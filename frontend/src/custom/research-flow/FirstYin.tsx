import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ResearchFirstYinItem, type ResearchFirstYinState } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { actionClass, inputClass, SessionTools, tableClass } from './SessionTools'
import { CopyPlanButton, QuickWatchlistButton, buildFirstYinPlan } from './trendActions'
import { SortableHeader, TrendKpiStrip, TrendNavigation, type SortDirection } from './trendWorkbench'

const STATES: Record<ResearchFirstYinState, { label: string; badgeClass: string }> = {
  divergence: { label: '首次分歧', badgeClass: 'border-warning/40 bg-warning/10 text-warning' },
  waiting: { label: '等待确认', badgeClass: 'border-accent/40 bg-accent/10 text-accent' },
  confirmed: { label: '修复确认', badgeClass: 'border-bull/40 bg-bull/10 text-bull' },
  failed: { label: '失效', badgeClass: 'border-bear/40 bg-bear/10 text-bear' },
  insufficient: { label: '证据不足', badgeClass: 'border-border bg-elevated/60 text-muted' },
}

const VOLUME_PATTERNS: Record<NonNullable<ResearchFirstYinItem['volume_pattern']>, { label: string; tone: string }> = {
  shrink: { label: '缩量分歧（筹码锁定佳）', tone: 'text-bull' },
  moderate: { label: '良性换手', tone: 'text-accent' },
  surge: { label: '放量分歧', tone: 'text-warning' },
  extreme: { label: '巨量分歧（警惕爆头）', tone: 'text-bear' },
}

const stateKeys = Object.keys(STATES) as ResearchFirstYinState[]
const percent = (value: number | null | undefined) => (value == null ? '—' : `${(value * 100).toFixed(1)}%`)
const eventKey = (item: ResearchFirstYinItem) => `${item.symbol}/${item.divergence_date}`

type FirstYinSortKey = 'divergence_date' | 'peak_boards' | 'repair' | 'turnover_ratio'

function RepairCorridorBar({ item }: { item: ResearchFirstYinItem }) {
  const confirm = item.confirm_line
  const failure = item.failure_line
  const current = item.latest_close
  if (confirm == null || failure == null || current == null || confirm <= failure) {
    return null
  }
  const minVal = Math.min(failure, current) * 0.995
  const maxVal = Math.max(confirm, current) * 1.005
  const span = Math.max(0.01, maxVal - minVal)
  const pos = (v: number) => `${Math.max(2, Math.min(98, ((v - minVal) / span) * 100)).toFixed(1)}%`

  return (
    <div className="rounded-lg border border-border/80 bg-elevated/30 p-3">
      <div className="mb-2 flex items-center justify-between text-xs text-secondary">
        <span>确认 / 失效攻防走廊</span>
        <span className="font-mono tabular-nums text-foreground">修复进度 {percent(item.repair)}</span>
      </div>
      <div className="relative my-4 h-2 rounded-full bg-elevated">
        <div
          className="absolute inset-y-0 rounded-full bg-accent/25"
          style={{
            left: pos(failure),
            width: `${Math.max(4, ((confirm - failure) / span) * 100).toFixed(1)}%`,
          }}
        />
        <div
          className="absolute top-1/2 h-3.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-bear"
          style={{ left: pos(failure) }}
          title={`失效线 ${fmtPrice(failure)}`}
        />
        <div
          className="absolute top-1/2 h-3.5 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-bull"
          style={{ left: pos(confirm) }}
          title={`确认线 ${fmtPrice(confirm)}`}
        />
        <div
          className="absolute top-1/2 h-4 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-foreground ring-2 ring-surface"
          style={{ left: pos(current) }}
          title={`回看日收盘 ${fmtPrice(current)}`}
        />
      </div>
      <div className="grid grid-cols-2 gap-2 text-xs">
        <div className="rounded border border-border/60 bg-surface px-2.5 py-1.5">
          <div className="text-muted">距确认线空间</div>
          <div className={`mt-0.5 font-mono tabular-nums ${item.dist_to_confirm != null && item.dist_to_confirm <= 0 ? 'text-bull' : 'text-accent'}`}>
            {item.dist_to_confirm == null
              ? '—'
              : item.dist_to_confirm <= 0
                ? `已站上 ${fmtPct(Math.abs(item.dist_to_confirm))}`
                : `需涨 ${fmtPct(item.dist_to_confirm)}`}
          </div>
        </div>
        <div className="rounded border border-border/60 bg-surface px-2.5 py-1.5">
          <div className="text-muted">距失效线缓冲</div>
          <div className={`mt-0.5 font-mono tabular-nums ${item.dist_to_failure != null && item.dist_to_failure < 0 ? 'text-bear' : 'text-foreground'}`}>
            {item.dist_to_failure != null ? fmtPct(item.dist_to_failure) : '—'}
          </div>
        </div>
      </div>
    </div>
  )
}

function RepairPathSvg({ item }: { item: ResearchFirstYinItem }) {
  const pts = item.daily_closes ?? []
  if (pts.length < 2) return null
  const values = pts.map(p => p.close)
  if (item.confirm_line != null) values.push(item.confirm_line)
  if (item.failure_line != null) values.push(item.failure_line)
  const minVal = Math.min(...values) * 0.99
  const maxVal = Math.max(...values) * 1.01
  const span = Math.max(0.01, maxVal - minVal)
  const width = 280
  const height = 84
  const padX = 12
  const padY = 10
  const toX = (idx: number) => padX + (idx / Math.max(1, pts.length - 1)) * (width - padX * 2)
  const toY = (val: number) => height - padY - ((val - minVal) / span) * (height - padY * 2)

  const polyline = pts.map((p, idx) => `${toX(idx).toFixed(1)},${toY(p.close).toFixed(1)}`).join(' ')

  return (
    <div className="rounded-lg border border-border/80 bg-elevated/20 p-2.5">
      <div className="mb-1 flex items-center justify-between text-xs text-secondary">
        <span>连板峰值 → 分歧 → 修复收盘路径</span>
        <span className="font-mono text-[11px] text-muted">{pts[0].date} ~ {pts[pts.length - 1].date}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-20 w-full" role="img" aria-label="首阴修复收盘走势图">
        {item.confirm_line != null && (
          <line
            x1={padX}
            y1={toY(item.confirm_line)}
            x2={width - padX}
            y2={toY(item.confirm_line)}
            stroke="currentColor"
            className="text-bull/60"
            strokeWidth="1"
            strokeDasharray="4 3"
          />
        )}
        {item.failure_line != null && (
          <line
            x1={padX}
            y1={toY(item.failure_line)}
            x2={width - padX}
            y2={toY(item.failure_line)}
            stroke="currentColor"
            className="text-bear/60"
            strokeWidth="1"
            strokeDasharray="4 3"
          />
        )}
        <polyline fill="none" stroke="currentColor" className="text-accent" strokeWidth="2" points={polyline} />
        {pts.map((p, idx) => (
          <circle
            key={p.date}
            cx={toX(idx)}
            cy={toY(p.close)}
            r={idx === 1 ? 3.5 : 2.8}
            className={idx === 1 ? 'fill-warning' : 'fill-accent'}
          >
            <title>{`${p.date}: ${fmtPrice(p.close)}`}</title>
          </circle>
        ))}
      </svg>
    </div>
  )
}

function FirstYinEvidence({
  item,
  watched,
  onSelectTheme,
}: {
  item: ResearchFirstYinItem
  watched: boolean
  onSelectTheme: (theme: string) => void
}) {
  const volInfo = item.volume_pattern ? VOLUME_PATTERNS[item.volume_pattern] : null
  const facts = [
    ['连板高标', `${item.peak_date} · ${item.peak_boards} 板`],
    ['首次分歧', `${item.divergence_date} · ${item.yin == null ? '阴阳未知' : item.yin ? '阴线' : '假阴/阳线'}`],
    ['分歧日涨跌 / 振幅', `${item.divergence_change != null ? fmtPct(item.divergence_change) : '—'} / ${percent(item.amplitude)}`],
    ['分歧日 / 回看日收盘', `${fmtPrice(item.divergence_close)} / ${fmtPrice(item.latest_close)}`],
    ['确认线 · 收盘站上', fmtPrice(item.confirm_line)],
    ['失效线 · 收盘跌破', fmtPrice(item.failure_line)],
    ['分歧换手 / 换手倍数', `${percent(item.turnover)} / ${item.turnover_ratio == null ? '—' : `${fmtPrice(item.turnover_ratio)} 倍`}`],
    ['修复窗口进度', `${item.sessions} / 3 个交易日`],
  ]

  return (
    <aside className="rounded-card border border-border bg-surface p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-[15px] font-semibold text-foreground">{item.name || item.symbol}</h2>
          <span className={`rounded border px-2 py-0.5 text-xs ${STATES[item.state].badgeClass}`}>
            {STATES[item.state].label}
          </span>
        </div>
        <span className="font-mono text-xs text-muted">{item.symbol}</span>
      </div>

      <p className="text-sm text-secondary">
        {item.reason}
        {item.result_date && ` · 判定日 ${item.result_date}`}
      </p>

      {volInfo && (
        <div className="rounded border border-border/70 bg-elevated/40 px-3 py-2 text-xs">
          <span className="text-muted">量能性质诊断：</span>
          <span className={`font-medium ${volInfo.tone}`}>{volInfo.label}</span>
        </div>
      )}

      <RepairCorridorBar item={item} />
      <RepairPathSvg item={item} />

      <dl className="grid grid-cols-2 gap-3 text-xs">
        {facts.map(([label, value]) => (
          <div key={label}>
            <dt className="text-secondary">{label}</dt>
            <dd className="mt-0.5 font-mono text-sm tabular-nums text-foreground">{value}</dd>
          </div>
        ))}
      </dl>

      <div>
        <h3 className="mb-1.5 text-xs font-medium text-secondary">当前题材归属（点击筛选）</h3>
        {item.themes.length ? (
          <div className="flex flex-wrap gap-1.5">
            {item.themes.map(theme => (
              <button
                key={theme}
                type="button"
                onClick={() => onSelectTheme(theme)}
                className="rounded-btn border border-border bg-elevated px-2 py-0.5 text-xs text-secondary hover:border-accent hover:text-accent"
              >
                {theme}
              </button>
            ))}
          </div>
        ) : (
          <p className="text-xs text-secondary">暂无可用的题材映射。</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
        <button
          type="button"
          className="inline-flex h-8 items-center rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90"
          onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined })}
        >
          查看个股 K 线
        </button>
        <QuickWatchlistButton
          symbol={item.symbol}
          name={item.name}
          watched={watched}
          note={`首阴回踩 ${item.peak_boards}板`}
        />
        <CopyPlanButton plan={buildFirstYinPlan(item)} showJournalLink />
      </div>
    </aside>
  )
}

export default function FirstYin() {
  const queryClient = useQueryClient()
  const [date, setDate] = useState('')
  const [state, setState] = useState<ResearchFirstYinState | ''>('')
  const [theme, setTheme] = useState('')
  const [search, setSearch] = useState('')
  const [minBoards, setMinBoards] = useState(3)
  const [volFilter, setVolFilter] = useState<'all' | 'healthy' | 'surge'>('all')
  const [sortKey, setSortKey] = useState<FirstYinSortKey>('divergence_date')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [key, setKey] = useState('')

  const watchlist = useQuery({ queryKey: QK.watchlist, queryFn: api.watchlistList })
  const session = useQuery({
    queryKey: QK.researchFirstYin(date || undefined),
    queryFn: () => api.researchFirstYin(date || undefined),
    staleTime: 30_000,
  })
  const data = session.data
  const latest = queryClient.getQueryData<Awaited<ReturnType<typeof api.researchFirstYin>>>(QK.researchFirstYin())
  const dates = [...new Set([...(data?.trading_dates ?? []), ...(latest?.trading_dates ?? [])])].sort()
  const items = data?.items ?? []

  const watchedSymbols = useMemo(
    () => new Set((watchlist.data?.symbols ?? []).map(entry => entry.symbol)),
    [watchlist.data?.symbols],
  )
  const themes = [...new Set(items.flatMap(item => item.themes))].sort((left, right) => left.localeCompare(right, 'zh'))

  const byFacet = useMemo(() => {
    const query = search.trim().toLowerCase()
    return items.filter(
      item =>
        (!theme || item.themes.includes(theme))
        && item.peak_boards >= minBoards
        && (volFilter === 'all'
          || (volFilter === 'healthy' && (item.volume_pattern === 'shrink' || item.volume_pattern === 'moderate'))
          || (volFilter === 'surge' && (item.volume_pattern === 'surge' || item.volume_pattern === 'extreme')))
        && (!query || `${item.symbol} ${item.name ?? ''} ${item.themes.join(' ')}`.toLowerCase().includes(query)),
    )
  }, [items, theme, minBoards, volFilter, search])

  const visible = useMemo(() => {
    const filtered = byFacet.filter(item => !state || item.state === state)
    const valOf = (item: ResearchFirstYinItem) => {
      switch (sortKey) {
        case 'divergence_date':
          return item.divergence_date
        case 'peak_boards':
          return item.peak_boards
        case 'repair':
          return item.repair ?? -999
        case 'turnover_ratio':
          return item.turnover_ratio ?? -999
      }
    }
    return [...filtered].sort((a, b) => {
      const av = valOf(a)
      const bv = valOf(b)
      const diff = typeof av === 'string' && typeof bv === 'string'
        ? (sortDir === 'asc' ? av.localeCompare(bv) : bv.localeCompare(av))
        : (sortDir === 'asc' ? Number(av) - Number(bv) : Number(bv) - Number(av))
      return diff !== 0 ? diff : a.symbol.localeCompare(b.symbol)
    })
  }, [byFacet, state, sortKey, sortDir])

  const selected = visible.find(item => eventKey(item) === key) ?? visible[0]

  const watchingCount = useMemo(
    () => byFacet.filter(item => item.state === 'divergence' || item.state === 'waiting').length,
    [byFacet],
  )
  const winStats = useMemo(() => {
    const confirmed = byFacet.filter(item => item.state === 'confirmed').length
    const failed = byFacet.filter(item => item.state === 'failed').length
    const decided = confirmed + failed
    return { confirmed, failed, decided, rate: decided > 0 ? confirmed / decided : null }
  }, [byFacet])
  const topThemes = useMemo(() => {
    const counts = new Map<string, number>()
    for (const item of items) {
      for (const t of item.themes) counts.set(t, (counts.get(t) ?? 0) + 1)
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3)
  }, [items])

  function handleSort(column: string) {
    const typed = column as FirstYinSortKey
    if (sortKey === typed) setSortDir(dir => (dir === 'asc' ? 'desc' : 'asc'))
    else {
      setSortKey(typed)
      setSortDir('desc')
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="首阴回踩" subtitle="追踪三板及以上首次分歧与其后 3 个交易日的收盘弱转强修复" />
      <TrendNavigation />
      <SessionTools
        date={date}
        onDate={value => { setDate(value); setTheme('') }}
        actual={data?.date}
        dates={dates}
        busy={session.isFetching}
        onRefresh={() => void session.refetch()}
      >
        {themes.length > 0 && (
          <select aria-label="题材筛选" className={inputClass} value={theme} onChange={event => setTheme(event.target.value)}>
            <option value="">全部题材</option>
            {themes.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        )}
        <select aria-label="连板高度" className={inputClass} value={minBoards} onChange={event => setMinBoards(Number(event.target.value))}>
          <option value={3}>高标 ≥ 3 板</option>
          <option value={4}>高标 ≥ 4 板</option>
          <option value={5}>高标 ≥ 5 板</option>
        </select>
        <select aria-label="量能性质筛选" className={inputClass} value={volFilter} onChange={event => setVolFilter(event.target.value as 'all' | 'healthy' | 'surge')}>
          <option value="all">全部量能</option>
          <option value="healthy">缩量 / 良性换手</option>
          <option value="surge">放量 / 巨量分歧</option>
        </select>
        <input
          aria-label="搜索首阴标的"
          placeholder="搜索代码 / 名称 / 题材"
          value={search}
          onChange={event => setSearch(event.target.value)}
          className="h-9 w-44 rounded-input border border-border bg-surface px-3 text-sm"
        />
      </SessionTools>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
        {session.isPending && <p role="status" className="text-sm text-secondary">正在回放本地连板与日线…</p>}
        {session.isError && <p role="alert" className="text-sm text-danger">首阴回踩读取失败，可刷新重试。</p>}
        {data && (
          <>
            <p className="mb-3 text-sm text-secondary">
              {data.date} · 回放近 {data.trading_dates.length} 个交易日 · {items.length} 个分歧事件 · 前复权收盘口径
            </p>
            {data.status === 'waiting_close' && <p className="text-sm text-warning">当日等待收盘；收盘后按日线重新判断。</p>}
            {data.status === 'daily_missing' && (
              <DataRecoveryHint
                className="mb-3"
                message="该日缺少可核对的日线或连板记录。"
                actions={[
                  { label: '前往同步日 K', to: '/data?open=daily', primary: true },
                  { label: '前往数据同步', to: '/data' },
                ]}
              />
            )}
            {data.status === 'ok' && (
              <>
                <TrendKpiStrip
                  items={[
                    {
                      label: '分歧事件总数',
                      value: byFacet.length,
                      hint: `全窗口共 ${items.length} 个高标分歧`,
                      onClick: () => setState(''),
                      active: state === '',
                    },
                    {
                      label: '窗口盯盘观察',
                      value: watchingCount,
                      hint: '首次分歧 + 等待确认（可点击过滤待确认）',
                      tone: watchingCount > 0 ? 'warning' : 'default',
                      onClick: () => setState(current => (current === 'waiting' ? '' : 'waiting')),
                      active: state === 'waiting',
                    },
                    {
                      label: '本窗口首阴修复胜率',
                      value: winStats.rate != null ? fmtPct(winStats.rate, 1).replace(/^\+/, '') : '—',
                      hint: `确认 ${winStats.confirmed} vs 失效 ${winStats.failed}`,
                      tone: winStats.rate != null && winStats.rate >= 0.5 ? 'bull' : 'accent',
                      onClick: () => setState(current => (current === 'confirmed' ? '' : 'confirmed')),
                      active: state === 'confirmed',
                    },
                    {
                      label: '活跃分歧题材 Top',
                      value: topThemes.length ? topThemes.map(([t]) => t).join(' · ') : '—',
                      hint: topThemes[0] ? `点击聚焦主分歧题材：${topThemes[0][0]}` : '暂无题材分布',
                      onClick: topThemes[0] ? () => setTheme(current => (current === topThemes[0][0] ? '' : topThemes[0][0])) : undefined,
                      active: Boolean(topThemes[0] && theme === topThemes[0][0]),
                    },
                  ]}
                />

                <div className="mb-4 flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={`${actionClass} ${!state ? 'border-accent bg-accent/10 text-accent' : ''}`}
                    aria-pressed={!state}
                    onClick={() => setState('')}
                  >
                    全部 {byFacet.length}
                  </button>
                  {stateKeys.map(value => (
                    <button
                      key={value}
                      type="button"
                      className={`${actionClass} ${state === value ? 'border-accent bg-accent/10 text-accent' : ''}`}
                      aria-pressed={state === value}
                      onClick={() => setState(value)}
                    >
                      {STATES[value].label} {byFacet.filter(item => item.state === value).length}
                    </button>
                  ))}
                </div>

                {!visible.length && <p className="text-sm text-secondary">当前回看窗口和筛选条件下没有匹配事件。</p>}
                {selected && (
                  <div className="grid min-h-[28rem] flex-1 gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(340px,2fr)] xl:items-stretch">
                    <div className="relative flex min-h-[26rem] flex-col overflow-hidden rounded-card border border-border bg-surface xl:min-h-0">
                      <div className="table-scroll min-h-0 flex-1 !max-h-none xl:absolute xl:inset-0">
                      <table className={`${tableClass} min-w-[760px]`}>
                        <thead>
                          <tr>
                            <th>证券</th>
                            <SortableHeader label="高标" sortKey="peak_boards" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <SortableHeader label="分歧日" sortKey="divergence_date" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <th>状态</th>
                            <SortableHeader label="量能" sortKey="turnover_ratio" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                            <th>确认线 / 失效线</th>
                            <SortableHeader label="修复进度" sortKey="repair" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                          </tr>
                        </thead>
                        <tbody>
                          {visible.map(item => {
                            const isSelected = eventKey(item) === eventKey(selected)
                            return (
                              <tr
                                key={eventKey(item)}
                                onClick={() => setKey(eventKey(item))}
                                className={`cursor-pointer transition-colors ${isSelected ? 'bg-elevated/70' : 'hover:bg-elevated/35'}`}
                              >
                                <td>
                                  <button
                                    type="button"
                                    className="font-medium text-accent hover:underline"
                                    aria-pressed={isSelected}
                                    onClick={event => {
                                      event.stopPropagation()
                                      setKey(eventKey(item))
                                    }}
                                  >
                                    {item.name || item.symbol}
                                  </button>
                                  {item.name && <div className="font-mono text-xs text-muted">{item.symbol}</div>}
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">{item.peak_boards} 板</td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div>{item.divergence_date}</div>
                                  {item.divergence_change != null && (
                                    <div className={`text-xs ${priceColorClass(item.divergence_change)}`}>
                                      {fmtPct(item.divergence_change)}
                                    </div>
                                  )}
                                </td>
                                <td>
                                  <span className={`inline-block rounded border px-1.5 py-0.5 text-xs ${STATES[item.state].badgeClass}`}>
                                    {STATES[item.state].label}
                                  </span>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div className={item.volume_pattern ? VOLUME_PATTERNS[item.volume_pattern].tone : 'text-secondary'}>
                                    {item.turnover_ratio != null ? `${fmtPrice(item.turnover_ratio)}x` : '—'}
                                  </div>
                                  <div className="text-xs text-muted">{percent(item.turnover)}</div>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums text-xs">
                                  <div className="text-bull">确 {fmtPrice(item.confirm_line)}</div>
                                  <div className="text-bear">失 {fmtPrice(item.failure_line)}</div>
                                </td>
                                <td className="whitespace-nowrap font-mono tabular-nums">
                                  <div>{percent(item.repair)}</div>
                                  {item.dist_to_confirm != null && (
                                    <div className="text-xs text-muted">
                                      {item.dist_to_confirm <= 0 ? '已突破' : `差 ${fmtPct(item.dist_to_confirm, 1)}`}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            )
                          })}
                        </tbody>
                      </table>
                      </div>
                    </div>
                    <FirstYinEvidence
                      item={selected}
                      watched={watchedSymbols.has(selected.symbol)}
                      onSelectTheme={tag => setTheme(current => (current === tag ? '' : tag))}
                    />
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </section>
  )
}
