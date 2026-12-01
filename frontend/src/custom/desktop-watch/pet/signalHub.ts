import type { WatchlistQuote } from '@/lib/api'
import type { DesktopPetSettings } from '@/lib/desktopWatchBridge'
import { advanceQuoteFreshness } from '@/lib/quote-freshness'
import { fmtPct } from '@/lib/format'
import type { PetDecision, PetRouteTarget, PetSignal } from './contracts'
import { IDLE, quoteMood } from './petStateMachine'

const shanghaiClock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
const symbolPattern = /^\d{6}\.(SH|SZ|BJ)$/
const stock = (symbol: string): PetRouteTarget => ({ kind: 'stock', symbol })

export function petSignal(category: PetSignal['category'], id: string, now: number, priority: number,
  slot: PetDecision['slot'], halo: PetDecision['overlay']['halo'], badge: PetDecision['overlay']['badge'],
  title?: string, body = '', route?: PetRouteTarget, cooldownMs?: number): PetSignal {
  return { id, category, ts: now, priority, cooldownMs, decision: {
    slot, overlay: { halo, badge },
    bubble: title ? { title, body, route, ttlMs: 7500, level: halo === 'warn' ? 'warn' : halo === 'bull' || halo === 'gold' ? 'positive' : 'info' } : undefined,
  } }
}

export function quoteSignal(quotes: WatchlistQuote[], settings: DesktopPetSettings, now: number,
  previous: PetDecision['slot'], connected: boolean, tradingDay?: boolean | null) {
  const time = shanghaiClock.format(now)
  if (tradingDay === false || time >= '15:15' || time < '09:15') {
    return { baseline: { slot: 'sleep', overlay: { halo: 'none', badge: 'zzz' } } as const }
  }
  if (tradingDay && time >= '11:30' && time < '13:00') {
    return { baseline: { slot: 'tea', overlay: { halo: 'calm', badge: 'zzz' } } as const }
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
  const extremes = live.find(row => row.change_pct! <= -0.095) ?? live.find(row => row.change_pct! >= 0.098)
  const mean = live.length ? live.reduce((sum, row) => sum + row.change_pct!, 0) / live.length : undefined
  const slot = quoteMood(mean, previous, settings.surge / 100, settings.plunge / 100)
  const baseline: PetDecision = { slot, overlay: slot === 'idle' ? IDLE.overlay
    : { halo: slot === 'bullish' ? 'bull' : 'bear', badge: slot === 'bearish' ? 'ice' : 'none' } }
  if (!extremes) return { baseline }
  const up = extremes.change_pct! > 0
  return { baseline, event: petSignal('quote', `quote.${up ? 'limit_up' : 'limit_down'}:${extremes.symbol}`,
    now, 55, up ? 'rocket' : 'panic', up ? 'bull' : 'warn', up ? 'flame' : 'ice',
    up ? '个股大涨' : '个股大跌', `${extremes.name || extremes.symbol} ${fmtPct(extremes.change_pct)}`, stock(extremes.symbol), 300_000) }
}

export function alertSignals(payload: string, symbols: Set<string> | null, now: number): PetSignal[] {
  try {
    const alerts: unknown = JSON.parse(payload)?.alerts
    if (!Array.isArray(alerts)) return []
    return alerts.flatMap(alert => {
      if (!alert || typeof alert !== 'object') return []
      const { source, type, symbol, name, message, rule_id, signals } = alert
      const hasSymbol = typeof symbol === 'string' && symbolPattern.test(symbol)
      if (symbols && hasSymbol && !symbols.has(symbol)) return []
      if (symbols && !hasSymbol && source !== 'strategy') return []
      const parts = Array.isArray(signals) ? signals : []
      const broken = source === 'market' && parts.includes('signal_broken_limit_up')
      const limit = source === 'market' && parts.includes('signal_limit_up')
      const dropped = source === 'strategy' && type === 'dropped'
      const title = broken ? '炸板提醒' : limit ? '封板异动' : dropped ? '策略移出'
        : source === 'strategy' && type === 'new_entry' ? '策略新入选'
          : source === 'price' ? '到价提醒' : source === 'signal' ? '信号触发' : null
      if (!title) return []
      const detail = [typeof name === 'string' ? name : hasSymbol ? symbol : '', typeof message === 'string' ? message : '']
        .filter(Boolean).join(' · ').slice(0, 240)
      return [petSignal('alert', JSON.stringify([source, type, rule_id, symbol, message]).slice(0, 512),
        now, broken ? 100 : 90, broken ? 'panic' : limit ? 'rocket' : dropped ? 'bearish' : 'alert',
        limit || source === 'signal' ? 'bull' : source === 'strategy' && !dropped ? 'gold' : 'warn',
        limit ? 'flame' : 'alert_dot', title, detail, hasSymbol && !dropped ? stock(symbol) : { kind: 'page', path: '/monitor' })]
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
      done ? '今日复盘已就绪' : '正在生成复盘', '点击查看复盘', { kind: 'page', path: '/review' }, 60_000)
  } catch {
    return
  }
}
