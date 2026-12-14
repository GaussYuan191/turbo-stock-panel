import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

export function ResearchScore({ symbol }: { symbol: string }) {
  const [flow, setFlow] = useState('')
  const sources = useQuery({ queryKey: QK.extData, queryFn: api.extDataList, staleTime: 60000 })
  const query = useQuery({
    queryKey: QK.researchScore(symbol, flow), queryFn: () => api.researchScore(symbol, flow),
    staleTime: 60000, retry: false,
  })
  const result = query.data?.symbol === symbol ? query.data : undefined
  return <section className="max-h-full overflow-auto rounded-card border border-border bg-surface p-4 text-xs text-secondary">
    <div className="flex flex-wrap items-center gap-3">
      <h3 className="text-sm font-semibold text-foreground">独立研究评分 v1</h3>
      <span>{symbol} · {result?.date ?? '日期未知'}</span>
      <strong className="text-accent">{result?.total == null ? '总分不可计算' : result.total + ' / 100'}</strong>
      <button onClick={() => void query.refetch()} className="ml-auto underline">刷新</button>
    </div>
    <label className="my-3 flex flex-wrap items-center gap-2">日净流入额（元）
      <select className="max-w-full rounded border border-border bg-base p-1" value={flow} onChange={e => setFlow(e.target.value)}>
        <option value="">未选择，请核实字段单位</option>
        {sources.data?.items.filter(c => c.mode === 'timeseries' && !c.market_level && c.granularity_effective !== 'intraday')
          .flatMap(c => c.fields.filter(f => ['int','float'].includes(f.dtype)).map(f =>
            <option key={c.id + '.' + f.name} value={c.id + '.' + f.name}>{c.label} · {f.label || f.name}</option>))}
      </select>
    </label>
    {query.isLoading ? '正在读取行情…' : query.isError ? '评分获取失败，请检查资产类型或刷新。' :
      !result?.items.length ? '没有同日有效行情' : result.items.map(item =>
        <div key={item.name} className="flex flex-wrap items-baseline gap-2 border-t border-border py-2">
          <b className="w-24 text-foreground">{item.name} {item.weight}%</b>
          <span className="w-32 tabular-nums">{item.score == null ? '缺数据' : item.score + ' 分 · 贡献 ' + item.contribution?.toFixed(2)}</span>
          <span className="min-w-40 flex-1">{item.evidence}
            {item.name === '风险与盈亏比' && item.contribution != null && ' · 扣 ' + (item.weight - item.contribution).toFixed(2) + ' 分'}
          </span>
          <span className="text-muted">失效条件 · {item.invalid}</span>
        </div>)}
    <p className="mt-2 text-muted">使用当前行业映射。缺项不补分，区间位置不代表未来收益。策略原分和排序保持不变。</p>
  </section>
}
