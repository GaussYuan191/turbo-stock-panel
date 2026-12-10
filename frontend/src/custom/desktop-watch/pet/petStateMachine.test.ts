import { describe, expect, it } from 'vitest'
import type { IntradayMonitorMetric, IntradayMonitorSignal, WatchlistQuote } from '@/lib/api'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import type { PetManifest } from './contracts'
import { IDLE, PetStateMachine, quoteMood, resolveAction } from './petStateMachine'
import { alertSignals, monitorPetSignal, petSignal, quoteSignal, reviewSignal } from './signalHub'

const eventTime = Date.parse('2026-12-10T10:05:00+08:00')
function minuteSignal(metric: IntradayMonitorMetric, direction: 'up' | 'down' = 'up'): IntradayMonitorSignal {
  const signal_time = '2026-12-10T10:05:00+08:00'
  return {
    schema_version: 1, event_id: `sample:${metric}:${direction}`, rule_version: '1', label: '测试',
    metric, direction, unit: metric === 'volume_ratio' ? 'multiple' : 'ratio', signal_time, window_start: signal_time,
    anchor_time: signal_time, price: 10.2, anchor_price: 10, amount: 120_000, baseline_amount: null,
    value: metric === 'volume_ratio' ? 2.4 : 0.02, threshold: 0.01, window_minutes: 5,
    parameters: {
      metric, scope: 'personal', window_minutes: 5, baseline_minutes: 20, confirm_minutes: 1,
      threshold: 0.01, min_amount: null, direction, desktop_pet: true, system_notify: false,
    },
  }
}

describe('desktop pet signals', () => {
  it.each([
    ['rapid_rise', 'up', 'rocket_rise', '分时快速拉升', '5 分钟上涨 2.00%'],
    ['rapid_fall', 'down', 'catch_knife', '分时快速下跌', '5 分钟下跌 2.00%'],
    ['pullback', 'down', 'thigh_slap', '冲高回落', '5 分钟距高点 −2.00%'],
    ['rebound', 'up', 'bull_ride', '探底回升', '5 分钟距低点 +2.00%'],
    ['vwap_cross', 'up', 'find_good_news', '上穿分时均价', '较均价 +2.00%'],
    ['vwap_cross', 'down', 'find_good_news', '下穿分时均价', '较均价 −2.00%'],
    ['volume_ratio', 'up', 'count_cash', '窗口放量', '5 分钟成交额 2.40 倍'],
  ] as const)('renders %s %s with its own clip and measured bubble', (metric, direction, clip, title, detail) => {
    const signal = minuteSignal(metric, direction)
    expect(monitorPetSignal(signal, '600000.SH', '浦发银行', eventTime)).toMatchObject({
      id: signal.event_id, monitor: signal,
      decision: {
        monitorMetric: metric, sequence: [clip],
        bubble: { title, body: '浦发银行', detail, route: { kind: 'stock', symbol: '600000.SH' } },
      },
    })
  })

  it('queues concurrent personal monitor signals and ignores ordinary favorites and duplicate IDs', () => {
    const alert = (symbol: string, metric: IntradayMonitorMetric, desktop_pet = true) => ({
      source: 'intraday', symbol, desktop_pet, ts: eventTime, monitor_signal: minuteSignal(metric),
    })
    const batch = JSON.stringify({ alerts: [
      alert('600000.SH', 'rapid_rise'), alert('600000.SH', 'rapid_rise'),
      alert('000001.SZ', 'volume_ratio'), alert('600519.SH', 'rapid_fall'),
      alert('000001.SZ', 'pullback', false),
    ] })
    const personalSymbols = new Set(['600000.SH', '000001.SZ'])
    const signals = alertSignals(batch, null, eventTime, undefined, false, personalSymbols)
    expect(signals.map(signal => signal.monitor?.metric)).toEqual(['rapid_rise', 'rapid_rise', 'volume_ratio'])
    expect(alertSignals(batch, null, eventTime + 120_001, undefined, false, personalSymbols)).toEqual([])
    const pet = new PetStateMachine()
    expect(pet.enqueueMonitors(signals, eventTime)).toBe(true)
    expect(pet.current(eventTime, IDLE).monitorMetric).toBe('rapid_rise')
    expect(pet.enqueueMonitors(signals, eventTime + 100)).toBe(false)
    expect(pet.advance(pet.expiresAt)).toBe(true)
    expect(pet.current(eventTime + 4500, IDLE).bubble?.route).toEqual({ kind: 'stock', symbol: '000001.SZ' })
    expect(pet.advance(pet.expiresAt)).toBe(false)
    expect(pet.current(eventTime + 9000, IDLE)).toBe(IDLE)
  })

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
