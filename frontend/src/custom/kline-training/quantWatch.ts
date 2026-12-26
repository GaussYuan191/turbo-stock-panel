/**
 * K 线训练专属「零未来函数」量化盯盘引擎。
 *
 * 严格保证:
 * - evaluateTrainingQuantAt(series, idx, ...) 只访问 0..idx 的数据，绝不读取 idx+1..N
 * - 镜像内置高收益策略 quant_watch_resonance 核心因果规则 (2021-2026 回测年化 +27.51%)
 * - 分钟模式下叠加 VWAP / ORB / 5根涨跌速 / 10根冲高回落微观信号
 */
import type { ComputedSeries } from './indicators'
import {
  advanceBarStep,
  executeOrderBuy,
  executeOrderSell,
  initPositionState,
  type ExecutionConfig,
  type PositionState,
  type TradeRecord,
} from './engine'

export type TrainingQuantAction = 'buy' | 'sell' | 'watch' | 'risk_warn'
export type TrainingQuantVerdict = 'buy' | 'watch' | 'hold' | 'sell' | 'risk_warn'

export interface TrainingQuantSignalItem {
  signalId: string
  action: TrainingQuantAction
  strength: number
  title: string
  reason: string
}

export interface TrainingQuantMarker {
  barIdx: number
  action: 'buy' | 'sell' | 'risk_warn'
  title: string
  strength: number
  stamp: string
  reason: string
}

export interface TrainingQuantReferences {
  ma20: number | null
  priorHigh10: number | null
  atrStopPrice: number | null
  takeProfitPrice: number | null
  vwap: number | null
  bias20Pct: number | null
  volRatio5: number | null
  boxAmpPct: number | null
}

export interface TrainingQuantSnapshot {
  idx: number
  score: number
  breakdown: {
    trend: number
    volumePrice: number
    momentum: number
    intraday: number | null
    risk: number
  }
  verdict: TrainingQuantVerdict
  headline: string
  signals: TrainingQuantSignalItem[]
  references: TrainingQuantReferences
}

export interface TrainingQuantSummary {
  buySignals: number
  sellSignals: number
  buyAlignedCount: number
  totalBuys: number
  sellAlignedCount: number
  totalSells: number
  buyAlignPct: number | null
  sellAlignPct: number | null
  quantRefRetPct: number
  quantRefTrades: number
}

function smaAt(vals: readonly number[], period: number, endIdx: number): number | null {
  if (endIdx + 1 < period || period <= 0) return null
  let sum = 0
  for (let i = endIdx - period + 1; i <= endIdx; i++) sum += vals[i]
  return sum / period
}

export function evaluateTrainingQuantAt(
  series: ComputedSeries,
  idx: number,
  options: {
    isMinute?: boolean
    pos?: PositionState
    liveDailySeries?: ComputedSeries | null
  } = {},
): TrainingQuantSnapshot {
  const safeIdx = Math.max(0, Math.min(idx, series.bars.length - 1))
  const bar = series.bars[safeIdx]
  if (!bar) {
    return {
      idx: safeIdx,
      score: 50,
      breakdown: { trend: 12, volumePrice: 12, momentum: 10, intraday: null, risk: 12 },
      verdict: 'watch',
      headline: '等待行情',
      signals: [],
      references: {
        ma20: null,
        priorHigh10: null,
        atrStopPrice: null,
        takeProfitPrice: null,
        vwap: null,
        bias20Pct: null,
        volRatio5: null,
        boxAmpPct: null,
      },
    }
  }

  const close = bar.close
  const open = bar.open
  const high = bar.high
  const ma5 = series.ma5[safeIdx]
  const ma20 = series.ma20[safeIdx]
  const ma20Prev3 = safeIdx >= 3 ? series.ma20[safeIdx - 3] : null
  const ma60 = series.ma60[safeIdx]
  const ma20Up = ma20 != null && ma20Prev3 != null && ma20 >= ma20Prev3
  const bias20 = ma20 != null && ma20 > 0 ? (close - ma20) / ma20 : null

  const dif = series.macd.dif[safeIdx] ?? 0
  const dea = series.macd.dea[safeIdx] ?? 0
  const hist = series.macd.hist[safeIdx] ?? 0
  const prevDif = safeIdx > 0 ? (series.macd.dif[safeIdx - 1] ?? dif) : dif
  const prevDea = safeIdx > 0 ? (series.macd.dea[safeIdx - 1] ?? dea) : dea
  const macdGolden = prevDif <= prevDea && dif > dea
  const macdDead = prevDif >= prevDea && dif < dea

  // 5 根量比（严格只看 safeIdx 及之前）
  let volRatio5: number | null = null
  if (safeIdx >= 5) {
    let sum = 0
    for (let i = safeIdx - 5; i < safeIdx; i++) sum += Math.max(0, series.bars[i].volume)
    const avg = sum / 5
    if (avg > 0) volRatio5 = bar.volume / avg
  }

  // 10 根箱体（不含当前根 safeIdx）
  let priorHigh10: number | null = null
  let priorLow10: number | null = null
  if (safeIdx >= 2) {
    const start = Math.max(0, safeIdx - 10)
    let hi = -Infinity
    let lo = Infinity
    for (let i = start; i < safeIdx; i++) {
      const b = series.bars[i]
      if (b.high > hi) hi = b.high
      if (b.low < lo) lo = b.low
    }
    if (Number.isFinite(hi) && Number.isFinite(lo)) {
      priorHigh10 = hi
      priorLow10 = lo
    }
  }
  const boxAmp = priorHigh10 != null && priorLow10 != null && close > 0
    ? (priorHigh10 - priorLow10) / close
    : null

  const prevClose = safeIdx > 0 ? series.bars[safeIdx - 1].close : (bar.prev_close ?? close)
  const chg = prevClose > 0 ? (close - prevClose) / prevClose : 0
  const atr14 = series.atr14[safeIdx]

  const isMinute = Boolean(options.isMinute)
  const vwap = isMinute ? (series.vwap[safeIdx] ?? null) : null
  const prevVwap = isMinute && safeIdx > 0 ? (series.vwap[safeIdx - 1] ?? null) : null
  const orbHigh = isMinute ? (series.orbHigh[safeIdx] ?? null) : null

  // 日线辅助参考（分钟模式下仅取零未来函数的 liveDailySeries 尾部）
  const liveDaily = options.liveDailySeries
  const dailyTailIdx = liveDaily && liveDaily.bars.length > 0 ? liveDaily.bars.length - 1 : -1
  const dailyMa20 = dailyTailIdx >= 0 ? liveDaily!.ma20[dailyTailIdx] : null
  const dailyClose = dailyTailIdx >= 0 ? liveDaily!.bars[dailyTailIdx].close : null
  const dailyAboveMa20 = dailyMa20 != null && dailyClose != null && dailyClose > dailyMa20

  const signals: TrainingQuantSignalItem[] = []

  // 1) 镜像 quant_watch_resonance 窄幅平台放量突破
  const boxBreakout =
    boxAmp != null && boxAmp <= 0.10 &&
    priorHigh10 != null && close > priorHigh10 &&
    ma20 != null && close > ma20 &&
    (ma60 == null || ma20 > ma60) &&
    ma20Up &&
    volRatio5 != null && volRatio5 >= 1.45 &&
    chg >= 0.004 && chg <= (isMinute ? 0.05 : 0.075) &&
    bias20 != null && bias20 <= 0.10

  if (boxBreakout) {
    signals.push({
      signalId: 'qw_box_breakout',
      action: 'buy',
      strength: 88,
      title: '平台放量突破',
      reason: `箱体振幅 ${(boxAmp! * 100).toFixed(1)}% 收敛后放量突破 ${priorHigh10!.toFixed(2)}（量比 ${volRatio5!.toFixed(2)}x）`,
    })
  }

  // 2) 趋势回踩企稳买点
  const trendPullback =
    !boxBreakout &&
    ma20 != null && close > ma20 && ma20Up &&
    (ma60 == null || ma20 >= ma60 * 0.99) &&
    volRatio5 != null && volRatio5 <= 1.05 &&
    bias20 != null && bias20 >= -0.005 && bias20 <= 0.05 &&
    close >= open &&
    dif >= dea * 0.98

  if (trendPullback) {
    signals.push({
      signalId: 'qw_trend_pullback',
      action: 'buy',
      strength: 78,
      title: '趋势缩量回踩',
      reason: `守住 MA20 (${ma20!.toFixed(2)}) 且缩量整理（量比 ${volRatio5!.toFixed(2)}x，乖离 ${(bias20! * 100).toFixed(1)}%）`,
    })
  }

  // 3) 高位放量派发预警
  const body = Math.abs(close - open)
  const upperShadow = high - Math.max(close, open)
  const blowoffThresh = isMinute ? 0.06 : 0.16
  const blowoff =
    bias20 != null && bias20 >= blowoffThresh &&
    volRatio5 != null && volRatio5 >= 2.1 &&
    (close < open || upperShadow > body * 1.5)

  if (blowoff) {
    signals.push({
      signalId: 'qw_blowoff',
      action: 'risk_warn',
      strength: 92,
      title: '高位放量派发',
      reason: `乖离 ${(bias20! * 100).toFixed(1)}% 放量 ${volRatio5!.toFixed(2)}x 收阴/长上影，警惕见顶回落`,
    })
  }

  // 4) 有效跌破 MA20
  const ma20BreakRatio = isMinute ? 0.985 : 0.96
  const ma20Break = ma20 != null && ma20 > 0 && close < ma20 * ma20BreakRatio
  if (ma20Break) {
    signals.push({
      signalId: 'qw_ma20_break',
      action: 'sell',
      strength: 86,
      title: '跌破 MA20 防线',
      reason: `现价 ${close.toFixed(2)} 失守 MA20 (${ma20!.toFixed(2)}) 下沿支撑`,
    })
  }

  // 5) MACD 金叉 / 死叉
  if (macdGolden) {
    signals.push({
      signalId: 'qw_macd_golden',
      action: 'buy',
      strength: dif >= 0 ? 72 : 64,
      title: 'MACD 金叉',
      reason: `DIF ${dif.toFixed(2)} 上穿 DEA ${dea.toFixed(2)}`,
    })
  } else if (macdDead) {
    signals.push({
      signalId: 'qw_macd_dead',
      action: 'sell',
      strength: 68,
      title: 'MACD 死叉',
      reason: `DIF ${dif.toFixed(2)} 下穿 DEA ${dea.toFixed(2)}`,
    })
  }

  // 6) 分钟微观信号（仅在分钟模式开启且只读 safeIdx 及以前）
  let intradayScore: number | null = null
  if (isMinute) {
    intradayScore = 7.5
    if (vwap != null && vwap > 0) {
      const pVsV = (close - vwap) / vwap
      if (pVsV > 0.002) intradayScore += 4
      else if (pVsV < -0.004) intradayScore -= 3.5

      if (prevVwap != null && prevClose <= prevVwap && close > vwap) {
        signals.push({
          signalId: 'qw_vwap_up',
          action: 'buy',
          strength: 76,
          title: '上穿分时均价',
          reason: `站上 VWAP ${vwap.toFixed(2)}（现价 ${close.toFixed(2)}）`,
        })
      } else if (prevVwap != null && prevClose >= prevVwap && close < vwap) {
        signals.push({
          signalId: 'qw_vwap_down',
          action: 'sell',
          strength: 74,
          title: '下穿分时均价',
          reason: `跌破 VWAP ${vwap.toFixed(2)}（现价 ${close.toFixed(2)}）`,
        })
      }
    }
    if (orbHigh != null && safeIdx > 0 && series.bars[safeIdx - 1].close <= orbHigh && close > orbHigh && (volRatio5 ?? 1) >= 1.2) {
      signals.push({
        signalId: 'qw_orb_break',
        action: 'buy',
        strength: 80,
        title: '突破开盘区间',
        reason: `放量上破 ORB 上沿 ${orbHigh.toFixed(2)}`,
      })
    }
    if (safeIdx >= 5 && series.bars[safeIdx - 5].close > 0) {
      const ret5 = close / series.bars[safeIdx - 5].close - 1
      if (ret5 >= 0.018) {
        intradayScore += 3.5
        signals.push({
          signalId: 'qw_rapid_rise',
          action: 'buy',
          strength: 77,
          title: '快速拉升',
          reason: `近 5 根上涨 ${(ret5 * 100).toFixed(2)}%`,
        })
      } else if (ret5 <= -0.018) {
        intradayScore -= 4
        signals.push({
          signalId: 'qw_rapid_fall',
          action: 'risk_warn',
          strength: 84,
          title: '快速下跌',
          reason: `近 5 根下跌 ${Math.abs(ret5 * 100).toFixed(2)}%`,
        })
      }
    }
    if (dailyAboveMa20) intradayScore = Math.min(15, intradayScore + 1.5)
    intradayScore = Math.max(0, Math.min(15, intradayScore))
  }

  // 7) 持仓风控提示
  const pos = options.pos
  let pnlPct: number | null = null
  if (pos && pos.totalShares > 0 && pos.avgCost > 0) {
    pnlPct = (close - pos.avgCost) / pos.avgCost
    if (pnlPct <= -0.05) {
      signals.push({
        signalId: 'qw_hold_stop_warn',
        action: 'risk_warn',
        strength: 95,
        title: '持仓止损警戒',
        reason: `当前浮亏 ${(pnlPct * 100).toFixed(2)}%（成本 ${pos.avgCost.toFixed(2)}），注意严守纪律`,
      })
    } else if (pnlPct >= 0.15 && (macdDead || blowoff)) {
      signals.push({
        signalId: 'qw_hold_tp_warn',
        action: 'sell',
        strength: 82,
        title: '浮盈滞涨止盈提示',
        reason: `浮盈 +${(pnlPct * 100).toFixed(2)}% 且动能转弱，可分批兑现`,
      })
    }
  }

  // 5 维量化共振评分 (0..100)
  let trend = 0
  if (ma20 != null && close > ma20) trend += 9
  if (ma20Up) trend += 6
  if (ma60 != null && ma20 != null && ma20 > ma60) trend += 6
  else if (ma60 == null && dailyAboveMa20) trend += 6
  if (ma5 != null && ma20 != null && ma5 > ma20) trend += 4
  if (ma60 == null && dailyMa20 == null) trend = Math.min(25, trend * (25 / 19))

  let volumePrice = 8
  if (boxBreakout) volumePrice = 25
  else if (trendPullback) volumePrice = 22
  else if (ma20Break) volumePrice = 3
  else if (volRatio5 != null && volRatio5 >= 1.8 && chg < -0.015) volumePrice = 4
  else if (ma20 != null && close > ma20 && (volRatio5 ?? 1) <= 1.2) volumePrice = 16

  let momentum = 6
  if (dif > dea) momentum += 7
  if (hist > 0) momentum += 4
  if (chg > 0) momentum += 3
  momentum = Math.min(20, momentum)

  let risk = 15
  if (bias20 != null) {
    if (blowoff || bias20 >= blowoffThresh) risk = 2
    else if (bias20 >= blowoffThresh * 0.65) risk = 7
    else if (bias20 < -0.05) risk = 6
    else if (bias20 >= -0.01 && bias20 <= 0.08) risk = 15
    else risk = 11
  }
  if (pnlPct != null && pnlPct <= -0.05) risk = Math.min(risk, 3)

  const breakdown = {
    trend: Number(trend.toFixed(1)),
    volumePrice: Number(volumePrice.toFixed(1)),
    momentum: Number(momentum.toFixed(1)),
    intraday: intradayScore != null ? Number(intradayScore.toFixed(1)) : null,
    risk: Number(risk.toFixed(1)),
  }
  const availMax = intradayScore != null ? 100 : 85
  const rawSum = trend + volumePrice + momentum + risk + (intradayScore ?? 0)
  const score = Math.round(Math.max(0, Math.min(100, (rawSum / availMax) * 100)))

  signals.sort((a, b) => b.strength - a.strength)

  const hasRisk = signals.some((s) => s.action === 'risk_warn')
  const hasSell = signals.some((s) => s.action === 'sell')
  const hasBuy = signals.some((s) => s.action === 'buy' && s.strength >= 75)

  let verdict: TrainingQuantVerdict = 'watch'
  if (hasRisk) verdict = 'risk_warn'
  else if (hasSell && (ma20Break || score < 55)) verdict = 'sell'
  else if (hasBuy || score >= 74) verdict = 'buy'
  else if (pos && pos.totalShares > 0) verdict = 'hold'

  const headline = signals[0]?.title ?? (
    verdict === 'buy' ? '多头共振偏强' : verdict === 'risk_warn' ? '注意风控' : verdict === 'hold' ? '持仓跟踪' : '震荡观望'
  )

  const atrStopPrice = atr14 != null && atr14 > 0
    ? Math.max(0.01, close - 2 * atr14)
    : ma20 != null ? ma20 * 0.96 : close * 0.95
  const takeProfitPrice = close + (close - atrStopPrice) * 2.5

  // Unused helper guard kept clean
  void smaAt

  return {
    idx: safeIdx,
    score,
    breakdown,
    verdict,
    headline,
    signals,
    references: {
      ma20,
      priorHigh10,
      atrStopPrice,
      takeProfitPrice,
      vwap,
      bias20Pct: bias20 != null ? bias20 * 100 : null,
      volRatio5,
      boxAmpPct: boxAmp != null ? boxAmp * 100 : null,
    },
  }
}

/** 仅在信号由未触发转为触发（上升沿）时输出事件标记，避免连续刷屏。 */
export function detectEdgeQuantSignals(
  prev: TrainingQuantSnapshot | null,
  curr: TrainingQuantSnapshot,
  barIdx: number,
  stamp: string,
): TrainingQuantMarker[] {
  const prevIds = new Set((prev?.signals ?? []).map((s) => s.signalId))
  const out: TrainingQuantMarker[] = []
  for (const sig of curr.signals) {
    if (sig.action === 'watch') continue
    if (prevIds.has(sig.signalId)) continue
    if (sig.strength < 72) continue
    out.push({
      barIdx,
      action: sig.action,
      title: sig.title,
      strength: sig.strength,
      stamp,
      reason: sig.reason,
    })
  }
  return out
}

/**
 * 复盘统计：交易员操作与量化信号的对齐率 + 同成本/T+1 约束下的纯量化信号参考收益。
 */
export function computeQuantAlignmentSummary(
  signalLog: readonly TrainingQuantMarker[],
  trades: readonly TradeRecord[],
  series: ComputedSeries,
  warmupEnd: number,
  maxBar: number,
  startCash: number,
  execConfig: ExecutionConfig,
): TrainingQuantSummary {
  const buySignals = signalLog.filter((m) => m.action === 'buy')
  const sellSignals = signalLog.filter((m) => m.action === 'sell' || m.action === 'risk_warn')

  const userBuys = trades.filter((t) => t.side === 'BUY')
  const userSells = trades.filter((t) => t.side === 'SELL')

  const buyAlignedCount = userBuys.filter((t) =>
    buySignals.some((m) => Math.abs(m.barIdx - t.barIdx) <= 2),
  ).length
  const sellAlignedCount = userSells.filter((t) =>
    sellSignals.some((m) => Math.abs(m.barIdx - t.barIdx) <= 2),
  ).length

  // 纯量化因果参考模拟（使用完全相同的 T+1 / 手续费 / 滑点 / 涨跌停规则）
  let refPos = initPositionState(startCash, series.bars[warmupEnd], execConfig.tradingMode, execConfig.lotSize)
  let refTrades = 0
  const markerByBar = new Map<number, TrainingQuantMarker[]>()
  for (const m of signalLog) {
    const arr = markerByBar.get(m.barIdx) ?? []
    arr.push(m)
    markerByBar.set(m.barIdx, arr)
  }

  for (let idx = warmupEnd; idx <= maxBar; idx++) {
    const b = series.bars[idx]
    if (!b) break
    if (idx > warmupEnd) {
      const step = advanceBarStep(refPos, series.bars[idx - 1], b, idx, warmupEnd, execConfig, 'quant-ref', [])
      refPos = step.state
      refTrades += step.trades.length
    }
    const barMarkers = markerByBar.get(idx) ?? []
    const wantSell = barMarkers.some((m) => m.action === 'sell' || m.action === 'risk_warn')
    const wantBuy = barMarkers.some((m) => m.action === 'buy' && m.strength >= 76)
    if (wantSell && refPos.sellableShares > 0) {
      const out = executeOrderSell(refPos, b, idx, warmupEnd, {
        closeAll: true,
        tag: '量化信号',
        indicatorNote: 'quant-ref',
      }, execConfig)
      if (out.ok) {
        refPos = out.state
        refTrades += 1
      }
    } else if (wantBuy && refPos.totalShares === 0) {
      const out = executeOrderBuy(refPos, b, idx, warmupEnd, {
        sizeRatio: 1,
        sizeBasis: 'cash',
        tag: '量化信号',
        indicatorNote: 'quant-ref',
      }, execConfig)
      if (out.ok) {
        refPos = out.state
        refTrades += 1
      }
    }
  }
  const endBar = series.bars[Math.min(maxBar, series.bars.length - 1)]
  const endEquity = refPos.cash + refPos.totalShares * (endBar?.close ?? 0)
  const quantRefRetPct = startCash > 0 ? Number((((endEquity - startCash) / startCash) * 100).toFixed(2)) : 0

  return {
    buySignals: buySignals.length,
    sellSignals: sellSignals.length,
    buyAlignedCount,
    totalBuys: userBuys.length,
    sellAlignedCount,
    totalSells: userSells.length,
    buyAlignPct: userBuys.length > 0 ? Math.round((buyAlignedCount / userBuys.length) * 100) : null,
    sellAlignPct: userSells.length > 0 ? Math.round((sellAlignedCount / userSells.length) * 100) : null,
    quantRefRetPct,
    quantRefTrades: refTrades,
  }
}
