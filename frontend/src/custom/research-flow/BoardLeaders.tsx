import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type LimitLadderResult } from '@/lib/api'
import { fmtPct, fmtVolume, priceColorClass } from '@/lib/format'
import { cnToday } from '@/lib/kline'
import { QK } from '@/lib/queryKeys'

export function buildBoardLadder(data?: LimitLadderResult) {
  const rows = (data?.tiers ?? []).flatMap(tier => tier.stocks.map(stock => ({ ...stock, height: tier.boards })))
    .filter(stock => stock.height >= 2)
  const heights = new Map<number, number>()
  for (const stock of rows) {
    if (stock.status !== 'limit_up') continue
    heights.set(stock.height, (heights.get(stock.height) ?? 0) + 1)
  }
  return { rows, heights: [...heights.entries()].sort(([left], [right]) => right - left) }
}

const statuses = { limit_up: '涨停', broken: '炸板', failed: '断板' }

export default function BoardLeaders() {
  const [date, setDate] = useState('')
  const [height, setHeight] = useState<number | null>(null)
  const [status, setStatus] = useState('limit_up')
  const asOf = date || undefined
  const ladder = useQuery({
    queryKey: [...QK.limitLadder(asOf), undefined, 'up'],
    queryFn: () => api.limitLadder(asOf, undefined, 'up'),
    staleTime: 20_000,
  })
  const data = ladder.data
  const { rows, heights } = buildBoardLadder(data)
  const filtered = rows.filter(row => (height == null || row.height === height) && (!status || row.status === status))
    .sort((left, right) => right.height - left.height || left.symbol.localeCompare(right.symbol))
  const navList = filtered.map(({ symbol, name }) => ({ symbol, name }))
  const maxHeight = heights[0]?.[0]

  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="连板龙头" subtitle="关注二板及以上梯队 · 炸板和断板按尝试晋级高度展示"
      right={<Link to="/limit-ladder" className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm text-accent">查看完整涨停梯队</Link>} />
    <div className="flex flex-wrap items-center gap-3 border-b border-border px-5 py-3 text-sm">
      <label className="inline-flex items-center gap-2">交易日
        <input type="date" aria-label="连板交易日" max={cnToday()} value={date} onChange={event => {
          setDate(event.target.value); setHeight(null)
        }} className="h-9 rounded-input border border-border bg-surface px-2" />
      </label>
      <button type="button" onClick={() => { setDate(''); setHeight(null) }}
        className="rounded-btn border border-border px-2.5 py-1.5">最新</button>
      <select aria-label="板态" value={status} onChange={event => { setStatus(event.target.value); setHeight(null) }}
        className="h-9 rounded-input border border-border bg-surface px-2">
        <option value="">全部板态</option>
        {Object.entries(statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <button type="button" onClick={() => void ladder.refetch()} disabled={ladder.isFetching}
        className="rounded-btn border border-border px-2.5 py-1.5 disabled:opacity-50">刷新梯队</button>
    </div>
    <div className="min-h-0 flex-1 overflow-auto p-5">
      {ladder.isPending && <p role="status" className="text-sm text-secondary">正在加载连板梯队…</p>}
      {ladder.isError && <p role="alert" className="mb-3 text-sm text-danger">梯队读取失败，可刷新重试。</p>}
      {data && <>
        <div className="flex flex-wrap gap-3 text-sm text-secondary">
          <span>数据日 {data.as_of}</span>
          <span>最高连板 <strong className="text-foreground">{maxHeight == null ? '—' : `${maxHeight} 板`}</strong></span>
          <span>连板层数 <strong className="text-foreground">{heights.length}</strong></span>
          <span className={data.sealed_ready ? '' : 'text-warning'}>{data.sealed_ready ? '已取得封单证据' : '封单证据不足'}</span>
        </div>
        <div className="my-3 flex flex-wrap gap-2">
          {heights.map(([level, count]) => <button type="button" key={level} aria-pressed={height === level}
            onClick={() => setHeight(height === level ? null : level)}
            className={`rounded-btn border px-3 py-1.5 text-sm ${height === level ? 'border-accent text-accent' : 'border-border text-secondary'}`}>
            {level} 板 · {count} 只
          </button>)}
        </div>
        {!filtered.length && <p className="text-sm text-secondary">当前交易日和筛选条件下暂无符合的连板记录。</p>}
        {filtered.length > 0 && <div className="overflow-x-auto rounded-card border border-border bg-surface">
          <table className="w-full min-w-[570px] text-left text-sm">
            <thead className="bg-elevated/40 text-secondary"><tr>
              {['证券', '梯队高度', '板态', '涨跌幅', '封单量（手）'].map(title =>
                <th key={title} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{title}</th>,
              )}
            </tr></thead>
            <tbody className="divide-y divide-border/60">
              {filtered.map(stock => <tr key={stock.symbol}>
                <td className="px-3 py-2.5">
                  <button type="button" className="text-accent hover:underline"
                    onClick={() => openStockPreview({ symbol: stock.symbol, name: stock.name, navList })}>{stock.name || stock.symbol}</button>
                  <div className="text-xs text-muted">{stock.symbol}</div>
                </td>
                <td className="px-3 py-2.5 font-mono">{stock.height} 板</td>
                <td className="px-3 py-2.5">{stock.status && stock.status in statuses ? statuses[stock.status as keyof typeof statuses] : '—'}</td>
                <td className={`px-3 py-2.5 font-mono ${priceColorClass(stock.change_pct)}`}>{fmtPct(stock.change_pct)}</td>
                <td className="px-3 py-2.5 font-mono">{data.sealed_ready && stock.sealed_status === 'real' && stock.sealed_vol != null
                  ? fmtVolume(stock.sealed_vol) : '—'}</td>
              </tr>)}
            </tbody>
          </table>
        </div>}
      </>}
    </div>
  </section>
}
