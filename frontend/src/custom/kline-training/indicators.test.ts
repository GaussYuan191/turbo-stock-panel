import { describe, expect, it } from 'vitest'
import {
  buildAggregatedMinuteSeries,
  buildLiveDailySeries,
  buildWeeklySeries,
  calcATR,
  calcBOLL,
  calcMACD,
  calcSMA,
  calcVWAP,
  computeDailySeries,
  getPrecomputedSeriesAt,
  getSessionStats,
  precomputeMTFStore,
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

function makeMinuteBars(): TrainingBar[] {
  return [
    { open: 10, high: 10.2, low: 9.9, close: 10.1, volume: 1000, day_idx: 0, hhmm: '09:35', prev_close: 10 },
    { open: 10.1, high: 10.4, low: 10.0, close: 10.3, volume: 2000, day_idx: 0, hhmm: '09:40', prev_close: 10 },
    { open: 10.3, high: 10.5, low: 10.2, close: 10.4, volume: 1500, day_idx: 0, hhmm: '09:45', prev_close: 10 },
    { open: 20, high: 20.4, low: 19.8, close: 20.2, volume: 1000, day_idx: 1, hhmm: '09:35', prev_close: 10.4 },
    { open: 20.2, high: 20.6, low: 20.0, close: 20.5, volume: 1000, day_idx: 1, hhmm: '09:40', prev_close: 10.4 },
  ]
}

describe('kline-training indicators', () => {
  it('computes SMA, BOLL, MACD, and ATR accurately', () => {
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

    const atr = calcATR(makeBars(20, 10), 14)
    expect(atr[12]).toBeNull()
    expect(atr[13]).not.toBeNull()
    expect(atr[13]!).toBeGreaterThan(0)
  })

  it('resets VWAP cleanly on each new day_idx', () => {
    const mBars = makeMinuteBars()
    const vwap = calcVWAP(mBars)
    // Day 0 bar 0 typical = (10.2 + 9.9 + 10.1)/3
    expect(vwap[0]).toBeCloseTo((10.2 + 9.9 + 10.1) / 3, 4)
    // Day 1 bar 0 resets to day 1 price (~20.13), NOT blended with day 0 (~10)
    expect(vwap[3]).toBeCloseTo((20.4 + 19.8 + 20.2) / 3, 4)
  })

  it('aggregates minute bars to higher timeframe with zero look-ahead', () => {
    const mBars = makeMinuteBars()
    const aggAt2 = buildAggregatedMinuteSeries(mBars, 2, 15)
    expect(aggAt2.bars).toHaveLength(1)
    expect(aggAt2.bars[0].open).toBe(10)
    expect(aggAt2.bars[0].high).toBe(10.5)
    expect(aggAt2.bars[0].low).toBe(9.9)
    expect(aggAt2.bars[0].close).toBe(10.4)
    expect(aggAt2.bars[0].volume).toBe(4500)
  })

  it('builds live daily K-line series from context + intraday bars with zero look-ahead', () => {
    const ctx = makeBars(3, 9)
    const mBars = makeMinuteBars()
    const dailyAt2 = buildLiveDailySeries(ctx, mBars, 2)
    expect(dailyAt2.contextCount).toBe(3)
    expect(dailyAt2.bars).toHaveLength(4) // 3 context + day 0
    expect(dailyAt2.bars[3].close).toBe(10.4)

    const dailyAt4 = buildLiveDailySeries(ctx, mBars, 4)
    expect(dailyAt4.bars).toHaveLength(5) // 3 context + day 0 + day 1
    expect(dailyAt4.bars[4].open).toBe(20)
    expect(dailyAt4.bars[4].close).toBe(20.5)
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
      default_indicators: { ma: true, vwap: true, boll: false, vol: true, macd: true },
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
          total_fees: 25,
          payoff_ratio: 2.2,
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
          total_fees: 35,
          payoff_ratio: 1.4,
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
    expect(stats.totalFees).toBeCloseTo(60, 6)
    expect(stats.avgPayoff).toBeCloseTo(1.8, 6)
    expect(stats.isCompleted).toBe(false)
  })

  it('precomputes MTF series identically to reference builders with zero look-ahead', () => {
    const ctx = makeBars(3, 9)
    const mBars = makeMinuteBars()
    const store = precomputeMTFStore(mBars, ctx, '5m')

    // At bar index 1 (mid-bucket inside 15m candle), must match reference exactly
    const ref15 = buildAggregatedMinuteSeries(mBars, 1, 15)
    const pre15 = getPrecomputedSeriesAt(store['15m'], 1)
    expect(pre15).not.toBeNull()
    expect(pre15!.bars).toHaveLength(ref15.bars.length)
    expect(pre15!.bars[0].close).toBeCloseTo(ref15.bars[0].close, 6)
    expect(pre15!.bars[0].high).toBeCloseTo(ref15.bars[0].high, 6)
    expect(pre15!.bars[0].volume).toBeCloseTo(ref15.bars[0].volume, 6)
    expect(pre15!.vwap[0]).toBeCloseTo(ref15.vwap[0]!, 6)
    expect(pre15!.macd.dif[0]).toBeCloseTo(ref15.macd.dif[0], 6)

    // At bar index 2 & 4, daily must match buildLiveDailySeries
    for (const idx of [2, 4]) {
      const refD = buildLiveDailySeries(ctx, mBars, idx)
      const preD = getPrecomputedSeriesAt(store.daily, idx)
      expect(preD).not.toBeNull()
      expect(preD!.bars).toHaveLength(refD.bars.length)
      const last = preD!.bars.length - 1
      expect(preD!.bars[last].close).toBeCloseTo(refD.bars[last].close, 6)
      expect(preD!.macd.dif[last]).toBeCloseTo(refD.macd.dif[last], 6)
      expect(preD!.macd.dea[last]).toBeCloseTo(refD.macd.dea[last], 6)
      expect(preD!.ma5[last]).toBe(refD.ma5[last])
    }
  })
})
