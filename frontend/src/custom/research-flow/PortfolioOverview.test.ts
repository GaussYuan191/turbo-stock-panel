import { expect, it } from 'vitest'
import type { Lot, WatchlistQuote } from '@/lib/api'
import { aggregateLots, aggregateLotsByAccount, DEFAULT_ACCOUNT, holdingReturns, summarizeAccountRows } from './portfolioValuation'

function lot(id: string, symbol: string, qty: number, cost: number, account?: string): Lot {
  return { id, symbol, qty, cost_price: cost, target_pct: 0, stop_pct: 0, lead_days: 1, ...(account ? { account } : {}) }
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

it('isolates same-symbol holdings across accounts and summarizes account returns accurately', () => {
  const lots = [
    lot('1', '600519.SH', 100, 20),
    lot('2', '600519.SH', 200, 22, '短线户'),
    lot('3', '000001.SZ', 300, 10, '短线户'),
  ]
  const byAcc = aggregateLotsByAccount(lots)
  expect(byAcc).toEqual([
    { account: DEFAULT_ACCOUNT, symbol: '600519.SH', qty: 100, batches: 1, averageCost: 20, lotIds: ['1'] },
    { account: '短线户', symbol: '600519.SH', qty: 200, batches: 1, averageCost: 22, lotIds: ['2'] },
    { account: '短线户', symbol: '000001.SZ', qty: 300, batches: 1, averageCost: 10, lotIds: ['3'] },
  ])

  const quotes: WatchlistQuote[] = [
    {
      symbol: '600519.SH', name: '茅台', asset_type: 'stock', price: 24, change_amount: 1, change_pct: 0.04,
      quote_freshness: { data_date: '2026-12-04', quote_ts: null, checked_at: 0, max_age_ms: 0, state: 'historical', message: '' },
    },
    {
      symbol: '000001.SZ', name: '平安', asset_type: 'stock', price: 11, change_amount: -0.5, change_pct: -0.04,
      quote_freshness: { data_date: '2026-12-04', quote_ts: null, checked_at: 0, max_age_ms: 0, state: 'historical', message: '' },
    },
  ]

  const summaries = summarizeAccountRows(lots, quotes, [{ name: '短线户', note: '打板', color: 'emerald' }])
  expect(summaries.map(s => s.account)).toEqual([DEFAULT_ACCOUNT, '短线户'])
  expect(summaries[0]).toMatchObject({
    account: DEFAULT_ACCOUNT, lotCount: 1, symbolCount: 1, profit: 400, dailyChange: 100, marketValue: 2400,
  })
  expect(summaries[1]).toMatchObject({
    account: '短线户', color: 'emerald', note: '打板', lotCount: 2, symbolCount: 2, profit: 700, dailyChange: 50, marketValue: 8100,
  })
})
