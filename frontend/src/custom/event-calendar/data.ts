import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { JournalEntry } from '../stock-analysis/research-api'

export const DAYS = [7, 30, 90] as const
export type CalendarDays = typeof DAYS[number]
export type EventKind = 'criterion' | 'review' | 'action' | 'disclosure' | 'lockup' | 'dividend' | 'macro'
export interface CalendarEvent {
  date: string
  kind: EventKind
  symbol: string | null
  name: string
  title: string
  detail: string[]
  source: string
  fetched_at: string | null
  time?: string | null
  ref?: string
}

export type CriterionEntry = Extract<JournalEntry, { kind: 'criterion' }>
export type CriterionType = CriterionEntry['type']
export const VERDICTS = {
  decision_point: { label: '裁决点', met: '兑现', broken: '没兑现' },
  falsifier: { label: '证伪条件', met: '到期没触发', broken: '触发了' },
} as const
export interface VerdictRow {
  entry: CriterionEntry
  name: string
  thesis: string | null
}

interface VerdictSummary {
  type: CriterionType
  met: number
  broken: number
  dropped: number
  due: number
  upcoming: number
  unscheduled: number
}

export interface CalendarResult {
  window: { from: string; to: string; days: CalendarDays }
  generated_at: string
  symbols: { symbol: string; name: string; origins: string[] }[]
  events: CalendarEvent[]
  overdue: CalendarEvent[]
  gaps: string[]
  verdicts: { due: (VerdictRow & { since: string })[]; calibration: VerdictSummary[]; judged: VerdictRow[] }
}

const base = '/api/custom/event-calendar'
export const readEventCalendar = (days: CalendarDays, signal?: AbortSignal, method = 'GET') =>
  request<CalendarResult>(`${base}?days=${days}`, { signal, method, quiet: true, timeoutMs: 150_000 })

export function useEventCalendar(today: string, days: CalendarDays) {
  const client = useQueryClient()
  const key = QK.eventCalendar(today, days)
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => readEventCalendar(days, signal),
    staleTime: 60_000,
    retry: false,
  })
  const refresh = useMutation({
    mutationFn: (window: CalendarDays) => readEventCalendar(window, undefined, 'POST'),
    onMutate: window => client.cancelQueries({ queryKey: QK.eventCalendar(today, window), exact: true }),
    onSuccess: result => {
      client.setQueryData(QK.eventCalendar(result.window.from, result.window.days), result)
      void client.invalidateQueries({ queryKey: QK.eventCalendars,
        predicate: candidate => candidate.queryKey[1] !== result.window.from || candidate.queryKey[2] !== result.window.days,
      })
    },
  })
  return { query, refresh }
}

interface Facts {
  items: { id: string; date: string; title: string; url: string; source: string }[]
  total: number
  fetched_at: string | null
  note: string | null
}

export function useVerdictFacts(symbol: string, since: string, today: string, enabled: boolean) {
  return useQuery({
    queryKey: QK.eventCalendarFacts(symbol, since, today),
    queryFn: ({ signal }) => request<Facts>(
      `${base}/facts/${encodeURIComponent(symbol)}?since=${encodeURIComponent(since)}`, { signal, quiet: true },
    ),
    enabled,
    staleTime: 120_000,
    retry: false,
  })
}
