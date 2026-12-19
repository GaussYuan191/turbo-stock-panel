import { useState } from 'react'
import { AlertTriangle, CalendarDays as CalendarIcon, Loader2, RefreshCw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/PageHeader'
import { cn } from '@/lib/cn'
import { cnToday } from '@/lib/kline'
import { stockAnalysisSearch } from '@/lib/stockAnalysisSearch'
import { useQuoteClock } from '@/lib/useQuoteClock'
import { DAYS, useEventCalendar, type CalendarDays, type CalendarEvent, type EventKind } from './data'
import { Verdicts } from './Verdicts'

const CATEGORY = { company: '公司事件', ledger: '我的台账', macro: '宏观' } as const
type Category = keyof typeof CATEGORY
const categories = ['company', 'ledger', 'macro'] as const
const meta: Record<EventKind, [Category, string]> = {
  disclosure: ['company', '财报'],
  lockup: ['company', '解禁'],
  dividend: ['company', '分红'],
  criterion: ['ledger', '判据'],
  review: ['ledger', '复核'],
  action: ['ledger', '提醒'],
  macro: ['macro', '宏观'],
}
const tone: Record<Category, string> = {
  company: 'border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300',
  ledger: 'border-violet-500/30 bg-violet-500/10 text-violet-700 dark:text-violet-300',
  macro: 'border-border bg-elevated text-secondary',
}
const sectionClass = 'rounded-card border border-border bg-surface p-4'
const dayLabel = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', month: 'long', day: 'numeric', weekday: 'short' })
const stamp = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short' })

function EventRow({ event, showDate = false }: { event: CalendarEvent; showDate?: boolean }) {
  const [category, label] = meta[event.kind]
  return <li className="grid items-start gap-x-3 gap-y-1 rounded-btn border border-border/60 bg-base/40 px-3 py-2.5 sm:grid-cols-[auto_minmax(0,1fr)_auto]">
    <div className="flex flex-wrap items-center gap-2">
      <span className={cn('rounded border px-1.5 py-0.5 text-[10px]', tone[category])}>{label}</span>
      {showDate && <time className="font-mono text-xs text-warning">{event.date}</time>}
    </div>
    <div className="min-w-0 space-y-1 break-words">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-sm">
        {event.symbol ? <Link to={{ pathname: '/stock-analysis', search: stockAnalysisSearch(event.symbol) }}
          state={{ symbol: event.symbol, name: event.name }} className="font-medium text-accent hover:underline">
          {event.name || event.symbol} {event.name && event.name !== event.symbol && <span className="font-mono text-[10px] text-muted">{event.symbol}</span>}
        </Link> : event.name && <span className="text-xs text-muted">{event.name}</span>}
        <span className="font-medium text-foreground">{event.title}</span>
      </div>
      {(event.time || event.detail.length > 0) && <p className="whitespace-pre-wrap text-xs leading-relaxed text-secondary">
        {[event.time, ...event.detail].filter(Boolean).join(' · ')}
      </p>}
    </div>
    <div className="space-y-0.5 text-[10px] leading-relaxed text-muted sm:text-right">
      <p>{event.source}</p>
      {event.fetched_at && <time dateTime={event.fetched_at}>{stamp.format(new Date(event.fetched_at))} 取数</time>}
    </div>
  </li>
}

function EventList({ events, showDate = false }: { events: CalendarEvent[]; showDate?: boolean }) {
  return <ul className="space-y-1.5">{events.map((event, index) =>
    <EventRow key={event.ref ? `${event.kind}:${event.ref}` : `${event.date}:${event.kind}:${event.symbol}:${index}`}
      event={event} showDate={showDate} />,
  )}</ul>
}

export function EventCalendar() {
  const today = cnToday(new Date(useQuoteClock()))
  const [days, setDays] = useState<CalendarDays>(7)
  const [shown, setShown] = useState<readonly Category[]>(categories)
  const { query, refresh } = useEventCalendar(today, days)
  const data = query.data
  const busy = query.isFetching || refresh.isPending
  const failure = query.error || (refresh.variables === days ? refresh.error : null)
  const counts = { company: 0, ledger: 0, macro: 0 }
  const dates = new Map<string, CalendarEvent[]>()
  for (const event of data?.events ?? []) {
    const category = meta[event.kind][0]
    counts[category] += 1
    if (!shown.includes(category)) continue
    const list = dates.get(event.date)
    if (list) list.push(event)
    else dates.set(event.date, [event])
  }
  const overdue = data?.overdue.filter(event => event.kind !== 'criterion' && shown.includes(meta[event.kind][0])) ?? []
  const from = data?.window.from ?? today
  const tomorrow = new Date(Date.parse(`${from}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10)

  function selectDays(value: CalendarDays) {
    refresh.reset()
    setDays(value)
  }

  return <>
    <PageHeader title="事件日历" subtitle="自选与持仓的公司事件、研究台账和全球宏观日程"
      right={<button type="button" disabled={busy} onClick={() => refresh.mutate(days)}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 py-1.5 text-xs font-medium text-secondary hover:border-accent/40 hover:text-accent disabled:opacity-60">
        <RefreshCw className={cn('size-3.5', busy && 'animate-spin')} aria-hidden="true" />{busy ? '取数中…' : '重新取数'}
      </button>} />
    <div className="space-y-4 px-3 py-4 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-border bg-surface/70 px-3 py-2.5">
        <div role="group" aria-label="事件分类" className="flex flex-wrap gap-1.5">
          {categories.map(group => <button key={group} type="button" aria-pressed={shown.includes(group)}
            onClick={() => setShown(previous => previous.includes(group) ? previous.filter(value => value !== group) : [...previous, group])}
            className={cn('rounded-full border px-2.5 py-1 text-xs font-medium transition-colors',
              shown.includes(group) ? 'border-accent/35 bg-accent/10 text-accent' : 'border-border text-muted hover:text-foreground')}>
            {CATEGORY[group]}{data ? ` ${counts[group]}` : ''}
          </button>)}
        </div>
        <div role="group" aria-label="日历范围" className="flex rounded-btn border border-border bg-base p-0.5">
          {DAYS.map(value => <button key={value} type="button" onClick={() => selectDays(value)} aria-pressed={days === value}
            disabled={refresh.isPending} className={cn('rounded px-2.5 py-1 text-xs font-medium disabled:opacity-60',
              days === value ? 'bg-accent/15 text-accent' : 'text-secondary hover:text-foreground')}>
            {value} 天
          </button>)}
        </div>
        {data && <p className="basis-full text-xs text-muted">
          {data.window.from} 至 {data.window.to}（北京时间） · 自选与持仓 {data.symbols.length} 只
        </p>}
      </div>
      {failure && <p role="alert" className="rounded-btn border border-danger/20 bg-danger/5 px-3 py-2 text-xs text-danger">
        日历读取失败。{data && ' 当前仍显示上次结果。'} {failure.message}
      </p>}
      {!data && busy && <p role="status" className="flex items-center gap-2 rounded-card border border-border bg-surface p-4 text-sm text-secondary">
        <Loader2 className="size-4 animate-spin" aria-hidden="true" />正在读取事件日历…
      </p>}
      {data && <>
        <Verdicts data={data.verdicts} today={from} />
        {overdue.length > 0 && <section aria-labelledby="calendar-overdue" className={`${sectionClass} space-y-3`}>
          <h2 id="calendar-overdue" className="flex items-center gap-2 text-sm font-semibold">
            <AlertTriangle className="size-4 text-warning" aria-hidden="true" />已过期事件 <span className="text-muted">{overdue.length}</span>
          </h2>
          <EventList events={overdue} showDate />
        </section>}
        <section aria-labelledby="calendar-timeline" className={`${sectionClass} space-y-4`}>
          <h2 id="calendar-timeline" className="flex items-center gap-2 text-sm font-semibold">
            <CalendarIcon className="size-4 text-accent" aria-hidden="true" />时间轴
          </h2>
          {dates.size > 0 ? <ol className="space-y-4">
            {[...dates].map(([day, events]) => <li key={day} className="space-y-2">
              <h3 className="flex flex-wrap items-baseline gap-2 text-sm font-medium">
                <time dateTime={day}>{dayLabel.format(new Date(`${day}T00:00:00+08:00`))}</time>
                {day === from && <span className="text-xs text-accent">今天</span>}
                {day === tomorrow && <span className="text-xs text-accent">明天</span>}
              </h3>
              <EventList events={events} />
            </li>)}
          </ol> : <p className="py-4 text-center text-xs text-muted">
            {shown.length ? '当前范围内暂无所选分类的事件。' : '选择一种事件分类查看时间轴。'}
          </p>}
        </section>
        {data.gaps.length > 0 && <details className={`${sectionClass} space-y-2 text-xs`}>
          <summary className="cursor-pointer font-medium text-warning">取数缺口 · {data.gaps.length} 项</summary>
          <ul className="list-disc space-y-1 pl-4 text-secondary">{data.gaps.map(gap => <li key={gap}>{gap}</li>)}</ul>
        </details>}
      </>}
    </div>
  </>
}
