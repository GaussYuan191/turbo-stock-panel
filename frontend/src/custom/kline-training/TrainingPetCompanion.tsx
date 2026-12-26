import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { BellOff, BellRing, X } from 'lucide-react'
import { WatchPet } from '@/custom/desktop-watch/WatchPet'
import { IDLE, PetStateMachine } from '@/custom/desktop-watch/pet/petStateMachine'
import { petAsset, petSkinsQuery } from '@/custom/desktop-watch/pet/petApi'
import { petSignal } from '@/custom/desktop-watch/pet/signalHub'
import { updateWebPetState, useWebPetState } from '@/custom/desktop-watch/pet/webPetStore'
import type { PetSignal } from '@/custom/desktop-watch/pet/contracts'

interface Props {
  active: boolean
  signal: PetSignal | null
  onClose: () => void
}

/**
 * K 线训练页内嵌「量化陪练桌宠」。
 * 复用 WatchPet + PetStateMachine + webPetStore 皮肤选择，完全跟随训练进度，零额外网络轮询。
 */
export function TrainingPetCompanion({ active, signal, onClose }: Props) {
  const webPet = useWebPetState()
  const [panelOpen, setPanelOpen] = useState(false)
  const [rev, setRev] = useState(0)
  const machineRef = useRef(new PetStateMachine())
  const lastSignalIdRef = useRef<string | null>(null)

  const skinsQuery = useQuery({ ...petSkinsQuery, enabled: active })
  const skins = skinsQuery.data?.items ?? []
  const skin = useMemo(
    () => skins.find((s) => s.id === webPet.skinId) ?? skins[0],
    [skins, webPet.skinId],
  )
  const assetFn = useCallback(
    (name: string) => (skin ? petAsset(skin.id, name) : ''),
    [skin],
  )

  useEffect(() => {
    if (!active || !signal) return
    const key = `${signal.id}:${signal.ts}`
    if (lastSignalIdRef.current === key) return
    lastSignalIdRef.current = key
    if (machineRef.current.push(signal, Date.now())) {
      setRev((r) => r + 1)
    }
  }, [active, signal])

  useEffect(() => {
    const exp = machineRef.current.expiresAt
    if (!active || !exp) return
    const timer = window.setTimeout(() => {
      machineRef.current.advance(Date.now())
      setRev((r) => r + 1)
    }, Math.max(0, exp - Date.now()) + 20)
    return () => window.clearTimeout(timer)
  }, [active, rev])

  if (!active || !skin) return null

  const decision = machineRef.current.current(Date.now(), IDLE, webPet.dnd)
  const scale = 0.82
  const noticeHeight = decision.bubble ? (decision.bubble.detail ? 62 : 44) : 0
  const width = Math.max(134, decision.bubble ? 204 : 0)
  const height = Math.round(134 * scale) + noticeHeight

  return (
    <div className="fixed bottom-16 right-4 z-30 select-none">
      {panelOpen && (
        <div className="mb-1.5 w-56 rounded-card border border-border bg-surface/95 p-2.5 text-[11px] shadow-xl backdrop-blur-md">
          <div className="mb-1.5 flex items-center justify-between font-semibold text-foreground">
            <span>陪练桌宠 · {skin.name}</span>
            <button type="button" onClick={() => setPanelOpen(false)} className="text-muted hover:text-foreground">
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {skins.length > 1 && (
            <select
              aria-label="陪练桌宠皮肤"
              value={skin.id}
              onChange={(e) => updateWebPetState({ skinId: e.target.value })}
              className="mb-1.5 w-full rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-foreground"
            >
              {skins.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
          )}
          <div className="flex items-center justify-between gap-1.5">
            <button
              type="button"
              onClick={() => updateWebPetState({ dnd: !webPet.dnd })}
              className="inline-flex flex-1 items-center justify-center gap-1 rounded-btn border border-border bg-base py-1 text-secondary hover:text-foreground"
            >
              {webPet.dnd ? <BellOff className="h-3 w-3" /> : <BellRing className="h-3 w-3" />}
              {webPet.dnd ? '静音' : '播报'}
            </button>
            <button
              type="button"
              onClick={() => { setPanelOpen(false); onClose() }}
              className="rounded-btn border border-border bg-base px-2 py-1 text-secondary hover:text-foreground"
            >
              收起
            </button>
          </div>
        </div>
      )}
      <div style={{ width: `${width}px`, height: `${height}px` }} className="ml-auto">
        <WatchPet
          decision={decision}
          active={active}
          composited
          scale={scale}
          manifest={skin}
          asset={assetFn}
          onExpand={() => setPanelOpen((o) => !o)}
          onPoke={() => {
            machineRef.current.push(
              petSignal('ui', `kt.poke:${Date.now()}`, Date.now(), 40, 'poke', 'gold', 'none', '按计划执行！', '严守止损就是赢', undefined, 1500, 'comfort'),
              Date.now(),
            )
            setRev((r) => r + 1)
          }}
          onNotice={() => setPanelOpen((o) => !o)}
        />
      </div>
    </div>
  )
}
