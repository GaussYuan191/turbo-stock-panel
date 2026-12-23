import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ResearchClosingItem, type ResearchClosingTier } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { useChartTheme } from '@/lib/theme'
import { actionClass, ResearchChart, SessionTools, tableClass } from './SessionTools'
import { SortableTable } from '@/components/SortableTable'

const tiers: Record<ResearchClosingTier, string> = {
  active: '主动候选', confirm: '等待确认', retreat: '撤退预警', insufficient: '证据不足',
}
const tierOrder = Object.keys(tiers) as ResearchClosingTier[]
const dimensionLabels = { direction: '尾盘方向', position: '收盘位置', volume: '成交参与', path: '路径稳定', levels: '开盘 / 昨收' }

function ClosingEvidence({ item, closed }: { item: ResearchClosingItem; closed: boolean }) {
  const ct = useChartTheme()
  const { curve } = item
  const quotes = new Map(curve)
  const times = ['14:30', ...Array.from({ length: 29 }, (_, i) => `14:${31 + i}`), '15:00']
  const option: EChartsOption = {
    tooltip: {
      trigger: 'axis',
      renderMode: 'richText',
      backgroundColor: ct.tooltipBg,
      borderColor: ct.tooltipBorder,
      textStyle: { color: ct.tooltipText, fontSize: 12 },
    },
    grid: { left: 60, right: 22, top: 24, bottom: 30 },
    xAxis: {
      type: 'category',
      data: times,
      axisLine: { lineStyle: { color: ct.border } },
      axisLabel: { color: ct.text, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLine: { lineStyle: { color: ct.border } },
      axisLabel: { color: ct.text, fontSize: 11 },
      splitLine: { lineStyle: { color: ct.grid } },
    },
    series: [{ name: '分钟收盘价', type: 'line', color: ct.accent, data: times.map(time => quotes.get(time) ?? null), showSymbol: false }],
  }
  const details = [
    ['14:30 基价', fmtPrice(item.baseline)], ['最新尾盘价', fmtPrice(item.latest)],
    ['最后 10 分钟', fmtPct(item.late_return)], ['收盘区间位置', fmtPct(item.close_position)],
    ['分钟成交强度', item.volume_pace == null ? '—' : `${fmtPrice(item.volume_pace)} 倍`],
    ['尾盘最大回撤', fmtPct(item.drawdown)], ['方向效率', fmtPct(item.efficiency)],
    ['日开盘 / 昨收', `${fmtPrice(item.day_open)} / ${fmtPrice(item.previous_close)}`],
  ]
  return <aside className="rounded-card border border-border bg-surface p-4">
    <div className="flex items-center justify-between gap-2">
      <h2 className="text-[15px] font-semibold text-foreground">{item.name || item.symbol} · {tiers[item.tier]}</h2>
      <button type="button" className="text-sm text-accent hover:underline"
        onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined })}>查看个股</button>
    </div>
    <p className="mt-1 text-sm text-secondary">{item.symbol} · {item.minutes} 根尾盘分钟线 · {item.final_bar ? '含 15:00 收盘线' : '缺少 15:00 收盘线'}</p>
    {curve.length > 1 && <ResearchChart option={option} label="14:30 至 15:00 尾盘收盘价" />}
    <dl className="my-3 grid grid-cols-2 gap-3">
      {details.map(([label, value]) => <div key={label}><dt className="text-xs text-secondary">{label}</dt><dd className="font-mono text-sm">{value}</dd></div>)}
    </dl>
    <div className="rounded-card border border-border p-3 text-sm">
      <h3 className="mb-1 font-medium">五维证据</h3>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-secondary">
        {Object.entries(item.dimensions).map(([key, score]) => <span key={key}>{dimensionLabels[key as keyof typeof dimensionLabels]} {score ?? '缺数据'}</span>)}
      </div>
    </div>
    <div className="mt-3 text-sm">
      <h3 className="mb-1 font-medium">下一交易日观察条件</h3>
      {closed && item.final_bar && item.baseline != null && item.tier !== 'insufficient' ? <ul className="space-y-1 text-secondary">
        <li>确认条件 · 站上尾盘高点 {fmtPrice(item.high)}</li>
        <li>失效条件 · 跌破尾盘低点 {fmtPrice(item.low)}</li>
        <li>强弱参照 · 14:30 基价 {fmtPrice(item.baseline)}</li>
      </ul> : <p className="text-secondary">待有完整的尾盘证据后显示。</p>}
    </div>
  </aside>
}

export default function ClosingBehavior() {
  const [date, setDate] = useState('')
  const [tier, setTier] = useState<ResearchClosingTier | ''>('')
  const [symbol, setSymbol] = useState('')
  const session = useQuery({
    queryKey: QK.researchClosingSession(date || undefined),
    queryFn: () => api.researchClosingSession(date || undefined),
    staleTime: 20_000,
    refetchInterval: query => query.state.data?.mode === 'live' || query.state.data?.mode === 'waiting' ? 30_000 : false,
  })
  const data = session.data
  const items = data?.items ?? []
  const counts = Object.fromEntries(tierOrder.map(key => [key, items.filter(item => item.tier === key).length]))
  const visible = items.filter(item => !tier || item.tier === tier).sort((a, b) =>
    tierOrder.indexOf(a.tier) - tierOrder.indexOf(b.tier) || (b.score ?? -1) - (a.score ?? -1) || a.symbol.localeCompare(b.symbol))
  const selected = visible.find(item => item.symbol === symbol) ?? visible[0]
  const finalCount = items.filter(item => item.final_bar && item.baseline != null).length
  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="尾盘行为" subtitle="14:30–15:00 五维研判与次日确认条件" />
    <SessionTools date={date} onDate={setDate} actual={data?.date} dates={data?.minute_dates} busy={session.isFetching}
      onRefresh={() => void session.refetch()} />
    <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
      {session.isPending && <p role="status" className="text-sm text-secondary">正在读取尾盘分钟线…</p>}
      {session.isError && <p role="alert" className="text-sm text-danger">尾盘行为读取失败，可刷新重试。</p>}
      {data && <>
        <p className="mb-3 text-sm text-secondary">
          {data.date} · {data.mode === 'live' ? '盘中观察' : data.mode === 'closed' ? '收盘回看' : '等待尾盘'} · 评估 {items.length}/{data.universe} 只
          {data.mode === 'closed' && ` · ${finalCount} 只有 14:30 基价及 15:00 收盘线`}
        </p>
        <div className="mb-4 flex flex-wrap gap-2">
          <button type="button" aria-pressed={!tier} className={`${actionClass} ${!tier ? 'border-accent/60 bg-accent/12 text-accent' : ''}`} onClick={() => setTier('')}>全部 {items.length}</button>
          {tierOrder.map(key => <button type="button" key={key} aria-pressed={tier === key}
            className={`${actionClass} ${tier === key ? 'border-accent/60 bg-accent/12 text-accent' : ''}`} onClick={() => setTier(key)}>{tiers[key]} {counts[key]}</button>)}
        </div>
        {!visible.length && (
          data.universe ? (
            <p className="text-sm text-secondary">当前筛选没有匹配结果。</p>
          ) : (
            <DataRecoveryHint
              message="该交易日没有已落盘的个股分钟线。"
              hint="可在「数据同步 → 分钟 K」手动补拉当日或指定标的分钟线，或在「设置 → 实时监控」开启盘中全量分钟落盘。"
              actions={[
                ...(data.minute_dates.length > 0
                  ? [{
                      label: `切换至最新可用日 (${data.minute_dates[data.minute_dates.length - 1]})`,
                      onClick: () => setDate(''),
                      primary: true,
                    }]
                  : []),
                { label: '前往同步分钟 K', to: '/data?open=minute', primary: data.minute_dates.length === 0 },
                { label: '盘中全量分钟设置', to: '/settings?tab=monitoring&highlight=minute-refresh' },
              ]}
            />
          )
        )}
        {selected && <div className="grid min-h-[28rem] flex-1 gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(320px,2fr)] xl:items-stretch">
          <div className="relative flex min-h-[26rem] flex-col overflow-hidden rounded-card border border-border bg-surface xl:min-h-0">
            <div className="table-scroll min-h-0 flex-1 !max-h-none xl:absolute xl:inset-0">
            <SortableTable className={`${tableClass} min-w-[580px]`}>
              <thead><tr>{['证券', '研判', '评分', '尾盘涨跌', '末笔分钟', '分钟数'].map(label => <th key={label}>{label}</th>)}</tr></thead>
              <tbody>{visible.map(item => <tr key={item.symbol} className={item.symbol === selected.symbol ? 'bg-accent/10' : ''}>
                <td><button type="button" className="text-accent hover:underline" aria-pressed={item.symbol === selected.symbol}
                  onClick={() => setSymbol(item.symbol)}>{item.name || item.symbol}</button>
                  {item.name && <div className="text-xs text-muted">{item.symbol}</div>}</td>
                <td>{tiers[item.tier]}</td><td className="font-mono">{item.score ?? '—'}</td>
                <td className={`font-mono ${priceColorClass(item.tail_return)}`}>{fmtPct(item.tail_return)}</td>
                <td>{item.at ?? '—'}</td><td>{item.minutes}</td>
              </tr>)}</tbody>
            </SortableTable>
            </div>
          </div>
          <ClosingEvidence item={selected} closed={data.mode === 'closed'} />
        </div>}
      </>}
    </div>
  </section>
}
