import { describe, expect, it } from 'vitest'
import { resonance, rollingReturn } from './marketMetrics'

describe('research session minutes', () => {
  it('requires the exact window endpoints in the same trading half', () => {
    const times = ['11:29', '11:30', '13:00', '13:02', '13:03']
    const curve = [0.01, 0.02, 0.03, null, 0.05]
    expect(rollingReturn(times, curve, '11:30', 1)).toBeCloseTo(1.02 / 1.01 - 1)
    expect(rollingReturn(times, curve, '13:00', 90)).toBeNull()
    expect(rollingReturn(times, curve, '13:01', 0)).toBeNull()
    expect(rollingReturn(times, curve, '13:03', 1)).toBeNull()
  })

  it('requires 30 actual consecutive-minute pairs, without bridging a gap', () => {
    const prices = new Map(Array.from({ length: 31 }, (_, i) => [780 + i, 100 + Math.sin(i)]))
    expect(resonance(prices, prices)).toMatchObject({ sample: 30, correlation: 1, direction: 1, excess: 0, lag: 0 })
    const gap = new Map(prices)
    gap.delete(785)
    expect(resonance(prices, gap)).toMatchObject({ sample: 28, correlation: null, excess: null, lag: null })
  })
})
