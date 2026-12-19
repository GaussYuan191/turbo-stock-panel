import { useEffect, useRef, type ReactNode } from 'react'
import * as echarts from 'echarts'
import { DatePicker } from '@/components/DatePicker'
import { cnToday } from '@/lib/kline'
import { useChartTheme } from '@/lib/theme'

export const actionClass = 'inline-flex h-8 items-center justify-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-secondary transition-colors hover:border-accent/50 hover:bg-elevated hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/40 disabled:cursor-not-allowed disabled:opacity-45'
export const inputClass = 'h-8 rounded-btn border border-border bg-surface px-2.5 text-xs text-foreground transition-colors hover:border-accent/40 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20'

interface SessionToolsProps {
  date: string
  onDate: (date: string) => void
  actual?: string
  dates?: string[]
  busy: boolean
  onRefresh: () => void
  children?: ReactNode
}

export function SessionTools({ date, onDate, actual, dates = [], busy, onRefresh, children }: SessionToolsProps) {
  const current = date || actual
  const previous = dates.filter(day => current != null && day < current).at(-1)
  const next = dates.find(day => current != null && day > current)
  return <div className="flex flex-wrap items-center gap-2 border-b border-border bg-surface/50 px-5 py-2.5 text-xs">
    <div className="flex items-center gap-2">
      <span className="text-secondary">交易日</span>
      <DatePicker
        value={date || actual || ''}
        onChange={onDate}
        max={cnToday()}
        availableDates={dates}
        ariaLabel="交易日"
        align="left"
        buttonClassName="h-8 text-xs"
      />
    </div>
    {dates.length > 0 && <>
      <button type="button" className={actionClass} disabled={!previous} onClick={() => previous && onDate(previous)}>上一可用日</button>
      <button type="button" className={actionClass} disabled={!next} onClick={() => next && onDate(next)}>下一可用日</button>
    </>}
    <button type="button" className={actionClass} onClick={() => onDate('')}>最新可用</button>
    <button type="button" className={actionClass} disabled={busy} onClick={onRefresh}>{busy ? '加载中…' : '刷新'}</button>
    {children}
  </div>
}

export function ResearchChart({ option, label, onItem, className }: {
  option: echarts.EChartsOption
  label: string
  onItem?: (name: string) => void
  className?: string
}) {
  const ct = useChartTheme()
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)
  useEffect(() => {
    if (!host.current) return
    const instance = echarts.init(host.current)
    chart.current = instance
    const observer = new ResizeObserver(() => instance.resize())
    observer.observe(host.current)
    return () => {
      observer.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])
  useEffect(() => {
    if (!chart.current) return
    const rawTooltip = option.tooltip
    const themedTooltip = Array.isArray(rawTooltip)
      ? rawTooltip
      : {
          backgroundColor: ct.tooltipBg,
          borderColor: ct.tooltipBorder,
          textStyle: { color: ct.tooltipText, fontSize: 12 },
          ...(rawTooltip ?? {}),
        }
    chart.current.setOption({
      textStyle: { color: ct.text },
      ...option,
      tooltip: themedTooltip,
    }, { notMerge: true })
  }, [option, ct])
  useEffect(() => {
    const instance = chart.current
    if (!instance || !onItem) return
    const handle = (event: { name?: string }) => { if (event.name) onItem(event.name) }
    instance.on('click', handle)
    return () => { instance.off('click', handle) }
  }, [onItem])
  return <div ref={host} role={onItem ? 'group' : 'img'} aria-label={label} className={className ?? 'h-72 w-full'} />
}

export const tableClass = 'w-full text-left text-xs [&_th]:bg-elevated [&_th]:font-medium [&_th]:text-secondary [&_th]:px-3 [&_th]:py-2 [&_td]:border-t [&_td]:border-border/60 [&_td]:px-3 [&_td]:py-2 [&_tbody_tr]:transition-colors [&_tbody_tr:hover]:bg-elevated/55'
