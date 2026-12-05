import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { SessionTools, tableClass } from './SessionTools'

export default function DipBuy() {
  const [date, setDate] = useState('')
  const result = useQuery({
    queryKey: QK.researchDipBuy(date || undefined),
    queryFn: () => api.researchDipBuy(date || undefined),
    staleTime: 30_000,
  })
  const data = result.data
  const navList = data?.items.map(({ symbol, name }) => ({ symbol, name })) ?? []
  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="低吸雷达" subtitle="趋势回踩 · 以选定交易日的前复权收盘数据筛选" />
    <SessionTools date={date} onDate={setDate} actual={data?.date} busy={result.isFetching} onRefresh={() => void result.refetch()} />
    <div className="min-h-0 flex-1 overflow-auto p-5">
      {result.isPending && <p role="status" className="text-sm text-secondary">正在计算趋势候选…</p>}
      {result.isError && <p role="alert" className="text-sm text-danger">低吸雷达读取失败，可刷新重试。</p>}
      {data && <>
        <p className="mb-3 text-sm text-secondary">{data.date} · 最近 30 个交易日出现过二板及以上，收盘距 MA10 或 MA20 不超过 2%，且守住 MA30、MA20 未下行。</p>
        {data.status !== 'ok' && <p className="text-sm text-warning">{data.status === 'missing' ? '所选日无已落盘的收盘数据。' : '前复权日线覆盖不足 31 个交易日。'}</p>}
        {data.status === 'ok' && !data.items.length && <p className="text-sm text-secondary">当日没有满足趋势回踩条件的股票。</p>}
        {data.items.length > 0 && <div className="rounded-card border border-border bg-surface table-scroll">
          <table className={`${tableClass} min-w-[680px]`}>
            <thead><tr>{['证券', '近期最高连板', '收盘', '涨跌幅', '距 MA10', '距 MA20', 'MA30 支撑'].map(label => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{data.items.map(item => <tr key={item.symbol}>
              <td><button type="button" className="text-accent hover:underline"
                onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined, navList })}>{item.name || item.symbol}</button>
                {item.name && <p className="text-xs text-muted">{item.symbol}</p>}</td>
              <td>{item.recent_boards} 板</td><td className="font-mono">{fmtPrice(item.close)}</td>
              <td className={priceColorClass(item.change)}>{fmtPct(item.change)}</td>
              <td title={`MA10 ${fmtPrice(item.ma10)}`}>{fmtPct(item.distance10)}</td>
              <td title={`MA20 ${fmtPrice(item.ma20)}`}>{fmtPct(item.distance20)}</td>
              <td>{fmtPrice(item.ma30)}</td>
            </tr>)}</tbody>
          </table>
        </div>}
      </>}
    </div>
  </section>
}
