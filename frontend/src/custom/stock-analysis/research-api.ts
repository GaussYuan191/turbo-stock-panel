import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { publishDesktopPetActivity } from '@/lib/desktopPetEvents'

export const EVENT_TYPES = [
  ['earnings_forecast', '业绩预告'], ['holder_increase', '重要股东增持'], ['holder_decrease', '重要股东减持'],
  ['buyback', '回购方案'], ['survey', '机构调研'], ['dragon_tiger', '龙虎榜'], ['lockup', '限售解禁'],
] as const
export const HORIZONS = [
  ['pre', '事件前 5 日'], ['d0_1', '第 0–1 日'], ['d0_5', '第 0–5 日'], ['d0_20', '第 0–20 日'],
] as const
export type EventKind = typeof EVENT_TYPES[number][0]
type Horizon = typeof HORIZONS[number][0]

export interface Snapshot<T> {
  data: T
  saved_at: string
  origin: string
  warnings?: string[]
}

interface Sourced {
  notes: string[]
  sources: string[]
}

export interface Earnings extends Sourced {
  upcoming: { period: string; label: string; date: string; first_date: string | null; note?: string } | null
  consensus: { year: number; mean: number; low: number | null; high: number | null; count: number | null } | null
  forecast: { period: string; notice_date: string; type: string | null; low: number | null; high: number | null } | null
  history: {
    period: string; label: string; published: string; reaction_date: string | null; change: number | null
    surprise: { actual: number; low: number; high: number; position: string; ratio: number | null; notice_date: string | null } | null
  }[]
  reaction: { prior_n: number; mean_abs: number | null; latest_vs_mean: number | null; latest_label: string | null }
}

interface EventDetails { date: string; labels: string[]; details: string[] }
export interface EventStudy extends Sourced {
  upcoming: EventDetails[]
  events: (EventDetails & {
    dates: string[]; day0: string; halted_days: number; days_after: number; overlaps_prev: boolean
    horizons: Record<Horizon, number | null>
  })[]
  gaps: (EventDetails & { reason: string })[]
  summary: { label: string; n: number; horizons: Record<Horizon, {
    n: number; mean: number | null; median: number | null; positive_share: number | null
  }> }[]
  trend: { offsets: number[]; n: number; mean: number[]; median: number[] } | null
}

export type ThesisStatus = 'active' | 'paused' | 'closed'
export type CriterionStatus = 'pending' | 'met' | 'broken' | 'dropped'
export type EntryDraft =
  | { kind: 'thesis'; title: string; statement: string; review_by: string | null; status: ThesisStatus; note: string }
  | { kind: 'criterion'; type: 'decision_point' | 'falsifier'; statement: string; thesis_id: string | null
    due: string | null; status: CriterionStatus; judged_at: string | null; verdict_note: string; note: string }
export type JournalEntry = EntryDraft & { id: string; symbol: string; created_at: string; updated_at: string }

const base = (symbol: string) => `/api/custom/stock-research/${encodeURIComponent(symbol)}`

export function useResearchSnapshot<T>(symbol: string, section: string, enabled: boolean) {
  const client = useQueryClient()
  const key = QK.stockResearch(symbol, section)
  const query = useQuery({
    queryKey: key,
    queryFn: () => request<Snapshot<T> | null>(`${base(symbol)}/${section}`, { quiet: true, timeoutMs: 60_000 }),
    enabled, staleTime: Infinity, retry: false,
  })
  const mutation = useMutation({
    mutationFn: (selectedSection: string) => request<Snapshot<T>>(`${base(symbol)}/${selectedSection}`, {
      method: 'POST', quiet: true, timeoutMs: 240_000,
    }),
    onSuccess: (snapshot, selectedSection) => {
      client.setQueryData(QK.stockResearch(symbol, selectedSection), snapshot)
      if (selectedSection.startsWith('events/')) publishDesktopPetActivity('research.journal_logged')
    },
  })
  return {
    query,
    busy: query.isFetching || (mutation.isPending && mutation.variables === section),
    error: mutation.isError && mutation.variables === section ? mutation.error : query.error,
    refresh: () => mutation.mutate(section),
  }
}

export function useResearchJournal(symbol: string) {
  const key = QK.stockResearch(symbol, 'journal')
  const path = `${base(symbol)}/journal`
  const query = useQuery({
    queryKey: key, queryFn: ({ signal }) => request<JournalEntry[]>(path, { signal, quiet: true }),
    staleTime: 10_000, retry: false,
  })
  const save = useSaveResearchEntry(symbol)
  return { query, save }
}

export function useSaveResearchEntry(symbol: string) {
  const client = useQueryClient()
  const key = QK.stockResearch(symbol, 'journal')
  const path = `${base(symbol)}/journal`
  return useMutation({
    mutationFn: ({ entry, original }: { entry: EntryDraft; original?: JournalEntry }) => request<JournalEntry>(
      original ? `${path}/${encodeURIComponent(original.id)}` : path, {
        method: original ? 'PUT' : 'POST', quiet: true,
        body: JSON.stringify(original ? { entry, expected_updated_at: original.updated_at } : entry),
      },
    ),
    onMutate: () => client.cancelQueries({ queryKey: key, exact: true }),
    onSuccess: (entry, { original }) => {
      if (!original && entry.kind === 'thesis') publishDesktopPetActivity('research.journal_logged')
      client.setQueryData<JournalEntry[]>(key, old => old && (old.some(row => row.id === entry.id)
        ? old.map(row => row.id === entry.id ? entry : row) : [entry, ...old]))
      if (!client.getQueryData(key)) void client.invalidateQueries({ queryKey: key })
      void client.invalidateQueries({ queryKey: QK.eventCalendars })
    },
  })
}
