import { expect, it } from 'vitest'
import type { Lot, WatchlistQuote } from '@/lib/api'
import { aggregateLots, holdingReturns } from './portfolioValuation'

function lot(id: string, symbol: string, qty: number, cost: number): Lot {
  return { id, symbol, qty, cost_price: cost, target_pct: 0, stop_pct: 0, lead_days: 1 }
}

it('weights complete lots by quantity and leaves incomplete costs unavailable', () => {
  expect(aggregateLots([
    lot('1', '600519.SH', 100, 20),
    lot('2', '600519.SH', 300, 24),
    lot('3', '000001.SZ', 100, 10),
    lot('4', '000001.SZ', 100, 0),
    lot('5', '000002.SZ', 0, 0),
  ])).toEqual([
    { symbol: '600519.SH', batches: 2, qty: 400, averageCost: 23 },
    { symbol: '000001.SZ', batches: 2, qty: 200, averageCost: null },
    { symbol: '000002.SZ', batches: 1, qty: 0, averageCost: null },
  ])
})

it('keeps raw cost returns and single-session quote changes distinct', () => {
  const [holding] = aggregateLots([lot('1', '600519.SH', 400, 20)])
  const quote: WatchlistQuote = {
    symbol: '600519.SH', name: null, asset_type: 'stock', price: 24, change_amount: -1, change_pct: -0.04,
    quote_freshness: { data_date: '2026-12-03', quote_ts: null, checked_at: 0, max_age_ms: 0, state: 'historical', message: '' },
  }
  expect(holdingReturns(holding, quote)).toEqual({ profit: 1600, returnRatio: 0.2, dailyChange: -400 })
  expect(holdingReturns(holding)).toEqual({ profit: null, returnRatio: null, dailyChange: null })
  expect(holdingReturns({ ...holding, averageCost: null }, quote)).toEqual({ profit: null, returnRatio: null, dailyChange: -400 })
})
