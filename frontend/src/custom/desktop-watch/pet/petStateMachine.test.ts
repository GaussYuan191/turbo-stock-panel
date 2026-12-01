import { describe, expect, it } from 'vitest'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import { OWL } from './PetRenderer'
import { IDLE, PetStateMachine, quoteMood, resolveAction } from './petStateMachine'
import { alertSignals, petSignal, quoteSignal, reviewSignal } from './signalHub'

describe('desktop pet signals', () => {
  it('keeps the high priority alert, applies cooldown, and preserves pose in focus mode', () => {
    const engine = new PetStateMachine()
    const low = petSignal('calendar', 'review.generating', 50_000, 30, 'busy', 'calm', 'book', '复盘')
    const alert = petSignal('alert', 'price', 51_000, 90, 'alert', 'warn', 'alert_dot', '到价')
    expect(engine.push(low, 50_000)).toBe(true)
    expect(engine.push(alert, 51_000)).toBe(true)
    expect(engine.push({ ...low, id: 'calendar', ts: 52_000 }, 52_000)).toBe(false)
    expect(engine.current(52_000, IDLE, true)).toMatchObject({ slot: 'alert', bubble: undefined })
    expect(engine.current(58_600, IDLE)).toBe(IDLE)
    expect(engine.push({ ...alert, ts: 59_000 }, 59_000)).toBe(false)
  })

  it('uses hysteresis and follows core fallback paths', () => {
    expect(quoteMood(0.023, 'idle', 0.03, 0.03)).toBe('idle')
    expect(quoteMood(0.023, 'bullish', 0.03, 0.03)).toBe('bullish')
    expect(quoteMood(0.016, 'bullish', 0.03, 0.03)).toBe('idle')
    expect(resolveAction('poke', OWL)).toBe('bullish')
    expect(resolveAction('tea', OWL)).toBe('sleep')
    expect(quoteSignal([], DEFAULT_PET_SETTINGS, Date.parse('2026-12-01T04:00:00Z'), 'idle', true, true).baseline.slot).toBe('tea')
  })

  it('limits alerts to the selected symbols and keeps explicit page targets', () => {
    const alerts = JSON.stringify({ alerts: [
      { source: 'price', symbol: '000001.SZ' },
      { source: 'strategy', type: 'dropped', symbol: '600000.SH' },
    ] })
    const [accepted] = alertSignals(alerts, new Set(['600000.SH']), 50_000)
    expect(accepted.decision.bubble?.route).toEqual({ kind: 'page', path: '/monitor' })
    expect(reviewSignal('{"type":"done"}', 50_000)?.decision.bubble?.route).toEqual({ kind: 'page', path: '/review' })
    expect(alertSignals('invalid', null, 50_000)).toEqual([])
  })
})
