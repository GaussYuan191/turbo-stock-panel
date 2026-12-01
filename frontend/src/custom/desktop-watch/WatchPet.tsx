import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Bell } from 'lucide-react'
import type { WatchlistQuote } from '@/lib/api'
import type { DesktopPetEdge } from '@/lib/desktopWatchBridge'
import { advanceQuoteFreshness } from '@/lib/quote-freshness'
import './watch-pet.css'

export type PetPose = 'idle' | 'bullish' | 'bearish' | 'sleep'

export interface PetNotice {
  key: string
  symbol: string
  title: string
  detail: string
}

export function petPose(quote: WatchlistQuote | undefined, now: number): PetPose {
  if (!quote) return 'idle'
  const freshness = advanceQuoteFreshness(quote.quote_freshness, now - quote.quote_freshness.checked_at)
  if (freshness.state === 'historical') return 'sleep'
  if (freshness.state !== 'live' || quote.change_pct == null) return 'idle'
  if (quote.change_pct >= 0.03) return 'bullish'
  if (quote.change_pct <= -0.03) return 'bearish'
  return 'idle'
}

export function selectPetNotice(payload: string, symbols: Set<string> | null): PetNotice | undefined {
  let alerts: unknown
  try {
    alerts = JSON.parse(payload)?.alerts
  } catch {
    return
  }
  if (!Array.isArray(alerts)) return
  for (const alert of alerts) {
    const { source, type, symbol, name, message, rule_id } = alert ?? {}
    const title = source === 'price' ? '到价提醒'
      : source === 'strategy' && type === 'new_entry' ? '策略新入选' : null
    if (!title || typeof symbol !== 'string' || !/^\d{6}\.(SH|SZ|BJ)$/.test(symbol)) continue
    if (symbols && !symbols.has(symbol)) continue
    const detail = typeof name === 'string' && name.trim() ? name.trim() : symbol
    return { key: JSON.stringify([source, type, rule_id, symbol, message]), symbol, title, detail }
  }
}

interface WatchPetProps {
  pose: PetPose
  edge?: DesktopPetEdge | null
  notice?: PetNotice
  active: boolean
  through?: boolean
  composited: boolean
  onExpand: () => void
  onNotice: (symbol: string) => void
}

export function WatchPet({ pose, edge, notice, active, through, composited, onExpand, onNotice }: WatchPetProps) {
  const [motion, setMotion] = useState<'drag' | 'land' | null>(null)
  const press = useRef<{ x: number; y: number; id: number; moved: boolean } | null>(null)
  const suppressClick = useRef(false)
  const landTimer = useRef(0)

  useEffect(() => {
    function release(event: PointerEvent) {
      const start = press.current
      if (start?.id !== event.pointerId) return
      press.current = null
      const dragged = start.moved || Math.hypot(event.screenX - start.x, event.screenY - start.y) > 7
      suppressClick.current = dragged || event.type === 'pointercancel'
      if (dragged) {
        setMotion('land')
        landTimer.current = window.setTimeout(() => setMotion(null), 380)
      }
    }
    function move(event: PointerEvent) {
      const start = press.current
      if (start?.id !== event.pointerId) return
      if (!event.buttons) { release(event); return }
      if (start.moved || Math.hypot(event.screenX - start.x, event.screenY - start.y) <= 7) return
      start.moved = true
      setMotion('drag')
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', release)
    window.addEventListener('pointercancel', release)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', release)
      window.removeEventListener('pointercancel', release)
      window.clearTimeout(landTimer.current)
    }
  }, [])

  const shownNotice = active && !through && motion !== 'drag' ? notice : undefined
  const shownEdge = motion === 'drag' || shownNotice ? undefined : edge ?? undefined
  const shownPose = shownNotice ? 'alert' : motion === 'drag' ? 'bullish' : pose

  return <main className={`watch-pet${composited ? '' : ' desktop-watch-shell'}`} aria-label="盯盘桌宠"
    data-edge={shownEdge} data-motion={motion ?? undefined} data-active={active && !through}>
    <div className="watch-pet-figure">
      <span className="watch-pet-sprite" data-pose={shownPose} aria-hidden="true" />
      <button type="button" className="watch-pet-target pywebview-drag-region" disabled={through}
        aria-label="展开桌宠自选" title="单击展开自选，拖到屏幕边缘可探头"
        onPointerDown={event => {
          if (event.button !== 0) return
          window.clearTimeout(landTimer.current)
          setMotion(null)
          suppressClick.current = false
          press.current = { x: event.screenX, y: event.screenY, id: event.pointerId, moved: false }
        }}
        onClick={event => {
          const start = press.current
          press.current = null
          if (event.detail && (suppressClick.current || (start && Math.hypot(event.screenX - start.x, event.screenY - start.y) > 7))) return
          onExpand()
        }} />
    </div>
    {shownNotice && <button type="button" className="watch-pet-notice" title={`查看 ${shownNotice.detail}`}
      onClick={() => onNotice(shownNotice.symbol)}>
      <Bell size={14} className="watch-pet-notice-bell" aria-hidden="true" />
      <span><strong>{shownNotice.title}</strong><small>{shownNotice.detail}</small></span>
      <ArrowUpRight size={13} aria-hidden="true" />
    </button>}
  </main>
}
