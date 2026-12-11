import { describe, expect, it } from 'vitest'
import type { IntradayMonitorMetric, IntradayMonitorSignal, WatchlistQuote } from '@/lib/api'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import { GARDEN_REACTIONS, GARDEN_REACTION_SLOTS } from '@/lib/desktopPetReactions'
import type { PetManifest } from './contracts'
import { IDLE, PetStateMachine, quoteMood, resolveAction } from './petStateMachine'
import { alertSignals, monitorPetSignal, petSignal, quoteSignal, reviewSignal } from './signalHub'

const eventTime = Date.parse('2026-12-10T10:05:00+08:00')
const gardenSkin: PetManifest = {
  format: 'tick-desktop-pet', version: 1, id: 'tsp-garden-panda', name: '花园熊猫', render_mode: 'spritesheet',
  sheets: { 'reactions.png': { rows: 8, cols: 4 } },
  actions: Object.fromEntries(GARDEN_REACTION_SLOTS.map((slot, row) => [slot,
    { sheet: 'reactions.png', start: row * 4, frames: 4, fps: 4, loop: false }])),
  fallback: {},
}
const personal = new Set(['600000.SH'])
function gardenContext(quotes: WatchlistQuote[] = []) {
  return { phase: 'continuous' as const, held: personal, watched: personal,
    reactions: { skin: gardenSkin, quotes, brokenAt: new Map<string, number>() } }
}
function minuteAlert(signal: IntradayMonitorSignal, ts: number, desktop_pet = true) {
  return JSON.stringify({ alerts: [{ source: 'intraday', symbol: '600000.SH', ts, desktop_pet, monitor_signal: signal }] })
}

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

  it.each(GARDEN_REACTION_SLOTS)('applies the configured Garden Panda reaction %s without changing the measured signal', slot => {
    const signal = minuteSignal('rapid_fall', 'down')
    signal.parameters.pet_reaction = slot
    const batch = minuteAlert(signal, eventTime)
    const context = gardenContext()
    expect(alertSignals(batch, null, eventTime, context, true, personal)[0]).toMatchObject({
      id: signal.event_id, monitor: signal,
      decision: { sequence: [slot], bubble: { title: '分时快速下跌', detail: '5 分钟下跌 2.00%', speech: GARDEN_REACTIONS[slot].line } },
    })
    const otherSkin = { ...gardenSkin, id: 'tsp-bow-panda' }
    const other = { ...context, reactions: { ...context.reactions, skin: otherSkin } }
    const [untouched] = alertSignals(batch, null, eventTime, other, true, personal)
    expect(untouched.decision.sequence).toEqual(['catch_knife'])
    expect(untouched.decision.bubble).not.toHaveProperty('speech')
    expect(alertSignals(minuteAlert(signal, eventTime, false), null, eventTime, context, true, personal)).toEqual([])
    expect(alertSignals(batch, null, eventTime, context, true, new Set())).toEqual([])
  })

  it('selects the late flip only with a fresh same-day reference close and a move across it', () => {
    const lateTime = '2026-12-10T14:51:00+08:00'
    const stamp = Date.parse(lateTime)
    const signal = { ...minuteSignal('rebound'), signal_time: lateTime, anchor_time: '2026-12-10T14:46:00+08:00',
      anchor_price: 9.9, price: 10.1 }
    const quote = { symbol: '600000.SH', name: null, asset_type: 'stock', price: 10.2, change_amount: 0.2, change_pct: 0.02,
      quote_freshness: { state: 'live', data_date: '2026-12-10', checked_at: stamp, quote_ts: stamp, max_age_ms: 120_000, message: '' },
    } satisfies WatchlistQuote
    const batch = minuteAlert(signal, stamp)
    expect(alertSignals(batch, null, stamp, gardenContext([quote]), true, personal)[0].decision.sequence).toEqual(['garden_late_red'])
    expect(alertSignals(batch, null, stamp, gardenContext(), true, personal)[0].decision.sequence).toEqual(['garden_v_rebound'])
    const alreadyRed = minuteAlert({ ...signal, anchor_price: 10.01 }, stamp)
    expect(alertSignals(alreadyRed, null, stamp, gardenContext([quote]), true, personal)[0].decision.sequence).toEqual(['garden_v_rebound'])
    const down = minuteAlert(minuteSignal('rapid_fall', 'down'), eventTime)
    expect(alertSignals(down, null, eventTime, gardenContext(), true, personal)[0].decision.sequence).toEqual(['garden_dive'])
  })

  it('distinguishes first seal, observed board break and subsequent same-day reseal', () => {
    const context = gardenContext()
    const board = (key: string, stamp: number) => JSON.stringify({ alerts: [
      { source: 'signal', symbol: '600000.SH', signals: [key], ts: stamp },
    ] })
    const play = (key: string, stamp: number) => alertSignals(board(key, stamp), personal, stamp, context, true, personal)[0]
    expect(play('signal_limit_up', eventTime).decision.sequence).toEqual(['boss_chair'])
    expect(play('signal_broken_limit_up', eventTime + 1000).decision.sequence).toEqual(['garden_board_break'])
    expect(play('signal_limit_up', eventTime + 2000).decision).toMatchObject({
      sequence: ['garden_board_reseal'], bubble: { title: '涨停回封', speech: GARDEN_REACTIONS.garden_board_reseal.line },
    })
    expect(play('signal_limit_up', eventTime + 3000).decision.sequence).toEqual(['boss_chair'])
    play('signal_broken_limit_up', eventTime + 4000)
    expect(play('signal_limit_up', eventTime + 86_400_000).decision.sequence).toEqual(['boss_chair'])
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
