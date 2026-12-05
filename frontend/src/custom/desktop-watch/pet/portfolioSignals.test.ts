import { expect, it } from 'vitest'
import { valueHoldings } from '@/custom/research-flow/portfolioValuation'
import type { WatchlistQuote } from '@/lib/api'
import { portfolioCloseSignal } from './portfolioSignals'
import { CLOSE_SETTLE_MS } from './marketSession'

const date = '2026-12-04'
const close = Date.parse(`${date}T15:00:00+08:00`)
const holding = { symbol: '600000.SH', qty: 200, batches: 1, averageCost: 11 }

function quote(change: number): WatchlistQuote {
  return {
    symbol: holding.symbol, name: null, asset_type: 'stock', price: 10 + change, change_amount: change,
    change_pct: change / 10, quote_freshness: {
      data_date: date, state: 'historical', checked_at: close, quote_ts: close, max_age_ms: 90_000, message: '',
    },
  }
}

const evaluate = (rows: ReturnType<typeof valueHoldings>, plunge = 3) =>
  portfolioCloseSignal(rows, date, close, close + CLOSE_SETTLE_MS, { plunge, surge: 3 })

it('plays the closing-loss meme and adds ICU only for a drawdown beyond seven percent', () => {
  expect(evaluate(valueHoldings([holding], [quote(-0.4)]))?.decision).toMatchObject({
    sequence: ['noodles'],
    bubble: { title: '收盘持仓 -4.00%', body: '当日 -80.00 元', detail: '浮动盈亏 -280.00 元',
      route: { kind: 'page', path: '/research/portfolio' } },
  })
  expect(evaluate(valueHoldings([holding], [quote(-0.08 * 10)]))?.decision.sequence).toEqual(['noodles', 'icu'])
  expect(evaluate(valueHoldings([holding], [quote(-0.4)]), 5)).toBeUndefined()
})

it('weights holdings by previous market value and only celebrates when the day crosses the cost line', () => {
  const second = { ...holding, symbol: '600001.SH', qty: 100, averageCost: 11 }
  const gain = { ...quote(0.4), symbol: second.symbol }
  const mixed = valueHoldings([holding, second], [quote(-0.6), gain])
  expect(evaluate(mixed)).toBeUndefined() // -80 / 3000, not the first symbol's -6%.
  const nearCost = { ...holding, averageCost: 10.2 }
  expect(evaluate(valueHoldings([nearCost], [quote(0.4)]))?.decision.bubble?.title).toBe('收盘持仓回本')
  const deep = { ...holding, averageCost: 12.02 }
  const recovery = evaluate(valueHoldings([deep], [quote(2)]))
  expect(recovery?.decision.sequence).toEqual(['breakeven'])
  expect(recovery?.decision.bubble?.title).toBe('持仓接近登记成本')
  expect(evaluate(valueHoldings([{ ...nearCost, averageCost: 9 }], [quote(0.2)]))).toBeUndefined()
})

it('waits until settlement and triggers the feast for either the rise threshold or the cash gain', () => {
  const rows = valueHoldings([holding], [quote(0.4)])
  const settled = close + CLOSE_SETTLE_MS
  expect(portfolioCloseSignal(rows, date, close, settled - 1, { plunge: 3, surge: 3 })).toBeUndefined()
  expect(portfolioCloseSignal(rows, date, close, settled, { plunge: 3, surge: 5 })).toBeUndefined()
  expect(portfolioCloseSignal(rows, date, close, settled, { plunge: 3, surge: 5, feast_gain: 75 })?.decision.sequence?.[0]).toBe('feast')
  const first = evaluate(rows)?.decision
  expect(first).toMatchObject({
    overlay: { halo: 'bull' }, bubble: { title: '收盘持仓 +4.00%', body: '当日 +80.00 元', detail: '浮动盈亏 -120.00 元' },
  })
  expect(first?.sequence).toHaveLength(2)
  expect(first?.sequence?.[0]).toBe('feast')
  const tomorrow = '2026-12-10'
  const tomorrowClose = Date.parse(`${tomorrow}T15:00:00+08:00`)
  const rally = quote(0.4)
  const tomorrowRows = valueHoldings([holding], [{ ...rally, quote_freshness: {
    ...rally.quote_freshness, data_date: tomorrow, checked_at: tomorrowClose, quote_ts: tomorrowClose,
  } }])
  expect(portfolioCloseSignal(tomorrowRows, tomorrow, tomorrowClose, tomorrowClose + CLOSE_SETTLE_MS, { plunge: 3, surge: 3 })?.decision.sequence)
    .not.toEqual(first?.sequence)
  expect(portfolioCloseSignal(tomorrowRows, tomorrow, tomorrowClose, tomorrowClose + CLOSE_SETTLE_MS,
    { plunge: 3, surge: 3, pet_id: 'tsp-zhenpan-tiger' })?.decision.sequence).toEqual(['feast', 'count_cash'])
})

it('skips incomplete, stale and in-session prices and keeps incomplete costs out of the total', () => {
  const down = quote(-0.6)
  expect(evaluate(valueHoldings([holding, { ...holding, symbol: '600001.SH' }], [down]))).toBeUndefined()
  expect(evaluate(valueHoldings([holding], [{ ...down, quote_freshness: { ...down.quote_freshness, data_date: '2026-12-03' } }]))).toBeUndefined()
  expect(evaluate(valueHoldings([holding], [{ ...down, quote_freshness: { ...down.quote_freshness, quote_ts: close - 120_000 } }]))).toBeUndefined()
  expect(evaluate(valueHoldings([holding], [{ ...down, quote_freshness: { ...down.quote_freshness, state: 'live' } }]))).toBeUndefined()
  expect(evaluate(valueHoldings([{ ...holding, averageCost: null }], [down]))?.decision.bubble?.detail).toBe('浮动盈亏覆盖不全')
})
