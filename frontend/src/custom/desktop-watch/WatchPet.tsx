import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Bell } from 'lucide-react'
import type { WatchlistQuote } from '@/lib/api'
import type { DesktopPetEdge } from '@/lib/desktopWatchBridge'
import type { PetDecision, PetManifest, PetRouteTarget } from './pet/contracts'
import { PetRenderer } from './pet/PetRenderer'
import { fmtPct } from '@/lib/format'
import './watch-pet.css'

interface WatchPetProps {
  decision: PetDecision
  edge?: DesktopPetEdge | null
  active: boolean
  through?: boolean
  composited: boolean
  scale?: number
  quote?: WatchlistQuote
  manifest?: PetManifest
  asset?: (name: string) => string
  onExpand: () => void
  onPoke?: () => void
  onNotice: (target?: PetRouteTarget) => void
}

const BADGES = { none: '', alert_dot: '●', flame: '▲', ice: '❄', clock: '◷', book: '▤', zzz: 'Zz', wifi_off: '离线' }

export function WatchPet({ decision, edge, active, through, composited, scale = 1, quote, manifest, asset, onExpand, onPoke, onNotice }: WatchPetProps) {
  const [motion, setMotion] = useState<'drag' | 'land' | null>(null)
  const [poke, setPoke] = useState(false)
  const press = useRef<{ x: number; y: number; id: number; moved: boolean } | null>(null)
  const suppressClick = useRef(false)
  const landTimer = useRef(0)
  const clickTimer = useRef(0)
  const pokeTimer = useRef(0)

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
      window.clearTimeout(clickTimer.current)
      window.clearTimeout(pokeTimer.current)
    }
  }, [])

  const shownNotice = active && !through && motion !== 'drag' ? decision.bubble : undefined
  const shownEdge = motion === 'drag' || shownNotice ? undefined : edge ?? undefined
  const shownPose = motion === 'drag' ? 'drag' : poke ? 'poke' : decision.slot

  return <main className={`watch-pet${composited ? '' : ' desktop-watch-shell'}`} aria-label="盯盘桌宠"
    style={{ '--watch-pet-size': `${144 * scale}px` } as React.CSSProperties}
    data-edge={shownEdge} data-halo={decision.overlay.halo} data-quote={Boolean(quote)} data-slot={shownPose}
    data-motion={motion ?? undefined} data-active={active && !through}>
    <div className="watch-pet-figure">
      <span className="watch-pet-halo" aria-hidden="true" />
      <PetRenderer slot={shownPose} active={active && !through} manifest={manifest} asset={asset} />
      {decision.overlay.badge !== 'none' && <span className="watch-pet-badge">{BADGES[decision.overlay.badge]}</span>}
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
          if (!event.detail) { onExpand(); return }
          window.clearTimeout(clickTimer.current)
          if (event.detail === 1) clickTimer.current = window.setTimeout(onExpand, 250)
        }}
        onDoubleClick={() => {
          if (suppressClick.current) return
          window.clearTimeout(clickTimer.current)
          if (onPoke) { onPoke(); return }
          window.clearTimeout(pokeTimer.current)
          setPoke(true)
          pokeTimer.current = window.setTimeout(() => setPoke(false), 900)
        }} />
    </div>
    {quote && <button type="button" className="watch-pet-quote" disabled={through} onClick={onExpand}>
      {quote.name || quote.symbol} · {fmtPct(quote.change_pct)}
    </button>}
    {shownNotice && <button type="button" className="watch-pet-notice" title={`查看 ${shownNotice.body}`}
      onClick={() => onNotice(shownNotice.route)}>
      <Bell size={14} className="watch-pet-notice-bell" aria-hidden="true" />
      <span><strong>{shownNotice.title}</strong><small>{shownNotice.body}</small></span>
      <ArrowUpRight size={13} aria-hidden="true" />
    </button>}
  </main>
}
