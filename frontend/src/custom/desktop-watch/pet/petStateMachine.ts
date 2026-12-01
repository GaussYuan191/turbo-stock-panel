import type { PetActionSlot, PetDecision, PetManifest, PetSignal } from './contracts'

const FALLBACK: Partial<Record<PetActionSlot, PetActionSlot>> = {
  rocket: 'bullish', panic: 'bearish', busy: 'idle', study: 'idle', poke: 'cheer',
  drag: 'idle', cheer: 'bullish', tea: 'sleep', think: 'idle',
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

export function quoteMood(change: number | undefined, previous: PetActionSlot, surge: number, plunge: number): PetActionSlot {
  if (change === undefined) return 'idle'
  if (change >= surge * (previous === 'bullish' ? 0.65 : 1)) return 'bullish'
  if (change <= -plunge * (previous === 'bearish' ? 0.65 : 1)) return 'bearish'
  return 'idle'
}

export class PetStateMachine {
  private active?: { signal: PetSignal; until: number }
  private cooldowns = new Map<string, number>()

  push(signal: PetSignal, now: number) {
    const duration = signal.decision.bubble?.ttlMs ?? 3500
    if (signal.ts > now + 1000 || signal.ts + duration <= now) return false
    for (const [id, expires] of this.cooldowns) if (expires <= now) this.cooldowns.delete(id)
    if (this.cooldowns.has(signal.id)) return false
    if (this.active && this.active.until > now && this.active.signal.priority > signal.priority) return false
    this.cooldowns.set(signal.id, now + (signal.cooldownMs ?? 10_000))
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
