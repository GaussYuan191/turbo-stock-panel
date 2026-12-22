// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { computePeriodReturns, periodStartBoundary } from './periodReturns'

describe('computePeriodReturns', () => {
  it('returns null windows for empty curve or invalid capital', () => {
    expect(computePeriodReturns([], 1_000_000)).toEqual({ as_of: null, day: null, week: null, month: null })
    expect(computePeriodReturns([{ date: '2026-12-22', value: 1_010_000 }], 0)).toEqual({ as_of: null, day: null, week: null, month: null })
  })

  it('computes day, week, and month returns accurately from prior boundary closes', () => {
    // 2026-12-22 is Tuesday; Monday is 2026-12-21; month start is 2026-12-01.
    const curve = [
      { date: '2026-11-30', value: 1_000_000 },
      { date: '2026-12-18', value: 1_050_000 }, // Friday prior week
      { date: '2026-12-21', value: 1_060_000 }, // Monday
      { date: '2026-12-22', value: 1_081_200 }, // Tuesday
    ]
    const out = computePeriodReturns(curve, 1_000_000)
    expect(out.as_of).toBe('2026-12-22')
    expect(out.day?.return).toBeCloseTo((1_081_200 - 1_060_000) / 1_060_000, 8)
    expect(out.day?.pnl).toBeCloseTo(21_200, 4)
    expect(out.week?.return).toBeCloseTo((1_081_200 - 1_050_000) / 1_050_000, 8)
    expect(out.week?.start_date).toBe('2026-12-21')
    expect(out.week?.partial).toBe(false)
    expect(out.month?.return).toBeCloseTo((1_081_200 - 1_000_000) / 1_000_000, 8)
    expect(out.month?.start_date).toBe('2026-12-18')
    expect(out.month?.partial).toBe(false)
  })

  it('uses initialCapital and marks partial when curve starts inside the period', () => {
    const curve = [
      { date: '2026-12-22', value: 1_020_000 },
    ]
    const out = computePeriodReturns(curve, 1_000_000)
    expect(out.day?.return).toBeCloseTo(0.02, 8)
    expect(out.week?.partial).toBe(true)
    expect(out.month?.partial).toBe(true)
    expect(out.month?.return).toBeCloseTo(0.02, 8)
  })

  it('computes period boundaries', () => {
    expect(periodStartBoundary('2026-12-22', 'day')).toBe('2026-12-22')
    expect(periodStartBoundary('2026-12-22', 'week')).toBe('2026-12-21')
    expect(periodStartBoundary('2026-12-22', 'month')).toBe('2026-12-01')
    expect(periodStartBoundary('2026-12-22', 'all')).toBeNull()
  })
})
