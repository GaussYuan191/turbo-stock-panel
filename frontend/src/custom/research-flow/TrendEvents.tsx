import { useSearchParams } from 'react-router-dom'
import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type TrendEvent } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { CopyPlanButton } from './trendActions'
import { SortableHeader, TrendKpiStrip, TrendNavigation, useTrendWorkbench, type SortDirection } from './trendWorkbench'

const RULE_META: Record<TrendEvent['rule'], { label: string; badgeClass: string; kind: 'risk' | 'opportunity' }> = {
  below_ma60: {
    label: '跌破 MA60',
    badgeClass: 'border-bear/40 bg-bear/10 text-bear',
    kind: 'risk',
  },
  above_high20: {
    label: '突破近 20 日收盘高点',
    badgeClass: 'border-bull/40 bg-bull/10 text-bull',
    kind: 'opportunity',
  },
  down_5pct: {
    label: '单日下跌至少 5%',
    badgeClass: 'border-warning/40 bg-warning/10 text-warning',
    kind: 'risk',
  },
}

const STATE_META: Record<TrendEvent['state'], { label: string; badgeClass: string }> = {
  active: { label: '仍成立', badgeClass: 'border-accent/40 bg-accent/10 text-accent' },
  recovered: { label: '已恢复', badgeClass: 'border-border bg-elevated/60 text-secondary' },
  unknown: { label: '待补行情', badgeClass: 'border-border bg-elevated/40 text-muted' },
}

const PAGE_SIZE = 100
type EventSortKey = 'date' | 'change_since'

function formatEventBullet(event: TrendEvent): string {
  const name = event.name ? `${event.name}(${event.symbol})` : event.symbol
  const delta = event.change_since != null ? `，触发后涨跌 ${fmtPct(event.change_since)}` : ''
  return `[趋势事件] ${event.date} · ${name} 触发「${RULE_META[event.rule].label}」(触发价 ${fmtPrice(event.trigger_price)} / 阈值 ${fmtPrice(event.threshold)}) · 当前${STATE_META[event.state].label}${delta}`
}

export default function TrendEvents() {
  const [params, setParams] = useSearchParams()
  const day = params.get('date')
  const workbench = useTrendWorkbench()
  const queries = useQueryClient()
  const [showArchive, setShowArchive] = useState(false)
  const archive = useQuery({ queryKey: QK.trendEventArchive, queryFn: api.researchTrendArchive, enabled: showArchive })
  const save = useMutation({
    mutationFn: api.archiveResearchTrendEvents,
    onSuccess: () => queries.invalidateQueries({ queryKey: QK.trendEventArchive }),
  })
  const [direction, setDirection] = useState('')
  const [ruleFilter, setRuleFilter] = useState<TrendEvent['rule'] | ''>('')
  const [state, setState] = useState('')
  const [windowDays, setWindowDays] = useState<'all' | '5' | '20'>('all')
  const [heldOnly, setHeldOnly] = useState(false)
  const [search, setSearch] = useState('')
  const [viewMode, setViewMode] = useState<'stream' | 'grouped'>('stream')
  const [sortKey, setSortKey] = useState<EventSortKey>('date')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [page, setPage] = useState(1)

  const source = showArchive ? archive : workbench
  const events = source.data?.events ?? []

  const recentCutoffs = useMemo(() => {
    const distinctDates = [...new Set(events.map(e => e.date))].sort()
    return {
      d5: distinctDates.length >= 5 ? distinctDates[distinctDates.length - 5] : distinctDates[0] ?? '',
      d20: distinctDates.length >= 20 ? distinctDates[distinctDates.length - 20] : distinctDates[0] ?? '',
    }
  }, [events])

  const kpi = useMemo(() => {
    const heldActiveRisk = events.filter(e => e.held && RULE_META[e.rule].kind === 'risk' && e.state === 'active').length
    const activeBreakout = events.filter(e => e.rule === 'above_high20' && e.state === 'active').length
    const recent5Count = recentCutoffs.d5 ? events.filter(e => e.date >= recentCutoffs.d5).length : events.length

    const summarizeRule = (rule: TrendEvent['rule']) => {
      const vals = events
        .filter(e => e.rule === rule && e.change_since != null)
        .map(e => e.change_since as number)
      if (!vals.length) return { avg: null, count: 0 }
      return { avg: vals.reduce((acc, v) => acc + v, 0) / vals.length, count: vals.length }
    }
    return {
      heldActiveRisk,
      activeBreakout,
      recent5Count,
      breakoutPerf: summarizeRule('above_high20'),
      ma60BreakPerf: summarizeRule('below_ma60'),
    }
  }, [events, recentCutoffs])

  const visible = useMemo(() => {
    const query = search.trim().toLowerCase()
    const filtered = events.filter(
      event =>
        (!day || event.date === day) && (!direction || RULE_META[event.rule].kind === direction)
        && (!ruleFilter || event.rule === ruleFilter)
        && (!state || event.state === state)
        && (!heldOnly || event.held)
        && (windowDays === 'all'
          || (windowDays === '5' && (!recentCutoffs.d5 || event.date >= recentCutoffs.d5))
          || (windowDays === '20' && (!recentCutoffs.d20 || event.date >= recentCutoffs.d20)))
        && (!query || `${event.symbol} ${event.name ?? ''}`.toLowerCase().includes(query)),
    )
    return [...filtered].sort((a, b) => {
      if (sortKey === 'change_since') {
        const av = a.change_since ?? -999
        const bv = b.change_since ?? -999
        const diff = sortDir === 'asc' ? av - bv : bv - av
        return diff !== 0 ? diff : b.date.localeCompare(a.date)
      }
      const dateDiff = sortDir === 'asc' ? a.date.localeCompare(b.date) : b.date.localeCompare(a.date)
      return dateDiff !== 0 ? dateDiff : a.id.localeCompare(b.id)
    })
  }, [events, day, direction, ruleFilter, state, heldOnly, windowDays, recentCutoffs, search, sortKey, sortDir])

  const groupedBySymbol = useMemo(() => {
    const map = new Map<string, { symbol: string; name?: string | null; held?: boolean; items: TrendEvent[] }>()
    for (const event of visible) {
      const existing = map.get(event.symbol)
      if (existing) {
        existing.items.push(event)
      } else {
        map.set(event.symbol, { symbol: event.symbol, name: event.name, held: event.held, items: [event] })
      }
    }
    return [...map.values()].map(group => ({
      ...group,
      items: [...group.items].sort((a, b) => b.date.localeCompare(a.date)),
    }))
  }, [visible])

  const navList = [...new Map(visible.map(event => [event.symbol, { symbol: event.symbol, name: event.name }])).values()]

  function handleSort(column: string) {
    const typed = column as EventSortKey
    if (sortKey === typed) setSortDir(dir => (dir === 'asc' ? 'desc' : 'asc'))
    else {
      setSortKey(typed)
      setSortDir('desc')
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader
        title="趋势事件"
        subtitle={showArchive ? '显示首次归档时的触发与对照结果' : '近 60 根已收盘日线重算 · 触发价与阈值均为前复权价'}
        right={
          <button
            type="button"
            disabled={source.isFetching}
            onClick={() => void source.refetch()}
            className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm disabled:opacity-50"
          >
            刷新事件
          </button>
        }
      />
      <TrendNavigation />
      {day && <button className="text-xs text-accent" onClick={() => setParams({})}>触发日 {day} · 清除日期 ×</button>}
      <div className="flex flex-wrap items-center gap-2.5 border-b border-border px-5 py-3 text-sm">
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={showArchive}
            onChange={event => { setShowArchive(event.target.checked); setPage(1) }}
          />
          查看归档
        </label>
        {!showArchive && (
          <button
            type="button"
            disabled={save.isPending || !events.length}
            onClick={() => save.mutate()}
            className="rounded-btn border border-border px-2.5 py-1.5 disabled:opacity-50"
          >
            归档回放事件
          </button>
        )}
        <select
          aria-label="事件方向"
          value={direction}
          onChange={event => { setDirection(event.target.value); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部方向</option>
          <option value="risk">风险事件</option>
          <option value="opportunity">机会事件</option>
        </select>
        <select
          aria-label="触发规则"
          value={ruleFilter}
          onChange={event => { setRuleFilter(event.target.value as TrendEvent['rule'] | ''); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部规则</option>
          {(Object.keys(RULE_META) as TrendEvent['rule'][]).map(key => (
            <option key={key} value={key}>{RULE_META[key].label}</option>
          ))}
        </select>
        <select
          aria-label="事件状态"
          value={state}
          onChange={event => { setState(event.target.value); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="">全部状态</option>
          {(Object.keys(STATE_META) as TrendEvent['state'][]).map(key => (
            <option key={key} value={key}>{STATE_META[key].label}</option>
          ))}
        </select>
        <select
          aria-label="时间窗口"
          value={windowDays}
          onChange={event => { setWindowDays(event.target.value as 'all' | '5' | '20'); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2"
        >
          <option value="all">全部 60 日</option>
          <option value="20">近 20 日</option>
          <option value="5">近 5 日</option>
        </select>
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={heldOnly}
            onChange={event => { setHeldOnly(event.target.checked); setPage(1) }}
          />
          仅持仓相关
        </label>
        <input
          aria-label="搜索趋势事件"
          placeholder="搜索代码或名称"
          value={search}
          onChange={event => { setSearch(event.target.value); setPage(1) }}
          className="h-9 w-40 rounded-input border border-border bg-surface px-3"
        />
        <div className="ml-auto inline-flex rounded-btn border border-border bg-surface p-0.5 text-xs">
          <button
            type="button"
            aria-pressed={viewMode === 'stream'}
            onClick={() => setViewMode('stream')}
            className={`rounded px-2.5 py-1 ${viewMode === 'stream' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
          >
            时间流
          </button>
          <button
            type="button"
            aria-pressed={viewMode === 'grouped'}
            onClick={() => setViewMode('grouped')}
            className={`rounded px-2.5 py-1 ${viewMode === 'grouped' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
          >
            按标的聚合
          </button>
        </div>
        <span className="text-secondary">{visible.length} 条事件</span>
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
        {save.isSuccess && <p role="status" className="mb-3 text-sm text-secondary">新增归档 {save.data.added} 条。</p>}
        {save.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势事件归档失败，可重试。</p>}
        {source.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势事件读取失败，可刷新重试。</p>}
        {source.isPending && <p role="status" className="text-sm text-secondary">正在读取趋势事件…</p>}

        {source.data && (
          <TrendKpiStrip
            items={[
              {
                label: '活跃持仓风险警报',
                value: kpi.heldActiveRisk,
                hint: '已登记持仓仍成立的破位/大跌事件（点击过滤）',
                tone: kpi.heldActiveRisk > 0 ? 'bear' : 'default',
                active: heldOnly && direction === 'risk' && state === 'active',
                onClick: () => {
                  const isActive = heldOnly && direction === 'risk' && state === 'active'
                  if (isActive) {
                    setHeldOnly(false); setDirection(''); setRuleFilter(''); setState('')
                  } else {
                    setHeldOnly(true); setDirection('risk'); setRuleFilter(''); setState('active')
                  }
                  setPage(1)
                },
              },
              {
                label: '活跃 20 日突破机会',
                value: kpi.activeBreakout,
                hint: '突破近 20 日收盘高点且仍成立（点击过滤）',
                tone: kpi.activeBreakout > 0 ? 'bull' : 'default',
                active: ruleFilter === 'above_high20' && state === 'active',
                onClick: () => {
                  const isActive = ruleFilter === 'above_high20' && state === 'active'
                  if (isActive) {
                    setRuleFilter(''); setState(''); setDirection('')
                  } else {
                    setHeldOnly(false); setDirection(''); setRuleFilter('above_high20'); setState('active')
                  }
                  setPage(1)
                },
              },
              {
                label: '近 5 日新增异动',
                value: kpi.recent5Count,
                hint: '最近 5 个交易日内触发的新事件',
                tone: 'accent',
                active: windowDays === '5',
                onClick: () => { setWindowDays(w => (w === '5' ? 'all' : '5')); setPage(1) },
              },
              {
                label: '规则触发后平均涨跌',
                value: `${kpi.breakoutPerf.avg != null ? fmtPct(kpi.breakoutPerf.avg, 1) : '—'} / ${kpi.ma60BreakPerf.avg != null ? fmtPct(kpi.ma60BreakPerf.avg, 1) : '—'}`,
                hint: `突破20日高点 (${kpi.breakoutPerf.count}) vs 跌破MA60 (${kpi.ma60BreakPerf.count})`,
                tone: 'default',
              },
            ]}
          />
        )}

        {source.data && !visible.length && (
          events.length === 0 ? (
            <DataRecoveryHint
              message="当前暂无趋势事件，可能是本地日线覆盖不足或自选/持仓为空。"
              actions={[
                { label: '前往同步日 K', to: '/data?open=daily', primary: true },
                { label: '管理自选', to: '/watchlist' },
              ]}
            />
          ) : (
            <p className="text-sm text-secondary">当前筛选条件下暂无事件。</p>
          )
        )}

        {visible.length > 0 && viewMode === 'stream' && (
          <>
            <div className="flex min-h-[24rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
              <div className="table-scroll min-h-0 flex-1 !max-h-none">
              <table className="w-full min-w-[880px] text-left text-xs">
                <thead className="bg-elevated text-secondary">
                  <tr>
                    <SortableHeader label="触发日" sortKey="date" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">证券</th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">触发条件</th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">触发价</th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">阈值</th>
                    <SortableHeader label="触发后涨跌" sortKey="change_since" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">
                      {showArchive ? '归档时状态' : '当前状态'}
                    </th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">对照日</th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {visible.slice(0, page * PAGE_SIZE).map(event => (
                    <tr key={event.id}>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono tabular-nums">{event.date}</td>
                      <td className="px-3 py-2.5">
                        <button
                          type="button"
                          className="text-accent hover:underline"
                          onClick={() => openStockPreview({ symbol: event.symbol, name: event.name, navList })}
                        >
                          {event.name || event.symbol}
                        </button>
                        {event.held && <span className="ml-1.5 rounded bg-accent/10 px-1 py-0.5 text-[11px] text-accent">持仓</span>}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={`inline-block rounded border px-2 py-0.5 text-xs ${RULE_META[event.rule].badgeClass}`}>
                          {RULE_META[event.rule].label}
                        </span>
                      </td>
                      <td className="px-3 py-2.5 font-mono tabular-nums">{fmtPrice(event.trigger_price)}</td>
                      <td className="px-3 py-2.5 font-mono tabular-nums">{fmtPrice(event.threshold)}</td>
                      <td className={`px-3 py-2.5 font-mono tabular-nums ${priceColorClass(event.change_since)}`}>
                        {fmtPct(event.change_since)}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className={`inline-block rounded border px-1.5 py-0.5 text-xs ${STATE_META[event.state].badgeClass}`}>
                          {STATE_META[event.state].label}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 font-mono text-xs text-secondary">{event.comparison_date ?? '—'}</td>
                      <td className="px-3 py-2.5">
                        <CopyPlanButton plan={formatEventBullet(event)} label="复制要点" compact />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </div>
            {visible.length > page * PAGE_SIZE && (
              <button
                type="button"
                onClick={() => setPage(current => current + 1)}
                className="mt-3 self-start rounded-btn border border-border px-3 py-2 text-sm"
              >
                显示更多
              </button>
            )}
          </>
        )}

        {visible.length > 0 && viewMode === 'grouped' && (
          <div className="grid gap-3 md:grid-cols-2">
            {groupedBySymbol.map(group => (
              <div key={group.symbol} className="rounded-card border border-border bg-surface p-4">
                <div className="mb-3 flex items-center justify-between gap-2 border-b border-border/70 pb-2">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      className="text-[15px] font-semibold text-accent hover:underline"
                      onClick={() => openStockPreview({ symbol: group.symbol, name: group.name, navList })}
                    >
                      {group.name || group.symbol}
                    </button>
                    <span className="font-mono text-xs text-muted">{group.symbol}</span>
                    {group.held && <span className="rounded bg-accent/10 px-1.5 py-0.5 text-xs text-accent">持仓</span>}
                  </div>
                  <span className="text-xs text-secondary">{group.items.length} 条记录</span>
                </div>
                <ol className="space-y-2 text-xs">
                  {group.items.map(event => (
                    <li key={event.id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-border/60 bg-elevated/30 px-2.5 py-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-muted">{event.date}</span>
                        <span className={`rounded border px-1.5 py-0.5 ${RULE_META[event.rule].badgeClass}`}>
                          {RULE_META[event.rule].label}
                        </span>
                        <span className={`rounded border px-1.5 py-0.5 ${STATE_META[event.state].badgeClass}`}>
                          {STATE_META[event.state].label}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 font-mono tabular-nums">
                        <span className="text-secondary">
                          {fmtPrice(event.trigger_price)} / 阈 {fmtPrice(event.threshold)}
                        </span>
                        <span className={priceColorClass(event.change_since)}>{fmtPct(event.change_since)}</span>
                      </div>
                    </li>
                  ))}
                </ol>
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}
