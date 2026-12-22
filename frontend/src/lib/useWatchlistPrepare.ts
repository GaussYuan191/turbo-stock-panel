import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, type DataPreparationProgressInfo, type WatchlistPrepareResult } from './api'
import { QK } from './queryKeys'
import { preparationInterval } from './refreshPolicy'

const peakMissingByClient = new WeakMap<QueryClient, number>()

/** 缺数时后台补齐，普通列表和 SSE 读取共享已发布数据。 */
export function useWatchlistPrepare(rows: { symbol: string; close?: number | null }[] | undefined) {
  const client = useQueryClient()
  const missing = [...new Set((rows ?? []).filter(row => row.close == null).map(row => row.symbol))].sort()
  if (missing.length === 0) {
    peakMissingByClient.set(client, 0)
  } else {
    peakMissingByClient.set(client, Math.max(peakMissingByClient.get(client) ?? 0, missing.length))
  }
  const query = useQuery({
    queryKey: QK.watchlistPrepare(missing),
    queryFn: async () => {
      const results: WatchlistPrepareResult[] = []
      for (let i = 0; i < missing.length; i += 50) {
        results.push(...(await api.watchlistPrepare(missing.slice(i, i + 50), true)).results)
      }
      if (results.some(result => result.status === 'ready')) {
        await Promise.all([
          client.invalidateQueries({ queryKey: ['watchlist-enriched'] }),
          client.invalidateQueries({ queryKey: ['kline-batch'] }),
          client.invalidateQueries({ queryKey: ['kline'] }),
        ])
      }
      return results
    },
    enabled: missing.length > 0,
    staleTime: 60_000,
    refetchInterval: q => preparationInterval(q.state.data?.some(r => r.status === 'loading') ? 'loading'
      : q.state.data?.some(r => r.status === 'retrying') ? 'retrying' : undefined),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
  })

  const total = peakMissingByClient.get(client) ?? 0
  let progress: DataPreparationProgressInfo | null = null
  if (total > 0) {
    const readyInBatch = query.data?.filter(r => r.status === 'ready').length ?? 0
    const failedInBatch = query.data?.filter(r => r.status === 'busy' || r.status === 'no_data').length ?? 0
    const done = Math.min(total, Math.max(0, total - missing.length) + readyInBatch)
    progress = {
      done,
      total,
      percent: Math.round((done / total) * 1000) / 10,
      stage: query.isFetching || query.data?.some(r => r.status === 'loading')
        ? `后台补齐自选日K (${done}/${total})`
        : failedInBatch > 0
          ? '部分自选日K待重试'
          : '等待补齐自选日K',
      failed: failedInBatch,
    }
  }

  const result = query as typeof query & { progress: DataPreparationProgressInfo | null }
  result.progress = progress
  return result
}
