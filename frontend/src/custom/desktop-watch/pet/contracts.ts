import type { DesktopPetRoute } from '@/lib/desktopWatchBridge'
import type { IntradayMonitorMetric, IntradayMonitorSignal } from '@/lib/api'
import { GARDEN_REACTION_SLOTS } from '@/lib/desktopPetReactions'

export const CORE_ACTIONS = ['idle', 'bullish', 'bearish', 'alert', 'sleep'] as const
export const CLASSIC_MEMES = ['noodles', 'rooftop', 'catch_knife', 'bicycle', 'breakeven', 'icu', 'defend_3000', 'chives'] as const
export const TRADING_MEMES = ['thigh_slap', 'zen', 'double_down', 'missed_rocket', 'long_wait', 'forced_hold', 'eat_dirt', 'find_good_news'] as const
export const RALLY_MEMES = ['bull_ride', 'count_cash', 'boss_chair', 'feast', 'stock_god', 'shopping', 'rocket_rise', 'seaview'] as const
export const MEME_ACTIONS = [...CLASSIC_MEMES, ...TRADING_MEMES, ...RALLY_MEMES] as const
export type MemeActionSlot = typeof MEME_ACTIONS[number]
export const SESSION_ACTIONS = ['opening_watch', 'broken_board'] as const
export const GARDEN_STOCK_ACTIONS = [
  'garden_light', 'garden_generator', 'garden_hats', 'garden_index_gap', 'garden_shorts',
  'garden_receipt', 'garden_chip_pot', 'garden_fortune', 'garden_family', 'garden_robot',
] as const
export const GARDEN_ROUTINE_ACTIONS = [
  'garden_flower', 'garden_water', 'garden_tea', 'garden_leaf', 'garden_clean', 'garden_nap',
] as const
export const GARDEN_IDLE_ACTIONS = [...GARDEN_STOCK_ACTIONS, ...GARDEN_ROUTINE_ACTIONS] as const
export type GardenIdleAction = typeof GARDEN_IDLE_ACTIONS[number]
export const PET_ACTIONS = [
  ...CORE_ACTIONS, 'rocket', 'panic', 'busy', 'study', 'poke', 'drag', 'cheer', 'tea', 'think',
  ...MEME_ACTIONS, ...SESSION_ACTIONS, ...GARDEN_IDLE_ACTIONS, ...GARDEN_REACTION_SLOTS,
] as const
export type PetActionSlot = typeof PET_ACTIONS[number]
export type PetMood = 'surge' | 'drop' | 'broken' | 'lunch' | 'review' | 'comfort'
export const MONITOR_ALERT_MAX_AGE_MS = 120_000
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
  detail?: string
  speech?: string
  ttlMs: number
  route?: PetRouteTarget
}
export interface PetDecision {
  slot: PetActionSlot
  overlay: PetOverlaySpec
  mood?: PetMood
  sequence?: readonly PetActionSlot[]
  bubble?: PetBubbleSpec
  monitorMetric?: IntradayMonitorMetric
}
export interface PetSignal {
  id: string
  category: 'quote' | 'alert' | 'abnormal' | 'regime' | 'paper' | 'portfolio' | 'calendar' | 'training' | 'session' | 'ui'
  priority: number
  cooldownMs?: number
  ts: number
  decision: PetDecision
  monitor?: IntradayMonitorSignal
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
