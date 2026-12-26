import { useSyncExternalStore } from 'react'

export const DESKTOP_WATCH_PATH = '/desktop-watch'
export const DESKTOP_STOCK_EVENT = 'tsp-desktop-stock'
export const DESKTOP_WATCH_EVENT = 'tsp-desktop-watch-changed'
export type DesktopWatchMode = 'ticker' | 'ball' | 'pet'
export type DesktopWatchSurface = 'ticker' | 'ball' | 'panel'
export type DesktopPetEdge = 'left' | 'right'
export type DesktopPetRoute = '/monitor' | '/abnormal' | '/regime' | '/paper' | '/event-calendar' | '/kline-training' | '/review' | '/stock-analysis' | '/watchlist' | '/research/portfolio' | '/quant-watch'
export interface DesktopPetSettings {
  ball_style: 'ball' | 'pet'
  pet_id: string
  pet_scale: number
  show_quote_pill: boolean
  pet_dnd: boolean
  scope: 'group' | 'symbol' | 'paper'
  focus_symbol: string
  paper_account: string
  surge: number
  plunge: number
  market_alerts: boolean
  feast_gain?: number
  defense_point?: number
}

export const DEFAULT_PET_SETTINGS: DesktopPetSettings = {
  ball_style: 'ball', pet_id: 'tsp-garden-panda', pet_scale: 1, show_quote_pill: true, pet_dnd: false,
  scope: 'group', focus_symbol: '', paper_account: '', surge: 3, plunge: 3, market_alerts: false,
  feast_gain: 200, defense_point: 3000,
}
export type TickerDock = 'free' | 'top' | 'bottom' | 'bottom-full'

export interface DesktopWatchPreferences {
  group_id: string | null
  resident: boolean
  tray: boolean
  visible: boolean
  through: boolean
  expanded: boolean
  shortcut: string | null
  composited: boolean
  opacity: Record<DesktopWatchSurface, number>
  ticker_layout: { dock: TickerDock; columns: number; max_columns: number; auto_scroll: boolean }
  pet_edge?: DesktopPetEdge | null
  pet?: DesktopPetSettings
  trading_day?: boolean | null
}

interface DesktopBridge {
  desktop_open_watch?: (group: string | null, mode?: DesktopWatchMode) => Promise<boolean>
  desktop_take_stock?: () => Promise<string | null>
  desktop_get_pet_skin?: () => Promise<string | false>
  desktop_set_pet_skin?: (identifier: string) => Promise<boolean>
  watch_state?: () => Promise<DesktopWatchPreferences | false>
  watch_set_group?: (group: string | null, expected?: string) => Promise<boolean>
  watch_set_resident?: (enabled: boolean) => Promise<boolean>
  watch_set_expanded?: (enabled: boolean) => Promise<boolean>
  watch_set_through?: (enabled: boolean) => Promise<boolean>
  watch_recovery_anchor?: (x: number, y: number, width: number, height: number) => Promise<boolean>
  watch_configure_ticker?: (dock: TickerDock | null, step: -1 | 1 | null, toggleScroll: boolean | null) => Promise<boolean>
  watch_set_opacity?: (surface: DesktopWatchSurface, opacity: number) => Promise<boolean>
  watch_fit_panel?: (rows: number, appearance: boolean, petConfig?: boolean) => Promise<boolean>
  watch_fit_ticker?: (menu: boolean) => Promise<boolean>
  watch_fit_pet?: (width: number, height: number) => Promise<boolean>
  watch_set_pet?: (settings: Partial<DesktopPetSettings>) => Promise<boolean>
  watch_open_route?: (path: DesktopPetRoute, query?: Record<string, string>) => Promise<boolean>
  watch_open_stock?: (symbol: string) => Promise<boolean>
  watch_open_main?: (login: boolean, watchlist: boolean) => Promise<boolean>
  watch_reset_position?: () => Promise<boolean>
  watch_close?: () => Promise<boolean>
}

export function getDesktopBridge(): DesktopBridge | undefined {
  const api = (window as Window & { pywebview?: { api?: DesktopBridge } }).pywebview?.api
  return api?.desktop_open_watch || api?.watch_state ? api : undefined
}

function subscribe(listener: () => void) {
  window.addEventListener('pywebviewready', listener)
  return () => window.removeEventListener('pywebviewready', listener)
}

export function useDesktopBridge() {
  return useSyncExternalStore(subscribe, getDesktopBridge, () => undefined)
}
