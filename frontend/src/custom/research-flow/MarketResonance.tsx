import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { api } from '@/lib/api'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { useChartTheme } from '@/lib/theme'
import { minuteOf, resonance } from './marketMetrics'
import { actionClass, inputClass, ResearchChart, SessionTools, tableClass } from './SessionTools'
import { SortableTable } from '@/components/SortableTable'

const benchmarks = [
  { symbol: '000001.SH', name: '上证指数' },
  { symbol: '000300.SH', name: '沪深 300' },
  { symbol: '399006.SZ', name: '创业板指' },
]

export default function MarketResonance() {
  const ct = useChartTheme()
  const queryClient = useQueryClient()
  const [date, setDate] = useState('')
  const [symbol, setSymbol] = useState('000300.SH')
  const [industry, setIndustry] = useState('')
  const [branch, setBranch] = useState('')
  const [scope, setScope] = useState<'indices' | 'local'>('indices')
  const useIndices = scope === 'indices'
  const session = useQuery({
    queryKey: QK.researchMarketSession(date || undefined, true),
    queryFn: () => api.researchMarketSession(date || undefined, true),
    enabled: !useIndices,
    staleTime: 4_000,
    refetchInterval: query => query.state.data?.samples?.progress?.status === 'running' ? 2_000 : false,
  })
  const official = useQuery({
    queryKey: QK.researchIndustryIndices(date || undefined),
    queryFn: () => api.researchIndustryIndices(date || undefined),
    enabled: useIndices,
    staleTime: 4_000,
    refetchInterval: query => query.state.data?.progress?.status === 'running' ? 1_800 : false,
  })
  const market = session.data
  const industryData = official.data
  const activeQuery = useIndices ? official : session
  const actual = activeQuery.data?.date ?? ''
  const selectedDate = date || actual
  const progress = useIndices ? industryData?.progress : market?.samples?.progress
  const industryStart = useMutation({
    mutationFn: (selection: { date: string; scope: 'local' | 'indices' }) => selection.scope === 'indices'
      ? api.acquireResearchIndustryIndices(selection.date) : api.acquireResearchConstituentMinutes(selection.date),
    onSuccess: (_, selection) => queryClient.invalidateQueries({
      queryKey: selection.scope === 'indices' ? QK.researchIndustryIndicesRoot : QK.researchMarketSessionRoot,
    }),
  })
  const index = useQuery({
    queryKey: QK.researchBenchmark(symbol, selectedDate),
    queryFn: async () => {
      const saved = await api.researchBenchmark(symbol, selectedDate)
      if (saved.rows.length) return saved
      return api.indexMinute(symbol, selectedDate)
    },
    enabled: !!selectedDate,
    staleTime: 30_000,
  })
  const acquire = useMutation({
    mutationFn: (selection: { symbol: string; date: string }) => api.researchBenchmark(selection.symbol, selection.date, true),
    onSuccess: async (data, selection) => {
      if (!data.rows.length) return
      const key = QK.researchBenchmark(selection.symbol, selection.date)
      await queryClient.cancelQueries({ queryKey: key, exact: true })
      queryClient.setQueryData(key, data)
    },
  })
  const showAcquisition = acquire.variables?.date === selectedDate && acquire.variables?.symbol === symbol
  const acquired = showAcquisition ? acquire.data : undefined
  const acquiringIndustries = industryStart.isPending || progress?.status === 'running'
  const showProgress = progress?.date === selectedDate
  const base = useMemo(() => {
    const items = new Map<number, number>()
    const result = index.data
    if (!result || result.date !== actual || result.frequency !== '1m') return items
    for (const bar of result.rows) {
      if (bar.datetime.slice(0, 10) === actual && Number.isFinite(bar.close) && bar.close > 0) {
        items.set(minuteOf(bar.datetime.slice(11, 16)), bar.close)
      }
    }
    return items
  }, [actual, index.data])
  const rows = useMemo(() => {
    const inputs = useIndices ? (industryData?.items ?? []).map(row => ({
      code: row.code, name: row.name, dailyChange: row.daily_change, daily: row.breadth ?? null,
      members: 0, minute_members: 0, source: row.source ?? industryData?.source, sampled: false,
      prices: new Map(row.points.map(([at, price]) => [minuteOf(at), price] as const)),
    })) : (market?.industries ?? []).map(row => {
      const sample = market?.samples?.items.find(item => item.name === row.name)
      if (sample && sample.symbols.length >= row.minute_members) {
        return {
          ...row, code: null, dailyChange: row.daily?.change ?? null, minute_members: sample.symbols.length,
          prices: new Map(sample.points.map(([at, price]) => [minuteOf(at), price] as const)),
          source: '腾讯公开分时 · 成分样本等权', sampled: true,
        }
      }
      const prices = new Map<number, number>()
      market?.times.forEach((at, i) => {
        const level = row.curve[i]
        if (level != null && level > -1) prices.set(minuteOf(at), level + 1)
      })
      return { ...row, code: null, dailyChange: row.daily?.change ?? null, prices, source: '本地成分分钟线', sampled: false }
    })
    return inputs.map(row => ({ ...row, ...resonance(row.prices, base) })).sort((a, b) =>
      (b.correlation ?? -2) - (a.correlation ?? -2) || b.sample - a.sample || b.prices.size - a.prices.size,
    )
  }, [base, market, industryData, useIndices])
  const branches = [...new Set(rows.filter(row => row.name.includes('-')).map(row => row.name.split('-')[0]))]
  const visible = branch ? rows.filter(row => row.name.startsWith(`${branch}-`)) : rows
  const selected = visible.find(row => row.name === industry) ?? visible[0]
  const timeline = [...new Set([...(selected?.prices.keys() ?? []), ...base.keys()])].sort((a, b) => a - b)
  const anchor = timeline.find(at => selected?.prices.has(at) && base.has(at))
  const both = anchor == null ? [] : timeline.filter(at => at >= anchor)
  const indexName = benchmarks.find(item => item.symbol === symbol)?.name ?? symbol
  const compare = (prices: ReadonlyMap<number, number>) => both.map(at => {
    const value = prices.get(at)
    const baseline = anchor == null ? undefined : prices.get(anchor)
    return value == null || baseline == null ? null : (value / baseline - 1) * 100
  })
  const option: EChartsOption = {
    tooltip: {
      trigger: 'axis',
      renderMode: 'richText',
      backgroundColor: ct.tooltipBg,
      borderColor: ct.tooltipBorder,
      textStyle: { color: ct.tooltipText, fontSize: 12 },
      valueFormatter: value => typeof value === 'number' ? `${value.toFixed(2)}%` : '—',
    },
    legend: { textStyle: { color: ct.text, fontSize: 11 } },
    grid: { left: 55, right: 22, top: 42, bottom: 30 },
    xAxis: {
      type: 'category',
      data: both.map(at => `${String(Math.floor(at / 60)).padStart(2, '0')}:${String(at % 60).padStart(2, '0')}`),
      axisLine: { lineStyle: { color: ct.border } },
      axisLabel: { color: ct.text, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      axisLine: { lineStyle: { color: ct.border } },
      axisLabel: { color: ct.text, fontSize: 11, formatter: '{value}%' },
      splitLine: { lineStyle: { color: ct.grid } },
    },
    series: selected ? [
      { name: selected.name, type: 'line', data: compare(selected.prices), showSymbol: false, color: ct.accent },
      { name: indexName, type: 'line', data: compare(base), showSymbol: false, color: ct.warning },
    ] : [],
  }
  const lagLabel = (lag: number | null) => lag == null ? '—' : lag === 0 ? '同步' : lag < 0 ? `行业领先 ${-lag} 分钟` : `行业滞后 ${lag} 分钟`
  const covered = visible.filter(row => row.sample >= 30).length
  const localDates = [...new Set([...(market?.minute_dates ?? []), ...(market?.samples?.dates ?? [])])].sort()
  const changeScope = (next: 'indices' | 'local') => {
    if (!date && actual) setDate(actual)
    setScope(next)
    setIndustry('')
    setBranch('')
  }

  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="市场共振" subtitle="比较同交易日的行业与基准分钟收益" />
    <SessionTools date={date} onDate={setDate} actual={actual} dates={useIndices ? industryData?.dates : localDates}
      busy={activeQuery.isFetching || index.isFetching} onRefresh={() => {
        void activeQuery.refetch()
        if (selectedDate) void index.refetch()
      }}>
      <button type="button" className={`${actionClass} border-accent bg-accent/10 text-accent`}
        disabled={!selectedDate || acquire.isPending || acquiringIndustries} onClick={() => {
          industryStart.mutate({ date: selectedDate, scope })
          acquire.mutate({ symbol, date: selectedDate })
        }}>
        {acquire.isPending || acquiringIndustries ? '正在获取…' : '获取数据'}
      </button>
      <label className="flex items-center gap-2">行业
        <select aria-label="行业数据口径" className={inputClass} value={scope}
          onChange={event => changeScope(event.target.value === 'local' ? 'local' : 'indices')}>
          <option value="indices">原版 31 个行业指数</option><option value="local">TSP 行业成分</option>
        </select>
      </label>
      <label className="flex items-center gap-2">基准
        <select className={inputClass} aria-label="基准指数" value={symbol} onChange={event => setSymbol(event.target.value)}>
          {benchmarks.map(item => <option value={item.symbol} key={item.symbol}>{item.name}</option>)}
        </select>
      </label>
      {branches.length > 0 && <select aria-label="行业层级" className={inputClass} value={branch} onChange={event => setBranch(event.target.value)}>
        <option value="">全部行业</option>{branches.map(name => <option key={name}>{name}</option>)}
      </select>}
    </SessionTools>
    <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
      {activeQuery.isPending && <p role="status" className="text-sm text-secondary">正在读取行业分钟曲线…</p>}
      {activeQuery.isError && <p role="alert" className="text-sm text-danger">行业行情读取失败，可刷新重试。</p>}
      {activeQuery.data && <>
        <p className="mb-2 text-sm text-secondary">{actual} · {covered}/{visible.length} 个行业满足 30 个对齐样本 · 基准 {base.size} 根 1 分钟线
          {base.size > 0 && index.data?.source && index.data.source !== 'live' ? ` · ${index.data.source}` : ''}
          {useIndices && industryData?.source ? ` · ${industryData.source}` : ''}
        </p>
        {progress?.status === 'running' && <p role="status" className="mb-2 text-sm text-accent">
          {progress.total ? `正在获取 ${progress.date}，已检查 ${progress.checked}/${progress.total} 个行业，已有 ${progress.covered} 个行业取得分时。`
            : `正在为 ${progress.date} 选择行业成分样本。`}
        </p>}
        {showProgress && progress?.status === 'complete' && <p role="status" className="mb-2 text-sm text-foreground">{progress.covered} 个行业的分时已保存，可按交易日回看。</p>}
        {showProgress && progress?.status === 'partial' && <p role="status" className="mb-2 text-sm text-warning">
          已保存 {progress.covered}/{progress.total} 个行业。再次获取会补未完成的行业。
        </p>}
        {showProgress && progress?.status === 'unavailable' && <p role="status" className="mb-2 text-sm text-warning">
          所选日缺少可用的{useIndices ? '东方财富行业指数' : '行业成分样本'}分钟线。{progress.available_dates.length > 0 && ` 上游可用交易日 ${progress.available_dates.join('、')}。`}
        </p>}
        {showProgress && progress?.status === 'failed' && <p role="alert" className="mb-2 text-sm text-danger">
          行业分钟获取中断，已保存的结果仍可查看，点击「获取数据」可补采。
        </p>}
        {showProgress && progress?.status === 'unsupported' && (
          <DataRecoveryHint
            compact
            className="mb-2"
            message="当前未启用内置 A 股公开分钟源。"
            actions={[{ label: '前往数据源配置', to: '/settings?tab=data-sources' }]}
          />
        )}
        {industryStart.variables?.date === selectedDate && industryStart.variables.scope === scope && industryStart.isError &&
          <p role="alert" className="mb-2 text-sm text-danger">{industryStart.error.message}</p>}
        {acquired?.status === 'acquired' && <p role="status" className="mb-2 text-sm text-foreground">已获取 {acquired.rows.length} 根基准分时并保存。</p>}
        {acquired?.status === 'retained' && <p role="status" className="mb-2 text-sm text-secondary">已保留本地较完整的基准分时。</p>}
        {acquired?.status === 'unavailable' && <p role="status" className="mb-2 text-sm text-warning">当前数据源没有该交易日的基准 1 分钟线。
          {acquired.available_dates.length > 0 && ` 可获取日期 ${acquired.available_dates.join('、')}。`}</p>}
        {acquired?.status === 'unsupported' && (
          <DataRecoveryHint
            compact
            className="mb-2"
            message="请在数据源设置中选择支持基准分钟线的数据源。"
            actions={[{ label: '前往数据源配置', to: '/settings?tab=data-sources' }]}
          />
        )}
        {showAcquisition && acquire.isError && <p role="alert" className="mb-2 text-sm text-danger">{acquire.error.message}</p>}
        {visible.every(row => !row.prices.size) && !acquiringIndustries && <p className="mb-3 text-sm text-warning">
          {useIndices ? <>
            所选日暂无行业指数分钟数据，可点「获取数据」。
            <button type="button" className="ml-2 text-accent hover:underline" onClick={() => changeScope('local')}>查看同日 TSP 行业成分</button>
          </> : '该日缺少行业分钟数据，可点「获取数据」补采按前五个交易日成交额选出的成分样本。'}
        </p>}
        {!base.size && <p className="mb-3 text-sm text-warning" role={index.isError ? 'alert' : 'status'}>
          {index.isFetching ? '正在读取同日基准分钟线…' : index.data?.frequency === '5m'
            ? '已读到同日 5 分钟线。可点击「获取数据」补取用于共振计算的 1 分钟线。'
            : '基准缺少同日 1 分钟线，可点击「获取数据」。'}
        </p>}
        {selected && <div className="mb-4 shrink-0 rounded-card border border-border bg-surface p-3">
          <h2 className="mb-1 text-sm font-semibold text-foreground">{selected.name} · {indexName}</h2>
          <p className="text-sm text-secondary">{selected.sample} 个连续、同分钟收益样本 · {selected.sample < 30 ? '覆盖不足' : lagLabel(selected.lag)}
            {useIndices ? ` · ${selected.code} · ${selected.prices.size} 根行业指数分钟线` : ` · 行业分钟覆盖 ${selected.minute_members}/${selected.members} 只`}
            {selected.source && ` · ${selected.source}`}
          </p>
          {both.length > 1 && <ResearchChart option={option} label="从首个共同分钟起算的行业与基准涨跌幅" />}
        </div>}
        {visible.length ? <div className="flex min-h-[22rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
          <div className="table-scroll min-h-0 flex-1 !max-h-none">
          <SortableTable className={`${tableClass} min-w-[840px]`}>
            <thead><tr>{['行业', '共同样本', '相关系数', '同向率', '分钟超额', '近 30 分钟相关', '领先 / 滞后', '日线涨幅',
              '上涨 / 日线覆盖', '行业分钟证据'].map((title, idx) => <th key={title} className={idx >= 1 && idx <= 5 || idx === 7 ? 'text-right' : undefined}>{title}</th>)}</tr></thead>
            <tbody>{visible.map(row => <tr key={row.name} className={selected?.name === row.name ? 'bg-accent/10' : ''}>
              <td><button type="button" className="font-medium text-accent hover:underline" aria-pressed={selected?.name === row.name}
                onClick={() => setIndustry(row.name)}>{row.name}</button></td>
              <td className="text-right font-mono tabular-nums">{row.sample}</td><td className="text-right font-mono tabular-nums">{fmtPrice(row.correlation)}</td><td className="text-right font-mono tabular-nums">{row.direction == null ? '—' : `${(100 * row.direction).toFixed(0)}%`}</td>
              <td className={`text-right font-mono tabular-nums ${priceColorClass(row.excess)}`}>{fmtPct(row.excess)}</td><td className="text-right font-mono tabular-nums">{fmtPrice(row.recent)}</td><td>{lagLabel(row.lag)}</td>
              <td className={`text-right font-mono tabular-nums ${priceColorClass(row.dailyChange)}`}>{fmtPct(row.dailyChange)}</td>
              <td className="font-mono tabular-nums text-secondary">{row.daily ? `${row.daily.up}/${row.daily.covered}` : '—'}</td>
              <td className="text-secondary">{useIndices ? (row.prices.size ? `${row.prices.size} 根` : '待补采') :
                row.minute_members ? `${row.sampled ? '样本 ' : ''}${row.minute_members}/${row.members} 只` : '待补采'}</td>
            </tr>)}</tbody>
          </SortableTable>
          </div>
        </div> : (
          <DataRecoveryHint
            compact
            message="暂无行业成分映射。"
            actions={[
              { label: '前往行业板块获取成分', to: '/industry-analysis' },
              { label: '前往数据同步', to: '/data' },
            ]}
          />
        )}
      </>}
    </div>
  </section>
}
