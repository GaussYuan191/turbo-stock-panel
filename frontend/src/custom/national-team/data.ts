import { useQuery } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

export type DateRange = { start: string; end: string }

export interface EtfMetrics {
  shares: number | null
  size: number | null
  flow: number | null
  flow_5d: number | null
  flow_20d: number | null
}

export interface EtfDay {
  date: string
  total: EtfMetrics
  groups: Record<string, EtfMetrics>
}

interface Holding {
  date: string
  code: string
  group: string
  shares: number
  ratio_pct: number
}

type Reports = {
  daily: { sample: Record<string, string[]>; rows: EtfDay[]; incomplete: boolean }
  holdings: { rows: Holding[]; incomplete: boolean }
}

export function useNationalTeamReport<K extends keyof Reports>(report: K, range: DateRange) {
  const { start, end } = range
  return useQuery({
    queryKey: QK.nationalTeam(report, start, end),
    queryFn: () => request<Reports[K]>(`/api/custom/national-team/${report}?${new URLSearchParams(range)}`, {
      quiet: true, timeoutMs: 55_000,
    }),
    staleTime: 300_000,
    retry: false,
  })
}

export function etfMetrics(day: EtfDay, group: string) {
  return group ? day.groups[group] : day.total
}
