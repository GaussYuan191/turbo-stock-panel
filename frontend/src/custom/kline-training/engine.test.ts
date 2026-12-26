import { describe, expect, it } from 'vitest'
import type { TrainingBar } from './api'
import { buildCallAuctionScenario } from './auction'
import {
  advanceBarStep,
  compute1RBuyQty,
  computeRoundDiagnostics,
  estimateBuyQty,
  estimateSellQty,
  executeOrderBuy,
  executeOrderSell,
  getReservedBuyCash,
  initPositionState,
  placeLimitOrder,
  type ExecutionConfig,
} from './engine'

const t1Config: ExecutionConfig = {
  tradingMode: 't1',
  feeRate: 0.00025,
  stampDuty: 0.0005,
  slippageBps: 5,
  lotSize: 100,
  isMinute: true,
}

const day0Bar: TrainingBar = {
  open: 10,
  high: 10.2,
  low: 9.9,
  close: 10,
  volume: 100_000,
  day_idx: 0,
  hhmm: '09:35',
  prev_close: 10,
  limit_up: 11,
  limit_down: 9,
}

describe('kline-training trading engine', () => {
  it('enforces A-share T+1 lock and unlocks on next trading day', () => {
    const start = initPositionState(100_000, day0Bar, 't1')
    const buy = executeOrderBuy(
      start,
      day0Bar,
      0,
      0,
      { sizeRatio: 0.5, stopLossPrice: 9.5, tag: '回踩均价线', indicatorNote: 'test' },
      t1Config,
    )
    expect(buy.ok).toBe(true)
    expect(buy.state.lockedShares).toBeGreaterThan(0)
    expect(buy.state.sellableShares).toBe(0)
    expect(buy.state.totalShares % 100).toBe(0)

    // Same-day sell must fail
    const sameDaySell = executeOrderSell(
      buy.state,
      { ...day0Bar, hhmm: '10:00' },
      1,
      0,
      { closeAll: true, indicatorNote: 'test' },
      t1Config,
    )
    expect(sameDaySell.ok).toBe(false)
    expect(sameDaySell.message).toContain('T+1')

    // Next day 09:35 unlocks
    const day1Bar: TrainingBar = { ...day0Bar, day_idx: 1, hhmm: '09:35', close: 10.5, high: 10.6, low: 10.4 }
    const step = advanceBarStep(buy.state, day0Bar, day1Bar, 2, 0, t1Config, 'test')
    expect(step.unlockedShares).toBe(buy.state.lockedShares)
    expect(step.state.sellableShares).toBe(buy.state.lockedShares)
    expect(step.state.lockedShares).toBe(0)

    const nextDaySell = executeOrderSell(
      step.state,
      day1Bar,
      2,
      0,
      { closeAll: true, tag: '计划止盈', indicatorNote: 'test' },
      t1Config,
    )
    expect(nextDaySell.ok).toBe(true)
    expect(nextDaySell.trade?.fee).toBeGreaterThan(0)
    expect(nextDaySell.trade?.pnl).toBeGreaterThan(0)
  })

  it('blocks buying at limit-up and selling at limit-down', () => {
    const start = initPositionState(100_000, day0Bar, 't1')
    const luBar: TrainingBar = { ...day0Bar, close: 11, high: 11 }
    const buy = executeOrderBuy(start, luBar, 0, 0, { sizeRatio: 0.5, indicatorNote: '' }, t1Config)
    expect(buy.ok).toBe(false)
    expect(buy.message).toContain('涨停')

    const baseT = initPositionState(100_000, day0Bar, 'base_t')
    expect(baseT.sellableShares).toBeGreaterThan(0)
    const ldBar: TrainingBar = { ...day0Bar, close: 9, low: 9 }
    const sell = executeOrderSell(baseT, ldBar, 1, 0, { closeAll: true, indicatorNote: '' }, t1Config)
    expect(sell.ok).toBe(false)
    expect(sell.message).toContain('跌停')
  })

  it('triggers gap stop-loss at next day open price with T+1 protection on same day', () => {
    const start = initPositionState(100_000, day0Bar, 't1')
    const buy = executeOrderBuy(
      start,
      day0Bar,
      0,
      0,
      { sizeRatio: 0.2, stopLossPrice: 9.5, indicatorNote: '' },
      t1Config,
    )
    // Same day dip below stop loss: warns instead of illegal T+0 sell
    const dipBar: TrainingBar = { ...day0Bar, hhmm: '14:00', low: 9.3, close: 9.4 }
    const sameDayStep = advanceBarStep(buy.state, day0Bar, dipBar, 1, 0, t1Config, '')
    expect(sameDayStep.trade).toBeUndefined()
    expect(sameDayStep.message).toContain('T+1')

    // Next day gaps down below stop loss: unlocks and fills at open (gap_stop)
    const gapBar: TrainingBar = { ...day0Bar, day_idx: 1, hhmm: '09:35', open: 9.2, high: 9.3, low: 9.1, close: 9.25 }
    const nextStep = advanceBarStep(sameDayStep.state, dipBar, gapBar, 2, 0, t1Config, '')
    expect(nextStep.trade).toBeDefined()
    expect(nextStep.trade?.triggerType).toBe('gap_stop')
    expect(nextStep.trade?.price).toBeLessThan(9.21)
    expect(nextStep.state.totalShares).toBe(0)
  })

  it('computes 1R position sizing and round diagnostics accurately', () => {
    const qty = compute1RBuyQty(100_000, 100_000, 10, 9.5, 0.00025, 0, 100)
    // 1% of 100k = 1000 risk; 0.5/share risk => 2000 shares
    expect(qty).toBe(2000)

    const diag = computeRoundDiagnostics(
      [
        {
          barIdx: 0,
          dayNum: 1,
          dayIdx: 0,
          hhmm: '09:40',
          side: 'BUY',
          price: 10,
          shares: 1000,
          amount: 10000,
          fee: 5,
          pnl: null,
          tag: '突破放量',
          indicatorNote: '',
        },
        {
          barIdx: 1,
          dayNum: 2,
          dayIdx: 1,
          hhmm: '10:15',
          side: 'SELL',
          price: 10.6,
          shares: 1000,
          amount: 10600,
          fee: 10,
          pnl: 590,
          pnlPct: 5.9,
          tag: '计划止盈',
          triggerType: 'take_profit',
          maePct: -0.5,
          mfePct: 6.5,
          indicatorNote: '',
        },
      ],
      [day0Bar, { ...day0Bar, day_idx: 1, close: 10.6 }, { ...day0Bar, day_idx: 1, close: 11.0 }],
      [
        { idx: 0, equity: 100_000, bench: 100_000, basePrice: 10 },
        { idx: 2, equity: 100_585, bench: 101_000, basePrice: 10 },
      ],
      100_000,
      15,
    )
    expect(diag.takeProfitHits).toBe(1)
    expect(diag.expectancyPct).toBeCloseTo(5.9, 2)
    expect(diag.avgMaePct).toBeCloseTo(-0.5, 2)
    expect(diag.avgMfePct).toBeCloseTo(6.5, 2)
    expect(diag.tagStats['突破放量'].count).toBe(1)
    expect(diag.slotStats['10:00-11:30'].count).toBe(1)
    expect(diag.insights.length).toBeGreaterThan(0)
  })

  it('distinguishes equity vs cash sizing basis, uses nearest lot, and anchors 41-tick call auction', () => {
    // base_t starts with 50k cash + 50k shares (equity = 100k)
    const baseState = initPositionState(100_000, day0Bar, 'base_t')
    const byEquity = estimateBuyQty(baseState, day0Bar, 0.2, 'equity', t1Config)
    const byCash = estimateBuyQty(baseState, day0Bar, 0.2, 'cash', t1Config)
    expect(byEquity.qty).toBeGreaterThan(byCash.qty)
    expect(byEquity.qty).toBe(2000) // nearest lot for ¥20k / ¥10
    expect(byCash.qty).toBe(1000) // nearest lot for ¥10k / ¥10
    expect(estimateSellQty(baseState, 0.5, t1Config)).toBe(2500)

    // Regression: normalized price = 100.00, equity = 100,000 => 20% buys 200 shares (NOT 100!)
    const normBar: TrainingBar = { ...day0Bar, open: 100, high: 101, low: 99, close: 100, limit_up: 110, limit_down: 90 }
    const fresh = initPositionState(100_000, normBar, 't1')
    expect(estimateBuyQty(fresh, normBar, 0.1, 'equity', t1Config).qty).toBe(100)
    expect(estimateBuyQty(fresh, normBar, 0.2, 'equity', t1Config).qty).toBe(200)
    expect(estimateBuyQty(fresh, normBar, 0.5, 'equity', t1Config).qty).toBe(500)
    const buy20 = executeOrderBuy(fresh, normBar, 0, 0, { sizeRatio: 0.2, sizeBasis: 'equity', indicatorNote: '' }, t1Config)
    expect(buy20.ok).toBe(true)
    expect(buy20.state.totalShares).toBe(200)

    const nextBar: TrainingBar = { ...day0Bar, day_idx: 1, open: 10.35, close: 10.5 }
    const auction = buildCallAuctionScenario(10.0, nextBar, 2, 42)
    expect(auction.ticks).toHaveLength(41)
    expect(auction.ticks[0].hhmm).toBe('09:15')
    expect(auction.ticks[0].hhmmss).toBe('09:15:00')
    expect(auction.ticks[0].phase).toBe('cancelable')
    expect(auction.ticks[20].hhmm).toBe('09:20')
    expect(auction.ticks[20].phase).toBe('locked')
    expect(auction.ticks[40].hhmm).toBe('09:25')
    expect(auction.ticks[40].hhmmss).toBe('09:25:00')
    expect(auction.ticks[40].price).toBeCloseTo(10.35, 6)
  })

  it('matches limit buy/sell orders with 0 slippage and auto-expires unfilled orders at day end', () => {
    const start = initPositionState(100_000, day0Bar, 't1')
    const ord1 = placeLimitOrder(start, day0Bar, 0, [], { side: 'BUY', limitPrice: 9.8, shares: 2000 }, t1Config)
    expect(ord1.ok).toBe(true)
    const ord2 = placeLimitOrder(start, day0Bar, 0, [ord1.order!], { side: 'BUY', limitPrice: 9.2, shares: 2000 }, t1Config)
    expect(ord2.ok).toBe(true)
    expect(getReservedBuyCash([ord1.order!, ord2.order!])).toBeGreaterThan(38_000)

    // Insufficient cash after reservation check
    const tooBig = placeLimitOrder(
      start,
      day0Bar,
      0,
      [ord1.order!, ord2.order!],
      { side: 'BUY', limitPrice: 9.9, shares: 7000 },
      t1Config,
    )
    expect(tooBig.ok).toBe(false)
    expect(tooBig.message).toContain('可用资金不足')

    // Bar dips to 9.75: ord1 fills at min(9.8, open=9.9) = 9.80 with 0 slippage; ord2 stays pending
    const dipBar: TrainingBar = { ...day0Bar, hhmm: '10:00', open: 9.9, high: 9.95, low: 9.75, close: 9.85 }
    const step1 = advanceBarStep(start, day0Bar, dipBar, 1, 0, t1Config, 'dip', [ord1.order!, ord2.order!])
    expect(step1.trades).toHaveLength(1)
    expect(step1.trades[0].triggerType).toBe('limit_buy')
    expect(step1.trades[0].price).toBeCloseTo(9.8, 5)
    expect(step1.pendingOrders).toHaveLength(1)
    expect(step1.pendingOrders[0].id).toBe(ord2.order!.id)

    // Same-day limit sell is blocked by T+1 before 15:00
    const blockedSell = placeLimitOrder(step1.state, dipBar, 1, step1.pendingOrders, { side: 'SELL', limitPrice: 10.2, shares: 1000 }, t1Config)
    expect(blockedSell.ok).toBe(false)
    expect(blockedSell.message).toContain('T+1')

    // At 15:00 close, unfilled ord2 auto-expires
    const closeBar: TrainingBar = { ...day0Bar, hhmm: '15:00', open: 9.9, high: 10.0, low: 9.85, close: 9.95 }
    const step2 = advanceBarStep(step1.state, dipBar, closeBar, 2, 0, t1Config, 'close', step1.pendingOrders)
    expect(step2.pendingOrders).toHaveLength(0)
    expect(step2.expiredOrders).toHaveLength(1)
    expect(step2.message).toContain('自动作废')

    // After 15:00 close, placing a next-day limit sell is allowed and fills on next day gap/high
    const nextDaySellOrd = placeLimitOrder(step2.state, closeBar, 2, [], { side: 'SELL', limitPrice: 10.2, shares: 2000 }, t1Config)
    expect(nextDaySellOrd.ok).toBe(true)
    const nextDayBar: TrainingBar = { ...day0Bar, day_idx: 1, hhmm: '09:35', open: 10.3, high: 10.4, low: 10.1, close: 10.35 }
    const step3 = advanceBarStep(step2.state, closeBar, nextDayBar, 3, 0, t1Config, 'open', [nextDaySellOrd.order!])
    expect(step3.trades).toHaveLength(1)
    expect(step3.trades[0].triggerType).toBe('limit_sell')
    expect(step3.trades[0].price).toBeCloseTo(10.3, 5) // max(10.2, open=10.3)
    expect(step3.state.totalShares).toBe(0)
  })
})
