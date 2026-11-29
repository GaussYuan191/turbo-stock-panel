import { useEffect, useRef } from 'react'
import { useChartTheme, useTheme } from '@/lib/theme'
import type { IndicatorConfig } from './api'
import type {
  ComputedSeries,
  EquityPoint,
  TradeRecord,
  WeeklyComputedSeries,
} from './indicators'

export interface ChartWindowRange {
  startIdx: number
  endIdx: number
  totalSlots: number
  warmupEnd: number
  isWeekly: boolean
  series: ComputedSeries | WeeklyComputedSeries
}

export function getChartWindowRange(
  series: ComputedSeries | WeeklyComputedSeries,
  endIdx: number,
  warmupEnd: number,
  isWeekly: boolean,
): ChartWindowRange {
  const lookback = isWeekly ? 32 : 55
  const startIdx = Math.max(0, warmupEnd - lookback)
  const visibleSlots = isWeekly ? 44 : 115
  const totalSlots = Math.max(endIdx - startIdx + 1, visibleSlots)
  return { startIdx, endIdx, totalSlots, warmupEnd, isWeekly, series }
}

function resolvePalette(isDark: boolean) {
  const chart = useChartThemeRefColors(isDark)
  return chart
}

function useChartThemeRefColors(isDark: boolean) {
  // Exact TSP design tokens (index.css §6.0)
  return isDark
    ? {
        surface: '#18181B',
        elevated: '#212126',
        border: '#353539',
        grid: 'rgba(255,255,255,0.06)',
        text: '#A1A1AA',
        textStrong: '#E4E4E7',
        crosshair: 'rgba(255,255,255,0.28)',
        warmupWash: 'rgba(255,255,255,0.025)',
        warmupDivider: '#52525B',
        accent: '#3B82F6',
        accentFill: 'rgba(59,130,246,0.09)',
        bull: '#F04438',
        bullVol: 'rgba(240,68,56,0.68)',
        bear: '#12B76A',
        bearVol: 'rgba(18,183,106,0.68)',
        ma5: '#F59E0B',
        ma10: '#A78BFA',
        ma20: '#3B82F6',
        ma60: '#14B8A6',
        bollMid: '#3B82F6',
        bollBand: '#60A5FA',
        costLine: '#14B8A6',
        benchLine: '#71717A',
      }
    : {
        surface: '#FFFFFF',
        elevated: '#F4F4F5',
        border: '#E4E4E7',
        grid: 'rgba(0,0,0,0.06)',
        text: '#71717A',
        textStrong: '#27272A',
        crosshair: 'rgba(0,0,0,0.28)',
        warmupWash: 'rgba(15,23,42,0.03)',
        warmupDivider: '#CBD5E1',
        accent: '#2563EB',
        accentFill: 'rgba(59,130,246,0.07)',
        bull: '#DC2626',
        bullVol: 'rgba(220,38,38,0.68)',
        bear: '#059669',
        bearVol: 'rgba(5,150,105,0.68)',
        ma5: '#F59E0B',
        ma10: '#8B5CF6',
        ma20: '#2563EB',
        ma60: '#0F766E',
        bollMid: '#2563EB',
        bollBand: '#60A5FA',
        costLine: '#0F766E',
        benchLine: '#64748B',
      }
}

function prepCanvas(canvas: HTMLCanvasElement) {
  const rect = canvas.getBoundingClientRect()
  const dpr = window.devicePixelRatio || 1
  const w = Math.max(1, Math.round(rect.width))
  const h = Math.max(1, Math.round(rect.height))
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr)
    canvas.height = Math.round(h * dpr)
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
  const padRight = 64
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
  useEffect(() => {
    const el = canvasRef.current
    if (!el) return
    draw()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => draw())
    observer.observe(el)
    return () => observer.disconnect()
  }, [canvasRef, draw])
}

interface MainCanvasProps {
  range: ChartWindowRange
  indicators: IndicatorConfig
  shares: number
  avgCost: number
  currentClose: number
  trades: readonly TradeRecord[]
  hoverIdx: number | null
  onHoverIdx: (idx: number | null) => void
}

export function MainKlineCanvas({
  range,
  indicators,
  shares,
  avgCost,
  currentClose,
  trades,
  hoverIdx,
  onHoverIdx,
}: MainCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = resolvePalette(theme === 'dark')

    const pad = { top: 14, right: 64, bottom: 24, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    const { startIdx, endIdx, totalSlots, warmupEnd, isWeekly, series } = range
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
      if (indicators.boll) {
        const u = series.boll.upper[i]
        const l = series.boll.lower[i]
        if (u != null) maxP = Math.max(maxP, u)
        if (l != null) minP = Math.min(minP, l)
      }
    }
    if (!Number.isFinite(minP) || !Number.isFinite(maxP)) return
    const span = Math.max(0.5, maxP - minP)
    minP -= span * 0.08
    maxP += span * 0.08

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (val: number) => pad.top + ((maxP - val) / (maxP - minP)) * plotH

    // Warmup background wash + blind-box start divider
    if (warmupEnd > startIdx) {
      const splitX = pad.left + ((warmupEnd - startIdx) / totalSlots) * plotW
      ctx.fillStyle = p.warmupWash
      ctx.fillRect(pad.left, pad.top, Math.max(0, splitX - pad.left), plotH)
      ctx.strokeStyle = p.warmupDivider
      ctx.lineWidth = 1
      ctx.setLineDash([4, 4])
      ctx.beginPath()
      ctx.moveTo(splitX, pad.top)
      ctx.lineTo(splitX, pad.top + plotH)
      ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = p.text
      ctx.font = '10px Inter, sans-serif'
      ctx.fillText('盲盒起点 →', splitX + 6, pad.top + 12)
    }

    // Horizontal price grid + axis labels
    ctx.font = '11px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillStyle = p.text
    ctx.strokeStyle = p.grid
    ctx.lineWidth = 1
    for (let t = 0; t <= 4; t++) {
      const price = minP + ((maxP - minP) * t) / 4
      const y = yOf(price)
      ctx.beginPath()
      ctx.moveTo(pad.left, y)
      ctx.lineTo(w - pad.right, y)
      ctx.stroke()
      ctx.fillText(price.toFixed(2), w - pad.right + 6, y + 4)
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

    // Candlesticks (A-share red-up hollow / green-down solid)
    const candleW = Math.max(3, Math.min(12, (plotW / totalSlots) * 0.65))
    for (let i = startIdx; i <= endIdx; i++) {
      const b = bars[i]
      if (!b) continue
      const x = xOf(i)
      const isUp = b.close >= b.open
      const color = isUp ? p.bull : p.bear
      ctx.strokeStyle = color
      ctx.fillStyle = color
      ctx.lineWidth = 1.2
      ctx.beginPath()
      ctx.moveTo(x, yOf(b.high))
      ctx.lineTo(x, yOf(b.low))
      ctx.stroke()
      const yTop = yOf(Math.max(b.open, b.close))
      const yBot = yOf(Math.min(b.open, b.close))
      const bodyH = Math.max(1.5, yBot - yTop)
      if (isUp) {
        ctx.fillStyle = p.surface
        ctx.fillRect(x - candleW / 2, yTop, candleW, bodyH)
        ctx.strokeRect(x - candleW / 2, yTop, candleW, bodyH)
      } else {
        ctx.fillRect(x - candleW / 2, yTop, candleW, bodyH)
      }
    }

    // MA overlay lines
    if (indicators.ma) {
      const maDefs = [
        { arr: series.ma5, color: p.ma5 },
        { arr: series.ma10, color: p.ma10 },
        { arr: series.ma20, color: p.ma20 },
        { arr: series.ma60, color: p.ma60 },
      ]
      for (const m of maDefs) {
        ctx.strokeStyle = m.color
        ctx.lineWidth = 1.4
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
    }

    // Avg cost line & floating PnL badge
    if (shares > 0 && avgCost > 0) {
      const yC = Math.max(pad.top + 10, Math.min(pad.top + plotH - 10, yOf(avgCost)))
      ctx.strokeStyle = p.costLine
      ctx.lineWidth = 1.4
      ctx.setLineDash([5, 4])
      ctx.beginPath()
      ctx.moveTo(pad.left, yC)
      ctx.lineTo(w - pad.right, yC)
      ctx.stroke()
      ctx.setLineDash([])
      const holdRetPct = ((currentClose - avgCost) / avgCost) * 100
      const holdTag = `${holdRetPct >= 0 ? '+' : ''}${holdRetPct.toFixed(1)}%`
      ctx.fillStyle = holdRetPct >= 0 ? p.bull : p.bear
      ctx.fillRect(w - pad.right + 2, yC - 9, 58, 18)
      ctx.fillStyle = '#FFFFFF'
      ctx.font = '10px "JetBrains Mono", "IBM Plex Mono", monospace'
      ctx.fillText(holdTag, w - pad.right + 6, yC + 3)
    }

    // B / S trade markers
    for (const tr of trades) {
      const mappedIdx = isWeekly ? Math.floor(tr.barIdx / 5) : tr.barIdx
      if (mappedIdx < startIdx || mappedIdx > endIdx) continue
      const b = bars[mappedIdx]
      if (!b) continue
      const x = xOf(mappedIdx)
      const isBuy = tr.side === 'BUY'
      const y = isBuy
        ? Math.min(pad.top + plotH - 12, yOf(b.low) + 14)
        : Math.max(pad.top + 12, yOf(b.high) - 14)
      ctx.fillStyle = isBuy ? p.bull : p.bear
      ctx.beginPath()
      ctx.arc(x, y, 8, 0, Math.PI * 2)
      ctx.fill()
      ctx.fillStyle = '#FFFFFF'
      ctx.font = 'bold 10px Inter, sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText(isBuy ? 'B' : 'S', x, y + 3.5)
      ctx.textAlign = 'left'
    }

    // X-axis relative bar labels
    ctx.fillStyle = p.text
    ctx.font = '11px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.textAlign = 'center'
    const xStep = isWeekly ? 6 : 10
    for (let i = startIdx; i <= endIdx; i += xStep) {
      const label = isWeekly
        ? i < warmupEnd
          ? `预W-${warmupEnd - i}`
          : `W${i - warmupEnd + 1}`
        : i < warmupEnd
          ? `预-${warmupEnd - i}`
          : `D${i - warmupEnd + 1}`
      ctx.fillText(label, xOf(i), h - 6)
    }
    ctx.textAlign = 'left'

    // Crosshair
    if (hoverIdx != null && hoverIdx >= startIdx && hoverIdx <= endIdx) {
      const hx = xOf(hoverIdx)
      ctx.strokeStyle = p.crosshair
      ctx.lineWidth = 1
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

interface SubCanvasProps {
  range: ChartWindowRange
  hoverIdx: number | null
  onHoverIdx: (idx: number | null) => void
}

export function VolCanvas({ range, hoverIdx, onHoverIdx }: SubCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = resolvePalette(theme === 'dark')

    const pad = { top: 10, right: 64, bottom: 8, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    const { startIdx, endIdx, totalSlots, series } = range
    const bars = series.bars
    if (bars.length === 0 || endIdx < startIdx) return

    let maxV = 1
    for (let i = startIdx; i <= endIdx; i++) {
      if (bars[i]) maxV = Math.max(maxV, bars[i].volume)
    }

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (v: number) => pad.top + plotH - (v / maxV) * plotH
    const barW = Math.max(3, Math.min(12, (plotW / totalSlots) * 0.65))

    for (let i = startIdx; i <= endIdx; i++) {
      const b = bars[i]
      if (!b) continue
      const x = xOf(i)
      const y = yOf(b.volume)
      ctx.fillStyle = b.close >= b.open ? p.bullVol : p.bearVol
      ctx.fillRect(x - barW / 2, y, barW, pad.top + plotH - y)
    }

    ctx.strokeStyle = p.ma5
    ctx.lineWidth = 1.2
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
      const hx = xOf(hoverIdx)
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

export function MacdCanvas({ range, hoverIdx, onHoverIdx }: SubCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const theme = useTheme()
  useChartTheme()

  const draw = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const prep = prepCanvas(canvas)
    if (!prep) return
    const { ctx, w, h } = prep
    const p = resolvePalette(theme === 'dark')

    const pad = { top: 12, right: 64, bottom: 10, left: 10 }
    const plotW = Math.max(10, w - pad.left - pad.right)
    const plotH = Math.max(10, h - pad.top - pad.bottom)
    ctx.clearRect(0, 0, w, h)

    const { startIdx, endIdx, totalSlots, series } = range
    const { dif, dea, hist } = series.macd
    if (dif.length === 0 || endIdx < startIdx) return

    let maxAbs = 0.01
    for (let i = startIdx; i <= endIdx; i++) {
      maxAbs = Math.max(maxAbs, Math.abs(dif[i] ?? 0), Math.abs(dea[i] ?? 0), Math.abs(hist[i] ?? 0))
    }
    maxAbs *= 1.15

    const xOf = (i: number) => pad.left + ((i - startIdx + 0.5) / totalSlots) * plotW
    const yOf = (val: number) => pad.top + plotH / 2 - (val / maxAbs) * (plotH / 2)
    const zeroY = yOf(0)

    ctx.strokeStyle = p.border
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(pad.left, zeroY)
    ctx.lineTo(w - pad.right, zeroY)
    ctx.stroke()

    const barW = Math.max(2, Math.min(8, (plotW / totalSlots) * 0.45))
    for (let i = startIdx; i <= endIdx; i++) {
      const val = hist[i] ?? 0
      const x = xOf(i)
      const y = yOf(val)
      ctx.fillStyle = val >= 0 ? p.bullVol : p.bearVol
      ctx.fillRect(x - barW / 2, Math.min(zeroY, y), barW, Math.max(1, Math.abs(y - zeroY)))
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
    ctx.fillText('MACD', w - pad.right + 6, pad.top + 10)
    ctx.fillText('0.00', w - pad.right + 6, zeroY + 3)

    if (hoverIdx != null && hoverIdx >= startIdx && hoverIdx <= endIdx) {
      const hx = xOf(hoverIdx)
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
    const p = resolvePalette(theme === 'dark')

    const pad = { top: 16, right: 60, bottom: 22, left: 10 }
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

    const baseY = yOf(roundStartCash)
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
    ctx.font = '11px "JetBrains Mono", "IBM Plex Mono", monospace'
    ctx.fillStyle = p.accent
    ctx.fillText(`${sRet >= 0 ? '+' : ''}${sRet.toFixed(1)}%`, w - pad.right + 6, yOf(last.equity) + 4)
    ctx.fillStyle = p.text
    ctx.fillText(`${bRet >= 0 ? '+' : ''}${bRet.toFixed(1)}%`, w - pad.right + 6, yOf(last.bench) + 4)
  }

  useCanvasResizeRedraw(canvasRef, draw)

  return <canvas ref={canvasRef} className="block h-full w-full" />
}
