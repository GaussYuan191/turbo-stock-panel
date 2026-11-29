import type { TrainingBar, TrainingSessionRecord } from './api'

export interface WeeklyTrainingBar extends TrainingBar {
  startBarIdx: number
  endBarIdx: number
  daysCount: number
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
}

export interface WeeklyComputedSeries extends Omit<ComputedSeries, 'bars'> {
  bars: WeeklyTrainingBar[]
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
}

export interface TradeRecord {
  barIdx: number
  dayNum: number
  side: 'BUY' | 'SELL'
  price: number
  shares: number
  amount: number
  pnl: number | null
  pnlPct?: number
  costBasis?: number
  indicatorNote: string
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

function buildIndicators(bars: TrainingBar[]): Omit<ComputedSeries, 'bars'> {
  const closes = bars.map((b) => b.close)
  const vols = bars.map((b) => b.volume)
  return {
    ma5: calcSMA(closes, 5),
    ma10: calcSMA(closes, 10),
    ma20: calcSMA(closes, 20),
    ma60: calcSMA(closes, 60),
    boll: calcBOLL(closes, 20, 2),
    macd: calcMACD(closes),
    volMa5: calcSMA(vols, 5),
    volMa10: calcSMA(vols, 10),
  }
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
    }
  }
  const anchorIdx = Math.min(Math.max(0, warmupEnd), rawBars.length - 1)
  const baseClose = rawBars[anchorIdx].close
  const factor = normalizePrice && baseClose > 0 ? 100 / baseClose : 1
  const bars: TrainingBar[] = rawBars.map((b) => ({
    open: b.open * factor,
    high: b.high * factor,
    low: b.low * factor,
    close: b.close * factor,
    volume: b.volume,
  }))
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

  const list: SignalSummaryItem[] = []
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
    }
  }
  const avgRet = sess.rounds.reduce((a, r) => a + r.strat_ret, 0) / n
  const avgBench = sess.rounds.reduce((a, r) => a + r.bench_ret, 0) / n
  const avgAlpha = avgRet - avgBench
  const beatCount = sess.rounds.filter((r) => r.strat_ret >= r.bench_ret).length
  const maxDD = Math.max(...sess.rounds.map((r) => r.max_dd))
  return {
    avgRet,
    avgBench,
    avgAlpha,
    beatCount,
    maxDD,
    currentEquity,
    cumRet,
    isCompleted: n >= sess.planned_rounds,
  }
}
