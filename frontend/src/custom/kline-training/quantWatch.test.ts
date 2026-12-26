import { describe, expect, it } from 'vitest'
import type { TrainingBar } from './api'
import { computeDailySeries } from './indicators'
import {
  computeQuantAlignmentSummary,
  detectEdgeQuantSignals,
  evaluateTrainingQuantAt,
} from './quantWatch'
import type { ExecutionConfig, TradeRecord } from './engine'

function makeBars(count: number): TrainingBar[] {
  const bars: TrainingBar[] = []
  for (let i = 0; i < count; i++) {
    let close = 8.0 + i * 0.04
    let open = close - 0.02
    let high = close + 0.08
    let low = close - 0.08
    let volume = 1000
    if (i >= 60 && i < 70) {
      close = 10.4 + (i % 2 === 0 ? 0.04 : -0.04)
      open = close - 0.01
      high = 10.5
      low = 10.3
      volume = 1000
    }
    if (i === 70) {
      open = 10.45
      close = 10.82
      high = 10.86
      low = 10.42
      volume = 2500
    }
    if (i === 75) {
      open = 9.9
      close = 9.3
      high = 9.95
      low = 9.2
      volume = 2200
    }
    bars.push({ open, high, low, close, volume })
  }
  return bars
}

describe('kline-training quantWatch (zero look-ahead)', () => {
  it('never leaks future bars into evaluateTrainingQuantAt', () => {
    const baseBars = makeBars(90)
    const mutated = baseBars.map((b, i) =>
      i > 70 ? { ...b, open: b.open * 5, high: b.high * 5, low: b.low * 5, close: b.close * 5, volume: b.volume * 9 } : b,
    )
    const s1 = computeDailySeries(baseBars, 69, false)
    const s2 = computeDailySeries(mutated, 69, false)

    const q1 = evaluateTrainingQuantAt(s1, 70)
    const q2 = evaluateTrainingQuantAt(s2, 70)
    expect(q1).toEqual(q2)
    expect(q1.verdict).toBe('buy')
    expect(q1.signals.some((s) => s.signalId === 'qw_box_breakout')).toBe(true)
  })

  it('detects breakdown and edge-triggered markers without spamming', () => {
    const series = computeDailySeries(makeBars(80), 69, false)
    const prev = evaluateTrainingQuantAt(series, 69)
    const curr = evaluateTrainingQuantAt(series, 70)
    const markers = detectEdgeQuantSignals(prev, curr, 70, 'Day 2')
    expect(markers.some((m) => m.action === 'buy')).toBe(true)

    const dup = detectEdgeQuantSignals(curr, curr, 71, 'Day 3')
    expect(dup).toHaveLength(0)

    const bd = evaluateTrainingQuantAt(series, 75)
    expect(bd.signals.some((s) => s.signalId === 'qw_ma20_break')).toBe(true)
    expect(['sell', 'risk_warn']).toContain(bd.verdict)
  })

  it('computes alignment rate and causal quant reference return', () => {
    const series = computeDailySeries(makeBars(80), 69, false)
    const execCfg: ExecutionConfig = {
      tradingMode: 't1',
      feeRate: 0.00025,
      stampDuty: 0.0005,
      slippageBps: 5,
      lotSize: 100,
      isMinute: false,
    }
    const signalLog = [
      { barIdx: 70, action: 'buy' as const, title: '平台放量突破', strength: 88, stamp: 'Day 2', reason: 'test' },
      { barIdx: 75, action: 'sell' as const, title: '跌破 MA20 防线', strength: 86, stamp: 'Day 7', reason: 'test' },
    ]
    const trades: TradeRecord[] = [
      { barIdx: 71, dayNum: 3, side: 'BUY', price: 10.8, shares: 1000, amount: 10800, fee: 5, pnl: null, indicatorNote: '' },
      { barIdx: 76, dayNum: 8, side: 'SELL', price: 9.3, shares: 1000, amount: 9300, fee: 10, pnl: -1500, indicatorNote: '' },
    ]
    const summary = computeQuantAlignmentSummary(signalLog, trades, series, 69, 79, 100_000, execCfg)
    expect(summary.buySignals).toBe(1)
    expect(summary.sellSignals).toBe(1)
    expect(summary.buyAlignPct).toBe(100)
    expect(summary.sellAlignPct).toBe(100)
    expect(typeof summary.quantRefRetPct).toBe('number')
  })
})
