import { useSyncExternalStore } from 'react'
import type { PetSignal } from './contracts'

const STORAGE_KEY = 'tsp-web-pet-v1'

export interface WebPetState {
  enabled: boolean
  globalResident: boolean
  skinId: string
  scale: number
  dnd: boolean
  minStrength: number
  showQuotePill: boolean
  position: { right: number; bottom: number } | null
}

export const DEFAULT_WEB_PET_STATE: WebPetState = {
  enabled: true,
  globalResident: false,
  skinId: 'tsp-garden-panda',
  scale: 0.95,
  dnd: false,
  minStrength: 60,
  showQuotePill: true,
  position: null,
}

function loadState(): WebPetState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_WEB_PET_STATE
    const parsed = JSON.parse(raw) as Partial<WebPetState>
    const scale = typeof parsed.scale === 'number' && Number.isFinite(parsed.scale)
      ? Math.max(0.7, Math.min(1.4, parsed.scale))
      : DEFAULT_WEB_PET_STATE.scale
    const minStrength = typeof parsed.minStrength === 'number' && Number.isFinite(parsed.minStrength)
      ? Math.max(0, Math.min(100, Math.round(parsed.minStrength)))
      : DEFAULT_WEB_PET_STATE.minStrength
    const pos = parsed.position && typeof parsed.position.right === 'number' && typeof parsed.position.bottom === 'number'
      ? { right: Math.max(8, parsed.position.right), bottom: Math.max(8, parsed.position.bottom) }
      : null
    return {
      enabled: typeof parsed.enabled === 'boolean' ? parsed.enabled : DEFAULT_WEB_PET_STATE.enabled,
      globalResident: typeof parsed.globalResident === 'boolean' ? parsed.globalResident : DEFAULT_WEB_PET_STATE.globalResident,
      skinId: typeof parsed.skinId === 'string' && parsed.skinId ? parsed.skinId : DEFAULT_WEB_PET_STATE.skinId,
      scale,
      dnd: typeof parsed.dnd === 'boolean' ? parsed.dnd : DEFAULT_WEB_PET_STATE.dnd,
      minStrength,
      showQuotePill: typeof parsed.showQuotePill === 'boolean' ? parsed.showQuotePill : DEFAULT_WEB_PET_STATE.showQuotePill,
      position: pos,
    }
  } catch {
    return DEFAULT_WEB_PET_STATE
  }
}

let state: WebPetState = loadState()
const stateListeners = new Set<() => void>()
const signalListeners = new Set<(signal: PetSignal) => void>()
const alertListeners = new Set<(alerts: unknown[]) => void>()

function persist(next: WebPetState) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // localStorage quota or private mode: keep in-memory state working
  }
}

export function getWebPetState(): WebPetState {
  return state
}

export function updateWebPetState(patch: Partial<WebPetState>): WebPetState {
  state = { ...state, ...patch }
  persist(state)
  stateListeners.forEach((fn) => fn())
  return state
}

export function resetWebPetState(): void {
  state = DEFAULT_WEB_PET_STATE
  persist(state)
  stateListeners.forEach((fn) => fn())
}

function subscribeState(listener: () => void): () => void {
  stateListeners.add(listener)
  return () => {
    stateListeners.delete(listener)
  }
}

export function useWebPetState(): WebPetState {
  return useSyncExternalStore(subscribeState, getWebPetState, () => DEFAULT_WEB_PET_STATE)
}

export function publishWebPetSignal(signal: PetSignal): void {
  signalListeners.forEach((fn) => fn(signal))
}

export function subscribeWebPetSignal(listener: (signal: PetSignal) => void): () => void {
  signalListeners.add(listener)
  return () => {
    signalListeners.delete(listener)
  }
}

export function publishWebPetAlerts(alerts: unknown[]): void {
  if (!alerts.length) return
  alertListeners.forEach((fn) => fn(alerts))
}

export function subscribeWebPetAlerts(listener: (alerts: unknown[]) => void): () => void {
  alertListeners.add(listener)
  return () => {
    alertListeners.delete(listener)
  }
}
