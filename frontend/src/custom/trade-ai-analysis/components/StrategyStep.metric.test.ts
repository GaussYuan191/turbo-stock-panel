import { describe, expect, it } from 'vitest'
import { fmtMetric } from './StrategyStep'

describe('native backtest metric units', () => {
  it('always converts ratios to percentages, regardless of magnitude', () => {
    expect(fmtMetric(3.5, true)).toBe('350.00%')
    expect(fmtMetric(-0.05, true)).toBe('-5.00%')
    expect(fmtMetric(3.5)).toBe('3.50')
    expect(fmtMetric(null, true)).toBe('—')
  })
})
