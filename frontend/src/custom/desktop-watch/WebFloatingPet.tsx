import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { BellOff, BellRing, EyeOff, Pin, PinOff, Radar, Sparkles, X } from 'lucide-react'
import { openStockPreview } from '@/extensions/stockPreview'
import { DESKTOP_WATCH_PATH } from '@/lib/desktopWatchBridge'
import { cn } from '@/lib/cn'
import { QK } from '@/lib/queryKeys'
import { api } from '@/lib/api'
import { WatchPet } from './WatchPet'
import { IDLE, PetStateMachine } from './pet/petStateMachine'
import { alertSignals, petSignal } from './pet/signalHub'
import { petAsset, petSkinsQuery } from './pet/petApi'
import {
  subscribeWebPetAlerts,
  subscribeWebPetSignal,
  updateWebPetState,
  useWebPetState,
} from './pet/webPetStore'
import type { PetDecision, PetRouteTarget, PetSignal } from './pet/contracts'

interface SignalLogEntry {
  id: string
  title: string
  body: string
  detail?: string
  level: 'info' | 'warn' | 'danger' | 'positive'
  route?: PetRouteTarget
  ts: number
}

/**
 * 网页端悬浮量化桌宠。
 * - 复用 WatchPet / PetStateMachine / 桌宠工坊皮肤，不依赖 pywebview。
 * - 不另起第二个 EventSource：通过 webPetStore 接收全局 SSE 告警与 /quant-watch 实时量化信号。
 * - 在 /kline-training 页面自动隐藏（该页内自带嵌入式陪练桌宠，避免重叠）。
 */
export function WebFloatingPet() {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const webPet = useWebPetState()
  const visible =
    webPet.enabled &&
    pathname !== DESKTOP_WATCH_PATH &&
    pathname !== '/kline-training' &&
    (webPet.globalResident || pathname === '/quant-watch')

  const [panelOpen, setPanelOpen] = useState(false)
  const [petRevision, setPetRevision] = useState(0)
  const [recentLogs, setRecentLogs] = useState<SignalLogEntry[]>([])
  const [pillIdx, setPillIdx] = useState(0)
  const machineRef = useRef(new PetStateMachine())
  const dragRef = useRef<{ startX: number; startY: number; right: number; bottom: number; moved: boolean } | null>(null)
  const [dragPos, setDragPos] = useState<{ right: number; bottom: number } | null>(null)

  const skinsQuery = useQuery({ ...petSkinsQuery, enabled: visible })
  const skins = skinsQuery.data?.items ?? []
  const selectedSkin = useMemo(
    () => skins.find((s) => s.id === webPet.skinId) ?? skins[0],
    [skins, webPet.skinId],
  )
  const assetFn = useCallback(
    (filename: string) => (selectedSkin ? petAsset(selectedSkin.id, filename) : ''),
    [selectedSkin],
  )

  // 复用共享个人盯盘报价作为脚下轮播胶囊
  const quotesQuery = useQuery({
    queryKey: QK.personalWatchQuotes,
    queryFn: () => api.personalWatch(true),
    enabled: visible && webPet.showQuotePill,
    staleTime: 15_000,
    refetchInterval: visible && webPet.showQuotePill ? 30_000 : false,
    retry: false,
  })
  const quotes = quotesQuery.data?.quotes ?? []

  useEffect(() => {
    if (!visible || !webPet.showQuotePill || quotes.length < 2) return
    const timer = window.setInterval(() => setPillIdx((i) => (i + 1) % quotes.length), 10_000)
    return () => window.clearInterval(timer)
  }, [visible, webPet.showQuotePill, quotes.length])

  const pushSignal = useCallback((signal: PetSignal) => {
    const accepted = machineRef.current.push(signal, Date.now())
    if (accepted) {
      setPetRevision((r) => r + 1)
      if (signal.decision.bubble) {
        const b = signal.decision.bubble
        setRecentLogs((prev) => [
          {
            id: `${signal.id}:${Date.now()}`,
            title: b.title,
            body: b.body,
            detail: b.detail,
            level: b.level,
            route: b.route,
            ts: Date.now(),
          },
          ...prev,
        ].slice(0, 6))
      }
    }
    return accepted
  }, [])

  // 订阅 /quant-watch 主动推来的量化信号
  useEffect(() => {
    if (!visible) return
    return subscribeWebPetSignal((signal) => {
      pushSignal(signal)
    })
  }, [visible, pushSignal])

  // 订阅全局 SSE strategy_alert（由 useQuoteStream 单点转发）
  useEffect(() => {
    if (!visible) return
    return subscribeWebPetAlerts((alerts) => {
      const now = Date.now()
      const parsed = alertSignals(JSON.stringify({ alerts }), null, now)
      for (const sig of parsed.slice(0, 2)) {
        pushSignal(sig)
      }
    })
  }, [visible, pushSignal])

  // 到期自动回落待机
  useEffect(() => {
    const expiresAt = machineRef.current.expiresAt
    if (!visible || !expiresAt) return
    const timer = window.setTimeout(() => {
      machineRef.current.advance(Date.now())
      setPetRevision((r) => r + 1)
    }, Math.max(0, expiresAt - Date.now()) + 20)
    return () => window.clearTimeout(timer)
  }, [visible, petRevision])

  if (!visible || !selectedSkin) return null

  const activeDecision: PetDecision = machineRef.current.current(Date.now(), IDLE, webPet.dnd)
  const displayedQuote = webPet.showQuotePill && quotes.length > 0 ? quotes[pillIdx % quotes.length] : undefined
  const scale = webPet.scale
  const noticeHeight = activeDecision.bubble ? (activeDecision.bubble.detail ? 68 : 48) : 0
  const width = Math.max(Math.round(156 * scale), activeDecision.bubble ? 220 : 0)
  const height = Math.round(148 * scale) + (displayedQuote ? 22 : 0) + noticeHeight

  const effectivePos = dragPos ?? webPet.position ?? { right: 20, bottom: 20 }

  const handleRoute = (route?: PetRouteTarget) => {
    if (!route) {
      setPanelOpen((o) => !o)
      return
    }
    if (route.kind === 'stock') {
      openStockPreview({ symbol: route.symbol })
    } else if (route.kind === 'page') {
      navigate(route.path)
    } else {
      setPanelOpen((o) => !o)
    }
  }

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest('button.watch-pet-notice, .web-pet-panel')) return
    dragRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      right: effectivePos.right,
      bottom: effectivePos.bottom,
      moved: false,
    }
  }

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = dragRef.current
    if (!d) return
    const dx = e.clientX - d.startX
    const dy = e.clientY - d.startY
    if (!d.moved && Math.hypot(dx, dy) <= 6) return
    d.moved = true
    const maxRight = Math.max(12, window.innerWidth - width - 12)
    const maxBottom = Math.max(12, window.innerHeight - height - 12)
    setDragPos({
      right: Math.max(8, Math.min(maxRight, Math.round(d.right - dx))),
      bottom: Math.max(8, Math.min(maxBottom, Math.round(d.bottom - dy))),
    })
  }

  const handlePointerUp = () => {
    const d = dragRef.current
    dragRef.current = null
    if (d?.moved && dragPos) {
      updateWebPetState({ position: dragPos })
    }
    setDragPos(null)
  }

  return (
    <div
      className="fixed z-40 select-none"
      style={{ right: `${effectivePos.right}px`, bottom: `${effectivePos.bottom}px` }}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
    >
      {panelOpen && (
        <div
          className="web-pet-panel mb-2 w-72 rounded-card border border-border bg-surface/95 p-3 shadow-2xl backdrop-blur-md"
          onPointerDown={(e) => e.stopPropagation()}
        >
          <div className="mb-2 flex items-center justify-between gap-2 border-b border-border/60 pb-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
              <Sparkles className="h-3.5 w-3.5 text-accent" />
              <span>量化桌宠 · {selectedSkin.name}</span>
            </div>
            <button
              type="button"
              onClick={() => setPanelOpen(false)}
              className="rounded p-0.5 text-muted hover:text-foreground"
              aria-label="收起桌宠面板"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          <div className="mb-2 flex flex-wrap gap-1.5 text-[11px]">
            <button
              type="button"
              onClick={() => updateWebPetState({ globalResident: !webPet.globalResident })}
              className={cn(
                'inline-flex items-center gap-1 rounded-btn border px-2 py-1',
                webPet.globalResident
                  ? 'border-accent/40 bg-accent/10 text-accent'
                  : 'border-border bg-base text-secondary hover:text-foreground',
              )}
            >
              {webPet.globalResident ? <Pin className="h-3 w-3" /> : <PinOff className="h-3 w-3" />}
              {webPet.globalResident ? '全站常驻' : '仅盯盘页'}
            </button>
            <button
              type="button"
              onClick={() => updateWebPetState({ dnd: !webPet.dnd })}
              className={cn(
                'inline-flex items-center gap-1 rounded-btn border px-2 py-1',
                webPet.dnd
                  ? 'border-warning/40 bg-warning/10 text-warning'
                  : 'border-border bg-base text-secondary hover:text-foreground',
              )}
            >
              {webPet.dnd ? <BellOff className="h-3 w-3" /> : <BellRing className="h-3 w-3" />}
              {webPet.dnd ? '已静音' : '播报中'}
            </button>
            <button
              type="button"
              onClick={() => { setPanelOpen(false); updateWebPetState({ enabled: false }) }}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2 py-1 text-secondary hover:text-foreground"
            >
              <EyeOff className="h-3 w-3" />
              隐藏
            </button>
          </div>

          {skins.length > 1 && (
            <div className="mb-2">
              <div className="mb-1 text-[10px] text-muted">切换皮肤</div>
              <select
                aria-label="网页桌宠皮肤"
                value={selectedSkin.id}
                onChange={(e) => updateWebPetState({ skinId: e.target.value })}
                className="w-full rounded-btn border border-border bg-base px-2 py-1 text-xs text-foreground"
              >
                {skins.map((s) => (
                  <option key={s.id} value={s.id}>{s.name}</option>
                ))}
              </select>
            </div>
          )}

          <div className="mb-2 flex items-center justify-between gap-2 text-[11px] text-secondary">
            <span>仅播报强度 ≥ {webPet.minStrength}</span>
            <input
              type="range"
              min={0}
              max={90}
              step={5}
              value={webPet.minStrength}
              onChange={(e) => updateWebPetState({ minStrength: Number(e.target.value) })}
              className="w-24 accent-[var(--accent)]"
            />
          </div>

          <div className="mb-2 border-t border-border/60 pt-2">
            <div className="mb-1 text-[10px] text-muted">最近信号</div>
            {recentLogs.length === 0 ? (
              <div className="py-2 text-center text-[11px] text-muted">等待量化信号触发…</div>
            ) : (
              <ul className="max-h-36 space-y-1 overflow-y-auto text-[11px]">
                {recentLogs.map((entry) => (
                  <li key={entry.id}>
                    <button
                      type="button"
                      onClick={() => handleRoute(entry.route)}
                      className="w-full rounded-btn border border-border/60 bg-base px-2 py-1 text-left hover:border-accent/40 hover:bg-elevated"
                    >
                      <div className="flex items-center justify-between gap-1">
                        <span className={cn(
                          'font-medium truncate',
                          entry.level === 'danger' ? 'text-danger' : entry.level === 'warn' ? 'text-warning' : entry.level === 'positive' ? 'text-bull' : 'text-foreground',
                        )}>
                          {entry.title}
                        </span>
                        <span className="shrink-0 text-[9px] text-muted">
                          {new Date(entry.ts).toLocaleTimeString('zh-CN', { hour12: false })}
                        </span>
                      </div>
                      <div className="truncate text-[10px] text-secondary">{entry.body}</div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex items-center justify-between gap-2 border-t border-border/60 pt-2 text-[11px]">
            <button
              type="button"
              onClick={() => { setPanelOpen(false); navigate('/quant-watch') }}
              className="inline-flex items-center gap-1 rounded-btn bg-accent/10 px-2.5 py-1 font-medium text-accent hover:bg-accent/20"
            >
              <Radar className="h-3 w-3" />
              量化盯盘
            </button>
            <button
              type="button"
              onClick={() => { setPanelOpen(false); navigate('/desktop-pet-workshop') }}
              className="rounded-btn border border-border px-2.5 py-1 text-secondary hover:text-foreground"
            >
              桌宠工坊
            </button>
          </div>
        </div>
      )}

      <div style={{ width: `${width}px`, height: `${height}px` }} className="ml-auto">
        <WatchPet
          decision={activeDecision}
          active={visible}
          composited
          scale={scale}
          quote={displayedQuote}
          manifest={selectedSkin}
          asset={assetFn}
          onExpand={() => setPanelOpen((o) => !o)}
          onPoke={() => {
            pushSignal(
              petSignal(
                'ui',
                `web.poke:${Date.now()}`,
                Date.now(),
                50,
                'poke',
                'gold',
                'none',
                '严守纪律，不追高！',
                `当前皮肤：${selectedSkin.name}`,
                { kind: 'expand_panel' },
                1500,
                'comfort',
              ),
            )
          }}
          onNotice={handleRoute}
        />
      </div>
    </div>
  )
}
