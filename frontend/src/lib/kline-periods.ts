import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type ExtraKlinePeriod } from './api'
import { cnToday } from './kline'
import { QK } from './queryKeys'
import { preparationInterval } from './refreshPolicy'

export const KLINE_PERIODS = [
  ['daily', '日 K'], ['week', '周 K'], ['month', '月 K'], ['year', '年 K'],
  ['30m', '30 分钟'], ['5m', '5 分钟'],
] as const
export type KlinePeriod = typeof KLINE_PERIODS[number][0]

export function isMinutePeriod(period: string): period is '5m' | '30m' {
  return period === '5m' || period === '30m'
}

export const klinePeriodLabel = (period: KlinePeriod) => KLINE_PERIODS.find(option => option[0] === period)![1]

export function calendarBucket(date: string, period: Exclude<ExtraKlinePeriod, '5m' | '30m'>): string {
  if (period === 'year') return date.slice(0, 4)
  if (period === 'month') return date.slice(0, 7)
  const monday = new Date(`${date.slice(0, 10)}T00:00:00Z`)
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7)
  return monday.toISOString().slice(0, 10)
}

export function usePeriodicKline(symbol: string, period: ExtraKlinePeriod, end = cnToday(), start?: string, enabled = true) {
  const client = useQueryClient()
  const key = QK.klinePeriod(symbol, period, end, start)
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => api.klinePeriod(symbol, period, end, start, signal),
    enabled: enabled && !!symbol && !!end,
    staleTime: end < cnToday() ? Infinity : isMinutePeriod(period) ? 20_000 : 90_000,
    refetchInterval: q => preparationInterval(q.state.data?.preparation),
    retry: false,
  })
  const refresh = useMutation({
    mutationFn: ({ key: _key, symbol, period, end, start }: { key: typeof key; symbol: string; period: ExtraKlinePeriod; end: string; start?: string }) =>
      api.klinePeriod(symbol, period, end, start, undefined, true),
    onMutate: ({ key }) => client.cancelQueries({ queryKey: key, exact: true }),
    onSuccess: (data, { key }) => { client.setQueryData(key, data) },
  })
  return {
    query,
    refresh: () => refresh.mutate({ key, symbol, period, end, start }),
    refreshing: refresh.isPending,
    refreshFailed: refresh.isError,
  }
}
