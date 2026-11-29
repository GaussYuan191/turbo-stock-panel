import { useQuery } from '@tanstack/react-query'
import { request } from '@/lib/api'
import type { OHLC } from '@/lib/chart-types'

export interface IndexReading {
  code: string
  name: string
  date?: string
  value?: number
  returns?: Partial<Record<1 | 5 | 20 | 60 | 250, number | null>>
  ytd?: number | null
  from_high?: number | null
  ma?: Partial<Record<20 | 60 | 250, number | null>>
}

interface GlobalReading {
  code: string
  name: string
  market: string
  source: string
  value: number | null
  change: number | null
  time: string | null
}

export interface DatedValue {
  date: string
  value: number
}

interface IndexData {
  indices: IndexReading[]
  global: GlobalReading[]
  fetched_at: string
  errors: string[]
}

interface TrendsData {
  indices: IndexReading[]
  turnover: { rows: DatedValue[]; ma20?: number | null; ma60?: number | null }
  margin: { rows: DatedValue[]; change5?: number | null; change20?: number | null; buy5?: number | null; ratio?: number | null }
  valuation: {
    date?: string; pe?: number; pe_float?: number; dividend?: number; dividend_float?: number
    bond?: number | null; bond_date?: string | null; spread_date?: string
    dividend_spread?: number; earnings_spread?: number | null
  }
  errors: string[]
}

export interface FlowRow {
  code: string
  name: string
  net: number
  change: number | null
  date?: string | null
  reason?: string
}

interface FlowData {
  date: string | null
  industry_in?: FlowRow[]
  industry_out?: FlowRow[]
  dragon_in?: FlowRow[]
  dragon_out?: FlowRow[]
  errors: string[]
}

export type Period = 'day' | 'week' | 'month' | 'year'
type TechnicalData = { rows: (OHLC & { amount?: number | null })[]; source?: string }

type Reports = { indices: IndexData; trends: TrendsData; flows: FlowData; technical: TechnicalData }

export function useMarketReport<K extends keyof Reports>(report: K, asOf?: string, symbol?: string, period?: Period, enabled = true) {
  const params = new URLSearchParams()
  if (asOf) params.set('as_of', asOf)
  if (symbol) params.set('symbol', symbol)
  if (period) params.set('period', period)
  return useQuery({
    queryKey: ['market-context', report, asOf, symbol, period],
    queryFn: () => request<Reports[K]>(`/api/custom/market-context/${report}?${params}`, { quiet: true }),
    enabled,
    staleTime: report === 'indices' || report === 'flows' ? 90_000 : 300_000,
    refetchInterval: !asOf && (report === 'indices' || report === 'flows') ? 120_000 : false,
  })
}
