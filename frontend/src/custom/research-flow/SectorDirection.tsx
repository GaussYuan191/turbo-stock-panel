import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api } from '@/lib/api'
import { fmtPct, fmtVolume, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { actionClass, inputClass, SessionTools, tableClass } from './SessionTools'

export default function SectorDirection() {
  const [date, setDate] = useState('')
  const [scope, setScope] = useState<'industry' | 'concept'>('industry')
  const [direction, setDirection] = useState<'all' | 'positive' | 'negative'>('all')
  const result = useQuery({
    queryKey: QK.researchSectorDirection(scope, date || undefined),
    queryFn: () => api.researchSectorDirection(scope, date || undefined),
    staleTime: 30_000,
  })
  const data = result.data
  const items = data?.items ?? []
  const rows = items.filter(item => direction === 'all' ||
    (item.direction != null && (direction === 'positive' ? item.direction > 0 : item.direction < 0)),
  )
  const filters = [{ key: 'all', label: '全部' }, { key: 'positive', label: '偏强' }, { key: 'negative', label: '偏弱' }] as const
  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="板块资金流向" subtitle="按日回看行业与概念的成交方向强度" />
    <SessionTools date={date} onDate={setDate} actual={data?.date} busy={result.isFetching} onRefresh={() => void result.refetch()}>
      <select className={inputClass} aria-label="板块类型" value={scope}
        onChange={event => setScope(event.target.value === 'concept' ? 'concept' : 'industry')}>
        <option value="industry">行业</option><option value="concept">概念</option>
      </select>
    </SessionTools>
    <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
      {result.isPending && <p role="status" className="text-sm text-secondary">正在读取板块收盘数据…</p>}
      {result.isError && <p role="alert" className="text-sm text-danger">板块数据读取失败，可刷新重试。</p>}
      {data && <>
        <p className="mb-3 text-sm text-secondary">{data.date} · 本地收盘日线和当前板块成分。成交方向强度为上涨成分成交额减下跌成分成交额。主力净流入待补数据。</p>
        <div className="mb-3 flex flex-wrap gap-2">
          {filters.map(filter => <button type="button" className={`${actionClass} ${direction === filter.key ? 'border-accent/60 bg-accent/12 text-accent' : ''}`}
            key={filter.key} aria-pressed={direction === filter.key} onClick={() => setDirection(filter.key)}>{filter.label}</button>)}
        </div>
        {!rows.length ? (
          items.length ? (
            <p className="text-sm text-secondary">当前筛选没有匹配板块。</p>
          ) : (
            <DataRecoveryHint
              message="所选日缺少收盘行情或板块成分。"
              actions={[
                { label: '前往同步日 K', to: '/data?open=daily', primary: true },
                {
                  label: scope === 'industry' ? '获取行业成分' : '获取概念成分',
                  to: scope === 'industry' ? '/industry-analysis' : '/concept-analysis',
                },
              ]}
            />
          )
        ) :
          <div className="flex min-h-[24rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
            <div className="table-scroll min-h-0 flex-1 !max-h-none">
            <table className={`${tableClass} min-w-[680px]`}>
              <thead><tr>
                <th>板块</th><th className="text-right">等权涨跌幅</th><th className="text-right">上涨 / 日线覆盖</th>
                <th className="text-right">成交方向强度（元）</th><th className="text-right">成交额（元）</th>
                <th className="text-right">成交额覆盖</th><th>领涨股</th>
              </tr></thead>
              <tbody>{rows.map(item => <tr key={item.name}>
                <td className="font-medium text-foreground">{item.name}</td>
                <td className={`text-right font-mono tabular-nums ${priceColorClass(item.change)}`}>{fmtPct(item.change)}</td>
                <td className="text-right font-mono tabular-nums text-secondary">{item.up}/{item.covered}</td>
                <td className={`text-right font-mono tabular-nums ${priceColorClass(item.direction)}`}>{fmtVolume(item.direction)}</td>
                <td className="text-right font-mono tabular-nums text-foreground">{fmtVolume(item.turnover)}</td>
                <td className="text-right font-mono tabular-nums text-secondary">{item.amount_covered}/{item.covered}</td>
                <td><button type="button" className="text-accent hover:underline" onClick={() => openStockPreview({ symbol: item.leader })}>{item.leader}</button></td>
              </tr>)}</tbody>
            </table>
            </div>
          </div>}
      </>}
    </div>
  </section>
}
