import { useEffect, useRef, useState } from 'react'
import { useChartTheme, useTheme } from '@/lib/theme'
import type { CallAuctionScenario } from './auction'
import type { IndicatorConfig } from './api'
import type { PendingOrder, RiskPlan, TradeRecord } from './engine'
import type { TrainingQuantMarker } from './quantWatch'
import type {
  AggregatedComputedSeries,
  ComputedSeries,
  EquityPoint,
  LiveDailyComputedSeries,
  WeeklyComputedSeries,
} from './indicators'

export type AnyComputedSeries =
  | ComputedSeries
  | WeeklyComputedSeries
  | AggregatedComputedSeries
  | LiveDailyComputedSeries

export interface ChartWindowRange {
  startIdx: number
  endIdx: number
  latestIdx: number
  totalSlots: number
  warmupEnd: number
  isWeekly: boolean
  isMinute: boolean
  isDailyFromMinute?: boolean
  contextCount?: number
  viewLabel: string
  series: AnyComputedSeries
  mapTradeIdx?: (baseBarIdx: number) => number
}

export function getChartWindowRange(
  series: AnyComputedSeries,
  latestIdx: number,
  warmupEnd: number,
  options: {
    isWeekly?: boolean
    isMinute?: boolean
    isDailyFromMinute?: boolean
    contextCount?: number
    viewLabel?: string
    visibleSlots?: number
    panOffset?: number
    mapTradeIdx?: (baseBarIdx: number) => number
  } = {},
): ChartWindowRange {
  const isWeekly = Boolean(options.isWeekly)
  const isMinute = Boolean(options.isMinute)
  const defaultSlots = isWeekly ? 44 : isMinute ? 48 : 56
  const requestedSlots = Math.max(20, Math.min(200, options.visibleSlots ?? defaultSlots))
  const panOffset = Math.max(0, Math.floor(options.panOffset ?? 0))

  const safeLatest = Math.max(0, Math.min(latestIdx, Math.max(0, series.bars.length - 1)))
  const endIdx = Math.max(0, safeLatest - panOffset)
  const startIdx = Math.max(0, endIdx - requestedSlots + 1)
  const totalSlots = Math.max(endIdx - startIdx + 1, Math.min(requestedSlots, Math.max(30, safeLatest + 1)))

  return {
    startIdx,
    endIdx,
    latestIdx: safeLatest,
    totalSlots,
    warmupEnd,
    isWeekly,
    isMinute,
    isDailyFromMinute: options.isDailyFromMinute,
    contextCount: options.contextCount,
    viewLabel: options.viewLabel ?? (isWeekly ? '周K' : isMinute ? '分钟' : '日K'),
    series,
    mapTradeIdx: options.mapTradeIdx,
  }
}

const snapLine = (v: number) => Math.floor(v) + 0.5
const snapInt = (v: number) => Math.round(v)

function useChartThemeRefColors(isDark: boolean) {
  return isDark
    ? {
        surface: '#141417',
        canvasBg: '#0B0D12',
        watermark: 'rgba(255,255,255,0.06)',
        elevated: '#212126',
        border: '#3F3F46',
        grid: 'rgba(255,255,255,0.055)',
        text: '#CBD5E1',
        textMuted: '#94A3B8',
        crosshair: 'rgba(226,232,240,0.45)',
        warmupWash: 'rgba(255,255,255,0.025)',
        warmupDivider: '#64748B',
        dayDivider: 'rgba(148,163,184,0.34)',
        accent: '#3B82F6',
        accentFill: 'rgba(59,130,246,0.09)',
        bull: '#FF4D4F',
        bullVol: 'rgba(255,77,79,0.78)',
        bear: '#00C875',
        bearVol: 'rgba(0,200,117,0.78)',
        ma5: '#FBBF24',
        ma10: '#C084FC',
        ma20: '#60A5FA',
        ma60: '#2DD4BF',
        vwap: '#FDE047',
        bollMid: '#60A5FA',
        bollBand: '#93C5FD',
        costLine: '#2DD4BF',
        slLine: '#F97316',
        tpLine: '#22C55E',
        benchLine: '#94A3B8',
        prevClose: 'rgba(148,163,184,0.62)',
        limitLine: 'rgba(255,77,79,0.48)',
        limitDownLine: 'rgba(0,200,117,0.48)',
        highlightBg: 'rgba(59,130,246,0.16)',
        pillBg: '#27272A',
        pillText: '#F8FAFC',
      }
    : {
        surface: '#FFFFFF',
        canvasBg: '#FAFBFC',
        watermark: 'rgba(15,23,42,0.05)',
        elevated: '#F4F4F5',
        border: '#D4D4D8',
        grid: 'rgba(15,23,42,0.07)',
        text: '#334155',
        textMuted: '#64748B',
        crosshair: 'rgba(15,23,42,0.42)',
        warmupWash: 'rgba(15,23,42,0.035)',
        warmupDivider: '#94A3B8',
        dayDivider: 'rgba(71,85,105,0.34)',
        accent: '#2563EB',
        accentFill: 'rgba(37,99,235,0.08)',
        bull: '#DC2626',
        bullVol: 'rgba(220,38,38,0.76)',
        bear: '#059669',
        bearVol: 'rgba(5,150,105,0.76)',
        ma5: '#D97706',
        ma10: '#7C3AED',
        ma20: '#2563EB',
        ma60: '#0D9488',
        vwap: '#CA8A04',
        bollMid: '#2563EB',
        bollBand: '#60A5FA',
        costLine: '#0F766E',
        slLine: '#EA580C',
        tpLine: '#16A34A',
        benchLine: '#64748B',
        prevClose: 'rgba(71,85,105,0.55)',
        limitLine: 'rgba(220,38,38,0.45)',
        limitDownLine: 'rgba(5,150,105,0.45)',
        highlightBg: 'rgba(37,99,235,0.12)',
        pillBg: '#1E293B',
        pillText: '#FFFFFF',
      }
}

function prepCanvas(canvas: HTMLCanvasElement) {
  const rect = canvas.getBoundingClientRect()
  const dpr = Math.max(1, window.devicePixelRatio || 1)
  const w = Math.max(1, Math.round(rect.width))
  const h = Math.max(1, Math.round(rect.height))
  const targetW = Math.round(w * dpr)
  const targetH = Math.round(h * dpr)
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW
    canvas.height = targetH
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  return { ctx, w, h }
}

function computeHoverIndex(
  e: React.MouseEvent<HTMLCanvasElement>,
  range: ChartWindowRange,
): number | null {
  const rect = e.currentTarget.getBoundingClientRect()
  const x = e.clientX - rect.left
  const padLeft = 10
  const padRight = 72
  const plotW = rect.width - padLeft - padRight
  if (plotW <= 0 || x < padLeft || x > rect.width - padRight) return null
  const slot = Math.floor(((x - padLeft) / plotW) * range.totalSlots)
  const idx = range.startIdx + slot
  return idx >= range.startIdx && idx <= range.endIdx ? idx : null
}

function useCanvasResizeRedraw(
  canvasRef: React.RefObject<HTMLCanvasElement | null>,
  draw: () => void,
) {
  const drawRef = useRef(draw)
  drawRef.current = draw

  // Attach ResizeObserver once per canvas mount (zero teardown churn on playback ticks)
  useEffect(() => {
    const el = canvasRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => drawRef.current())
    observer.observe(el)
    return () => observer.disconnect()
  }, [canvasRef])

  useEffect(() => {
    drawRef.current()
  }, [draw])
}

interface MainCanvasProps {
  range: ChartWindowRange
  indicators: IndicatorConfig
  shares: number
  avgCost: number
  currentClose: number
  riskPlan?: RiskPlan
  pendingOrders?: readonly PendingOrder[]
  trades: readonly TradeRecord[]
  quantMarkers?: readonly TrainingQuantMarker[]
  highlightedTradeIdx?: number | null
  hoverIdx: number | null
  compact?: boolean
  watermark?: string
  onHoverIdx: (idx: number | null) => void
  onZoomDelta?: (deltaSlots: number) => void
  onPanDelta?: (deltaBars: number) => void
  onResetView?: () => void
}

export function MainKlineCanvas({
  range,
  indicators,
  shares,
  avgCost,
  currentClose,
  riskPlan,
  pendingOrders,
  trades,
  quantMarkers,
  highlightedTradeIdx,
  hoverIdx,
  compact = false,
  watermark,
  onHoverIdx,
  onZoomDelta,
  onPanDelta,
  onResetView,
}: MainCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const [hoverY, setHoverY] = useState<number | null>(null)
  const dragRef = useRef<{ active: boolean; lastX: number; accum: number }>({
    active: false,
    lastX: 0,
    accum: 0,
  })
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = useChartThemeRefColors(theme === 'dark')

    const pad = { top: compact ? 16 : 20, right: 72, bottom: compact ? 20 : 24, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.fillStyle = p.canvasBg
    ctx.fillRect(0, 0, w, h)

    if (watermark) {
      ctx.save()
      ctx.fillStyle = p.watermark
      ctx.font = compact ? 'bold 18px Inter, sans-serif' : 'bold 26px Inter, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText(watermark, pad.left + plotW / 2, pad.top + plotH * 0.38)
      ctx.restore()
    }

    const { startIdx, endIdx, totalSlots, warmupEnd, isWeekly, isMinute, isDailyFromMinute, series } = range
    const bars = series.bars
    if (bars.length === 0 || endIdx < startIdx) return

    let minP = Infinity
    let maxP = -Infinity
    for (let i = startIdx; i <= endIdx; i++) {
      const b = bars[i]
      if (!b) continue
      minP = Math.min(minP, b.low)
      maxP = Math.max(maxP, b.high)
      if (indicators.ma) {
        const maVals = [series.ma5[i], series.ma10[i], series.ma20[i], series.ma60[i]]
        for (const v of maVals) {
          if (v != null) {
            minP = Math.min(minP, v)
            maxP = Math.max(maxP, v)
          }
        }
      }
      if (indicators.vwap && isMinute && series.vwap[i] != null) {
        const v = series.vwap[i]!
        minP = Math.min(minP, v)
        maxP = Math.max(maxP, v)
      }
      if (indicators.boll) {
        const u = series.boll.upper[i]
        const l = series.boll.lower[i]
        if (u != null) maxP = Math.max(maxP, u)
        if (l != null) minP = Math.min(minP, l)
      }
    }
    if (shares > 0 && riskPlan?.stopLossPrice != null && riskPlan.stopLossPrice > 0) {
      const sl = riskPlan.stopLossPrice
      if (sl >= minP * 0.85 && sl <= maxP * 1.15) minP = Math.min(minP, sl)
    }
    if (shares > 0 && riskPlan?.takeProfitPrice != null && riskPlan.takeProfitPrice > 0) {
      const tp = riskPlan.takeProfitPrice
      if (tp >= minP * 0.85 && tp <= maxP * 1.15) maxP = Math.max(maxP, tp)
    }
    if (!Number.isFinite(minP) || !Number.isFinite(maxP)) return
    const span = Math.max(0.2, maxP - minP)
    minP -= span * 0.08
    maxP += span * 0.08

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (val: number) => pad.top + ((maxP - val) / (maxP - minP)) * plotH
    const priceOfY = (y: number) => maxP - ((y - pad.top) / plotH) * (maxP - minP)

    // Warmup background wash + blind-box start divider
    if (warmupEnd > startIdx && warmupEnd <= endIdx + 1) {
      const splitX = snapLine(pad.left + ((warmupEnd - startIdx) / totalSlots) * plotW)
      ctx.fillStyle = p.warmupWash
      ctx.fillRect(pad.left, pad.top, Math.max(0, Math.min(splitX, w - pad.right) - pad.left), plotH)
      if (splitX >= pad.left && splitX <= w - pad.right) {
        ctx.strokeStyle = p.warmupDivider
        ctx.lineWidth = 1
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(splitX, pad.top)
        ctx.lineTo(splitX, pad.top + plotH)
        ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = p.textMuted
        ctx.font = '10px Inter, sans-serif'
        const startLabel = isDailyFromMinute ? '推演区 →' : '盲盒起点 →'
        const startLabelW = ctx.measureText(startLabel).width
        const labelX = splitX + 5 + startLabelW > w - pad.right ? splitX - startLabelW - 5 : splitX + 5
        ctx.fillText(startLabel, Math.max(pad.left + 2, labelX), pad.top - 4)
      }
    }

    // Highlighted trade band
    if (highlightedTradeIdx != null && highlightedTradeIdx >= 0 && highlightedTradeIdx < trades.length) {
      const tr = trades[highlightedTradeIdx]
      const mapped = range.mapTradeIdx
        ? range.mapTradeIdx(tr.barIdx)
        : isWeekly
          ? Math.floor(tr.barIdx / 5)
          : tr.barIdx
      if (mapped >= startIdx && mapped <= endIdx) {
        const hx = xOf(mapped)
        const bandW = Math.max(12, (plotW / totalSlots) * 2.2)
        ctx.fillStyle = p.highlightBg
        ctx.fillRect(snapInt(hx - bandW / 2), pad.top, snapInt(bandW), plotH)
      }
    }

    // Alternating day background bands + high-contrast day transition divider & pill
    if (isMinute) {
      let bandStart = startIdx
      for (let i = startIdx + 1; i <= endIdx + 1; i++) {
        const isBoundary = i > endIdx || bars[i]?.day_idx !== bars[bandStart]?.day_idx
        if (isBoundary) {
          const dIdx = bars[bandStart]?.day_idx
          if (dIdx != null && dIdx % 2 === 1) {
            const x1 = pad.left + ((bandStart - startIdx) / totalSlots) * plotW
            const x2 = pad.left + ((i - startIdx) / totalSlots) * plotW
            ctx.fillStyle = theme === 'dark' ? 'rgba(148,163,184,0.045)' : 'rgba(15,23,42,0.032)'
            ctx.fillRect(x1, pad.top, Math.max(0, x2 - x1), plotH)
          }
          bandStart = i
        }
      }

      for (let i = Math.max(startIdx + 1, 1); i <= endIdx; i++) {
        const prev = bars[i - 1]
        const cur = bars[i]
        if (!prev || !cur || cur.day_idx == null || prev.day_idx == null) continue
        if (cur.day_idx !== prev.day_idx) {
          const dx = snapLine(pad.left + ((i - startIdx) / totalSlots) * plotW)
          ctx.strokeStyle = theme === 'dark' ? 'rgba(251,191,36,0.52)' : 'rgba(217,119,6,0.55)'
          ctx.lineWidth = 1.5
          ctx.setLineDash([4, 3])
          ctx.beginPath()
          ctx.moveTo(dx, pad.top)
          ctx.lineTo(dx, pad.top + plotH)
          ctx.stroke()
          ctx.setLineDash([])

          const gapPct = prev.close > 0 ? ((cur.open - prev.close) / prev.close) * 100 : 0
          const dayLabel = compact
            ? `D${cur.day_idx + 1} ${gapPct >= 0 ? '+' : ''}${gapPct.toFixed(1)}%`
            : `D${cur.day_idx + 1} 开盘 ${gapPct >= 0 ? '+' : ''}${gapPct.toFixed(1)}%`
          ctx.font = 'bold 10px "JetBrains Mono", "IBM Plex Mono", monospace'
          const dlW = ctx.measureText(dayLabel).width + 10
          if (dx + 3 + dlW <= w - pad.right - 2) {
            ctx.fillStyle = gapPct > 0.05 ? p.bull : gapPct < -0.05 ? p.bear : p.pillBg
            ctx.beginPath()
            ctx.roundRect(dx + 3, pad.top + 3, dlW, 16, 4)
            ctx.fill()
            ctx.fillStyle = '#FFFFFF'
            ctx.fillText(dayLabel, dx + 8, pad.top + 14)
          }
        }
      }
    }

    // Horizontal price grid + axis labels (crisp pixel-snapped)
    const ticks = compact ? 3 : 4
    ctx.font = '11px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillStyle = p.text
    ctx.strokeStyle = p.grid
    ctx.lineWidth = 1
    for (let t = 0; t <= ticks; t++) {
      const price = minP + ((maxP - minP) * t) / ticks
      const y = snapLine(yOf(price))
      ctx.beginPath()
      ctx.moveTo(pad.left, y)
      ctx.lineTo(w - pad.right, y)
      ctx.stroke()
      ctx.fillText(price.toFixed(2), w - pad.right + 6, y + 4)
    }

    // Prev-close & limit-up / limit-down reference lines for active minute bar
    if (isMinute) {
      const activeBar = bars[endIdx]
      if (activeBar?.prev_close != null && activeBar.prev_close >= minP && activeBar.prev_close <= maxP) {
        const py = snapLine(yOf(activeBar.prev_close))
        ctx.strokeStyle = p.prevClose
        ctx.lineWidth = 1
        ctx.setLineDash([4, 4])
        ctx.beginPath()
        ctx.moveTo(pad.left, py)
        ctx.lineTo(w - pad.right, py)
        ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = p.textMuted
        ctx.font = '10px Inter, sans-serif'
        ctx.fillText('昨收', pad.left + 4, py - 3)
      }
      if (!compact && activeBar?.limit_up != null && activeBar.limit_up >= minP && activeBar.limit_up <= maxP) {
        const uy = snapLine(yOf(activeBar.limit_up))
        ctx.strokeStyle = p.limitLine
        ctx.lineWidth = 1
        ctx.setLineDash([2, 3])
        ctx.beginPath()
        ctx.moveTo(pad.left, uy)
        ctx.lineTo(w - pad.right, uy)
        ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = p.bull
        ctx.font = '10px Inter, sans-serif'
        ctx.fillText(`涨停 ${activeBar.limit_up.toFixed(2)}`, pad.left + 4, uy - 3)
      }
      if (!compact && activeBar?.limit_down != null && activeBar.limit_down >= minP && activeBar.limit_down <= maxP) {
        const dy = snapLine(yOf(activeBar.limit_down))
        ctx.strokeStyle = p.limitDownLine
        ctx.lineWidth = 1
        ctx.setLineDash([2, 3])
        ctx.beginPath()
        ctx.moveTo(pad.left, dy)
        ctx.lineTo(w - pad.right, dy)
        ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = p.bear
        ctx.font = '10px Inter, sans-serif'
        ctx.fillText(`跌停 ${activeBar.limit_down.toFixed(2)}`, pad.left + 4, dy + 11)
      }
    }

    // BOLL channel
    if (indicators.boll) {
      const drawBollLine = (arr: Array<number | null>, color: string, dash: number[] = []) => {
        ctx.strokeStyle = color
        ctx.lineWidth = 1.2
        ctx.setLineDash(dash)
        ctx.beginPath()
        let started = false
        for (let i = startIdx; i <= endIdx; i++) {
          const val = arr[i]
          if (val == null) continue
          const x = xOf(i)
          const y = yOf(val)
          if (!started) {
            ctx.moveTo(x, y)
            started = true
          } else {
            ctx.lineTo(x, y)
          }
        }
        ctx.stroke()
        ctx.setLineDash([])
      }

      ctx.fillStyle = p.accentFill
      ctx.beginPath()
      let started = false
      for (let i = startIdx; i <= endIdx; i++) {
        const u = series.boll.upper[i]
        if (u == null) continue
        const x = xOf(i)
        const y = yOf(u)
        if (!started) {
          ctx.moveTo(x, y)
          started = true
        } else {
          ctx.lineTo(x, y)
        }
      }
      for (let i = endIdx; i >= startIdx; i--) {
        const l = series.boll.lower[i]
        if (l == null) continue
        ctx.lineTo(xOf(i), yOf(l))
      }
      ctx.closePath()
      ctx.fill()
      drawBollLine(series.boll.upper, p.bollBand, [3, 3])
      drawBollLine(series.boll.mid, p.bollMid)
      drawBollLine(series.boll.lower, p.bollBand, [3, 3])
    }

    // MA overlay lines drawn BEHIND candlesticks with lighter alpha for visual clarity
    if (indicators.ma) {
      const maDefs = compact
        ? [
            { arr: series.ma5, color: p.ma5 },
            { arr: series.ma20, color: p.ma20 },
          ]
        : [
            { arr: series.ma5, color: p.ma5 },
            { arr: series.ma10, color: p.ma10 },
            { arr: series.ma20, color: p.ma20 },
            { arr: series.ma60, color: p.ma60 },
          ]
      ctx.save()
      ctx.globalAlpha = 0.48
      for (const m of maDefs) {
        ctx.strokeStyle = m.color
        ctx.lineWidth = 1.05
        ctx.beginPath()
        let started = false
        for (let i = startIdx; i <= endIdx; i++) {
          const val = m.arr[i]
          if (val == null) continue
          const x = xOf(i)
          const y = yOf(val)
          if (!started) {
            ctx.moveTo(x, y)
            started = true
          } else {
            ctx.lineTo(x, y)
          }
        }
        ctx.stroke()
      }
      ctx.restore()
    }

    // Candlesticks ON TOP (razor-sharp solid high-contrast with clear spacing)
    const rawW = (plotW / totalSlots) * 0.60
    const candleW = Math.max(3, Math.min(15, snapInt(rawW)))
    const halfW = Math.floor(candleW / 2)
    for (let i = startIdx; i <= endIdx; i++) {
      const b = bars[i]
      if (!b) continue
      const cx = snapInt(xOf(i))
      const wx = snapLine(cx)
      const isUp = b.close >= b.open
      const color = isUp ? p.bull : p.bear
      ctx.strokeStyle = color
      ctx.fillStyle = color
      ctx.lineWidth = candleW >= 9 ? 1.4 : 1
      ctx.beginPath()
      ctx.moveTo(wx, snapInt(yOf(b.high)))
      ctx.lineTo(wx, snapInt(yOf(b.low)))
      ctx.stroke()

      const yTop = snapInt(yOf(Math.max(b.open, b.close)))
      const yBot = snapInt(yOf(Math.min(b.open, b.close)))
      const bodyH = Math.max(2, yBot - yTop)
      ctx.fillRect(cx - halfW, yTop, halfW * 2 + 1, bodyH)

      if (isMinute && b.hhmm === '15:00') {
        ctx.fillStyle = p.ma5
        ctx.font = 'bold 9px Inter, sans-serif'
        ctx.textAlign = 'center'
        ctx.fillText('收', cx, pad.top + plotH - 3)
        ctx.textAlign = 'left'
      }
    }

    // VWAP intraday average price line (resets cleanly per day_idx)
    if (indicators.vwap && isMinute) {
      ctx.strokeStyle = p.vwap
      ctx.lineWidth = 1.45
      ctx.setLineDash([5, 3])
      ctx.beginPath()
      let started = false
      let prevDay: number | null | undefined = undefined
      for (let i = startIdx; i <= endIdx; i++) {
        const val = series.vwap[i]
        const curDay = bars[i]?.day_idx
        if (val == null) {
          started = false
          continue
        }
        const x = xOf(i)
        const y = yOf(val)
        if (!started || (curDay != null && prevDay != null && curDay !== prevDay)) {
          ctx.moveTo(x, y)
          started = true
        } else {
          ctx.lineTo(x, y)
        }
        prevDay = curDay
      }
      ctx.stroke()
      ctx.setLineDash([])
    }

    // Draw horizontal guide lines & collect right-axis pills with collision avoidance
    interface AxisPill {
      y: number
      text: string
      bg: string
      font: string
    }
    const axisPills: AxisPill[] = []

    const latestBar = bars[endIdx]
    if (latestBar) {
      const lY = snapLine(Math.max(pad.top + 9, Math.min(pad.top + plotH - 9, yOf(latestBar.close))))
      const isUpBar = latestBar.close >= latestBar.open
      const pillColor = isUpBar ? p.bull : p.bear
      ctx.strokeStyle = pillColor
      ctx.lineWidth = 1
      ctx.setLineDash([2, 3])
      ctx.globalAlpha = 0.55
      ctx.beginPath()
      ctx.moveTo(pad.left, lY)
      ctx.lineTo(w - pad.right, lY)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.globalAlpha = 1
      axisPills.push({
        y: lY,
        text: latestBar.close.toFixed(2),
        bg: pillColor,
        font: 'bold 10px "JetBrains Mono", "IBM Plex Mono", monospace',
      })
    }

    if (shares > 0 && avgCost > 0) {
      const yC = snapLine(Math.max(pad.top + 9, Math.min(pad.top + plotH - 9, yOf(avgCost))))
      ctx.strokeStyle = p.costLine
      ctx.lineWidth = 1.4
      ctx.setLineDash([5, 4])
      ctx.beginPath()
      ctx.moveTo(pad.left, yC)
      ctx.lineTo(w - pad.right, yC)
      ctx.stroke()
      ctx.setLineDash([])
      const holdRetPct = ((currentClose - avgCost) / avgCost) * 100
      axisPills.push({
        y: yC,
        text: `成本 ${holdRetPct >= 0 ? '+' : ''}${holdRetPct.toFixed(1)}%`,
        bg: holdRetPct >= 0 ? p.bull : p.bear,
        font: 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace',
      })
    }

    if (shares > 0 && riskPlan?.stopLossPrice != null && riskPlan.stopLossPrice > 0) {
      const sl = riskPlan.stopLossPrice
      if (sl >= minP && sl <= maxP) {
        const yS = snapLine(yOf(sl))
        ctx.strokeStyle = p.slLine
        ctx.lineWidth = 1.3
        ctx.setLineDash([4, 3])
        ctx.beginPath()
        ctx.moveTo(pad.left, yS)
        ctx.lineTo(w - pad.right, yS)
        ctx.stroke()
        ctx.setLineDash([])
        axisPills.push({
          y: yS,
          text: `止损 ${sl.toFixed(1)}`,
          bg: p.slLine,
          font: 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace',
        })
      }
    }
    if (shares > 0 && riskPlan?.takeProfitPrice != null && riskPlan.takeProfitPrice > 0) {
      const tp = riskPlan.takeProfitPrice
      if (tp >= minP && tp <= maxP) {
        const yT = snapLine(yOf(tp))
        ctx.strokeStyle = p.tpLine
        ctx.lineWidth = 1.3
        ctx.setLineDash([4, 3])
        ctx.beginPath()
        ctx.moveTo(pad.left, yT)
        ctx.lineTo(w - pad.right, yT)
        ctx.stroke()
        ctx.setLineDash([])
        axisPills.push({
          y: yT,
          text: `止盈 ${tp.toFixed(1)}`,
          bg: p.tpLine,
          font: 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace',
        })
      }
    }

    // Active limit orders (horizontal dashed lines + left inline badge + right-axis pill)
    if (pendingOrders && pendingOrders.length > 0) {
      for (const ord of pendingOrders) {
        if (ord.limitPrice < minP || ord.limitPrice > maxP) continue
        const yO = snapLine(yOf(ord.limitPrice))
        const isBuyOrd = ord.side === 'BUY'
        const ordColor = isBuyOrd ? '#F43F5E' : '#10B981'
        ctx.strokeStyle = ordColor
        ctx.lineWidth = 1.3
        ctx.setLineDash([6, 3])
        ctx.beginPath()
        ctx.moveTo(pad.left, yO)
        ctx.lineTo(w - pad.right, yO)
        ctx.stroke()
        ctx.setLineDash([])

        const leftLabel = `${isBuyOrd ? '挂买' : '挂卖'} ${ord.shares}股 @ ${ord.limitPrice.toFixed(2)}`
        ctx.font = 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace'
        const tw = ctx.measureText(leftLabel).width
        ctx.fillStyle = ordColor
        ctx.fillRect(pad.left + 4, yO - 8, tw + 8, 15)
        ctx.fillStyle = '#FFFFFF'
        ctx.fillText(leftLabel, pad.left + 8, yO + 2.5)

        axisPills.push({
          y: yO,
          text: `${isBuyOrd ? '挂买' : '挂卖'} ${ord.limitPrice.toFixed(1)}`,
          bg: ordColor,
          font: 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace',
        })
      }
    }

    // Resolve vertical overlaps among right-axis pills
    axisPills.sort((a, b) => a.y - b.y)
    for (let i = 1; i < axisPills.length; i++) {
      if (axisPills[i].y < axisPills[i - 1].y + 19) {
        axisPills[i].y = Math.min(pad.top + plotH - 9, axisPills[i - 1].y + 19)
      }
    }
    for (const pill of axisPills) {
      ctx.fillStyle = pill.bg
      ctx.fillRect(w - pad.right + 1, pill.y - 8, 68, 17)
      ctx.fillStyle = '#FFFFFF'
      ctx.font = pill.font
      ctx.fillText(pill.text, w - pad.right + 5, pill.y + 3.5)
    }

    // Quant watch signal markers (strictly rendered only within visible 0..endIdx window)
    if (quantMarkers && quantMarkers.length > 0) {
      for (const m of quantMarkers) {
        const mappedIdx = range.mapTradeIdx
          ? range.mapTradeIdx(m.barIdx)
          : isWeekly
            ? Math.floor(m.barIdx / 5)
            : m.barIdx
        if (mappedIdx < startIdx || mappedIdx > endIdx) continue
        const b = bars[mappedIdx]
        if (!b) continue
        const x = xOf(mappedIdx)
        const isBuy = m.action === 'buy'
        const y = isBuy
          ? Math.min(pad.top + plotH - 6, yOf(b.low) + 25)
          : Math.max(pad.top + 8, yOf(b.high) - 25)
        ctx.fillStyle = isBuy ? p.bull : m.action === 'risk_warn' ? p.slLine : p.bear
        ctx.beginPath()
        if (isBuy) {
          ctx.moveTo(x, y - 5)
          ctx.lineTo(x - 4.5, y + 3)
          ctx.lineTo(x + 4.5, y + 3)
        } else {
          ctx.moveTo(x, y + 5)
          ctx.lineTo(x - 4.5, y - 3)
          ctx.lineTo(x + 4.5, y - 3)
        }
        ctx.closePath()
        ctx.fill()
        if (!compact) {
          ctx.font = 'bold 8px Inter, sans-serif'
          ctx.textAlign = 'center'
          ctx.fillText(isBuy ? 'Q买' : m.action === 'risk_warn' ? 'Q警' : 'Q卖', x, isBuy ? y + 11 : y - 5)
          ctx.textAlign = 'left'
        }
      }
    }

    // B / S trade markers
    trades.forEach((tr, tradePos) => {
      const mappedIdx = range.mapTradeIdx
        ? range.mapTradeIdx(tr.barIdx)
        : isWeekly
          ? Math.floor(tr.barIdx / 5)
          : tr.barIdx
      if (mappedIdx < startIdx || mappedIdx > endIdx) return
      const b = bars[mappedIdx]
      if (!b) return
      const x = xOf(mappedIdx)
      const isBuy = tr.side === 'BUY'
      const y = isBuy
        ? Math.min(pad.top + plotH - 10, yOf(b.low) + 12)
        : Math.max(pad.top + 10, yOf(b.high) - 12)
      const isHl = highlightedTradeIdx === tradePos
      const r = compact ? 6.5 : 8
      if (isHl) {
        ctx.strokeStyle = p.accent
        ctx.lineWidth = 2.5
        ctx.beginPath()
        ctx.arc(x, y, r + 3, 0, Math.PI * 2)
        ctx.stroke()
      }
      ctx.fillStyle = isBuy ? p.bull : tr.triggerType === 'stop_loss' || tr.triggerType === 'gap_stop' ? p.slLine : p.bear
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fill()
      ctx.fillStyle = '#FFFFFF'
      ctx.font = compact ? 'bold 8px Inter, sans-serif' : 'bold 10px Inter, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText(isBuy ? 'B' : 'S', x, y + 3)
      ctx.textAlign = 'left'
    })

    // X-axis relative bar labels (edge-safe clipping guard)
    ctx.fillStyle = p.text
    ctx.font = '10px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.textAlign = 'center'
    const minLabelGap = compact ? 92 : 96
    const approxLabels = Math.max(3, Math.floor(plotW / minLabelGap))
    const xStep = Math.max(1, Math.round((endIdx - startIdx + 1) / approxLabels))
    let lastRight = pad.left
    for (let i = startIdx; i <= endIdx; i += xStep) {
      const b = bars[i]
      let label = ''
      if (isMinute && b?.hhmm) {
        const dNum = (b.day_idx ?? 0) + 1
        label = `D${dNum} ${b.hhmm}`
      } else if (isDailyFromMinute) {
        const ctxN = range.contextCount ?? 0
        label = i < ctxN ? `背-${ctxN - i}` : `D${(b?.day_idx ?? i - ctxN) + 1}`
      } else if (isWeekly) {
        label = i < warmupEnd ? `预W-${warmupEnd - i}` : `W${i - warmupEnd + 1}`
      } else {
        label = i < warmupEnd ? `预-${warmupEnd - i}` : `D${i - warmupEnd + 1}`
      }
      const lx = xOf(i)
      const lw = ctx.measureText(label).width
      if (lx - lw / 2 < lastRight || lx + lw / 2 > w - pad.right) continue
      ctx.fillText(label, lx, h - 5)
      lastRight = lx + lw / 2 + 8
    }
    ctx.textAlign = 'left'

    // Full X+Y Crosshair & hover price pill
    if (hoverIdx != null && hoverIdx >= startIdx && hoverIdx <= endIdx) {
      const hx = snapLine(xOf(hoverIdx))
      ctx.strokeStyle = p.crosshair
      ctx.lineWidth = 1
      ctx.setLineDash([3, 3])
      ctx.beginPath()
      ctx.moveTo(hx, pad.top)
      ctx.lineTo(hx, pad.top + plotH)
      ctx.stroke()
      ctx.setLineDash([])
    }
    if (hoverY != null && hoverY >= pad.top && hoverY <= pad.top + plotH) {
      const hy = snapLine(hoverY)
      const hp = priceOfY(hoverY)
      ctx.strokeStyle = p.crosshair
      ctx.lineWidth = 1
      ctx.setLineDash([3, 3])
      ctx.beginPath()
      ctx.moveTo(pad.left, hy)
      ctx.lineTo(w - pad.right, hy)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = p.pillBg
      ctx.fillRect(w - pad.right + 1, hy - 8, 68, 16)
      ctx.fillStyle = p.pillText
      ctx.font = 'bold 10px "JetBrains Mono", "IBM Plex Mono", monospace'
      ctx.fillText(hp.toFixed(2), w - pad.right + 6, hy + 3.5)
    }
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return (
    <canvas
      ref={canvasRef}
      className={onPanDelta ? 'block h-full w-full cursor-grab select-none active:cursor-grabbing' : 'block h-full w-full cursor-crosshair select-none'}
      onWheel={(e) => {
        if (!onZoomDelta || !(e.ctrlKey || e.metaKey)) return
        e.preventDefault()
        onZoomDelta(e.deltaY > 0 ? 10 : -10)
      }}
      onMouseDown={(e) => {
        if (!onPanDelta) return
        dragRef.current = { active: true, lastX: e.clientX, accum: 0 }
      }}
      onMouseUp={() => {
        dragRef.current.active = false
      }}
      onDoubleClick={() => onResetView?.()}
      onMouseMove={(e) => {
        const rect = e.currentTarget.getBoundingClientRect()
        setHoverY(e.clientY - rect.top)
        onHoverIdx(computeHoverIndex(e, range))
        if (dragRef.current.active && onPanDelta) {
          const dx = e.clientX - dragRef.current.lastX
          dragRef.current.lastX = e.clientX
          dragRef.current.accum += dx
          const pxPerBar = Math.max(4, (rect.width - 82) / Math.max(1, range.totalSlots))
          if (Math.abs(dragRef.current.accum) >= pxPerBar) {
            const bars = Math.trunc(dragRef.current.accum / pxPerBar)
            dragRef.current.accum -= bars * pxPerBar
            onPanDelta(bars)
          }
        }
      }}
      onMouseLeave={() => {
        dragRef.current.active = false
        setHoverY(null)
        onHoverIdx(null)
      }}
    />
  )
}

interface SubCanvasProps {
  range: ChartWindowRange
  hoverIdx: number | null
  compact?: boolean
  watermark?: string
  onHoverIdx: (idx: number | null) => void
}

export function VolCanvas({ range, hoverIdx, compact = false, onHoverIdx }: SubCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = useChartThemeRefColors(theme === 'dark')

    const pad = { top: compact ? 6 : 8, right: 72, bottom: compact ? 6 : 8, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    const { startIdx, endIdx, totalSlots, series, isMinute } = range
    const bars = series.bars
    if (bars.length === 0 || endIdx < startIdx) return

    let maxV = 1
    for (let i = startIdx; i <= endIdx; i++) {
      if (bars[i]) maxV = Math.max(maxV, bars[i].volume)
    }

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (v: number) => pad.top + plotH - (v / maxV) * plotH
    const barW = Math.max(3, Math.min(14, snapInt((plotW / totalSlots) * 0.7)))
    const halfW = Math.floor(barW / 2)

    if (isMinute) {
      for (let i = Math.max(startIdx + 1, 1); i <= endIdx; i++) {
        if (bars[i]?.day_idx !== bars[i - 1]?.day_idx) {
          const dx = snapLine(pad.left + ((i - startIdx) / totalSlots) * plotW)
          ctx.strokeStyle = p.dayDivider
          ctx.setLineDash([3, 3])
          ctx.beginPath()
          ctx.moveTo(dx, pad.top)
          ctx.lineTo(dx, pad.top + plotH)
          ctx.stroke()
          ctx.setLineDash([])
        }
      }
    }

    for (let i = startIdx; i <= endIdx; i++) {
      const b = bars[i]
      if (!b) continue
      const cx = snapInt(xOf(i))
      const y = snapInt(yOf(b.volume))
      ctx.fillStyle = b.close >= b.open ? p.bullVol : p.bearVol
      ctx.fillRect(cx - halfW, y, halfW * 2 + 1, Math.max(1, snapInt(pad.top + plotH - y)))
    }

    ctx.strokeStyle = p.ma5
    ctx.lineWidth = 1.3
    ctx.beginPath()
    let started = false
    for (let i = startIdx; i <= endIdx; i++) {
      const v = series.volMa5[i]
      if (v == null) continue
      const x = xOf(i)
      const y = yOf(v)
      if (!started) {
        ctx.moveTo(x, y)
        started = true
      } else {
        ctx.lineTo(x, y)
      }
    }
    ctx.stroke()

    ctx.fillStyle = p.text
    ctx.font = '10px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillText('VOL', w - pad.right + 6, pad.top + 10)

    if (hoverIdx != null && hoverIdx >= startIdx && hoverIdx <= endIdx) {
      const hx = snapLine(xOf(hoverIdx))
      ctx.strokeStyle = p.crosshair
      ctx.setLineDash([3, 3])
      ctx.beginPath()
      ctx.moveTo(hx, pad.top)
      ctx.lineTo(hx, pad.top + plotH)
      ctx.stroke()
      ctx.setLineDash([])
    }
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return (
    <canvas
      ref={canvasRef}
      className="block h-full w-full cursor-crosshair"
      onMouseMove={(e) => onHoverIdx(computeHoverIndex(e, range))}
      onMouseLeave={() => onHoverIdx(null)}
    />
  )
}

export function MacdCanvas({ range, hoverIdx, compact = false, onHoverIdx }: SubCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = useChartThemeRefColors(theme === 'dark')

    const pad = { top: compact ? 7 : 10, right: 72, bottom: compact ? 6 : 10, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    const { startIdx, endIdx, totalSlots, series, isMinute } = range
    const { dif, dea, hist } = series.macd
    if (dif.length === 0 || endIdx < startIdx) return

    let maxAbs = 0.01
    for (let i = startIdx; i <= endIdx; i++) {
      maxAbs = Math.max(maxAbs, Math.abs(dif[i] ?? 0), Math.abs(dea[i] ?? 0), Math.abs(hist[i] ?? 0))
    }
    maxAbs *= 1.15

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (val: number) => pad.top + plotH / 2 - (val / maxAbs) * (plotH / 2)
    const zeroY = snapLine(yOf(0))

    if (isMinute) {
      for (let i = Math.max(startIdx + 1, 1); i <= endIdx; i++) {
        if (series.bars[i]?.day_idx !== series.bars[i - 1]?.day_idx) {
          const dx = snapLine(pad.left + ((i - startIdx) / totalSlots) * plotW)
          ctx.strokeStyle = p.dayDivider
          ctx.setLineDash([3, 3])
          ctx.beginPath()
          ctx.moveTo(dx, pad.top)
          ctx.lineTo(dx, pad.top + plotH)
          ctx.stroke()
          ctx.setLineDash([])
        }
      }
    }

    ctx.strokeStyle = p.border
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(pad.left, zeroY)
    ctx.lineTo(w - pad.right, zeroY)
    ctx.stroke()

    const barW = Math.max(2, Math.min(8, snapInt((plotW / totalSlots) * 0.48)))
    const halfW = Math.floor(barW / 2)
    for (let i = startIdx; i <= endIdx; i++) {
      const val = hist[i] ?? 0
      const cx = snapInt(xOf(i))
      const y = snapInt(yOf(val))
      ctx.fillStyle = val >= 0 ? p.bullVol : p.bearVol
      ctx.fillRect(cx - halfW, Math.min(zeroY, y), halfW * 2 + 1, Math.max(1, Math.abs(y - zeroY)))
    }

    const drawCurve = (arr: number[], color: string) => {
      ctx.strokeStyle = color
      ctx.lineWidth = 1.4
      ctx.beginPath()
      for (let i = startIdx; i <= endIdx; i++) {
        const x = xOf(i)
        const y = yOf(arr[i] ?? 0)
        if (i === startIdx) ctx.moveTo(x, y)
        else ctx.lineTo(x, y)
      }
      ctx.stroke()
    }
    drawCurve(dif, p.accent)
    drawCurve(dea, p.ma5)

    ctx.fillStyle = p.text
    ctx.font = '10px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillText('MACD', w - pad.right + 6, pad.top + 9)
    if (!compact) {
      ctx.fillText('0.00', w - pad.right + 6, zeroY + 3)
    }

    if (hoverIdx != null && hoverIdx >= startIdx && hoverIdx <= endIdx) {
      const hx = snapLine(xOf(hoverIdx))
      ctx.strokeStyle = p.crosshair
      ctx.setLineDash([3, 3])
      ctx.beginPath()
      ctx.moveTo(hx, pad.top)
      ctx.lineTo(hx, pad.top + plotH)
      ctx.stroke()
      ctx.setLineDash([])
    }
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return (
    <canvas
      ref={canvasRef}
      className="block h-full w-full cursor-crosshair"
      onMouseMove={(e) => onHoverIdx(computeHoverIndex(e, range))}
      onMouseLeave={() => onHoverIdx(null)}
    />
  )
}

export function ReviewEquityCanvas({
  points,
  roundStartCash,
}: {
  points: readonly EquityPoint[]
  roundStartCash: number
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = useChartThemeRefColors(theme === 'dark')

    const pad = { top: 16, right: 64, bottom: 22, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    if (points.length < 2) {
      ctx.fillStyle = p.text
      ctx.font = '12px Inter, sans-serif'
      ctx.fillText('推进 K 线后即可生成完整净值对比曲线', 16, h / 2)
      return
    }

    let minV = Infinity
    let maxV = -Infinity
    for (const pt of points) {
      minV = Math.min(minV, pt.equity, pt.bench)
      maxV = Math.max(maxV, pt.equity, pt.bench)
    }
    const span = Math.max(roundStartCash * 0.005, maxV - minV)
    minV -= span * 0.1
    maxV += span * 0.1

    const xOf = (idx: number) => pad.left + (idx / (points.length - 1)) * plotW
    const yOf = (v: number) => pad.top + ((maxV - v) / (maxV - minV)) * plotH

    const baseY = snapLine(yOf(roundStartCash))
    ctx.strokeStyle = p.border
    ctx.setLineDash([3, 3])
    ctx.beginPath()
    ctx.moveTo(pad.left, baseY)
    ctx.lineTo(w - pad.right, baseY)
    ctx.stroke()
    ctx.setLineDash([])

    ctx.strokeStyle = p.benchLine
    ctx.lineWidth = 1.8
    ctx.setLineDash([5, 4])
    ctx.beginPath()
    points.forEach((pt, i) => {
      const x = xOf(i)
      const y = yOf(pt.bench)
      if (i === 0) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
    })
    ctx.stroke()
    ctx.setLineDash([])

    ctx.strokeStyle = p.accent
    ctx.lineWidth = 2.4
    ctx.beginPath()
    points.forEach((pt, i) => {
      const x = xOf(i)
      const y = yOf(pt.equity)
      if (i === 0) ctx.moveTo(x, y)
      else ctx.lineTo(x, y)
    })
    ctx.stroke()

    const last = points[points.length - 1]
    const sRet = ((last.equity - roundStartCash) / roundStartCash) * 100
    const bRet = ((last.bench - roundStartCash) / roundStartCash) * 100
    let sY = yOf(last.equity) + 4
    let bY = yOf(last.bench) + 4
    if (Math.abs(sY - bY) < 12) {
      if (sY <= bY) {
        sY -= 6
        bY += 6
      } else {
        bY -= 6
        sY += 6
      }
    }
    ctx.font = '11px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillStyle = p.accent
    ctx.fillText(`${sRet >= 0 ? '+' : ''}${sRet.toFixed(1)}%`, w - pad.right + 6, sY)
    ctx.fillStyle = p.text
    ctx.fillText(`${bRet >= 0 ? '+' : ''}${bRet.toFixed(1)}%`, w - pad.right + 6, bY)
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return <canvas ref={canvasRef} className="block h-full w-full" />
}

export function CallAuctionMiniCanvas({
  scenario,
  tickIdx,
}: {
  scenario: CallAuctionScenario
  tickIdx: number
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const isDark = theme === 'dark'
    const p = useChartThemeRefColors(isDark)

    const pad = { top: 10, right: 58, bottom: 20, left: 54 }
    const plotW = Math.max(20, w - pad.left - pad.right)
    const totalPlotH = Math.max(40, h - pad.top - pad.bottom)
    const priceH = Math.floor(totalPlotH * 0.6)
    const volTop = pad.top + priceH
    const volH = Math.max(18, totalPlotH - priceH)

    ctx.fillStyle = p.canvasBg
    ctx.fillRect(0, 0, w, h)

    const ticks = scenario.ticks
    const safeIdx = Math.max(0, Math.min(tickIdx, ticks.length - 1))
    const lockIdx = Math.min(20, Math.max(1, Math.floor((ticks.length - 1) / 2)))
    const prevClose = scenario.prevClose

    // Symmetric Y-axis centered on prevClose (0.00%)
    let maxAbsDev = 0
    let maxMatched = 1
    let maxUnmatched = 1
    for (const tk of ticks) {
      maxAbsDev = Math.max(maxAbsDev, Math.abs(tk.price - prevClose))
      maxMatched = Math.max(maxMatched, tk.matchedLots)
      maxUnmatched = Math.max(maxUnmatched, tk.unmatchedLots)
    }
    const maxDev = Math.max(prevClose * 0.012, maxAbsDev * 1.3)
    const topP = prevClose + maxDev
    const botP = prevClose - maxDev
    const maxPct = (maxDev / prevClose) * 100

    const xOf = (i: number) => pad.left + (i / Math.max(1, ticks.length - 1)) * plotW
    const yOf = (val: number) => pad.top + ((topP - val) / (topP - botP)) * priceH

    // Subtle shaded cancelable zone (09:15-09:20)
    const lockX = snapLine(xOf(lockIdx))
    ctx.fillStyle = isDark ? 'rgba(148,163,184,0.055)' : 'rgba(100,116,139,0.06)'
    ctx.fillRect(pad.left, pad.top, Math.max(0, lockX - pad.left), totalPlotH)

    // Horizontal grid lines in price pane (top, 0%, bottom)
    const prevY = snapLine(yOf(prevClose))
    ctx.lineWidth = 1
    ctx.strokeStyle = isDark ? 'rgba(148,163,184,0.12)' : 'rgba(100,116,139,0.16)'
    ctx.beginPath()
    ctx.moveTo(pad.left, snapLine(pad.top))
    ctx.lineTo(w - pad.right, snapLine(pad.top))
    ctx.moveTo(pad.left, snapLine(volTop))
    ctx.lineTo(w - pad.right, snapLine(volTop))
    ctx.moveTo(pad.left, snapLine(pad.top + totalPlotH))
    ctx.lineTo(w - pad.right, snapLine(pad.top + totalPlotH))
    ctx.stroke()

    // Vertical grid lines (09:17:30, 09:20 highlight, 09:22:30)
    ctx.strokeStyle = isDark ? 'rgba(148,163,184,0.10)' : 'rgba(100,116,139,0.14)'
    ctx.setLineDash([2, 3])
    for (const gi of [10, 30]) {
      if (gi < ticks.length) {
        const gx = snapLine(xOf(gi))
        ctx.beginPath()
        ctx.moveTo(gx, pad.top)
        ctx.lineTo(gx, pad.top + totalPlotH)
        ctx.stroke()
      }
    }
    ctx.strokeStyle = isDark ? 'rgba(167,139,250,0.45)' : 'rgba(124,58,237,0.4)'
    ctx.setLineDash([4, 3])
    ctx.beginPath()
    ctx.moveTo(lockX, pad.top)
    ctx.lineTo(lockX, pad.top + totalPlotH)
    ctx.stroke()
    ctx.setLineDash([])

    // Prev-close 0.00% baseline
    ctx.strokeStyle = p.prevClose
    ctx.setLineDash([4, 3])
    ctx.beginPath()
    ctx.moveTo(pad.left, prevY)
    ctx.lineTo(w - pad.right, prevY)
    ctx.stroke()
    ctx.setLineDash([])

    // Left Y-axis price labels & Right Y-axis % labels
    const fontMono = '10px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.font = fontMono
    ctx.textAlign = 'right'
    ctx.fillStyle = p.bull
    ctx.fillText(topP.toFixed(2), pad.left - 6, pad.top + 9)
    ctx.fillStyle = p.textMuted
    ctx.fillText(prevClose.toFixed(2), pad.left - 6, prevY + 3)
    ctx.fillStyle = p.bear
    ctx.fillText(botP.toFixed(2), pad.left - 6, volTop - 4)

    ctx.textAlign = 'left'
    ctx.fillStyle = p.bull
    ctx.fillText(`+${maxPct.toFixed(2)}%`, w - pad.right + 6, pad.top + 9)
    ctx.fillStyle = p.bear
    ctx.fillText(`-${maxPct.toFixed(2)}%`, w - pad.right + 6, volTop - 4)

    // Volume pane: top-down hanging unmatched bars (未匹) + bottom-up matched bars (已匹)
    const stepW = plotW / Math.max(1, ticks.length - 1)
    const barW = Math.max(2, Math.min(6, Math.floor(stepW * 0.56)))
    const halfBar = Math.floor(barW / 2)
    const maxUnmatchH = Math.max(6, volH * 0.34)
    const maxMatchH = Math.max(8, volH * 0.58)

    for (let i = 0; i <= safeIdx; i++) {
      const tk = ticks[i]
      const bx = snapInt(xOf(i))
      // Top-down unmatched volume hanging from volTop
      const uh = Math.max(1, Math.round((tk.unmatchedLots / maxUnmatched) * maxUnmatchH))
      ctx.fillStyle = tk.unmatchedSide === 'buy' ? 'rgba(255,77,79,0.72)' : 'rgba(0,200,117,0.72)'
      ctx.fillRect(bx - halfBar, volTop + 1, barW, uh)

      // Bottom-up matched volume growing from bottom of volume pane
      const mh = Math.max(2, Math.round((tk.matchedLots / maxMatched) * maxMatchH))
      ctx.fillStyle = tk.price >= prevClose ? 'rgba(255,77,79,0.88)' : 'rgba(0,200,117,0.88)'
      ctx.fillRect(bx - halfBar, pad.top + totalPlotH - mh, barW, mh)
    }

    // Subtle inside-left volume labels
    ctx.font = '9px Inter, sans-serif'
    ctx.fillStyle = p.textMuted
    ctx.fillText('未匹', pad.left + 4, volTop + 11)
    ctx.fillText('已匹', pad.left + 4, pad.top + totalPlotH - 4)

    // Stepped white/silver price line with beaded tick dots (Tonghuashun/TDX call-auction style)
    const lineColor = isDark ? '#EEF2F7' : '#1E293B'
    ctx.strokeStyle = lineColor
    ctx.lineWidth = 1.6
    ctx.beginPath()
    for (let i = 0; i <= safeIdx; i++) {
      const x = xOf(i)
      const y = yOf(ticks[i].price)
      if (i === 0) {
        ctx.moveTo(x, y)
      } else {
        const prevTickY = yOf(ticks[i - 1].price)
        ctx.lineTo(x, prevTickY)
        ctx.lineTo(x, y)
      }
    }
    ctx.stroke()

    ctx.fillStyle = lineColor
    for (let i = 0; i <= safeIdx; i++) {
      ctx.beginPath()
      ctx.arc(xOf(i), yOf(ticks[i].price), 1.6, 0, Math.PI * 2)
      ctx.fill()
    }

    // Active tick highlight dot
    const act = ticks[safeIdx]
    const ax = xOf(safeIdx)
    const ay = yOf(act.price)
    const actColor = act.price >= prevClose ? p.bull : p.bear
    ctx.fillStyle = actColor
    ctx.beginPath()
    ctx.arc(ax, ay, 3.8, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = p.canvasBg
    ctx.lineWidth = 1.2
    ctx.stroke()

    // Right-axis 0.00% vs active price pill with collision avoidance
    let activePillY = Math.max(pad.top + 8, Math.min(volTop - 9, ay))
    if (Math.abs(activePillY - prevY) < 16) {
      activePillY = ay >= prevY ? Math.min(volTop - 9, prevY + 15) : Math.max(pad.top + 8, prevY - 15)
    }
    ctx.font = fontMono
    ctx.fillStyle = p.textMuted
    ctx.fillText('0.00%', w - pad.right + 6, prevY + 3)

    ctx.fillStyle = actColor
    ctx.fillRect(w - pad.right + 2, activePillY - 8, 53, 15)
    ctx.fillStyle = '#FFFFFF'
    ctx.font = 'bold 9px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillText(`${act.pct >= 0 ? '+' : ''}${act.pct.toFixed(2)}%`, w - pad.right + 5, activePillY + 3)

    // X-axis key stamps (edge-safe inside left/right margins)
    ctx.fillStyle = p.textMuted
    ctx.font = '9.5px "JetBrains Mono", monospace'
    ctx.textAlign = 'center'
    const labelIndices =
      ticks.length >= 41
        ? [0, 10, 20, 30, 40]
        : [0, Math.floor((ticks.length - 1) / 2), ticks.length - 1]
    for (const i of labelIndices) {
      const tk = ticks[i]
      if (!tk) continue
      const lx = xOf(i)
      ctx.fillText(tk.hhmm, lx, h - 5)
    }
    ctx.textAlign = 'left'
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return <canvas ref={canvasRef} className="block h-full w-full" />
}
