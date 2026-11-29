import type { KlineRow } from '@/lib/api'

export interface TechnicalAdvice { date: string; score: number | null; action: string; evidence: { text: string; delta: number }[]; tags: string[]; support?: number; resistance?: number }
const ok = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const avg = (v: number[]) => v.reduce((a, b) => a + b, 0) / v.length
const ema = (v: number[], n: number) => v.reduce<number[]>((a, x) => { a.push(a.length ? a[a.length - 1] + (x - a[a.length - 1]) * 2 / (n + 1) : x); return a }, [])

/** PanWatch 的日线评分口径；使用同一复权日线计算，不混用实时价和历史指标。 */
export function buildTechnicalAdvice(rows: KlineRow[]): TechnicalAdvice | null {
  if (rows.length < 35) return null
  const bars = rows.slice(-120)
  if (bars.some(r => !ok(r.close) || r.close <= 0)) return null
  const closes = bars.map(r => r.close)
  const last = bars[bars.length - 1]
  const last20 = bars.slice(-20)
  if (last20.some(r => !ok(r.high) || !ok(r.low) || r.high <= 0 || r.low <= 0 || r.high < r.low)) return null
  const volume5 = bars.slice(-5).map(r => r.volume)
  const hasVolume = volume5.every(v => ok(v) && v >= 0) && (volume5 as number[]).some(v => v > 0)
  const evidence: TechnicalAdvice['evidence'] = []
  const tags: string[] = []
  let score = 0
  const add = (text: string, delta: number, tag?: string) => { evidence.push({ text, delta }); score += delta; if (tag) tags.push(tag) }
  const ma5 = avg(closes.slice(-5)), ma10 = avg(closes.slice(-10)), ma20 = avg(closes.slice(-20))
  if (ma5 > ma10 && ma10 > ma20) add('均线多头排列，趋势偏强', 2, '多头排列')
  else if (ma5 < ma10 && ma10 < ma20) add('均线空头排列，趋势偏弱', -2, '空头排列')
  else add('均线交织，趋势不明', 0, '均线交织')
  const fast = ema(closes, 12), slow = ema(closes, 26)
  const dif = fast.map((v, i) => v - slow[i]), dea = ema(dif, 9)
  const d = dif[dif.length - 1], e = dea[dea.length - 1], hist = (d - e) * 2
  if (d > e) add('MACD 金叉，短线动能偏强', 2, 'MACD 金叉')
  else add('MACD 死叉，短线动能转弱', -2, 'MACD 死叉')
  if (hist > 0) add('MACD 柱体为正（动能偏多）', 1)
  else if (hist < 0) add('MACD 柱体为负（动能偏空）', -1)
  const changes = closes.slice(-7).slice(1).map((v, i) => v - closes[closes.length - 7 + i])
  const gains = changes.reduce((a, x) => a + Math.max(x, 0), 0), losses = changes.reduce((a, x) => a + Math.max(-x, 0), 0)
  const rsi = losses === 0 ? 100 : 100 - 100 / (1 + gains / losses)
  if (rsi > 80) add('RSI 超买，注意回调风险', -1, `RSI 超买 (${rsi.toFixed(0)})`)
  else if (rsi > 70) add('RSI 偏强，买盘占优', 1, `RSI 偏强 (${rsi.toFixed(0)})`)
  else if (rsi < 20) add('RSI 超卖，可能存在反弹', 1, `RSI 超卖 (${rsi.toFixed(0)})`)
  else if (rsi < 30) add('RSI 偏弱，短线承压', -1, `RSI 偏弱 (${rsi.toFixed(0)})`)
  else add('RSI 中性', 0, `RSI 中性 (${rsi.toFixed(0)})`)
  // KDJ 使用 PanWatch 的初始 K、D = 50，随后依次平滑。
  if (bars.every(r => ok(r.high) && ok(r.low) && r.high >= r.low)) {
    let k = 50, kd = 50
    for (let i = 9; i < bars.length; i++) {
      const window = bars.slice(i - 8, i + 1), high = Math.max(...window.map(r => r.high)), low = Math.min(...window.map(r => r.low))
      const rsv = high === low ? 50 : (bars[i].close - low) / (high - low) * 100
      k = k * 2 / 3 + rsv / 3; kd = kd * 2 / 3 + k / 3
    }
    if (k > kd) add('KDJ 金叉，短线转强', 1, 'KDJ 金叉')
    else add('KDJ 死叉，短线转弱', -1, 'KDJ 死叉')
  } else return null
  const std = Math.sqrt(avg(closes.slice(-20).map(x => (x - ma20) ** 2)))
  const upper = ma20 + 2 * std, lower = ma20 - 2 * std, width = (upper - lower) / ma20 * 100
  if (last.close > upper) add('突破布林上轨，趋势强势', 1, '突破上轨')
  else if (last.close < lower) add('跌破布林下轨，走势偏弱', -1, '跌破下轨')
  else tags.push(width < 5 ? 'BOLL 收口窄幅' : width > 15 ? 'BOLL 开口放大' : 'BOLL 正常波动')
  if (hasVolume) {
    const ratio = (volume5[4] as number) / avg(volume5 as number[])
    if (ratio > 1.5) add('放量配合，资金参与度提升', 1, `放量 (${ratio.toFixed(1)}x)`)
    else if (ratio < 0.7) add('缩量，动能不足', -1, `缩量 (${ratio.toFixed(1)}x)`)
    else tags.push(`平量 (${ratio.toFixed(1)}x)`)
  }
  const support = Math.min(...last20.map(r => r.low)), resistance = Math.max(...last20.map(r => r.high))
  if (last.close <= support * 1.02) add('价格接近支撑位', 1, '靠近支撑')
  if (last.close >= resistance * 0.98) add('价格接近压力位', -1, '靠近压力')
  return { date: String(last.date).slice(0, 10), score: hasVolume ? score : null,
    action: !hasVolume ? '数据不足' : score >= 3 ? '买入' : score <= -2 ? '回避' : '观望', evidence, tags, support, resistance }
}
