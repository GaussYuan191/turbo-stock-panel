import { describe, expect, it } from 'vitest'
import {
  buildWeeklySeries,
  calcBOLL,
  calcMACD,
  calcSMA,
  computeDailySeries,
  getSessionStats,
} from './indicators'
import type { TrainingBar, TrainingSessionRecord } from './api'

function makeBars(count: number, start = 10): TrainingBar[] {
  return Array.from({ length: count }, (_, i) => {
    const close = start + i * 0.5
    return {
      open: close - 0.2,
      high: close + 0.4,
      low: close - 0.4,
      close,
      volume: 1000 + i * 10,
    }
  })
}

describe('kline-training indicators', () => {
  it('computes SMA and BOLL accurately', () => {
    const vals = [1, 2, 3, 4, 5, 6]
    expect(calcSMA(vals, 3)).toEqual([null, null, 2, 3, 4, 5])

    const flat = new Array(25).fill(100)
    const boll = calcBOLL(flat, 20, 2)
    expect(boll.mid[19]).toBe(100)
    expect(boll.upper[19]).toBe(100)
    expect(boll.lower[19]).toBe(100)

    const macd = calcMACD(vals)
    expect(macd.dif).toHaveLength(vals.length)
    expect(macd.dea).toHaveLength(vals.length)
    expect(macd.hist).toHaveLength(vals.length)
  })

  it('normalizes prices around warmupEnd close = 100', () => {
    const bars = makeBars(10, 20)
    const series = computeDailySeries(bars, 4, true)
    expect(series.bars[4].close).toBeCloseTo(100, 6)
    expect(series.bars[5].close).toBeCloseTo((22.5 / 22) * 100, 6)
  })

  it('builds weekly bars strictly up to currentIdx with zero future look-ahead', () => {
    const bars = makeBars(12, 10)
    const wAt6 = buildWeeklySeries(bars, 6)
    expect(wAt6.bars).toHaveLength(2)
    expect(wAt6.bars[0].daysCount).toBe(5)
    expect(wAt6.bars[0].close).toBe(bars[4].close)
    expect(wAt6.bars[1].daysCount).toBe(2)
    expect(wAt6.bars[1].close).toBe(bars[6].close)
    // Future bar 9 must not affect bar 6 weekly close/high
    const barsModifiedFuture = bars.map((b, i) => (i >= 7 ? { ...b, high: 999, close: 999 } : b))
    const wModified = buildWeeklySeries(barsModifiedFuture, 6)
    expect(wModified.bars[1]).toEqual(wAt6.bars[1])
  })

  it('computes multi-round compound return and alpha stats', () => {
    const sess: TrainingSessionRecord = {
      id: 'kt-1',
      title: '测试策略',
      description: '规则',
      created_at: '2026-11-29',
      planned_rounds: 3,
      initial_cash: 100_000,
      data_source: 'real',
      default_normalize: true,
      default_indicators: { ma: true, boll: false, vol: true, macd: true },
      rounds: [
        {
          round_num: 1,
          data_source: 'real',
          scenario_key: 'real:000001.SZ:2025-01-01:2025-03-01',
          blind_box_label: 'A股盲盒 #1001',
          reveal_title: '平安银行 (000001.SZ)',
          reveal_desc: '',
          symbol: '000001.SZ',
          stock_name: '平安银行',
          start_date: '2025-01-01',
          end_date: '2025-03-01',
          start_equity: 100_000,
          end_equity: 110_000,
          strat_ret: 10,
          bench_ret: 4,
          win_rate: 100,
          trade_count: 2,
          max_dd: 2.5,
          completed_at: '2026-11-29T10:00:00',
        },
        {
          round_num: 2,
          data_source: 'real',
          scenario_key: 'real:600519.SH:2025-02-01:2025-04-01',
          blind_box_label: 'A股盲盒 #1002',
          reveal_title: '贵州茅台 (600519.SH)',
          reveal_desc: '',
          symbol: '600519.SH',
          stock_name: '贵州茅台',
          start_date: '2025-02-01',
          end_date: '2025-04-01',
          start_equity: 110_000,
          end_equity: 121_000,
          strat_ret: 10,
          bench_ret: 12,
          win_rate: 50,
          trade_count: 4,
          max_dd: 4.1,
          completed_at: '2026-11-29T10:15:00',
        },
      ],
    }

    const stats = getSessionStats(sess)
    expect(stats.currentEquity).toBe(121_000)
    expect(stats.cumRet).toBeCloseTo(21, 6)
    expect(stats.avgRet).toBeCloseTo(10, 6)
    expect(stats.avgBench).toBeCloseTo(8, 6)
    expect(stats.avgAlpha).toBeCloseTo(2, 6)
    expect(stats.beatCount).toBe(1)
    expect(stats.maxDD).toBeCloseTo(4.1, 6)
    expect(stats.isCompleted).toBe(false)
  })
})
