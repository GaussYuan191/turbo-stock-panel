import { expect, it } from 'vitest'
import type { WatchlistQuote } from '@/lib/api'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import { valueHoldings } from '@/custom/research-flow/portfolioValuation'
import { advanceDefense, advanceHoldingDrops, gardenBreadth, gardenIndexDivergence, gardenStockSignals,
  SHANGHAI_COMPOSITE, type GardenIndexPoint } from './gardenSignals'
import { gardenSession, PET_PRIORITY } from './marketSession'
import { PetStateMachine } from './petStateMachine'
import { alertSignals, petSignal, quoteSignal } from './signalHub'

const date = '2026-12-04'
const now = Date.parse(`${date}T10:05:00+08:00`)
const symbol = '688001.SH'
const holding = { symbol, qty: 100, averageCost: 10, batches: 1 }
const empty = new Set<string>()
const owned = new Set([symbol])

function quote(change: number, price = 10, stamp = now): WatchlistQuote {
  return {
    symbol, name: null, asset_type: 'stock', price, change_pct: change, change_amount: price - price / (1 + change),
    quote_freshness: { state: 'live', data_date: date, checked_at: stamp, quote_ts: stamp, max_age_ms: 90_000, message: '' },
  }
}

it('combines a fresh red upper index with a complete and negative holdings day', () => {
  const index = { symbol: SHANGHAI_COMPOSITE, last_price: 3015, prev_close: 3000, timestamp: now }
  const rows = valueHoldings([holding], [quote(-0.01, 9.9)])
  const signal = gardenIndexDivergence(index, rows, date, now)
  expect(signal?.decision.sequence).toEqual(['garden_index_gap', 'garden_tea'])
  expect(signal?.decision.bubble?.detail).toContain('-10.00')
  expect(gardenIndexDivergence({ ...index, timestamp: now - 90_001 }, rows, date, now)).toBeUndefined()
  expect(gardenIndexDivergence({ ...index, last_price: 3006 }, rows, date, now)).toBeUndefined()
  expect(gardenIndexDivergence(index, valueHoldings([holding, { ...holding, symbol: '600000.SH' }], [quote(-0.01, 9.9)]),
    date, now)).toBeUndefined()
  expect(gardenIndexDivergence(index, valueHoldings([holding], [quote(-0.002, 9.98)]), date, now)).toBeUndefined()
})

it('uses the Beijing trading calendar, auctions and the 15:00 closing boundary', () => {
  const cases = [
    ['09:14', 'closed'], ['09:15', 'auction'], ['09:25', 'opening'], ['09:30', 'watching'],
    ['09:35', 'continuous'], ['11:30', 'lunch'], ['13:00', 'continuous'], ['14:45', 'watching'],
    ['14:57', 'closing_auction'], ['15:00', 'closed'],
  ] as const
  for (const [clock, phase] of cases) expect(gardenSession(Date.parse(`${date}T${clock}:00+08:00`), true)).toBe(phase)
  expect(gardenSession(now, false)).toBe('closed')
  expect(gardenSession(now, null)).toBe('unknown')
  expect(quoteSignal([], DEFAULT_PET_SETTINGS, Date.parse(`${date}T12:00:00+08:00`), 'idle', true, true, {}).baseline.slot).toBe('sleep')
})

it('requires a successful holdings lookup to show a missed rally and never mistakes a daily gain for a board lock', () => {
  const unconfirmed = quoteSignal([quote(0.10)], DEFAULT_PET_SETTINGS, now, 'idle', true, true, {})
  expect(unconfirmed.event?.decision.sequence).toBeUndefined()
  const missed = quoteSignal([quote(0.10)], DEFAULT_PET_SETTINGS, now, 'idle', true, true, { registered: empty })
  expect(missed.event?.decision.sequence).toEqual(['missed_rocket'])
  const watchedHolding = quoteSignal([quote(0.10)], DEFAULT_PET_SETTINGS, now, 'idle', true, true, { registered: owned })
  expect(watchedHolding.event?.decision.sequence).toBeUndefined()
  expect(quoteSignal([quote(0.008)], DEFAULT_PET_SETTINGS, now, 'bullish', true, true, {}).baseline.slot).toBe('bullish')
  expect(quoteSignal([quote(0.006)], DEFAULT_PET_SETTINGS, now, 'bullish', true, true, {}).baseline.slot).toBe('idle')
})

it('uses the same board cooldown key for authoritative alerts and the snapshot', () => {
  const data = JSON.stringify({ alerts: [{ source: 'market', symbol, signals: ['signal_limit_down'] }] })
  const garden = { phase: 'continuous' as const, registered: owned, held: owned, watched: owned }
  const [event] = alertSignals(data, owned, now, garden)
  const [snapshot] = gardenStockSignals([{ symbol, signals: ['limit_down'] }], [], valueHoldings([holding], [quote(-0.20)]), owned, now)
  expect(event.id).toBe(snapshot.id)
  expect(event.decision.sequence).toEqual(['icu'])
  expect(snapshot.decision.sequence).toEqual(['icu'])
  expect(alertSignals(data, owned, now, { ...garden, phase: 'closed' })).toEqual([])
  expect(gardenStockSignals([{ symbol, signals: ['limit_down'] }], [quote(-0.20, 10, now - 180_000)], [], owned, now)).toEqual([])
})

it('uses fresh sampled prices to detect a five-minute holding drop and index crossings', () => {
  const start = advanceHoldingDrops(new Map(), valueHoldings([holding], [quote(0, 10, now - 120_000)]), now - 120_000)
  const drop = advanceHoldingDrops(start.history, valueHoldings([holding], [quote(-0.06, 9.4)]), now)
  expect(drop.signals[0]?.decision.sequence).toEqual(['find_good_news'])
  expect(advanceHoldingDrops(start.history, valueHoldings([holding], [quote(-0.06, 9.4, now + 240_000)]), now + 240_000).signals).toEqual([])
  let points: GardenIndexPoint[] = []
  for (const [offset, price] of [[-40_000, 2996], [-20_000, 3005]]) {
    const next = advanceDefense(points, { symbol: SHANGHAI_COMPOSITE, close: price, timestamp: now + offset }, now + offset, 3000)
    expect(next.signal).toBeUndefined()
    points = next.samples
  }
  expect(advanceDefense(points, { symbol: SHANGHAI_COMPOSITE, close: 2998, timestamp: now }, now, 3000).signal?.decision.sequence)
    .toEqual(['defend_3000'])
  expect(advanceDefense(points, { symbol: SHANGHAI_COMPOSITE, close: 2998, timestamp: now - 100_000 }, now, 3000).samples)
    .toEqual([])
})

it('keeps equal-priority scenes on screen and allows a manual replay to interrupt', () => {
  const machine = new PetStateMachine(true)
  const cue = petSignal('alert', 'board1', now, PET_PRIORITY.extreme, 'alert', 'warn', 'none')
  expect(machine.push(cue, now)).toBe(true)
  expect(machine.push({ ...cue, id: 'board2' }, now)).toBe(false)
  const manual = petSignal('ui', 'touch', now, PET_PRIORITY.manual, 'poke', 'gold', 'none', undefined, '', undefined, 0)
  expect(machine.push(manual, now)).toBe(true)
  expect(machine.push(manual, now)).toBe(true)
})

it('requires same-session breadth and applies each market-wide threshold at its boundary', () => {
  expect(gardenBreadth({ date, up_count: 3999, down_count: 900 }, date, now)).toBeUndefined()
  expect(gardenBreadth({ date, up_count: 4000, down_count: 900 }, date, now)?.decision.sequence).toEqual(['bull_ride'])
  expect(gardenBreadth({ date, up_count: 500, down_count: 4500 }, date, now)?.decision.sequence).toEqual(['rooftop'])
  expect(gardenBreadth({ date: '2026-12-03', up_count: 4000, down_count: 900 }, date, now)).toBeUndefined()
})
