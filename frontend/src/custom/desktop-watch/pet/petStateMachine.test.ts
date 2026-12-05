import { describe, expect, it } from 'vitest'
import type { WatchlistQuote } from '@/lib/api'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import type { PetManifest } from './contracts'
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
    const frame = { sheet: 'sprite.png', start: 0, frames: 1, fps: 1, loop: true }
    const skin: PetManifest = {
      format: 'tick-desktop-pet', version: 1, id: 'test-pet', name: '测试皮肤', render_mode: 'sticker_rig',
      sheets: { 'sprite.png': { rows: 1, cols: 1 } },
      actions: { idle: frame, bullish: frame, sleep: frame }, fallback: {},
    }
    expect(resolveAction('poke', skin)).toBe('bullish')
    expect(resolveAction('tea', skin)).toBe('sleep')
    const lunch = Date.parse('2026-12-01T04:00:00Z')
    expect(quoteSignal([], DEFAULT_PET_SETTINGS, lunch, 'idle', true, true).baseline).toMatchObject({ slot: 'tea', mood: 'lunch' })
    expect(quoteSignal([], DEFAULT_PET_SETTINGS, lunch, 'idle', true, false).baseline).toMatchObject({ slot: 'sleep' })
    expect(quoteSignal([], DEFAULT_PET_SETTINGS, lunch, 'idle', true, false).baseline).not.toHaveProperty('mood')
  })

  it('limits alerts to the selected symbols and keeps explicit page targets', () => {
    const alerts = JSON.stringify({ alerts: [
      { source: 'price', symbol: '000001.SZ' },
      { source: 'strategy', type: 'dropped', symbol: '600000.SH' },
    ] })
    const [accepted] = alertSignals(alerts, new Set(['600000.SH']), 50_000)
    expect(accepted.decision.bubble?.route).toEqual({ kind: 'page', path: '/monitor' })
    expect(reviewSignal('{"type":"done"}', 50_000)?.decision).toMatchObject({
      mood: 'review', bubble: { route: { kind: 'page', path: '/review' } },
    })
    expect(alertSignals('invalid', null, 50_000)).toEqual([])
  })

  it('distinguishes a broken limit alert from a steep drop and keeps the stock route', () => {
    const [broken] = alertSignals(JSON.stringify({ alerts: [
      { source: 'market', symbol: '600000.SH', signals: ['signal_broken_limit_up'] },
    ] }), null, 50_000)
    expect(broken.decision).toMatchObject({
      slot: 'panic', mood: 'broken', bubble: { title: '炸板提醒', route: { kind: 'stock', symbol: '600000.SH' } },
    })
  })

  it.each([
    { change: 0.098, mood: 'surge', slot: 'rocket' },
    { change: -0.095, mood: 'drop', slot: 'panic' },
  ])(
    'shows a mood at the existing $change quote threshold only with live data',
    ({ change, mood, slot }) => {
      const now = Date.parse('2026-12-01T02:15:00Z')
      const quote: WatchlistQuote = {
        symbol: '600000.SH', name: '浦发银行', asset_type: 'stock', price: 10, change_pct: change, change_amount: 0,
        quote_freshness: { state: 'live', message: '', data_date: '2026-12-01', quote_ts: now, checked_at: now, max_age_ms: 60_000 },
      }
      expect(quoteSignal([quote], DEFAULT_PET_SETTINGS, now, 'idle', true, true).event?.decision).toMatchObject({ mood, slot })
      expect(quoteSignal([quote], DEFAULT_PET_SETTINGS, now, 'idle', false, true).event?.decision).toMatchObject({ slot: 'think' })
      expect(quoteSignal([quote], DEFAULT_PET_SETTINGS, now + 60_001, 'idle', true, true).event?.decision).not.toHaveProperty('mood')
    },
  )

  it('queues a rally pair only when the live watchlist crosses its configured surge threshold', () => {
    const now = Date.parse('2026-12-01T02:15:00Z')
    const quotes: WatchlistQuote[] = [
      { symbol: '600000.SH', name: null, asset_type: 'stock', price: 10.5, change_pct: 0.05, change_amount: 0.5,
        quote_freshness: { state: 'live', message: '', data_date: '2026-12-01', quote_ts: now, checked_at: now, max_age_ms: 90_000 } },
      { symbol: '000001.SZ', name: null, asset_type: 'stock', price: 10.3, change_pct: 0.03, change_amount: 0.3,
        quote_freshness: { state: 'live', message: '', data_date: '2026-12-01', quote_ts: now, checked_at: now, max_age_ms: 90_000 } },
    ]
    const rally = quoteSignal(quotes, DEFAULT_PET_SETTINGS, now, 'idle', true, true).event
    expect(rally?.decision).toMatchObject({
      overlay: { halo: 'bull' }, bubble: { body: '有效报价均值 +4.00%', route: { kind: 'expand_panel' } },
    })
    expect(rally?.decision.sequence).toHaveLength(2)
    expect(quoteSignal(quotes, DEFAULT_PET_SETTINGS, now, 'bullish', true, true).event).toBeUndefined()
    expect(quoteSignal(quotes, { ...DEFAULT_PET_SETTINGS, surge: 5 }, now, 'idle', true, true).event).toBeUndefined()
    expect(quoteSignal(quotes, DEFAULT_PET_SETTINGS, now, 'idle', true, false).event).toBeUndefined()
  })
})
