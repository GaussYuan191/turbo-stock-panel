import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import type { TrendWorkbenchDimensions, TrendWorkbenchItem } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { CopyPlanButton, buildTrendRadarPlan } from './trendActions'
import {
  isTrendRisk,
  scoreDelta,
  SortableHeader,
  TrendBadge,
  TrendKpiStrip,
  TrendNavigation,
  useTrendWorkbench,
  type SortDirection,
} from './trendWorkbench'

const FILTERS = [
  { id: 'all', label: '全部', test: (_item: TrendWorkbenchItem) => true },
  { id: 'held', label: '我的持仓', test: (item: TrendWorkbenchItem) => item.held },
  { id: 'strengthening', label: '正在转强', test: (item: TrendWorkbenchItem) => item.state === 'strengthening' },
  { id: 'risk', label: '走弱或破位', test: (item: TrendWorkbenchItem) => isTrendRisk(item.state) },
  { id: 'strong', label: '保持强势', test: (item: TrendWorkbenchItem) => item.state === 'strong' },
  { id: 'insufficient', label: '数据不足', test: (item: TrendWorkbenchItem) => item.state === 'insufficient' },
]

const DIMENSION_SPECS: { key: keyof TrendWorkbenchDimensions; label: string; weight: number }[] = [
  { key: 'ma_alignment', label: '均线多头排列', weight: 25 },
  { key: 'above_ma60', label: '站上 60 日线', weight: 20 },
  { key: 'relative_strength', label: '20 日超额收益', weight: 20 },
  { key: 'drawdown_control', label: '20 日回撤控制', weight: 15 },
  { key: 'activity', label: '换手活跃度', weight: 15 },
  { key: 'macd_momentum', label: 'MACD 零上动量', weight: 10 },
  { key: 'above_ma20', label: '站上 20 日线', weight: 5 },
]

type RadarSortKey = 'default' | 'score' | 'delta_5d' | 'delta_20d' | 'excess_20d' | 'dist_ma60' | 'drawdown_20d'

function ScoreHistory({ history }: { history: TrendWorkbenchItem['history'] }) {
  const values = history.filter(point => point.score != null)
  if (!values.length) return <span className="text-muted">—</span>
  const first = values[0]
  const latest = values[values.length - 1]
  return (
    <div className="min-w-28">
      <div
        role="img"
        aria-label={`近期评分由 ${first.score} 到 ${latest.score}`}
        className="flex h-6 items-end gap-px border-b border-border"
        title={`${first.date} 至 ${latest.date}`}
      >
        {history.map(({ date, score }) => (
          <div key={date} className="h-full flex-1 content-end" title={`${date} · ${score ?? '数据不足'}`}>
            {score != null && (
              <div
                className={`min-h-px rounded-t-sm ${score >= 70 ? 'bg-bull/75' : score < 45 ? 'bg-bear/75' : 'bg-accent/70'}`}
                style={{ height: `${score}%` }}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

function ScoreTrajectorySvg({ history }: { history: TrendWorkbenchItem['history'] }) {
  const valid = history.filter((pt): pt is { date: string; score: number } => pt.score != null)
  if (valid.length < 2) return null
  const width = 300
  const height = 88
  const padX = 8
  const padY = 8
  const toX = (idx: number) => padX + (idx / Math.max(1, valid.length - 1)) * (width - padX * 2)
  const toY = (val: number) => height - padY - (Math.max(0, Math.min(100, val)) / 100) * (height - padY * 2)
  const polyline = valid.map((p, idx) => `${toX(idx).toFixed(1)},${toY(p.score).toFixed(1)}`).join(' ')

  return (
    <div className="rounded-lg border border-border/80 bg-elevated/25 p-2.5">
      <div className="mb-1 flex items-center justify-between text-xs text-secondary">
        <span>30 日评分轨迹（70 强势线 / 45 破位线）</span>
        <span className="font-mono text-[11px] text-muted">
          {valid[0].date} ~ {valid[valid.length - 1].date}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-[88px] w-full" role="img" aria-label="30日趋势评分曲线图">
        <line x1={padX} y1={toY(70)} x2={width - padX} y2={toY(70)} stroke="currentColor" className="text-bull/55" strokeWidth="1" strokeDasharray="4 3" />
        <line x1={padX} y1={toY(45)} x2={width - padX} y2={toY(45)} stroke="currentColor" className="text-bear/55" strokeWidth="1" strokeDasharray="4 3" />
        <polyline fill="none" stroke="currentColor" className="text-accent" strokeWidth="2" points={polyline} />
        {valid.map((p, idx) => (
          <circle
            key={p.date}
            cx={toX(idx)}
            cy={toY(p.score)}
            r={idx === valid.length - 1 ? 3.5 : 1.8}
            className={p.score >= 70 ? 'fill-bull' : p.score < 45 ? 'fill-bear' : 'fill-accent'}
          >
            <title>{`${p.date}: ${p.score}`}</title>
          </circle>
        ))}
      </svg>
    </div>
  )
}

function TrendDiagnosisCard({ item }: { item: TrendWorkbenchItem }) {
  const dims = item.dimensions
  const metrics = item.metrics

  const scoredDims = dims
    ? DIMENSION_SPECS.map(spec => ({ ...spec, value: dims[spec.key] })).filter(d => d.value != null)
    : []
  const bestDim = scoredDims.length ? [...scoredDims].sort((a, b) => (b.value ?? 0) - (a.value ?? 0))[0] : null
  const weakDim = scoredDims.length ? [...scoredDims].sort((a, b) => (a.value ?? 100) - (b.value ?? 100))[0] : null

  return (
    <aside className="rounded-card border border-border bg-surface p-4 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[15px] font-semibold text-foreground">{item.name || item.symbol}</h2>
            <TrendBadge state={item.state} />
            {item.held && (
              <span className="rounded border border-accent/40 bg-accent/10 px-1.5 py-0.5 text-xs text-accent">持仓</span>
            )}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="font-mono">{item.symbol}</span>
            {item.category && (
              <span className="rounded bg-elevated px-1.5 py-0.5 text-secondary">
                {item.category}{item.track ? ` · ${item.track}` : ''}
              </span>
            )}
          </div>
        </div>
        <div className="rounded-lg border border-border bg-elevated/40 px-3 py-1 text-center">
          <div className="text-[11px] text-secondary">综合评分</div>
          <div className="font-mono text-lg font-semibold tabular-nums text-foreground">{item.score ?? '—'}</div>
        </div>
      </div>

      {(bestDim || weakDim) && (
        <div className="grid grid-cols-2 gap-2 text-xs">
          {bestDim && (
            <div className="rounded border border-bull/30 bg-bull/5 px-2.5 py-1.5">
              <div className="text-muted">核心优势</div>
              <div className="mt-0.5 font-medium text-bull">
                {bestDim.label} ({bestDim.value})
              </div>
            </div>
          )}
          {weakDim && (
            <div className="rounded border border-warning/30 bg-warning/5 px-2.5 py-1.5">
              <div className="text-muted">主要短板</div>
              <div className="mt-0.5 font-medium text-warning">
                {weakDim.label} ({weakDim.value})
              </div>
            </div>
          )}
        </div>
      )}

      {dims && (
        <div className="space-y-2">
          <div className="text-xs font-medium text-secondary">七维趋势因子拆解（含权重）</div>
          <div className="space-y-1.5">
            {DIMENSION_SPECS.map(spec => {
              const val = dims[spec.key]
              const barColor =
                val == null
                  ? 'bg-muted/30'
                  : val >= 75
                    ? 'bg-bull'
                    : val >= 50
                      ? 'bg-accent'
                      : 'bg-warning'
              return (
                <div key={spec.key} className="grid grid-cols-[120px_1fr_36px] items-center gap-2 text-xs">
                  <span className="truncate text-secondary">
                    {spec.label} <span className="text-[11px] text-muted">({spec.weight})</span>
                  </span>
                  <div className="h-1.5 overflow-hidden rounded-full bg-elevated">
                    <div className={`h-full rounded-full ${barColor}`} style={{ width: `${val ?? 0}%` }} />
                  </div>
                  <span className="text-right font-mono tabular-nums text-foreground">{val ?? '—'}</span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      <ScoreTrajectorySvg history={item.history} />

      {metrics && (
        <dl className="grid grid-cols-2 gap-2.5 text-xs">
          <div className="rounded border border-border/60 bg-elevated/25 px-2.5 py-1.5">
            <dt className="text-muted">MA20 参考 / 偏离</dt>
            <dd className="mt-0.5 font-mono tabular-nums text-foreground">
              {fmtPrice(metrics.ma20)}{' '}
              <span className={priceColorClass(metrics.dist_ma20)}>({fmtPct(metrics.dist_ma20)})</span>
            </dd>
          </div>
          <div className="rounded border border-border/60 bg-elevated/25 px-2.5 py-1.5">
            <dt className="text-muted">MA60 参考 / 偏离</dt>
            <dd className="mt-0.5 font-mono tabular-nums text-foreground">
              {fmtPrice(metrics.ma60)}{' '}
              <span className={priceColorClass(metrics.dist_ma60)}>({fmtPct(metrics.dist_ma60)})</span>
            </dd>
          </div>
          <div className="rounded border border-border/60 bg-elevated/25 px-2.5 py-1.5">
            <dt className="text-muted">20 日峰值回撤</dt>
            <dd className="mt-0.5 font-mono tabular-nums text-bear">{fmtPct(-metrics.drawdown_20d)}</dd>
          </div>
          <div className="rounded border border-border/60 bg-elevated/25 px-2.5 py-1.5">
            <dt className="text-muted">换手比（10日/前20日）</dt>
            <dd className="mt-0.5 font-mono tabular-nums text-foreground">
              {metrics.turnover_ratio != null ? `${metrics.turnover_ratio.toFixed(2)} 倍` : '—'}
            </dd>
          </div>
        </dl>
      )}

      <div className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
        <button
          type="button"
          onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined })}
          className="inline-flex h-8 items-center rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90"
        >
          查看 K 线图
        </button>
        <CopyPlanButton plan={buildTrendRadarPlan(item)} label="复制跟踪计划" />
        <Link
          to="/research/trend-events"
          className="inline-flex h-8 items-center rounded-btn border border-border px-2.5 text-xs text-secondary hover:border-accent hover:text-accent"
        >
          趋势事件
        </Link>
      </div>
    </aside>
  )
}

export default function TrendRadar() {
  const workbench = useTrendWorkbench()
  const [filter, setFilter] = useState('all')
  const [category, setCategory] = useState('')
  const [onlyOutperform, setOnlyOutperform] = useState(false)
  const [search, setSearch] = useState('')
  const [sortKey, setSortKey] = useState<RadarSortKey>('default')
  const [sortDir, setSortDir] = useState<SortDirection>('desc')
  const [selectedSymbol, setSelectedSymbol] = useState('')

  const items = workbench.data?.items ?? []
  const categories = useMemo(
    () => [...new Set(items.flatMap(item => (item.category ? [item.category] : [])))].sort((a, b) => a.localeCompare(b, 'zh')),
    [items],
  )

  const stats = useMemo(() => {
    const scored = items.filter(item => item.score != null)
    const avgScore = scored.length ? Math.round(scored.reduce((acc, i) => acc + (i.score ?? 0), 0) / scored.length) : null
    const strongCount = items.filter(i => i.state === 'strong' || i.state === 'strengthening').length
    const heldRiskCount = items.filter(i => i.held && isTrendRisk(i.state)).length
    const excessKnown = items.filter(i => i.excess_20d != null)
    const outperformCount = excessKnown.filter(i => (i.excess_20d ?? 0) > 0).length
    return {
      total: items.length,
      strongCount,
      strongRatio: items.length ? strongCount / items.length : 0,
      avgScore,
      heldRiskCount,
      outperformRatio: excessKnown.length ? outperformCount / excessKnown.length : null,
      outperformCount,
      excessTotal: excessKnown.length,
    }
  }, [items])

  const rows = useMemo(() => {
    const query = search.trim().toLowerCase()
    const base = items.filter(
      item =>
        (FILTERS.find(candidate => candidate.id === filter)?.test(item) ?? true)
        && (!category || item.category === category)
        && (!onlyOutperform || (item.excess_20d ?? -1) > 0)
        && (!query || `${item.symbol} ${item.name ?? ''} ${item.category ?? ''} ${item.track ?? ''}`.toLowerCase().includes(query)),
    )

    if (sortKey === 'default') {
      return [...base].sort(
        (left, right) =>
          Number(isTrendRisk(right.state)) - Number(isTrendRisk(left.state))
          || Number(right.held) - Number(left.held)
          || (right.score ?? -1) - (left.score ?? -1)
          || left.symbol.localeCompare(right.symbol),
      )
    }

    const getMetric = (item: TrendWorkbenchItem): number => {
      switch (sortKey) {
        case 'score':
          return item.score ?? -999
        case 'delta_5d':
          return item.delta_5d ?? -999
        case 'delta_20d':
          return item.delta_20d ?? -999
        case 'excess_20d':
          return item.excess_20d ?? -999
        case 'dist_ma60':
          return item.metrics?.dist_ma60 ?? -999
        case 'drawdown_20d':
          return item.metrics?.drawdown_20d ?? 999
      }
    }

    return [...base].sort((a, b) => {
      const av = getMetric(a)
      const bv = getMetric(b)
      const diff = sortDir === 'asc' ? av - bv : bv - av
      return diff !== 0 ? diff : a.symbol.localeCompare(b.symbol)
    })
  }, [items, filter, category, onlyOutperform, search, sortKey, sortDir])

  const selected = rows.find(item => item.symbol === selectedSymbol) ?? rows[0]
  const navList = rows.map(({ symbol, name }) => ({ symbol, name }))

  function handleSort(column: string) {
    const typed = column as RadarSortKey
    if (sortKey === typed) {
      setSortDir(dir => (dir === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(typed)
      setSortDir(typed === 'drawdown_20d' ? 'asc' : 'desc')
    }
  }

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader
        title="趋势雷达"
        subtitle={workbench.data?.as_of ? `日线截至 ${workbench.data.as_of} · 20 日超额对照沪深 300 · 7 维量化打分` : '观察池与登记持仓'}
        right={
          <button
            type="button"
            disabled={workbench.isFetching}
            onClick={() => void workbench.refetch()}
            className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm disabled:opacity-50"
          >
            刷新评分
          </button>
        }
      />
      <TrendNavigation />

      <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-3 text-sm">
        {FILTERS.map(option => (
          <button
            key={option.id}
            type="button"
            aria-pressed={filter === option.id}
            onClick={() => setFilter(option.id)}
            className={`rounded-btn border px-2.5 py-1.5 ${
              filter === option.id ? 'border-accent bg-accent/10 text-accent' : 'border-border text-secondary'
            }`}
          >
            {option.label} <span className="font-mono text-xs">{items.filter(option.test).length}</span>
          </button>
        ))}
        {categories.length > 0 && (
          <select
            aria-label="雷达分类筛选"
            value={category}
            onChange={event => setCategory(event.target.value)}
            className="h-9 rounded-input border border-border bg-surface px-2"
          >
            <option value="">全部分类</option>
            {categories.map(value => (
              <option key={value} value={value}>{value}</option>
            ))}
          </select>
        )}
        <label className="flex items-center gap-1.5 text-secondary">
          <input type="checkbox" checked={onlyOutperform} onChange={event => setOnlyOutperform(event.target.checked)} />
          <span>跑赢沪深 300</span>
        </label>
        <input
          aria-label="搜索趋势雷达"
          placeholder="搜索代码 / 名称 / 分类"
          value={search}
          onChange={event => setSearch(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-3"
        />
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
        {workbench.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势数据读取失败，可刷新重试。</p>}
        {workbench.isPending && <p role="status" className="text-sm text-secondary">正在计算趋势评分…</p>}

        {workbench.data && (
          <TrendKpiStrip
            items={[
              {
                label: '强势结构占比',
                value: `${stats.strongCount}/${stats.total}`,
                hint: stats.total ? `强势+转强占比 ${fmtPct(stats.strongRatio, 0).replace(/^\+/, '')}` : '暂无标的',
                tone: 'bull',
                onClick: () => setFilter(current => (current === 'strong' ? 'all' : 'strong')),
                active: filter === 'strong',
              },
              {
                label: '平均趋势评分',
                value: stats.avgScore ?? '—',
                hint: '70+ 强势 · <45 结构破坏',
                tone: stats.avgScore != null && stats.avgScore >= 65 ? 'bull' : 'accent',
              },
              {
                label: '持仓风险警报',
                value: stats.heldRiskCount,
                hint: '已登记持仓处于走弱或破位（点击聚焦）',
                tone: stats.heldRiskCount > 0 ? 'bear' : 'default',
                onClick: () => setFilter(current => (current === 'risk' ? 'all' : 'risk')),
                active: filter === 'risk',
              },
              {
                label: '20 日跑赢沪深 300',
                value: stats.outperformRatio != null ? fmtPct(stats.outperformRatio, 0).replace(/^\+/, '') : '—',
                hint: `${stats.outperformCount}/${stats.excessTotal} 只超额为正`,
                tone: 'accent',
                onClick: () => setOnlyOutperform(v => !v),
                active: onlyOutperform,
              },
            ]}
          />
        )}

        {workbench.data && items.some(item => item.state === 'insufficient') && (
          <DataRecoveryHint
            compact
            className="mb-3"
            message="部分标的历史日 K 不足，趋势评分显示为「数据不足」。"
            actions={[{ label: '同步日 K 补齐评分', to: '/data?open=daily' }]}
          />
        )}

        {workbench.data && !rows.length && (
          items.length === 0 ? (
            <DataRecoveryHint
              message="暂无观察池或登记持仓标的。"
              actions={[
                { label: '管理自选', to: '/watchlist', primary: true },
                { label: '登记持仓', to: '/lots' },
              ]}
            />
          ) : (
            <p className="text-sm text-secondary">当前筛选条件下暂无标的。</p>
          )
        )}

        {rows.length > 0 && (
          <div className="grid min-h-[28rem] flex-1 gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(340px,2fr)] xl:items-stretch">
            <div className="relative flex min-h-[26rem] flex-col overflow-hidden rounded-card border border-border bg-surface xl:min-h-0">
              <div className="table-scroll min-h-0 flex-1 !max-h-none xl:absolute xl:inset-0">
              <table className="w-full min-w-[820px] text-left text-xs">
                <thead className="bg-elevated text-secondary">
                  <tr>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">证券</th>
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">状态</th>
                    <SortableHeader label="评分" sortKey="score" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <SortableHeader label="5日" sortKey="delta_5d" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <SortableHeader label="20日" sortKey="delta_20d" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <SortableHeader label="20日超额" sortKey="excess_20d" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <SortableHeader label="距MA60" sortKey="dist_ma60" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <SortableHeader label="20日回撤" sortKey="drawdown_20d" activeKey={sortKey} sortDir={sortDir} onSort={handleSort} />
                    <th scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">近期轨迹</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {rows.map(item => {
                    const isSelected = selected?.symbol === item.symbol
                    return (
                      <tr
                        key={item.symbol}
                        onClick={() => setSelectedSymbol(item.symbol)}
                        className={`cursor-pointer transition-colors ${isSelected ? 'bg-elevated/70' : 'hover:bg-elevated/35'}`}
                      >
                        <td className="px-3 py-2.5">
                          <button
                            type="button"
                            className="font-medium text-accent hover:underline"
                            onClick={event => {
                              event.stopPropagation()
                              openStockPreview({ symbol: item.symbol, name: item.name, navList })
                            }}
                          >
                            {item.name || item.symbol}
                          </button>
                          <div className="whitespace-nowrap text-xs text-muted">
                            <span className="font-mono">{item.symbol}</span>
                            {item.held ? ' · 持仓' : ''}
                            {item.category ? ` · ${item.category}` : ''}
                          </div>
                        </td>
                        <td className="px-3 py-2.5"><TrendBadge state={item.state} /></td>
                        <td className="px-3 py-2.5 font-mono tabular-nums">{item.score ?? '—'}</td>
                        <td className={`px-3 py-2.5 font-mono tabular-nums ${priceColorClass(item.delta_5d)}`}>{scoreDelta(item.delta_5d)}</td>
                        <td className={`px-3 py-2.5 font-mono tabular-nums ${priceColorClass(item.delta_20d)}`}>{scoreDelta(item.delta_20d)}</td>
                        <td className={`px-3 py-2.5 font-mono tabular-nums ${priceColorClass(item.excess_20d)}`}>{fmtPct(item.excess_20d)}</td>
                        <td className={`px-3 py-2.5 font-mono tabular-nums ${priceColorClass(item.metrics?.dist_ma60)}`}>
                          {fmtPct(item.metrics?.dist_ma60)}
                        </td>
                        <td className="px-3 py-2.5 font-mono tabular-nums text-bear">
                          {item.metrics ? fmtPct(-item.metrics.drawdown_20d, 1) : '—'}
                        </td>
                        <td className="px-3 py-2.5"><ScoreHistory history={item.history} /></td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              </div>
            </div>

            {selected && <TrendDiagnosisCard item={selected} />}
          </div>
        )}
      </div>
    </section>
  )
}
