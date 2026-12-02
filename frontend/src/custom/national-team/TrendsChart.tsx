import { useEffect, useId, useMemo, useState, type ReactNode } from 'react'
import { connect, disconnect, getInstanceByDom, type EChartsOption } from 'echarts'
import type { KlineRow } from '@/lib/api'
import { useChartTheme, type ChartTheme } from '@/lib/theme'
import { useECharts } from '@/pages/backtest/charts/useECharts'
import { etfMetrics, type EtfDay } from './data'

const YI = 1e8
const UP = '#f04452'
const DOWN = '#16a675'
const COLORS = ['#4f83ff', '#e4a337', '#b875ed', '#27b7b2', '#f270a4', '#6cbd62', '#ff8754']

function inYi(value: number | null | undefined) {
  return value == null ? null : Number((value / YI).toFixed(2))
}

function chartOptions(dates: string[], theme: ChartTheme, { scale = false, slider = false, legend = [] as string[] } = {}): EChartsOption {
  return {
    color: COLORS, animation: false, textStyle: { color: theme.textStrong },
    tooltip: {
      trigger: 'axis', renderMode: 'richText', confine: true,
      backgroundColor: theme.tooltipBg, borderColor: theme.tooltipBorder, textStyle: { color: theme.tooltipText },
      axisPointer: { type: 'line', lineStyle: { color: theme.crosshair } },
    },
    legend: legend.length ? {
      type: 'scroll', top: 8, left: 12, right: 12,
      textStyle: { color: theme.textStrong }, pageTextStyle: { color: theme.text }, data: legend,
    } : [],
    grid: { top: legend.length ? 44 : 12, bottom: slider ? 54 : 30, left: 65, right: 27 },
    xAxis: {
      type: 'category', data: dates,
      axisLabel: { color: theme.text, hideOverlap: true },
      axisTick: { show: false }, axisLine: { onZero: false, lineStyle: { color: theme.border } },
    },
    yAxis: {
      type: 'value', scale, splitNumber: 4,
      axisLabel: { color: theme.text, hideOverlap: true },
      splitLine: { lineStyle: { color: theme.grid, type: 'dashed' } },
    },
    dataZoom: [
      { id: 'window', type: 'inside', xAxisIndex: 0, zoomOnMouseWheel: 'ctrl', moveOnMouseWheel: false },
      {
        id: 'slider', type: 'slider', show: slider, xAxisIndex: 0, bottom: 5, height: 17, showDetail: false,
        left: 65, right: 27, fillerColor: theme.zoomFill, borderColor: theme.border, textStyle: { color: theme.text },
      },
    ],
  }
}

function ChartCard({ title, unit, option, groupId, height, empty, controls }: {
  title: string
  unit: string
  option: EChartsOption
  groupId: string
  height: string
  empty: boolean
  controls?: ReactNode
}) {
  const ref = useECharts(null)
  useEffect(() => {
    const chart = ref.current && getInstanceByDom(ref.current)
    if (!chart) return
    chart.group = groupId
    // Refresh the plotted series without resetting the date window shared by the charts.
    chart.setOption(option, { replaceMerge: ['series', 'legend'] })
  }, [option, groupId, ref])

  return <section aria-label={title} className="min-w-0 rounded-card border border-border bg-surface">
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border px-4 py-2.5">
      <div className="flex items-baseline gap-2">
        <h3 className="text-sm font-semibold text-foreground">{title}</h3>
        <span className="text-xs text-muted">{unit}</span>
      </div>
      {controls}
    </div>
    <div className="relative">
      <div ref={ref} role="img" aria-label={title + '（' + unit + '）'} aria-hidden={empty}
        className={`w-full min-w-0 ${height}${empty ? ' invisible' : ''}`} />
      {empty && <p className="absolute inset-0 grid place-items-center text-sm text-muted">所选日期内暂无数据</p>}
    </div>
  </section>
}

export function TrendsChart({ bars, days, groups, group }: {
  bars: KlineRow[]; days: EtfDay[]; groups: string[]; group: string
}) {
  const theme = useChartTheme()
  const groupId = useId()
  const [sharesGroup, setSharesGroup] = useState<string | null>(null)
  const selectedShares = sharesGroup === '' || (sharesGroup && groups.includes(sharesGroup))
    ? sharesGroup : group || groups[0] || ''
  const scope = <span className="text-xs text-secondary">{group || '样本合计'}</span>

  useEffect(() => {
    connect(groupId)
    return () => disconnect(groupId)
  }, [groupId])

  const { dates, daily, etfs } = useMemo(() => {
    const indexByDate = new Map(bars.map(bar => [bar.date, bar]))
    const etfsByDate = new Map(days.map(day => [day.date, day]))
    const dates = [...new Set([...indexByDate.keys(), ...etfsByDate.keys()])].sort()
    return { dates, daily: dates.map(date => indexByDate.get(date)), etfs: dates.map(date => etfsByDate.get(date)) }
  }, [bars, days])

  const index = useMemo<EChartsOption>(() => ({
    ...chartOptions(dates, theme, { scale: true, slider: true }),
    series: [{
      name: '指数日 K', type: 'candlestick',
      data: daily.map(bar => bar && [bar.open, bar.close, bar.low, bar.high].every(Number.isFinite)
        ? [bar.open, bar.close, bar.low, bar.high] : [null, null, null, null]),
      itemStyle: { color: UP, color0: DOWN, borderColor: UP, borderColor0: DOWN },
    }],
  }), [dates, daily, theme])

  const turnover = useMemo<EChartsOption>(() => ({
    ...chartOptions(dates, theme),
    series: [{
      name: '指数成交额', type: 'bar', barMaxWidth: 18,
      data: daily.map(bar => bar ? {
        value: inYi(bar.amount), itemStyle: { color: bar.close >= bar.open ? UP : DOWN },
      } : null),
    }],
  }), [dates, daily, theme])

  const flows = useMemo<EChartsOption>(() => ({
    ...chartOptions(dates, theme),
    series: [{
      name: '估算净申赎', type: 'bar', barMaxWidth: 18,
      data: etfs.map(day => {
        const value = inYi(day && etfMetrics(day, group)?.flow)
        return value == null ? null : { value, itemStyle: { color: value >= 0 ? UP : DOWN } }
      }),
    }],
  }), [dates, etfs, group, theme])

  const size = useMemo<EChartsOption>(() => ({
    ...chartOptions(dates, theme, { scale: true }),
    series: [{
      name: '估算规模', type: 'line', showSymbol: etfs.length === 1,
      data: etfs.map(day => inYi(day && etfMetrics(day, group)?.size)),
      lineStyle: { color: COLORS[0], width: 2 }, itemStyle: { color: COLORS[0] },
    }],
  }), [dates, etfs, group, theme])

  const shares = useMemo<EChartsOption>(() => ({
    ...chartOptions(dates, theme, { scale: !!selectedShares, legend: selectedShares ? [] : groups }),
    series: groups.flatMap((name, i) => selectedShares && name !== selectedShares ? [] : [{
      name, type: 'line' as const, showSymbol: etfs.length === 1,
      data: etfs.map(day => inYi(day?.groups[name]?.shares)),
      lineStyle: { color: COLORS[i], width: 2 }, itemStyle: { color: COLORS[i] },
    }]),
  }), [dates, etfs, groups, selectedShares, theme])

  return <div className="grid min-w-0 gap-3">
    <ChartCard title="指数日 K" unit="点" option={index} groupId={groupId} height="h-72 md:h-80" empty={!bars.length} />
    <ChartCard title="指数成交额" unit="亿元" option={turnover} groupId={groupId} height="h-44 md:h-48"
      empty={!bars.some(bar => bar.amount != null)} />
    <ChartCard title="ETF 净申赎估算" unit="亿元" option={flows} groupId={groupId} height="h-48 md:h-52"
      empty={!days.some(day => etfMetrics(day, group)?.flow != null)} controls={scope} />
    <ChartCard title="ETF 规模估算" unit="亿元" option={size} groupId={groupId} height="h-48 md:h-52"
      empty={!days.some(day => etfMetrics(day, group)?.size != null)} controls={scope} />
    <ChartCard title="ETF 份额走势" unit="亿份" option={shares} groupId={groupId} height="h-60 md:h-64"
      empty={!days.some(day => (selectedShares ? day.groups[selectedShares]?.shares != null
        : Object.values(day.groups).some(value => value.shares != null)))}
      controls={groups.length > 0 && <label className="flex items-center gap-2 text-xs text-muted">
        ETF 分组
        <select value={selectedShares} onChange={event => setSharesGroup(event.target.value)}
          className="rounded-btn border border-border bg-base px-2.5 py-1.5 text-sm text-foreground focus:border-accent focus:outline-none">
          {groups.map(name => <option key={name}>{name}</option>)}
          <option value="">全部对比</option>
        </select>
      </label>} />
  </div>
}
