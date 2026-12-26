import type { IntradayMonitorMetric, IntradayMonitorSignal, WatchlistQuote } from '@/lib/api'
import type { DesktopPetSettings } from '@/lib/desktopWatchBridge'
import { advanceQuoteFreshness } from '@/lib/quote-freshness'
import { fmtPct } from '@/lib/format'
import { cnToday } from '@/lib/kline'
import { MONITOR_ALERT_MAX_AGE_MS, type PetDecision, type PetManifest, type PetMood, type PetRouteTarget, type PetSignal } from './contracts'
import { gardenMonitorReaction, withGardenReaction } from './gardenReactions'
import { rallySequence } from './memes'
import { EXTREME_COOLDOWN, gardenSession, gardenTrading, PET_PRIORITY, QUOTE_COOLDOWN, shanghaiTime } from './marketSession'
import { IDLE, quoteMood } from './petStateMachine'

const symbolPattern = /^\d{6}\.(SH|SZ|BJ)$/
const stock = (symbol: string): PetRouteTarget => ({ kind: 'stock', symbol })

const MONITOR_ACTIONS = {
  rapid_rise: { slot: 'rocket', clip: 'rocket_rise', halo: 'bull', badge: 'flame', mood: 'surge', priority: 85 },
  rapid_fall: { slot: 'panic', clip: 'catch_knife', halo: 'warn', badge: 'ice', mood: 'drop', priority: 90 },
  pullback: { slot: 'bearish', clip: 'thigh_slap', halo: 'bear', badge: 'alert_dot', mood: 'broken', priority: 87 },
  rebound: { slot: 'cheer', clip: 'bull_ride', halo: 'bull', badge: 'flame', mood: 'comfort', priority: 84 },
  vwap_cross: { slot: 'think', clip: 'find_good_news', halo: 'calm', badge: 'book', mood: 'review', priority: 82 },
  volume_ratio: { slot: 'alert', clip: 'count_cash', halo: 'gold', badge: 'clock', mood: 'lunch', priority: 80 },
} as const satisfies Record<IntradayMonitorMetric, {
  slot: PetDecision['slot']; clip: PetDecision['slot']; halo: PetDecision['overlay']['halo']
  badge: PetDecision['overlay']['badge']; mood: PetMood; priority: number
}>

export function petSignal(category: PetSignal['category'], id: string, now: number, priority: number,
  slot: PetDecision['slot'], halo: PetDecision['overlay']['halo'], badge: PetDecision['overlay']['badge'],
  title?: string, body = '', route?: PetRouteTarget, cooldownMs?: number, mood?: PetMood): PetSignal {
  return { id, category, ts: now, priority, cooldownMs, decision: {
    slot, overlay: { halo, badge }, ...(mood ? { mood } : {}),
    bubble: title ? { title, body, route, ttlMs: 7500, level: halo === 'warn' ? 'warn' : halo === 'bull' || halo === 'gold' ? 'positive' : 'info' } : undefined,
  } }
}

export function quoteSignal(quotes: WatchlistQuote[], settings: DesktopPetSettings, now: number,
  previous: PetDecision['slot'], connected: boolean, tradingDay?: boolean | null, garden?: { registered?: ReadonlySet<string> }) {
  const time = shanghaiTime(now)
  const phase = garden && gardenSession(now, tradingDay)
  if (phase === 'closed' || phase === 'lunch') {
    return { baseline: { slot: 'sleep', overlay: { halo: 'none', badge: 'zzz' } } as const }
  }
  if (phase === 'unknown') return { baseline: IDLE }
  if (phase === 'auction' || phase === 'opening') {
    const baseline = { slot: 'alert', overlay: { halo: 'calm', badge: 'clock' } } as const
    if (phase === 'opening') return { baseline }
    const event = petSignal('session', `garden.greeting:${cnToday(new Date(now))}`, now, PET_PRIORITY.ambient,
      'poke', 'calm', 'clock', '早安，今天红盘！', '早盘集合竞价', { kind: 'expand_panel' }, 12 * 3600_000)
    event.decision.sequence = ['opening_watch']
    return { baseline, event }
  }
  if (tradingDay === false || time >= '15:15' || time < '09:15') {
    return { baseline: { slot: 'sleep', overlay: { halo: 'none', badge: 'zzz' } } as const }
  }
  if (tradingDay && time >= '11:30' && time < '13:00') {
    return { baseline: { slot: 'tea', mood: 'lunch', overlay: { halo: 'calm', badge: 'zzz' } } as const }
  }
  if (tradingDay && time < '09:25') return {
    baseline: { slot: 'busy', overlay: { halo: 'calm', badge: 'clock' } } as const,
    event: petSignal('session', 'session.pre_auction', now, 20, 'busy', 'calm', 'clock',
      '早盘集合竞价', '点击查看自选行情', { kind: 'expand_panel' }, 900_000),
  }
  if (settings.scope === 'paper') return { baseline: IDLE }
  const watched = settings.scope === 'symbol' ? quotes.filter(row => row.symbol === settings.focus_symbol) : quotes
  const live = watched.filter(row => row.change_pct != null && Number.isFinite(row.change_pct) &&
    advanceQuoteFreshness(row.quote_freshness, now - row.quote_freshness.checked_at).state === 'live')
  if (watched.length && (!connected || !live.length)) {
    return { baseline: { slot: 'think', overlay: { halo: 'calm', badge: 'wifi_off' } } as const,
      event: petSignal('quote', 'quote.stale', now, 22, 'think', 'calm', 'wifi_off',
        '行情暂未更新', '点击检查自选行情和数据源', { kind: 'page', path: '/watchlist' }, 300_000) }
  }
  if (garden && phase && gardenTrading(phase)) {
    const mean = live.length ? live.reduce((sum, row) => sum + row.change_pct!, 0) / live.length : undefined
    const slot = quoteMood(mean, previous, 0.01, 0.01, 0.003)
    const baseline: PetDecision = slot !== 'idle'
      ? { slot, overlay: { halo: slot === 'bullish' ? 'bull' : 'bear', badge: 'none' } }
      : phase === 'continuous' ? IDLE
        : { slot: 'alert', overlay: { halo: 'calm', badge: 'clock' } }
    const missed = garden.registered && live.filter(row => row.asset_type === 'stock' && row.change_pct! > 0.07 &&
      !garden.registered!.has(row.symbol)).sort((a, b) => b.change_pct! - a.change_pct!)[0]
    if (missed) {
      const event = petSignal('quote', `garden.missed:${missed.symbol}`, now, PET_PRIORITY.market + 10, 'alert',
        'bull', 'none', '自选股大涨', `${missed.name || missed.symbol} ${fmtPct(missed.change_pct)} · 未登记持仓`,
        stock(missed.symbol), QUOTE_COOLDOWN)
      event.decision.sequence = ['missed_rocket']
      return { baseline, event }
    }
    if (mean == null || mean < settings.surge / 100) return { baseline }
    const focused = settings.scope === 'symbol'
    const event = petSignal('quote', `garden.surge:${focused ? settings.focus_symbol : 'group'}`, now, PET_PRIORITY.market,
      'bullish', 'bull', 'none', focused ? '关注标的走强' : '自选整体走强', `有效报价均值 ${fmtPct(mean)}`,
      focused ? stock(settings.focus_symbol) : { kind: 'expand_panel' }, QUOTE_COOLDOWN, 'surge')
    return { baseline, event }
  }
  const extremes = live.find(row => row.change_pct! <= -0.095) ?? live.find(row => row.change_pct! >= 0.098)
  const mean = live.length ? live.reduce((sum, row) => sum + row.change_pct!, 0) / live.length : undefined
  const slot = quoteMood(mean, previous, settings.surge / 100, settings.plunge / 100)
  const baseline: PetDecision = { slot, overlay: slot === 'idle' ? IDLE.overlay
    : { halo: slot === 'bullish' ? 'bull' : 'bear', badge: slot === 'bearish' ? 'ice' : 'none' } }
  if (!extremes) {
    if (tradingDay !== true || mean == null || slot !== 'bullish' || previous === 'bullish') return { baseline }
    const focused = settings.scope === 'symbol'
    const signal = petSignal('quote', `quote.surge:${focused ? settings.focus_symbol : 'group'}`, now, 40, 'bullish', 'bull', 'none',
      focused ? '关注标的走强' : '自选整体走强', `有效报价均值 ${fmtPct(mean)}`,
      focused ? stock(settings.focus_symbol) : { kind: 'expand_panel' }, 300_000, 'surge')
    signal.decision.sequence = [...rallySequence(cnToday(new Date(now)))]
    return { baseline, event: signal }
  }
  const up = extremes.change_pct! > 0
  const signal = petSignal('quote', `quote.${up ? 'limit_up' : 'limit_down'}:${extremes.symbol}`,
    now, 55, up ? 'rocket' : 'panic', up ? 'bull' : 'warn', up ? 'flame' : 'ice',
    up ? '个股大涨' : '个股大跌', `${extremes.name || extremes.symbol} ${fmtPct(extremes.change_pct)}`,
    stock(extremes.symbol), 300_000, up ? 'surge' : 'drop')
  signal.decision.sequence = up ? ['bull_ride', 'rocket_rise'] : ['zen', 'find_good_news']
  return { baseline, event: signal }
}

/** Keep the measured move separate from the skin's animation caption. */
export function monitorPetSignal(signal: IntradayMonitorSignal, symbol: string, name: string, now: number,
  receivedAt = Date.parse(signal.signal_time)): PetSignal | undefined {
  const age = now - receivedAt
  if (signal.schema_version !== 1 || typeof signal.event_id !== 'string' || !signal.event_id
    || !Number.isFinite(age) || age < -5000 || age > MONITOR_ALERT_MAX_AGE_MS || !Number.isFinite(signal.value)
    || !Object.hasOwn(MONITOR_ACTIONS, signal.metric)) return
  const action = MONITOR_ACTIONS[signal.metric]
  const pct = `${(signal.value * 100).toFixed(2)}%`
  const window = `${signal.window_minutes} 分钟`
  const downward = signal.direction === 'down'
  const titles = {
    rapid_rise: '分时快速拉升', rapid_fall: '分时快速下跌',
    pullback: '冲高回落', rebound: '探底回升',
    vwap_cross: downward ? '下穿分时均价' : '上穿分时均价', volume_ratio: '窗口放量',
  }
  const details = {
    rapid_rise: `${window}上涨 ${pct}`, rapid_fall: `${window}下跌 ${pct}`,
    pullback: `${window}距高点 −${pct}`, rebound: `${window}距低点 +${pct}`,
    vwap_cross: `较均价 ${downward ? '−' : '+'}${pct}`,
    volume_ratio: `${window}成交额 ${signal.value.toFixed(2)} 倍`,
  }
  return {
    id: signal.event_id, category: 'alert', ts: Math.min(now, receivedAt), priority: action.priority, cooldownMs: MONITOR_ALERT_MAX_AGE_MS,
    monitor: signal,
    decision: {
      slot: action.slot, sequence: [action.clip], mood: action.mood, monitorMetric: signal.metric,
      overlay: { halo: action.halo, badge: action.badge },
      bubble: {
        title: titles[signal.metric], body: name || symbol, detail: details[signal.metric],
        level: downward ? 'warn' : signal.metric === 'volume_ratio' ? 'info' : 'positive',
        route: stock(symbol), ttlMs: 4500,
      },
    },
  }
}

export interface QuantPetSignalInput {
  signalId?: string
  symbol?: string
  name?: string
  action: 'buy' | 'sell' | 'watch' | 'risk_warn'
  strength?: number
  title?: string
  reason?: string
  held?: boolean
  route?: PetRouteTarget
  cooldownMs?: number
}

/** 量化信号 → 桌宠三路决策 (动作槽位 + 叠加层 + 气泡与跳转路由)。 */
export function quantToPetSignal(input: QuantPetSignalInput, now: number): PetSignal {
  const strength = typeof input.strength === 'number' && Number.isFinite(input.strength)
    ? Math.max(0, Math.min(100, Math.round(input.strength)))
    : 70
  const hasSymbol = typeof input.symbol === 'string' && symbolPattern.test(input.symbol)
  const route: PetRouteTarget = input.route
    ?? (hasSymbol ? stock(input.symbol!) : { kind: 'page', path: '/quant-watch' })
  const label = input.name || input.symbol || '量化盯盘'
  const id = `quant:${input.symbol || 'pool'}:${input.signalId || input.action}:${input.title || ''}`
  const cooldownMs = input.cooldownMs ?? 60_000

  if (input.action === 'risk_warn' || input.action === 'sell') {
    const isRisk = input.action === 'risk_warn'
    const priority = input.held ? 98 : isRisk ? 94 : 90
    const signal = petSignal(
      'alert',
      id,
      now,
      priority,
      'panic',
      'warn',
      'ice',
      input.title || (isRisk ? '量化风控预警' : '量化卖点提醒'),
      `${label}${input.held ? '（持仓）' : ''}`,
      route,
      cooldownMs,
      'broken',
    )
    signal.decision.sequence = isRisk ? ['broken_board', 'catch_knife'] : ['thigh_slap', 'find_good_news']
    if (signal.decision.bubble) {
      signal.decision.bubble.detail = input.reason || ''
      signal.decision.bubble.level = isRisk ? 'danger' : 'warn'
    }
    return signal
  }

  if (input.action === 'buy' && strength >= 75) {
    const signal = petSignal(
      'alert',
      id,
      now,
      92,
      'rocket',
      'bull',
      'flame',
      input.title || `量化买点 ${strength}分`,
      label,
      route,
      cooldownMs,
      'surge',
    )
    signal.decision.sequence = ['rocket_rise', 'bull_ride']
    if (signal.decision.bubble) {
      signal.decision.bubble.detail = input.reason || `共振强度 ${strength} 分`
      signal.decision.bubble.level = 'positive'
    }
    return signal
  }

  const signal = petSignal(
    'alert',
    id,
    now,
    76,
    'alert',
    'gold',
    'alert_dot',
    input.title || (input.action === 'buy' ? '量化关注买点' : '量化观察'),
    label,
    route,
    cooldownMs,
    'review',
  )
  if (signal.decision.bubble) {
    signal.decision.bubble.detail = input.reason || `共振强度 ${strength} 分`
    signal.decision.bubble.level = 'info'
  }
  return signal
}

export function alertSignals(payload: string, symbols: Set<string> | null, now: number,
  garden?: { phase: ReturnType<typeof gardenSession>; registered?: ReadonlySet<string>;
    held: ReadonlySet<string>; watched: ReadonlySet<string>;
    reactions?: { skin: PetManifest; quotes: WatchlistQuote[]; brokenAt: Map<string, number> } }, personalOnly = false,
  personalSymbols?: ReadonlySet<string>): PetSignal[] {
  try {
    const alerts: unknown = JSON.parse(payload)?.alerts
    if (!Array.isArray(alerts)) return []
    return alerts.flatMap(alert => {
      if (!alert || typeof alert !== 'object') return []
      const { source, type, symbol, name, message, rule_id, signals } = alert
      const hasSymbol = typeof symbol === 'string' && symbolPattern.test(symbol)
      if (source === 'intraday') {
        if (!hasSymbol || !personalSymbols?.has(symbol) || alert.desktop_pet !== true || !alert.monitor_signal) return []
        const next = monitorPetSignal(alert.monitor_signal, symbol, typeof name === 'string' ? name : '', now, alert.ts)
        if (!next) return []
        const reactions = garden?.reactions
        const clip = reactions && gardenMonitorReaction(alert.monitor_signal, reactions.quotes.find(quote => quote.symbol === symbol))
        return [clip ? withGardenReaction(next, reactions?.skin, clip) : next]
      }
      if (source === 'quant') {
        if (symbols && hasSymbol && !symbols.has(symbol)) return []
        const action = (type === 'buy' || type === 'sell' || type === 'risk_warn' || type === 'watch') ? type : 'watch'
        const strength = typeof alert.strength === 'number' ? alert.strength : 75
        const held = Boolean(alert.held) || (hasSymbol && Boolean(garden?.held.has(symbol)))
        return [quantToPetSignal({
          signalId: Array.isArray(signals) && typeof signals[0] === 'string' ? signals[0] : undefined,
          symbol: hasSymbol ? symbol : undefined,
          name: typeof name === 'string' ? name : undefined,
          action,
          strength,
          title: typeof alert.title === 'string' ? alert.title : undefined,
          reason: typeof message === 'string' ? message : undefined,
          held,
        }, now)]
      }
      if (symbols && hasSymbol && !symbols.has(symbol)) return []
      if (symbols && !hasSymbol && (personalOnly || source !== 'strategy')) return []
      if (personalOnly && source === 'paper') return []
      const parts = Array.isArray(signals) ? signals : []
      const reactions = garden?.reactions
      const boardEvent = source === 'market' || source === 'signal' && Boolean(reactions?.skin.actions.garden_board_break)
      const broken = boardEvent && parts.includes('signal_broken_limit_up')
      const limit = boardEvent && parts.includes('signal_limit_up')
      const limitDown = Boolean(garden && source === 'market' && parts.includes('signal_limit_down'))
      if (garden && (source === 'market' || broken || limit) && !gardenTrading(garden.phase)) return []
      const boardStamp = alert.ts
      const freshBoard = hasSymbol && typeof boardStamp === 'number' && Number.isFinite(boardStamp) &&
        boardStamp <= now && now - boardStamp <= MONITOR_ALERT_MAX_AGE_MS
      const previousBreak = freshBoard && reactions ? reactions.brokenAt.get(symbol) : undefined
      const reseal = limit && !broken && !limitDown && previousBreak !== undefined &&
        boardStamp > previousBreak && cnToday(new Date(boardStamp)) === cnToday(new Date(previousBreak))
      if (reactions && freshBoard && !limitDown) {
        if (broken && (previousBreak === undefined || boardStamp > previousBreak)) {
          if (previousBreak === undefined && reactions.brokenAt.size >= 128) {
            const oldest = reactions.brokenAt.keys().next().value
            if (oldest !== undefined) reactions.brokenAt.delete(oldest)
          }
          reactions.brokenAt.set(symbol, boardStamp)
        } else if (reseal) reactions.brokenAt.delete(symbol)
      }
      const dropped = source === 'strategy' && type === 'dropped'
      const title = limitDown ? '跌停提醒' : broken ? '炸板提醒' : reseal ? '涨停回封' : limit ? (garden ? '涨停提醒' : '封板异动') : dropped ? '策略移出'
        : source === 'strategy' && type === 'new_entry' ? '策略新入选'
          : source === 'price' ? '到价提醒' : source === 'signal' ? '信号触发' : null
      if (!title) return []
      const detail = [typeof name === 'string' ? name : hasSymbol ? symbol : '', typeof message === 'string' ? message : '']
        .filter(Boolean).join(' · ').slice(0, 240)
      const keyed = garden && (broken || limit || limitDown)
      const signal = petSignal('alert', keyed ? `garden.board:${limitDown ? 'down' : broken ? 'broken' : reseal ? 'reseal' : 'up'}:${symbol}`
        : JSON.stringify([source, type, rule_id, symbol, message]).slice(0, 512),
        now, broken ? 100 : garden && !keyed ? 70 : PET_PRIORITY.extreme,
        broken || limitDown ? 'panic' : limit ? 'rocket' : dropped ? 'bearish' : 'alert',
        limit || source === 'signal' ? 'bull' : source === 'strategy' && !dropped ? 'gold' : 'warn',
        limit ? 'flame' : 'alert_dot', title, detail, hasSymbol && !dropped ? stock(symbol) : { kind: 'page', path: '/monitor' },
        keyed ? EXTREME_COOLDOWN : undefined, broken ? 'broken' : limit ? 'surge' : undefined)
      if (garden) {
        const held = hasSymbol && garden.held.has(symbol)
        if (limitDown) signal.decision.sequence = held ? ['icu'] : ['find_good_news']
        else if (broken) signal.decision.sequence = ['broken_board']
        else if (limit) signal.decision.sequence = held ? ['boss_chair']
          : garden.registered && hasSymbol && garden.watched.has(symbol) && !garden.registered.has(symbol)
            ? ['missed_rocket'] : ['rocket_rise']
      } else if (broken) signal.decision.sequence = ['catch_knife']
      else if (limit) signal.decision.sequence = ['bull_ride', 'rocket_rise']
      if (freshBoard && !limitDown && (broken || reseal)) {
        return [withGardenReaction(signal, reactions?.skin, broken ? 'garden_board_break' : 'garden_board_reseal')]
      }
      return [signal]
    }).sort((a, b) => b.priority - a.priority)
  } catch {
    return []
  }
}

export function reviewSignal(payload: string, now: number): PetSignal | undefined {
  try {
    const event = JSON.parse(payload)
    if (!event || ['error', 'cancelled'].includes(event.type)) return
    const done = event.type === 'done'
    return petSignal('calendar', done ? 'review.done' : 'review.generating', now, done ? 65 : 35,
      done ? 'cheer' : 'busy', done ? 'gold' : 'calm', 'book',
      done ? '今日复盘已就绪' : '正在生成复盘', '点击查看复盘', { kind: 'page', path: '/review' }, 60_000,
      done ? 'review' : undefined)
  } catch {
    return
  }
}
