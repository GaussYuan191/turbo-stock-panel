import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, type MainlineRow, type RegimeRow } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { persistence } from './historyMetrics'
import { SortableTable } from '@/components/SortableTable'

export function PersistenceTable({ days, ranks, date, kind, active }: {
  kind: 'concept' | 'industry'
  active: boolean
  days: RegimeRow[]
  ranks: MainlineRow[]
  date: string
}) {
  const items = useMemo(() => persistence(days, ranks, date), [days, ranks, date])
  const members = items.map(item => item.today.member)
  const metrics = useQuery({
    queryKey: QK.regimeMainlineMetrics(kind, date, members),
    queryFn: () => api.regimeMainlineMetrics(kind, date, members),
    enabled: active && members.length > 0,
    staleTime: 60_000,
    retry: false,
  })
  const values = metrics.data?.as_of === date && metrics.data.kind === kind ? metrics.data.items : undefined
  return <section aria-label="主线持续性" className="my-4 space-y-2">
    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
      <h3 className="font-semibold text-foreground">主线持续性 · {date}</h3>
      <Link className="text-accent hover:underline" to={`/research/board-leaders?date=${date}`}>查看当日连板龙头 →</Link>
    </div>
    {!items.length ? <p className="text-xs text-muted">当日没有可用榜单，无法判断是否掉榜。</p> :
      <div className="overflow-x-auto">
        <SortableTable className="w-full whitespace-nowrap text-right text-xs tabular-nums">
          <thead className="text-muted"><tr>
            {['排名 · 主线', '近 3 日', '近 5 日', '近 10 日', '连续上榜', '成交额占比', '相对强度', '梯队档数', '龙头变化'].map(label =>
              <th key={label} className="px-2 py-2 font-medium first:text-left">{label}</th>)}
          </tr></thead>
          <tbody>{items.map(({ today, previous, priorKnown, windows, streak, lowerBound }) => {
            const metric = values?.[today.member]
            const pp = metric?.relative_pp
            const changed = previous?.leader_symbol && today.leader_symbol && previous.leader_symbol !== today.leader_symbol
            return <tr key={today.member} className="border-t border-border/60 hover:bg-elevated">
              <td className="px-2 py-2 text-left"><span className="mr-2 text-muted">{today.rank}</span>{today.member}</td>
              {windows.map((count, i) => <td key={i} className="px-2">{count}</td>)}
              <td className="px-2 text-accent">{lowerBound && '≥'}{streak} 天</td>
              <td className="px-2">{metric?.amount_share == null ? '—' : (metric.amount_share * 100).toFixed(2) + '%'}</td>
              <td className="px-2" title={`有效收益样本 ${metric?.valid_returns ?? '—'} 只`}>
                {pp == null ? '—' : `${pp > 0 ? '+' : ''}${pp.toFixed(2)} 个百分点`}
              </td>
              <td className="px-2">{previous && previous.rungs_filled !== today.rungs_filled && `${previous.rungs_filled} → `}{today.rungs_filled}</td>
              <td className="px-2">
                <span className="mr-1 text-muted">{!priorKnown ? '前榜未知' : !previous ? '新入前十'
                  : changed ? `${previous.leader_symbol} →` : previous.leader_symbol && today.leader_symbol ? '延续' : '未知'}</span>
                {today.leader_symbol || '—'}
              </td>
            </tr>
          })}</tbody>
        </SortableTable>
      </div>}
    {metrics.isLoading && <p role="status">正在计算当日板块指标…</p>}
    {metrics.isError && <button className="text-xs text-warning" onClick={() => void metrics.refetch()}>板块指标获取失败，点击重试</button>}
    {items.length > 0 && <p className="text-[11px] text-muted">相对强度为当日板块等权涨跌幅减全市场等权涨跌幅。成交额占比按全部成分股计算，跨板块可能重叠。当前成分回看历史存在偏差，缺数据用 — 表示。</p>}
    <p className="text-[11px] leading-relaxed text-muted">上榜次数 / 有榜交易日，按当日前十名统计。整日无榜时不计入分母，连续天数仅能确认下限。梯队和龙头与上一交易日比较。</p>
  </section>
}
