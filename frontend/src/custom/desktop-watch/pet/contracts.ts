import type { DesktopPetRoute } from '@/lib/desktopWatchBridge'

export const CORE_ACTIONS = ['idle', 'bullish', 'bearish', 'alert', 'sleep'] as const
export const PET_ACTIONS = [...CORE_ACTIONS, 'rocket', 'panic', 'busy', 'study', 'poke', 'drag', 'cheer', 'tea', 'think'] as const
export type PetActionSlot = typeof PET_ACTIONS[number]
export type PetRouteTarget =
  | { kind: 'stock'; symbol: string }
  | { kind: 'page'; path: DesktopPetRoute; query?: Record<string, string> }
  | { kind: 'expand_panel' }
export interface PetOverlaySpec {
  halo: 'none' | 'bull' | 'bear' | 'warn' | 'calm' | 'gold'
  badge: 'none' | 'alert_dot' | 'flame' | 'ice' | 'clock' | 'book' | 'zzz' | 'wifi_off'
  badgeText?: string
}
export interface PetBubbleSpec {
  level: 'info' | 'warn' | 'danger' | 'positive'
  title: string
  body: string
  ttlMs: number
  route?: PetRouteTarget
}
export interface PetDecision {
  slot: PetActionSlot
  overlay: PetOverlaySpec
  bubble?: PetBubbleSpec
}
export interface PetSignal {
  id: string
  category: 'quote' | 'alert' | 'abnormal' | 'regime' | 'paper' | 'calendar' | 'training' | 'session' | 'ui'
  priority: number
  cooldownMs?: number
  ts: number
  decision: PetDecision
}
export interface PetAction {
  sheet: string
  start: number
  frames: number
  fps: number
  loop: boolean
}
export interface PetManifest {
  format: 'tick-desktop-pet'
  version: 1
  id: string
  name: string
  render_mode: 'spritesheet' | 'sticker_rig'
  sheets: Record<string, { rows: number; cols: number }>
  actions: Partial<Record<PetActionSlot, PetAction>>
  fallback: Partial<Record<PetActionSlot, PetActionSlot>>
}
