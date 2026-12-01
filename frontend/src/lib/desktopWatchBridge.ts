import { useSyncExternalStore } from 'react'

export const DESKTOP_WATCH_PATH = '/desktop-watch'
export const DESKTOP_STOCK_EVENT = 'tsp-desktop-stock'
export const DESKTOP_WATCH_EVENT = 'tsp-desktop-watch-changed'
export type DesktopWatchMode = 'ticker' | 'ball' | 'pet'
export type DesktopWatchSurface = 'ticker' | 'ball' | 'panel'
export type DesktopPetEdge = 'left' | 'right'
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
}

interface DesktopBridge {
  desktop_open_watch?: (group: string | null, mode?: DesktopWatchMode) => Promise<boolean>
  desktop_take_stock?: () => Promise<string | null>
  watch_state?: () => Promise<DesktopWatchPreferences | false>
  watch_set_group?: (group: string | null, expected?: string) => Promise<boolean>
  watch_set_resident?: (enabled: boolean) => Promise<boolean>
  watch_set_expanded?: (enabled: boolean) => Promise<boolean>
  watch_set_through?: (enabled: boolean) => Promise<boolean>
  watch_recovery_anchor?: (x: number, y: number, width: number, height: number) => Promise<boolean>
  watch_configure_ticker?: (dock: TickerDock | null, step: -1 | 1 | null, toggleScroll: boolean | null) => Promise<boolean>
  watch_set_opacity?: (surface: DesktopWatchSurface, opacity: number) => Promise<boolean>
  watch_fit_panel?: (rows: number, appearance: boolean) => Promise<boolean>
  watch_fit_ticker?: (menu: boolean) => Promise<boolean>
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
