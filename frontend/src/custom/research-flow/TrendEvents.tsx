import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type TrendEvent } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { TrendNavigation, useTrendWorkbench } from './trendWorkbench'

const labels: Record<TrendEvent['rule'], string> = {
  below_ma60: '跌破 MA60',
  above_high20: '突破近 20 日收盘高点',
  down_5pct: '单日下跌至少 5%',
}
const states: Record<TrendEvent['state'], string> = { active: '仍成立', recovered: '已恢复', unknown: '待补行情' }
const PAGE_SIZE = 100

export default function TrendEvents() {
  const workbench = useTrendWorkbench()
  const queries = useQueryClient()
  const [showArchive, setShowArchive] = useState(false)
  const archive = useQuery({ queryKey: QK.trendEventArchive, queryFn: api.researchTrendArchive, enabled: showArchive })
  const save = useMutation({
    mutationFn: api.archiveResearchTrendEvents,
    onSuccess: () => queries.invalidateQueries({ queryKey: QK.trendEventArchive }),
  })
  const [direction, setDirection] = useState('')
  const [state, setState] = useState('')
  const [heldOnly, setHeldOnly] = useState(false)
  const [page, setPage] = useState(1)
  const source = showArchive ? archive : workbench
  const events = source.data?.events ?? []
  const visible = events.filter(event =>
    (!direction || (event.rule === 'above_high20' ? 'opportunity' : 'risk') === direction)
    && (!state || event.state === state)
    && (!heldOnly || event.held),
  )
  const navList = [...new Map(visible.map(event => [event.symbol, { symbol: event.symbol, name: event.name }])).values()]

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="趋势事件" subtitle={showArchive ? '显示首次归档时的触发与对照结果' : '近 60 根已收盘日线重算 · 触发价与阈值均为前复权价'}
        right={<button type="button" disabled={source.isFetching} onClick={() => void source.refetch()}
          className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm disabled:opacity-50">刷新事件</button>} />
      <TrendNavigation />
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-5 py-3 text-sm">
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={showArchive}
          onChange={event => { setShowArchive(event.target.checked); setPage(1) }} />查看归档</label>
        {!showArchive && <button type="button" disabled={save.isPending || !events.length} onClick={() => save.mutate()}
          className="rounded-btn border border-border px-2.5 py-1.5 disabled:opacity-50">归档回放事件</button>}
        <select aria-label="事件方向" value={direction} onChange={event => { setDirection(event.target.value); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部方向</option><option value="risk">风险</option><option value="opportunity">机会</option>
        </select>
        <select aria-label="事件状态" value={state} onChange={event => { setState(event.target.value); setPage(1) }}
          className="h-9 rounded-input border border-border bg-surface px-2">
          <option value="">全部状态</option>
          {Object.entries(states).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={heldOnly}
          onChange={event => { setHeldOnly(event.target.checked); setPage(1) }} />仅持仓相关</label>
        <span className="text-secondary">{visible.length} 条事件</span>
      </div>
      <div className="min-h-0 flex-1 overflow-auto p-5">
        {save.isSuccess && <p role="status" className="mb-3 text-sm text-secondary">新增归档 {save.data.added} 条。</p>}
        {save.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势事件归档失败，可重试。</p>}
        {source.isError && <p role="alert" className="mb-3 text-sm text-danger">趋势事件读取失败，可刷新重试。</p>}
        {source.isPending && <p role="status" className="text-sm text-secondary">正在读取趋势事件…</p>}
        {source.data && !visible.length && <p className="text-sm text-secondary">当前筛选条件下暂无事件。</p>}
        {visible.length > 0 && <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table className="w-full min-w-[860px] text-left text-sm">
            <thead className="bg-elevated/40 text-secondary"><tr>
              {['触发日', '证券', '触发条件', '触发价', '阈值', '触发后涨跌', showArchive ? '归档时状态' : '当前状态', '对照日'].map(title =>
                <th key={title} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{title}</th>,
              )}
            </tr></thead>
            <tbody className="divide-y divide-border/60">
              {visible.slice(0, page * PAGE_SIZE).map(event => (
                <tr key={event.id}>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono">{event.date}</td>
                  <td className="px-3 py-2.5">
                    <button type="button" className="text-accent hover:underline" onClick={() => openStockPreview({
                      symbol: event.symbol, name: event.name, navList,
                    })}>{event.name || event.symbol}</button>
                    {event.held && <span className="ml-1 text-xs text-muted">持仓</span>}
                  </td>
                  <td className="px-3 py-2.5">{labels[event.rule]}</td>
                  <td className="px-3 py-2.5 font-mono">{fmtPrice(event.trigger_price)}</td>
                  <td className="px-3 py-2.5 font-mono">{fmtPrice(event.threshold)}</td>
                  <td className={`px-3 py-2.5 font-mono ${priceColorClass(event.change_since)}`}>{fmtPct(event.change_since)}</td>
                  <td className="px-3 py-2.5 text-secondary">{states[event.state]}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-secondary">{event.comparison_date ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
        {visible.length > page * PAGE_SIZE && <button type="button" onClick={() => setPage(current => current + 1)}
          className="mt-3 rounded-btn border border-border px-3 py-2 text-sm">显示更多</button>}
      </div>
    </section>
  )
}
