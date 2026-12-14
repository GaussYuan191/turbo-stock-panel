import type { OverviewMarket, SealQuality } from './api'

export const SEAL_LABELS: Record<SealQuality, string> = {
  corrected: '已修正', uncorrected: '未修正', missing: '数据不全', unknown: '状态未知',
}

export function sealQuality(limit?: OverviewMarket['limit']): SealQuality {
  if (!limit || [limit.limit_up, limit.limit_down, limit.broken, limit.seal_rate].some(v => v == null)) return 'missing'
  if (limit.sealed_ready == null) return 'unknown'
  return limit.sealed_ready ? 'corrected' : 'uncorrected'
}

export function sealRateText(rate?: number | null) {
  return rate == null ? '—' : `${rate.toFixed(0)}%`
}
