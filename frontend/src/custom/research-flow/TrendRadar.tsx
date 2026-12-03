import { useState } from 'react'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import type { TrendWorkbenchItem } from '@/lib/api'
import { fmtPct, priceColorClass } from '@/lib/format'
import { isTrendRisk, scoreDelta, TrendBadge, TrendNavigation, useTrendWorkbench } from './trendWorkbench'

const filters = [
  { id: 'all', label: '全部', test: (_item: TrendWorkbenchItem) => true },
  { id: 'held', label: '我的持仓', test: (item: TrendWorkbenchItem) => item.held },
  { id: 'strengthening', label: '正在转强', test: (item: TrendWorkbenchItem) => item.state === 'strengthening' },
  { id: 'risk', label: '走弱或破位', test: (item: TrendWorkbenchItem) => isTrendRisk(item.state) },
  { id: 'strong', label: '保持强势', test: (item: TrendWorkbenchItem) => item.state === 'strong' },
  { id: 'insufficient', label: '数据不足', test: (item: TrendWorkbenchItem) => item.state === 'insufficient' },
]

function ScoreHistory({ history }: { history: TrendWorkbenchItem['history'] }) {
  const values = history.filter(point => point.score != null)
  if (!values.length) return <span className="text-muted">—</span>
  const first = values[0]
  const latest = values[values.length - 1]
  return (
    <div className="min-w-28">
      <div role="img" aria-label={`近期评分由 ${first.score} 到 ${latest.score}`}
        className="flex h-6 items-end gap-px border-b border-border" title={`${first.date} 至 ${latest.date}`}>
        {history.map(({ date, score }) => (
          <div key={date} className="h-full flex-1 content-end" title={`${date} · ${score ?? '数据不足'}`}>
            {score != null && <div className="min-h-px rounded-t-sm bg-accent/70" style={{ height: `${score}%` }} />}
          </div>
        ))}
      </div>
    </div>
  )
}

export default function TrendRadar() {
  const workbench = useTrendWorkbench()
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')
  const items = workbench.data?.items ?? []
  const query = search.trim().toLowerCase()
  const rows = items.filter(item =>
    (filters.find(candidate => candidate.id === filter)?.test(item) ?? true)
    && `${item.symbol} ${item.name ?? ''}`.toLowerCase().includes(query),
  ).sort((left, right) =>
    Number(isTrendRisk(right.state)) - Number(isTrendRisk(left.state))
      || Number(right.held) - Number(left.held)
      || (right.score ?? -1) - (left.score ?? -1)
      || left.symbol.localeCompare(right.symbol),
  )
  const navList = rows.map(({ symbol, name }) => ({ symbol, name }))

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="趋势雷达" subtitle={workbench.data?.as_of ? `日线截至 ${workbench.data.as_of} · 20 日超额对照沪深 300` : '观察池与登记持仓'}
        right={<button type="button" disabled={workbench.isFetching} onClick={() => void workbench.refetch()}
          className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm disabled:opacity-50">刷新评分</button>} />
      <TrendNavigation />
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-3 text-sm">
        {filters.map(option => (
          <button key={option.id} type="button" aria-pressed={filter === option.id} onClick={() => setFilter(option.id)}
            className={`rounded-btn border px-2.5 py-1.5 ${filter === option.id ? 'border-accent bg-accent/10 text-accent' : 'border-border text-secondary'}`}>
            {option.label} <span className="font-mono text-xs">{items.filter(option.test).length}</span>
          </button>
        ))}
        <input aria-label="搜索趋势雷达" placeholder="搜索代码或名称" value={search} onChange={event => setSearch(event.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-3" />
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-5">
        {workbench.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势数据读取失败，可刷新重试。</p>}
        {workbench.isPending && <p role="status" className="text-sm text-secondary">正在计算趋势评分…</p>}
        {workbench.data && !rows.length && <p className="text-sm text-secondary">当前筛选条件下暂无标的。</p>}
        {rows.length > 0 && <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table className="w-full min-w-[840px] text-left text-sm">
            <thead className="bg-elevated/40 text-secondary"><tr>
              {['证券', '趋势状态', '评分', '5 日变化', '20 日变化', '20 日超额', '近期评分轨迹', '评分日 / 覆盖'].map(title =>
                <th key={title} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{title}</th>,
              )}
            </tr></thead>
            <tbody className="divide-y divide-border/60">
              {rows.map(item => <tr key={item.symbol}>
                <td className="px-3 py-2.5">
                  <button type="button" className="text-accent hover:underline"
                    onClick={() => openStockPreview({ symbol: item.symbol, name: item.name, navList })}>{item.name || item.symbol}</button>
                  <div className="whitespace-nowrap text-xs text-muted">{item.symbol}{item.held ? ' · 持仓' : ''}</div>
                </td>
                <td className="px-3 py-2.5"><TrendBadge state={item.state} /></td>
                <td className="px-3 py-2.5 font-mono">{item.score ?? '—'}</td>
                <td className={`px-3 py-2.5 font-mono ${priceColorClass(item.delta_5d)}`}>{scoreDelta(item.delta_5d)}</td>
                <td className={`px-3 py-2.5 font-mono ${priceColorClass(item.delta_20d)}`}>{scoreDelta(item.delta_20d)}</td>
                <td className={`px-3 py-2.5 font-mono ${priceColorClass(item.excess_20d)}`}>{fmtPct(item.excess_20d)}</td>
                <td className="px-3 py-2.5"><ScoreHistory history={item.history} /></td>
                <td className="whitespace-nowrap px-3 py-2.5 text-xs text-secondary">
                  {item.score_date ?? '—'}<div>{item.bars} 根 · 权重 {item.coverage_pct}%</div>
                </td>
              </tr>)}
            </tbody>
          </table>
        </div>}
      </div>
    </section>
  )
}
