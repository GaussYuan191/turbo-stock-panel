import { api, type KlineRow } from '@/lib/api'
import { getDailyBatchChunkSize } from '@/lib/klineBatchLimits'

// 日K批量分块助手: 后端 /api/kline/daily-batch 单次 symbols 上限由用户偏好
// 配置 (系统设置 → 批量请求)。分块大小直接读该上限 —— 与后端校验同源,
// 不会出现「后端调小、前端仍按旧值分块」导致的必然 400。
// 调用方 (自选/选股/中签页) 统一走这里分块串行拉取并合并, 响应形状与单次调用一致。

const DAILY_CACHE_TTL_MS = 5 * 60_000
const DAILY_CACHE_MAX_PER_DAYS = 600
const _dailyBatchCache = new Map<number, Map<string, { ts: number; rows: KlineRow[] }>>()

export function clearDailyBatchCache(): void {
  _dailyBatchCache.clear()
}

function getDaysBucket(days: number): Map<string, { ts: number; rows: KlineRow[] }> {
  let bucket = _dailyBatchCache.get(days)
  if (!bucket) {
    bucket = new Map()
    _dailyBatchCache.set(days, bucket)
  }
  return bucket
}

function storeRows(bucket: Map<string, { ts: number; rows: KlineRow[] }>, symbol: string, rows: KlineRow[], now: number): void {
  if (bucket.has(symbol)) bucket.delete(symbol)
  bucket.set(symbol, { ts: now, rows })
  while (bucket.size > DAILY_CACHE_MAX_PER_DAYS) {
    const oldest = bucket.keys().next().value
    if (oldest === undefined) break
    bucket.delete(oldest)
  }
}

export async function fetchDailyBatchChunked(
  symbols: string[],
  days = 12,
): Promise<{ data: Record<string, KlineRow[]> }> {
  const data: Record<string, KlineRow[]> = {}
  const chunkSize = getDailyBatchChunkSize()
  for (let i = 0; i < symbols.length; i += chunkSize) {
    const part = symbols.slice(i, i + chunkSize)
    const resp = await api.klineDailyBatch(part, days)
    Object.assign(data, resp.data ?? {})
  }
  return { data }
}

export async function fetchDailyBatchIncremental(
  symbols: string[],
  days = 12,
): Promise<{ data: Record<string, KlineRow[]> }> {
  const data: Record<string, KlineRow[]> = {}
  const bucket = getDaysBucket(days)
  const now = Date.now()
  const missing: string[] = []
  for (const sym of symbols) {
    const cached = bucket.get(sym)
    if (cached && now - cached.ts < DAILY_CACHE_TTL_MS) {
      data[sym] = cached.rows
    } else {
      missing.push(sym)
    }
  }
  const chunkSize = getDailyBatchChunkSize()
  for (let i = 0; i < missing.length; i += chunkSize) {
    const part = missing.slice(i, i + chunkSize)
    const resp = await api.klineDailyBatch(part, days)
    const fetched = resp.data ?? {}
    const stamp = Date.now()
    for (const sym of part) {
      const rows = fetched[sym] ?? []
      data[sym] = rows
      if (rows.length > 0) {
        storeRows(bucket, sym, rows, stamp)
      }
    }
  }
  return { data }
}
