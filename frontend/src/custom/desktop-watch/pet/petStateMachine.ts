import { MONITOR_ALERT_MAX_AGE_MS, type PetActionSlot, type PetDecision, type PetManifest, type PetSignal } from './contracts'

const FALLBACK: Partial<Record<PetActionSlot, PetActionSlot>> = {
  rocket: 'bullish', panic: 'bearish', busy: 'idle', study: 'idle', poke: 'cheer',
  drag: 'idle', cheer: 'bullish', tea: 'sleep', think: 'idle',
  noodles: 'bearish', rooftop: 'sleep', catch_knife: 'panic', bicycle: 'bearish',
  breakeven: 'cheer', icu: 'sleep', defend_3000: 'alert', chives: 'poke',
  thigh_slap: 'bearish', zen: 'tea', double_down: 'panic', missed_rocket: 'panic',
  long_wait: 'sleep', forced_hold: 'sleep', eat_dirt: 'bearish', find_good_news: 'study',
  bull_ride: 'rocket', count_cash: 'cheer', boss_chair: 'bullish', feast: 'cheer',
  stock_god: 'cheer', shopping: 'cheer', rocket_rise: 'rocket', seaview: 'tea',
  opening_watch: 'alert', broken_board: 'panic',
}
export const IDLE: PetDecision = { slot: 'idle', overlay: { halo: 'none', badge: 'none' } }

export function resolveAction(slot: PetActionSlot, manifest: PetManifest): PetActionSlot {
  const seen = new Set<PetActionSlot>()
  while (!seen.has(slot)) {
    if (manifest.actions[slot]) return slot
    seen.add(slot)
    slot = manifest.fallback[slot] ?? FALLBACK[slot] ?? 'idle'
  }
  return 'idle'
}

export function quoteMood(change: number | undefined, previous: PetActionSlot, surge: number, plunge: number,
  hysteresis?: number): PetActionSlot {
  if (change === undefined) return 'idle'
  const exit = (threshold: number) => hysteresis === undefined ? threshold * 0.65 : Math.max(0, threshold - hysteresis)
  if (change >= (previous === 'bullish' ? exit(surge) : surge)) return 'bullish'
  if (change <= -(previous === 'bearish' ? exit(plunge) : plunge)) return 'bearish'
  return 'idle'
}

export class PetStateMachine {
  private active?: { signal: PetSignal; until: number }
  private cooldowns = new Map<string, number>()
  private monitorQueue: PetSignal[] = []

  constructor(private readonly keepEqualPriority = false) {}

  get expiresAt() { return this.active?.until ?? 0 }

  enqueueMonitors(signals: PetSignal[], now: number) {
    this.monitorQueue = this.monitorQueue.filter(signal => now - signal.ts < MONITOR_ALERT_MAX_AGE_MS)
    const ids = new Set(this.monitorQueue.map(signal => signal.id))
    for (const signal of signals) {
      if (!signal.monitor || ids.has(signal.id) || (this.cooldowns.get(signal.id) ?? 0) > now) continue
      ids.add(signal.id)
      this.monitorQueue.push(signal)
    }
    this.monitorQueue.sort((a, b) => b.priority - a.priority || a.ts - b.ts)
    this.monitorQueue = this.monitorQueue.slice(0, 12)
    return this.advance(now)
  }

  advance(now: number): boolean {
    if (this.expiresAt > now) return false
    this.active = undefined
    for (let signal = this.monitorQueue.shift(); signal; signal = this.monitorQueue.shift()) {
      if (now - signal.ts <= MONITOR_ALERT_MAX_AGE_MS && this.push({ ...signal, ts: now }, now)) return true
    }
    return false
  }

  push(signal: PetSignal, now: number) {
    const duration = signal.decision.bubble?.ttlMs ?? 3500
    if (signal.ts > now + 1000 || signal.ts + duration <= now) return false
    for (const [id, expires] of this.cooldowns) if (expires <= now) this.cooldowns.delete(id)
    if (this.cooldowns.has(signal.id)) return false
    const cooldown = signal.cooldownMs ?? 10_000
    if (this.active && this.active.until > now) {
      const priority = this.active.signal.priority
      if (priority > signal.priority || (this.keepEqualPriority && priority === signal.priority && cooldown > 0)) return false
    }
    if (cooldown > 0) this.cooldowns.set(signal.id, now + cooldown)
    if (this.cooldowns.size > 128) this.cooldowns.delete(this.cooldowns.keys().next().value!)
    this.active = { signal, until: signal.ts + duration }
    return true
  }

  current(now: number, baseline: PetDecision, dnd = false): PetDecision {
    const result = this.active && this.active.until > now ? this.active.signal.decision : baseline
    return dnd ? { ...result, bubble: undefined } : result
  }
  dismiss() { this.active = undefined }
}
