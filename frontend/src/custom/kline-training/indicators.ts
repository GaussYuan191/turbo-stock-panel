import type { TrainingBar, TrainingSessionRecord } from './api'

export interface WeeklyTrainingBar extends TrainingBar {
  startBarIdx: number
  endBarIdx: number
  daysCount: number
}

export interface AggregatedTrainingBar extends TrainingBar {
  startBarIdx: number
  endBarIdx: number
  barsCount: number
}

export interface LiveDailyTrainingBar extends TrainingBar {
  isContext: boolean
  startBarIdx: number
  endBarIdx: number
  barsCount: number
}

export interface BollSeries {
  mid: Array<number | null>
  upper: Array<number | null>
  lower: Array<number | null>
}

export interface MacdSeries {
  dif: number[]
  dea: number[]
  hist: number[]
}

export interface ComputedSeries {
  bars: TrainingBar[]
  ma5: Array<number | null>
  ma10: Array<number | null>
  ma20: Array<number | null>
  ma60: Array<number | null>
  boll: BollSeries
  macd: MacdSeries
  volMa5: Array<number | null>
  volMa10: Array<number | null>
  vwap: Array<number | null>
  atr14: Array<number | null>
  orbHigh: Array<number | null>
  orbLow: Array<number | null>
}

export interface WeeklyComputedSeries extends Omit<ComputedSeries, 'bars'> {
  bars: WeeklyTrainingBar[]
}

export interface AggregatedComputedSeries extends Omit<ComputedSeries, 'bars'> {
  bars: AggregatedTrainingBar[]
}

export interface LiveDailyComputedSeries extends Omit<ComputedSeries, 'bars'> {
  bars: LiveDailyTrainingBar[]
  contextCount: number
}

export type SignalTone = 'bull' | 'bear' | 'warn' | 'accent' | 'neutral'

export interface SignalSummaryItem {
  label: string
  text: string
  tone: SignalTone
}

export interface SessionStats {
  avgRet: number
  avgBench: number
  avgAlpha: number
  beatCount: number
  maxDD: number
  currentEquity: number
  cumRet: number
  isCompleted: boolean
  totalFees: number
  avgPayoff: number | null
  avgExpectancy: number | null
  avgMae: number | null
  avgMfe: number | null
}

export interface EquityPoint {
  idx: number
  equity: number
  bench: number
  basePrice: number
}

export function calcSMA(values: readonly number[], period: number): Array<number | null> {
  const out: Array<number | null> = new Array(values.length).fill(null)
  let sum = 0
  for (let i = 0; i < values.length; i++) {
    sum += values[i]
    if (i >= period) sum -= values[i - period]
    if (i >= period - 1) out[i] = sum / period
  }
  return out
}

export function calcEMA(values: readonly number[], period: number): number[] {
  if (values.length === 0) return []
  const out: number[] = new Array(values.length)
  const k = 2 / (period + 1)
  let prev = values[0]
  out[0] = prev
  for (let i = 1; i < values.length; i++) {
    prev = values[i] * k + prev * (1 - k)
    out[i] = prev
  }
  return out
}

export function calcBOLL(closes: readonly number[], period = 20, mult = 2): BollSeries {
  const mid = calcSMA(closes, period)
  const upper: Array<number | null> = new Array(closes.length).fill(null)
  const lower: Array<number | null> = new Array(closes.length).fill(null)
  for (let i = period - 1; i < closes.length; i++) {
    const m = mid[i]
    if (m == null) continue
    let sq = 0
    for (let j = i - period + 1; j <= i; j++) {
      const d = closes[j] - m
      sq += d * d
    }
    const sd = Math.sqrt(sq / period)
    upper[i] = m + mult * sd
    lower[i] = m - mult * sd
  }
  return { mid, upper, lower }
}

export function calcMACD(closes: readonly number[]): MacdSeries {
  if (closes.length === 0) return { dif: [], dea: [], hist: [] }
  const ema12 = calcEMA(closes, 12)
  const ema26 = calcEMA(closes, 26)
  const dif = closes.map((_, i) => ema12[i] - ema26[i])
  const dea = calcEMA(dif, 9)
  const hist = dif.map((d, i) => (d - dea[i]) * 2)
  return { dif, dea, hist }
}

/**
 * Intraday VWAP resetting automatically whenever day_idx changes.
 */
export function calcVWAP(bars: readonly TrainingBar[]): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  let cumPV = 0
  let cumV = 0
  let lastDay: number | null | undefined = undefined

  for (let i = 0; i < bars.length; i++) {
    const b = bars[i]
    if (b.day_idx != null && b.day_idx !== lastDay) {
      cumPV = 0
      cumV = 0
      lastDay = b.day_idx
    }
    const typical = (b.high + b.low + b.close) / 3
    const v = Math.max(0, b.volume)
    cumPV += typical * v
    cumV += v
    out[i] = cumV > 0 ? cumPV / cumV : b.close
  }
  return out
}

export function calcATR(bars: readonly TrainingBar[], period = 14): Array<number | null> {
  const out: Array<number | null> = new Array(bars.length).fill(null)
  if (bars.length === 0) return out
  const trs: number[] = []
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i]
    if (i === 0) {
      trs.push(b.high - b.low)
    } else {
      const prevC = bars[i - 1].close
      trs.push(Math.max(b.high - b.low, Math.abs(b.high - prevC), Math.abs(b.low - prevC)))
    }
  }
  let sum = 0
  for (let i = 0; i < trs.length; i++) {
    sum += trs[i]
    if (i >= period) sum -= trs[i - period]
    if (i >= period - 1) out[i] = sum / period
  }
  return out
}

/**
 * Opening 30-minute range breakout (09:30–10:00) per trading day.
 */
export function calcORB(
  bars: readonly TrainingBar[],
): { orbHigh: Array<number | null>; orbLow: Array<number | null> } {
  const orbHigh: Array<number | null> = new Array(bars.length).fill(null)
  const orbLow: Array<number | null> = new Array(bars.length).fill(null)
  let currentDay: number | null | undefined = undefined
  let hi = -Infinity
  let lo = Infinity
  let hasOrb = false

  for (let i = 0; i < bars.length; i++) {
    const b = bars[i]
    if (b.day_idx == null || !b.hhmm) continue
    if (b.day_idx !== currentDay) {
      currentDay = b.day_idx
      hi = -Infinity
      lo = Infinity
      hasOrb = false
    }
    if (b.hhmm <= '10:00') {
      hi = Math.max(hi, b.high)
      lo = Math.min(lo, b.low)
      hasOrb = true
    }
    if (hasOrb) {
      orbHigh[i] = hi
      orbLow[i] = lo
    }
  }
  return { orbHigh, orbLow }
}

function buildIndicators(bars: TrainingBar[]): Omit<ComputedSeries, 'bars'> {
  const closes = bars.map((b) => b.close)
  const vols = bars.map((b) => b.volume)
  const { orbHigh, orbLow } = calcORB(bars)
  return {
    ma5: calcSMA(closes, 5),
    ma10: calcSMA(closes, 10),
    ma20: calcSMA(closes, 20),
    ma60: calcSMA(closes, 60),
    boll: calcBOLL(closes, 20, 2),
    macd: calcMACD(closes),
    volMa5: calcSMA(vols, 5),
    volMa10: calcSMA(vols, 10),
    vwap: calcVWAP(bars),
    atr14: calcATR(bars, 14),
    orbHigh,
    orbLow,
  }
}

export function getNormalizationFactor(
  rawBars: readonly TrainingBar[],
  warmupEnd: number,
  normalizePrice: boolean,
): number {
  if (!normalizePrice || rawBars.length === 0) return 1
  const anchorIdx = Math.min(Math.max(0, warmupEnd), rawBars.length - 1)
  const baseClose = rawBars[anchorIdx].close
  return baseClose > 0 ? 100 / baseClose : 1
}

export function scaleBar(b: TrainingBar, factor: number): TrainingBar {
  return {
    open: b.open * factor,
    high: b.high * factor,
    low: b.low * factor,
    close: b.close * factor,
    volume: b.volume,
    day_idx: b.day_idx,
    hhmm: b.hhmm,
    prev_close: b.prev_close != null ? b.prev_close * factor : b.prev_close,
    limit_up: b.limit_up != null ? b.limit_up * factor : b.limit_up,
    limit_down: b.limit_down != null ? b.limit_down * factor : b.limit_down,
  }
}

export function normalizeContextBars(
  contextBars: readonly TrainingBar[],
  factor: number,
): TrainingBar[] {
  return contextBars.map((b) => scaleBar(b, factor))
}

export function computeDailySeries(
  rawBars: readonly TrainingBar[],
  warmupEnd: number,
  normalizePrice: boolean,
): ComputedSeries {
  if (rawBars.length === 0) {
    return {
      bars: [],
      ma5: [],
      ma10: [],
      ma20: [],
      ma60: [],
      boll: { mid: [], upper: [], lower: [] },
      macd: { dif: [], dea: [], hist: [] },
      volMa5: [],
      volMa10: [],
      vwap: [],
      atr14: [],
      orbHigh: [],
      orbLow: [],
    }
  }
  const factor = getNormalizationFactor(rawBars, warmupEnd, normalizePrice)
  const bars = rawBars.map((b) => scaleBar(b, factor))
  return {
    bars,
    ...buildIndicators(bars),
  }
}

/**
 * Strictly aggregate daily bars 0..currentIdx into 5-day synthetic weeks.
 * Never reads beyond currentIdx so weekly indicators have zero look-ahead bias.
 */
export function buildWeeklySeries(
  dailyBars: readonly TrainingBar[],
  currentIdx: number,
): WeeklyComputedSeries {
  const limit = Math.min(currentIdx, dailyBars.length - 1)
  const weeklyBars: WeeklyTrainingBar[] = []
  for (let i = 0; i <= limit; i++) {
    const wkIdx = Math.floor(i / 5)
    const b = dailyBars[i]
    const existing = weeklyBars[wkIdx]
    if (!existing) {
      weeklyBars[wkIdx] = {
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
        startBarIdx: i,
        endBarIdx: i,
        daysCount: 1,
      }
    } else {
      existing.high = Math.max(existing.high, b.high)
      existing.low = Math.min(existing.low, b.low)
      existing.close = b.close
      existing.volume += b.volume
      existing.endBarIdx = i
      existing.daysCount += 1
    }
  }
  return {
    bars: weeklyBars,
    ...buildIndicators(weeklyBars),
  }
}

function hhmmBucketEnd(hhmm: string, targetMinutes: number): string | null {
  const hh = Number(hhmm.slice(0, 2))
  const mm = Number(hhmm.slice(3, 5))
  if (!Number.isFinite(hh) || !Number.isFinite(mm)) return null
  const clock = hh * 60 + mm
  let sStart = -1
  if (clock >= 9 * 60 + 30 && clock <= 11 * 60 + 30) {
    sStart = 9 * 60 + 30
  } else if (clock >= 13 * 60 && clock <= 15 * 60) {
    sStart = 13 * 60
  } else {
    return null
  }
  const elapsed = Math.max(1, clock - sStart)
  const endMin = sStart + Math.ceil(elapsed / targetMinutes) * targetMinutes
  const outH = Math.floor(endMin / 60)
  const outM = endMin % 60
  return `${String(outH).padStart(2, '0')}:${String(outM).padStart(2, '0')}`
}

/**
 * Strictly aggregate minute bars 0..currentIdx into a higher minute timeframe.
 * Zero look-ahead bias: never reads past currentIdx.
 */
export function buildAggregatedMinuteSeries(
  baseBars: readonly TrainingBar[],
  currentIdx: number,
  targetMinutes: number,
): AggregatedComputedSeries {
  const limit = Math.min(currentIdx, baseBars.length - 1)
  const out: AggregatedTrainingBar[] = []
  const keyToPos = new Map<string, number>()

  for (let i = 0; i <= limit; i++) {
    const b = baseBars[i]
    const dayIdx = b.day_idx ?? 0
    const endHhmm = b.hhmm ? hhmmBucketEnd(b.hhmm, targetMinutes) : null
    if (!endHhmm) continue
    const key = `${dayIdx}|${endHhmm}`
    const pos = keyToPos.get(key)
    if (pos == null) {
      keyToPos.set(key, out.length)
      out.push({
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
        day_idx: dayIdx,
        hhmm: endHhmm,
        prev_close: b.prev_close,
        limit_up: b.limit_up,
        limit_down: b.limit_down,
        startBarIdx: i,
        endBarIdx: i,
        barsCount: 1,
      })
    } else {
      const target = out[pos]
      target.high = Math.max(target.high, b.high)
      target.low = Math.min(target.low, b.low)
      target.close = b.close
      target.volume += b.volume
      target.endBarIdx = i
      target.barsCount += 1
    }
  }

  return {
    bars: out,
    ...buildIndicators(out),
  }
}

/**
 * Build a zero-look-ahead daily K-line series combining pre-window daily_context
 * with live aggregated daily candles from baseBars[0..currentIdx].
 */
export function buildLiveDailySeries(
  dailyContext: readonly TrainingBar[],
  baseBars: readonly TrainingBar[],
  currentIdx: number,
): LiveDailyComputedSeries {
  const bars: LiveDailyTrainingBar[] = dailyContext.map((b) => ({
    open: b.open,
    high: b.high,
    low: b.low,
    close: b.close,
    volume: b.volume,
    isContext: true,
    startBarIdx: -1,
    endBarIdx: -1,
    barsCount: 1,
  }))
  const contextCount = bars.length
  const dayToPos = new Map<number, number>()
  const limit = Math.min(currentIdx, baseBars.length - 1)

  for (let i = 0; i <= limit; i++) {
    const b = baseBars[i]
    const dIdx = b.day_idx ?? 0
    const pos = dayToPos.get(dIdx)
    if (pos == null) {
      dayToPos.set(dIdx, bars.length)
      bars.push({
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
        day_idx: dIdx,
        prev_close: b.prev_close,
        limit_up: b.limit_up,
        limit_down: b.limit_down,
        isContext: false,
        startBarIdx: i,
        endBarIdx: i,
        barsCount: 1,
      })
    } else {
      const target = bars[pos]
      target.high = Math.max(target.high, b.high)
      target.low = Math.min(target.low, b.low)
      target.close = b.close
      target.volume += b.volume
      target.endBarIdx = i
      target.barsCount += 1
    }
  }

  return {
    bars,
    contextCount,
    ...buildIndicators(bars),
  }
}

export function getSignalSummary(series: ComputedSeries, idx: number): SignalSummaryItem[] {
  const b = series.bars[idx]
  if (!b) return []
  const ma5 = series.ma5[idx]
  const ma20 = series.ma20[idx]
  const ma60 = series.ma60[idx]
  const dif = series.macd.dif[idx]
  const dea = series.macd.dea[idx]
  const prevDif = idx > 0 ? series.macd.dif[idx - 1] : undefined
  const prevDea = idx > 0 ? series.macd.dea[idx - 1] : undefined
  const volMa5 = series.volMa5[idx]
  const bollU = series.boll.upper[idx]
  const bollL = series.boll.lower[idx]
  const vwap = series.vwap[idx]

  const list: SignalSummaryItem[] = []
  if (b.prev_close != null && b.prev_close > 0 && b.hhmm) {
    const dayPct = ((b.close - b.prev_close) / b.prev_close) * 100
    list.push({
      label: '日内涨跌',
      text: `${dayPct >= 0 ? '+' : ''}${dayPct.toFixed(2)}%`,
      tone: dayPct > 0.05 ? 'bull' : dayPct < -0.05 ? 'bear' : 'neutral',
    })
  }
  if (vwap != null && vwap > 0 && b.hhmm) {
    const diff = ((b.close - vwap) / vwap) * 100
    list.push({
      label: 'VWAP 均价',
      text: diff >= 0 ? `线上强势 (+${diff.toFixed(2)}%)` : `线下偏弱 (${diff.toFixed(2)}%)`,
      tone: diff >= 0.05 ? 'bull' : diff <= -0.05 ? 'bear' : 'neutral',
    })
  }
  if (ma5 != null && ma20 != null && ma60 != null) {
    if (ma5 > ma20 && ma20 > ma60) {
      list.push({ label: 'MA 排列', text: '多头排列（强势趋势）', tone: 'bull' })
    } else if (ma5 < ma20 && ma20 < ma60) {
      list.push({ label: 'MA 排列', text: '空头排列（弱势承压）', tone: 'bear' })
    } else {
      list.push({ label: 'MA 排列', text: '均线交织（震荡整固）', tone: 'neutral' })
    }
  }
  if (prevDif != null && prevDea != null && dif != null && dea != null) {
    if (prevDif <= prevDea && dif > dea) {
      list.push({ label: 'MACD', text: '刚刚形成金叉', tone: 'bull' })
    } else if (prevDif >= prevDea && dif < dea) {
      list.push({ label: 'MACD', text: '刚刚形成死叉', tone: 'bear' })
    } else if (dif > dea) {
      list.push({
        label: 'MACD',
        text: dif >= 0 ? '零轴上红柱多头' : '零轴下反弹修复',
        tone: 'bull',
      })
    } else {
      list.push({
        label: 'MACD',
        text: dif < 0 ? '零轴下绿柱偏弱' : '零轴上回调钝化',
        tone: 'bear',
      })
    }
  }
  if (bollU != null && bollL != null) {
    if (b.close >= bollU) {
      list.push({ label: 'BOLL', text: '触及/突破上轨', tone: 'warn' })
    } else if (b.close <= bollL) {
      list.push({ label: 'BOLL', text: '触及/跌破下轨', tone: 'accent' })
    } else {
      list.push({ label: 'BOLL', text: '通道中轨附近运行', tone: 'neutral' })
    }
  }
  if (volMa5 != null && volMa5 > 0) {
    const ratio = b.volume / volMa5
    if (ratio >= 1.35) {
      list.push({ label: '量能 VOL', text: `明显放量 (${ratio.toFixed(1)}x)`, tone: 'bull' })
    } else if (ratio <= 0.72) {
      list.push({ label: '量能 VOL', text: `缩量整理 (${ratio.toFixed(1)}x)`, tone: 'neutral' })
    } else {
      list.push({ label: '量能 VOL', text: `温和换手 (${ratio.toFixed(1)}x)`, tone: 'neutral' })
    }
  }
  return list
}

export function getSessionCurrentCapital(sess: TrainingSessionRecord): number {
  if (!sess.rounds.length) return sess.initial_cash
  const last = sess.rounds[sess.rounds.length - 1]
  return last.end_equity != null ? last.end_equity : sess.initial_cash
}

export function getSessionStats(sess: TrainingSessionRecord): SessionStats {
  const n = sess.rounds.length
  const currentEquity = getSessionCurrentCapital(sess)
  const cumRet = sess.initial_cash > 0 ? ((currentEquity - sess.initial_cash) / sess.initial_cash) * 100 : 0
  if (n === 0) {
    return {
      avgRet: 0,
      avgBench: 0,
      avgAlpha: 0,
      beatCount: 0,
      maxDD: 0,
      currentEquity,
      cumRet: 0,
      isCompleted: false,
      totalFees: 0,
      avgPayoff: null,
      avgExpectancy: null,
      avgMae: null,
      avgMfe: null,
    }
  }
  const avgRet = sess.rounds.reduce((a, r) => a + r.strat_ret, 0) / n
  const avgBench = sess.rounds.reduce((a, r) => a + r.bench_ret, 0) / n
  const avgAlpha = avgRet - avgBench
  const beatCount = sess.rounds.filter((r) => r.strat_ret >= r.bench_ret).length
  const maxDD = Math.max(...sess.rounds.map((r) => r.max_dd))
  const totalFees = sess.rounds.reduce((a, r) => a + (r.total_fees ?? 0), 0)
  const meanOpt = (vals: Array<number | null | undefined>) => {
    const valid = vals.filter((v): v is number => v != null && Number.isFinite(v))
    return valid.length ? valid.reduce((a, b) => a + b, 0) / valid.length : null
  }
  return {
    avgRet,
    avgBench,
    avgAlpha,
    beatCount,
    maxDD,
    currentEquity,
    cumRet,
    isCompleted: n >= sess.planned_rounds,
    totalFees,
    avgPayoff: meanOpt(sess.rounds.map((r) => r.payoff_ratio)),
    avgExpectancy: meanOpt(sess.rounds.map((r) => r.expectancy_pct)),
    avgMae: meanOpt(sess.rounds.map((r) => r.avg_mae_pct)),
    avgMfe: meanOpt(sess.rounds.map((r) => r.avg_mfe_pct)),
  }
}

export interface MTFSnapshotEntry {
  bucketIdx: number
  bar: TrainingBar
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  bollMid: number | null
  bollUpper: number | null
  bollLower: number | null
  dif: number
  dea: number
  hist: number
  volMa5: number | null
  volMa10: number | null
  vwap: number | null
  atr14: number | null
  orbHigh: number | null
  orbLow: number | null
}

export interface PrecomputedMTFTimeline {
  tf: string
  completedSeries: ComputedSeries
  contextCount: number
  snapshots: Array<MTFSnapshotEntry | null>
  /** Maps baseBarIdx -> bucketIdx for fast O(1) trade marker projection */
  baseToBucket: number[]
}

export type PrecomputedMTFStore = Record<string, PrecomputedMTFTimeline>

function _windowSma(values: readonly number[], endIdx: number, formingVal: number, period: number): number | null {
  if (endIdx + 1 < period) return null
  let sum = formingVal
  for (let j = endIdx - period + 1; j < endIdx; j++) {
    sum += values[j]
  }
  return sum / period
}

function _windowBoll(
  closes: readonly number[],
  endIdx: number,
  formingClose: number,
  period = 20,
  mult = 2,
): { mid: number | null; upper: number | null; lower: number | null } {
  const mid = _windowSma(closes, endIdx, formingClose, period)
  if (mid == null) return { mid: null, upper: null, lower: null }
  let sq = (formingClose - mid) ** 2
  for (let j = endIdx - period + 1; j < endIdx; j++) {
    const d = closes[j] - mid
    sq += d * d
  }
  const sd = Math.sqrt(sq / period)
  return { mid, upper: mid + mult * sd, lower: mid - mult * sd }
}

function _buildTimelineFromBuckets(
  tf: string,
  baseBars: readonly TrainingBar[],
  prefixBars: readonly TrainingBar[],
  bucketKeyOf: (bar: TrainingBar, baseIdx: number) => string | null,
): PrecomputedMTFTimeline {
  const contextCount = prefixBars.length
  const fullBars: TrainingBar[] = prefixBars.map((b) => ({ ...b }))
  const baseToBucket: number[] = new Array(baseBars.length).fill(Math.max(0, contextCount - 1))
  const keyToPos = new Map<string, number>()

  // First pass: collect completed buckets
  for (let i = 0; i < baseBars.length; i++) {
    const b = baseBars[i]
    const key = bucketKeyOf(b, i)
    if (!key) {
      baseToBucket[i] = Math.max(0, fullBars.length - 1)
      continue
    }
    const existingPos = keyToPos.get(key)
    if (existingPos == null) {
      const pos = fullBars.length
      keyToPos.set(key, pos)
      fullBars.push({
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
        day_idx: b.day_idx,
        hhmm: b.hhmm,
        prev_close: b.prev_close,
        limit_up: b.limit_up,
        limit_down: b.limit_down,
      })
      baseToBucket[i] = pos
    } else {
      const t = fullBars[existingPos]
      t.high = Math.max(t.high, b.high)
      t.low = Math.min(t.low, b.low)
      t.close = b.close
      t.volume += b.volume
      if (tf === '15m' || tf === '30m' || tf === '60m') {
        const endHhmm = b.hhmm ? hhmmBucketEnd(b.hhmm, Number(tf.replace('m', ''))) : t.hhmm
        t.hhmm = endHhmm
      }
      baseToBucket[i] = existingPos
    }
  }

  // Ensure hhmm on first bar of minute buckets reflects bucket end time
  if (tf === '15m' || tf === '30m' || tf === '60m') {
    const mins = Number(tf.replace('m', ''))
    for (let p = contextCount; p < fullBars.length; p++) {
      const rawH = fullBars[p].hhmm
      if (rawH) fullBars[p].hhmm = hhmmBucketEnd(rawH, mins)
    }
  }

  const completedSeries: ComputedSeries = {
    bars: fullBars,
    ...buildIndicators(fullBars),
  }

  // Precompute EMA12/26/DEA arrays once for O(1) forming-bar MACD
  const closes = fullBars.map((b) => b.close)
  const vols = fullBars.map((b) => b.volume)
  const ema12 = calcEMA(closes, 12)
  const ema26 = calcEMA(closes, 26)
  const difArr = completedSeries.macd.dif
  const deaArr = completedSeries.macd.dea
  const k12 = 2 / 13
  const k26 = 2 / 27
  const k9 = 2 / 10

  // Second pass: incremental O(1) forming-bar snapshots for every baseBar index
  const snapshots: Array<MTFSnapshotEntry | null> = new Array(baseBars.length).fill(null)
  let activeBucketIdx = -1
  let formingBar: TrainingBar | null = null
  let dayVwapPV = 0
  let dayVwapV = 0
  let lastVwapDay: number | null | undefined = undefined
  let completedDayVwapPV = 0
  let completedDayVwapV = 0
  let lastCompletedDay: number | null | undefined = undefined

  for (let i = 0; i < baseBars.length; i++) {
    const b = baseBars[i]
    const bIdx = baseToBucket[i]
    if (bIdx < contextCount) continue

    if (bIdx !== activeBucketIdx) {
      // Commit previous completed bucket into completed-day VWAP accumulator
      if (activeBucketIdx >= contextCount && formingBar) {
        if (formingBar.day_idx != null && formingBar.day_idx !== lastCompletedDay) {
          completedDayVwapPV = 0
          completedDayVwapV = 0
          lastCompletedDay = formingBar.day_idx
        }
        const typ = (formingBar.high + formingBar.low + formingBar.close) / 3
        const v = Math.max(0, formingBar.volume)
        completedDayVwapPV += typ * v
        completedDayVwapV += v
      }
      activeBucketIdx = bIdx
      const endHhmm =
        (tf === '15m' || tf === '30m' || tf === '60m') && b.hhmm
          ? hhmmBucketEnd(b.hhmm, Number(tf.replace('m', '')))
          : b.hhmm
      formingBar = {
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.volume,
        day_idx: b.day_idx,
        hhmm: endHhmm,
        prev_close: b.prev_close,
        limit_up: b.limit_up,
        limit_down: b.limit_down,
      }
      if (b.day_idx != null && b.day_idx !== lastVwapDay) {
        dayVwapPV = 0
        dayVwapV = 0
        lastVwapDay = b.day_idx
      } else {
        dayVwapPV = completedDayVwapPV
        dayVwapV = completedDayVwapV
      }
    } else if (formingBar !== null) {
      const prevForming: TrainingBar = formingBar
      formingBar = {
        ...prevForming,
        high: Math.max(prevForming.high, b.high),
        low: Math.min(prevForming.low, b.low),
        close: b.close,
        volume: prevForming.volume + b.volume,
      }
    }

    if (!formingBar) continue
    const fc = formingBar.close
    const fv = formingBar.volume
    const ma5 = _windowSma(closes, bIdx, fc, 5)
    const ma10 = _windowSma(closes, bIdx, fc, 10)
    const ma20 = _windowSma(closes, bIdx, fc, 20)
    const ma60 = _windowSma(closes, bIdx, fc, 60)
    const boll = _windowBoll(closes, bIdx, fc, 20, 2)
    const volMa5 = _windowSma(vols, bIdx, fv, 5)
    const volMa10 = _windowSma(vols, bIdx, fv, 10)

    let e12: number
    let e26: number
    let dif: number
    let dea: number
    if (bIdx === 0) {
      e12 = fc
      e26 = fc
      dif = 0
      dea = 0
    } else {
      e12 = fc * k12 + ema12[bIdx - 1] * (1 - k12)
      e26 = fc * k26 + ema26[bIdx - 1] * (1 - k26)
      dif = e12 - e26
      dea = dif * k9 + deaArr[bIdx - 1] * (1 - k9)
    }
    const hist = (dif - dea) * 2
    void difArr

    const typNow = (formingBar.high + formingBar.low + formingBar.close) / 3
    const vNow = Math.max(0, formingBar.volume)
    const vwapNum = dayVwapPV + typNow * vNow
    const vwapDen = dayVwapV + vNow
    const vwap = vwapDen > 0 ? vwapNum / vwapDen : fc

    snapshots[i] = {
      bucketIdx: bIdx,
      bar: formingBar,
      ma5,
      ma10,
      ma20,
      ma60,
      bollMid: boll.mid,
      bollUpper: boll.upper,
      bollLower: boll.lower,
      dif,
      dea,
      hist,
      volMa5,
      volMa10,
      vwap,
      atr14: completedSeries.atr14[bIdx],
      orbHigh: completedSeries.orbHigh[bIdx],
      orbLow: completedSeries.orbLow[bIdx],
    }
  }

  return {
    tf,
    completedSeries,
    contextCount,
    snapshots,
    baseToBucket,
  }
}

/**
 * Precompute all higher timeframe series ONCE when a blind-box loads so
 * playback stepping runs in O(1) with ZERO look-ahead bias.
 */
export function precomputeMTFStore(
  baseBars: readonly TrainingBar[],
  dailyContext: readonly TrainingBar[],
  baseInterval: string,
): PrecomputedMTFStore {
  const store: PrecomputedMTFStore = {}
  if (baseBars.length === 0) return store

  if (baseInterval === '1d') {
    store.weekly = _buildTimelineFromBuckets('weekly', baseBars, [], (_b, i) => `W_${Math.floor(i / 5)}`)
    return store
  }

  const minuteTargets = ['5m', '15m', '30m', '60m']
  const baseMin = Number(baseInterval.replace('m', ''))
  for (const tf of minuteTargets) {
    const tMin = Number(tf.replace('m', ''))
    if (tMin <= baseMin) continue
    store[tf] = _buildTimelineFromBuckets(tf, baseBars, [], (b) => {
      if (!b.hhmm) return null
      const end = hhmmBucketEnd(b.hhmm, tMin)
      return end ? `${b.day_idx ?? 0}|${end}` : null
    })
  }

  store.daily = _buildTimelineFromBuckets(
    'daily',
    baseBars,
    dailyContext,
    (b) => `D_${b.day_idx ?? 0}`,
  )
  return store
}

/**
 * Zero-look-ahead O(1) lookup returning a ComputedSeries strictly ending at currentIdx.
 */
export function getPrecomputedSeriesAt(
  timeline: PrecomputedMTFTimeline | undefined,
  currentIdx: number,
): ComputedSeries | null {
  if (!timeline || timeline.snapshots.length === 0) return null
  const clamped = Math.max(0, Math.min(currentIdx, timeline.snapshots.length - 1))
  const snap = timeline.snapshots[clamped]
  if (!snap) return null
  const len = snap.bucketIdx + 1
  const cs = timeline.completedSeries
  const copyTail = <T,>(src: readonly T[], tailVal: T): T[] => {
    const arr = src.slice(0, len)
    arr[len - 1] = tailVal
    return arr
  }
  return {
    bars: copyTail(cs.bars, snap.bar),
    ma5: copyTail(cs.ma5, snap.ma5),
    ma10: copyTail(cs.ma10, snap.ma10),
    ma20: copyTail(cs.ma20, snap.ma20),
    ma60: copyTail(cs.ma60, snap.ma60),
    boll: {
      mid: copyTail(cs.boll.mid, snap.bollMid),
      upper: copyTail(cs.boll.upper, snap.bollUpper),
      lower: copyTail(cs.boll.lower, snap.bollLower),
    },
    macd: {
      dif: copyTail(cs.macd.dif, snap.dif),
      dea: copyTail(cs.macd.dea, snap.dea),
      hist: copyTail(cs.macd.hist, snap.hist),
    },
    volMa5: copyTail(cs.volMa5, snap.volMa5),
    volMa10: copyTail(cs.volMa10, snap.volMa10),
    vwap: copyTail(cs.vwap, snap.vwap),
    atr14: copyTail(cs.atr14, snap.atr14),
    orbHigh: copyTail(cs.orbHigh, snap.orbHigh),
    orbLow: copyTail(cs.orbLow, snap.orbLow),
  }
}
