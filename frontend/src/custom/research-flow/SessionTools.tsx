import { useEffect, useRef, type ReactNode } from 'react'
import * as echarts from 'echarts'
import { DatePicker } from '@/components/DatePicker'
import { cnToday } from '@/lib/kline'

export const actionClass = 'rounded-btn border border-border px-3 py-1.5 text-sm disabled:opacity-50'
export const inputClass = 'h-9 rounded-input border border-border bg-surface px-2 text-sm'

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
  return <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-3 text-sm">
    <div className="flex items-center gap-2">
      <span>交易日</span>
      <DatePicker
        value={date || actual || ''}
        onChange={onDate}
        max={cnToday()}
        availableDates={dates}
        ariaLabel="交易日"
        align="left"
        buttonClassName="h-9 text-sm"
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

export function ResearchChart({ option, label, onItem }: {
  option: echarts.EChartsOption
  label: string
  onItem?: (name: string) => void
}) {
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
    chart.current?.setOption(option, { notMerge: true })
  }, [option])
  useEffect(() => {
    const instance = chart.current
    if (!instance || !onItem) return
    const handle = (event: { name?: string }) => { if (event.name) onItem(event.name) }
    instance.on('click', handle)
    return () => { instance.off('click', handle) }
  }, [onItem])
  return <div ref={host} role={onItem ? 'group' : 'img'} aria-label={label} className="h-72 w-full" />
}

export const tableClass = 'w-full text-left text-sm [&_th]:bg-elevated/40 [&_th]:font-medium [&_th]:text-secondary [&_td]:border-t [&_td]:border-border/60 [&_td]:px-3 [&_td]:py-2.5 [&_th]:px-3 [&_th]:py-2.5'
