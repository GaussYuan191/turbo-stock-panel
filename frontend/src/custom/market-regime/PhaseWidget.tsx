import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, MARKET_PHASE_COLORS, MARKET_PHASE_LABELS, REGIME_STATE_LABELS } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { phaseWindow } from './historyMetrics'

const pct = (value?: number | null) => value == null ? '—' : Math.round(value * 100) + '%'

export default function PhaseWidget({ asOf }: { asOf?: string }) {
  const query = useQuery({
    queryKey: QK.regimeHistory({ end: asOf, limit: 250 }),
    queryFn: () => api.regimeHistory(undefined, asOf, 250),
    staleTime: 300_000,
  })
  const days = phaseWindow(query.data?.rows ?? [], asOf)
  const latest = days.at(-1)
  const row = latest?.row
  return <section className="h-full overflow-auto rounded-card border border-border bg-surface p-3 text-xs text-secondary">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-semibold text-foreground">情绪周期 · 近 20 个交易日</h2>
      <span>{row?.date} {asOf && asOf !== row?.date && `（截至 ${asOf}）`}</span>
    </div>
    {query.isError && <button className="mt-2 text-warning" onClick={() => void query.refetch()}>获取失败，点击重试</button>}
    {query.isLoading && <p>正在加载市场阶段…</p>}
    {!latest && query.isSuccess && <p className="mt-3">暂无环境历史，请在市场环境页检查数据。</p>}
    {latest && row && <>
      <div className="my-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        <span>环境 <b>{REGIME_STATE_LABELS[row.state]}</b></span>
        <span>阶段 {row.phase ? <b className="regime-tone" style={{ '--metric-color': MARKET_PHASE_COLORS[row.phase] } as React.CSSProperties}>
          {MARKET_PHASE_LABELS[row.phase]} · {latest.lowerBound ? '至少 ' : ''}{latest.streak} 天
        </b> : '—'}</span>
        <span>晋级率<b className="ml-1">{pct(row.promo_rate)}</b></span>
        <span>梯队完整度 <b>{pct(row.ladder_completeness)}</b></span>
      </div>
      <div className="flex gap-1">
        {days.map(({ row: d, streak, lowerBound }) => {
          const label = d.phase ? MARKET_PHASE_LABELS[d.phase] : '未知'
          const title = `${d.date} · ${REGIME_STATE_LABELS[d.state]} · ${label}${d.phase ? (lowerBound ? ' 至少 ' : ' ') + streak + ' 天' : ''} · 晋级率 ${pct(d.promo_rate)} · 梯队完整度 ${pct(d.ladder_completeness)}`
          return <Link key={d.date} to={`/regime?phaseDate=${d.date}`} title={title} aria-label={title}
            className="flex h-10 min-w-0 flex-1 items-end rounded bg-elevated hover:ring-1 hover:ring-accent focus-visible:ring-1">
            <span className="w-full rounded" style={{ background: d.phase ? MARKET_PHASE_COLORS[d.phase] : 'hsl(var(--border))', height: d.promo_rate == null ? 3 : 4 + d.promo_rate * 34 }} />
          </Link>
        })}
      </div>
      <div className="mt-2 flex flex-wrap justify-between gap-2 text-[10px] text-muted">
        <span>{days[0].row.date}</span><span>共 {days.length} 日 · 颜色为阶段，柱高为晋级率 · 点击回看</span><span>{row.date}</span>
      </div>
    </>}
    <nav className="mt-2 flex flex-wrap gap-3 text-accent">
      <Link to="/regime">市场背景</Link><Link to="/screener">候选</Link>
      <Link to="/backtest">信号归因</Link><Link to="/research/portfolio">持仓风险</Link>
      {days.length > 1 && <Link to={'/research/trend-events?date=' + days[days.length - 2].row.date}>上一交易日趋势信号</Link>}
    </nav>
  </section>
}
