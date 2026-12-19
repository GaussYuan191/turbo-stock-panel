import { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { useChartTheme } from '@/lib/theme'
import type { EventStudy } from './research-api'

export function EventTrend({ trend }: { trend: NonNullable<EventStudy['trend']> }) {
  const node = useRef<HTMLDivElement>(null)
  const theme = useChartTheme()
  useEffect(() => {
    const element = node.current
    if (!element) return
    const chart = echarts.init(element)
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(element)
    chart.setOption({
      animation: false,
      grid: { left: 65, right: 20, top: 34, bottom: 30 },
      legend: { textStyle: { color: theme.text } },
      tooltip: { trigger: 'axis', confine: true, backgroundColor: theme.tooltipBg, borderColor: theme.tooltipBorder,
        textStyle: { color: theme.tooltipText }, valueFormatter: (value: unknown) => `${Number(value).toFixed(2)}%` },
      xAxis: { type: 'category', data: trend.offsets.map(String), axisLine: { lineStyle: { color: theme.border } }, axisLabel: { color: theme.text } },
      yAxis: { type: 'value', axisLabel: { color: theme.text, formatter: '{value}%' },
        splitLine: { lineStyle: { color: theme.grid } } },
      series: [
        { name: '均值', type: 'line', showSymbol: false, data: trend.mean.map(value => value * 100),
          color: '#3B82F6', markLine: { symbol: 'none', label: { show: false }, data: [{ xAxis: '0' }] } },
        { name: '中位数', type: 'line', showSymbol: false, data: trend.median.map(value => value * 100), color: '#F59E0B' },
      ],
    })
    return () => { resize.disconnect(); chart.dispose() }
  }, [trend, theme])
  return <figure className="rounded-btn border border-border/60 px-2 pt-2">
    <figcaption className="px-2 text-xs text-muted">完整窗口累计超额收益 · {trend.n} 个有效样本</figcaption>
    <div ref={node} className="h-56" role="img" aria-label="事件累计超额收益的均值和中位数路径" />
  </figure>
}
