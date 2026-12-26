import { request, type QuoteFreshness } from '@/lib/api'

export type QuantWatchScope = 'personal' | 'focused' | 'holdings'
export type QuantAction = 'buy' | 'sell' | 'watch' | 'risk_warn'
export type QuantVerdict = 'buy' | 'watch' | 'hold' | 'sell' | 'risk_warn' | 'insufficient'

export interface QuantSignalItem {
  signal_id: string
  source: string
  provider: string
  action: QuantAction
  strength: number
  timeframe: string
  title: string
  reason: string
  ts: number
  symbol?: string
  name?: string
  price?: number | null
  change_pct?: number | null
  held?: boolean
}

export interface QuantStrategyValidation {
  annual_return_pct?: number | null
  total_return_pct?: number | null
  max_drawdown_pct?: number | null
  sharpe?: number | null
  win_rate_pct?: number | null
  n_trades?: number | null
  period?: string | null
  oos_annual_return_pct?: number | null
}

export interface QuantStrategyHit {
  strategy_id: string
  name: string
  score: number | null
  as_of: string | null
  validation_summary: QuantStrategyValidation | null
}

export interface QuantStrategyCatalogItem {
  id: string
  name: string
  source: string
  description: string
  tags: string[]
  is_default: boolean
  validation_summary: QuantStrategyValidation | null
}

export interface QuantWatchReferences {
  ma20: number | null
  ma60: number | null
  prior_high_10d: number | null
  stop_loss_ref: number | null
  take_profit_ref: number | null
  vwap: number | null
  bias20_pct: number | null
  vol_ratio_5d: number | null
  box_amp_pct: number | null
  limit_up_count_60d: number
}

export interface QuantWatchSparkPoint {
  time: string
  price: number
  vwap: number
}

export interface QuantWatchItem {
  symbol: string
  name: string
  asset_type: 'stock' | 'etf' | 'index'
  watch_roles: Array<'holdings' | 'focused'>
  qty: number
  avg_cost: number | null
  pnl_pct: number | null
  price: number | null
  change_pct: number | null
  quote_freshness: QuoteFreshness
  score: number | null
  score_breakdown: Partial<Record<'trend' | 'volume_price' | 'momentum' | 'intraday' | 'risk', number>>
  missing_dims: string[]
  minute_status: 'ok' | 'unavailable'
  verdict: QuantVerdict
  primary_signal: QuantSignalItem
  signals: QuantSignalItem[]
  strategy_hits: QuantStrategyHit[]
  references: QuantWatchReferences
  sparkline: QuantWatchSparkPoint[]
}

export interface QuantWatchSummary {
  total: number
  holdings_count: number
  focused_count: number
  buy_count: number
  watch_count: number
  risk_count: number
  avg_score: number | null
}

export interface QuantWatchSnapshot {
  scope: QuantWatchScope
  selected_strategies: string[]
  strategy_catalog: QuantStrategyCatalogItem[]
  summary: QuantWatchSummary
  items: QuantWatchItem[]
  signals: QuantSignalItem[]
  minute_capable: boolean
  minute_note: string
  strategy_notes?: string[]
  as_of: string
  is_trading_hours: boolean
}

export const quantWatchApi = {
  snapshot: (scope: QuantWatchScope, strategies: string[], notifyPet = false) => {
    const params = new URLSearchParams({ scope })
    if (strategies.length > 0) params.set('strategies', strategies.join(','))
    if (notifyPet) params.set('notify_pet', 'true')
    return request<QuantWatchSnapshot>(`/api/custom/quant-watch/snapshot?${params.toString()}`)
  },
  testPet: (payload: {
    symbol?: string
    name?: string
    action?: QuantAction
    strength?: number
    title?: string
    reason?: string
    held?: boolean
  }) =>
    request<{ ok: boolean; delivered: boolean }>('/api/custom/quant-watch/test-pet', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
}
