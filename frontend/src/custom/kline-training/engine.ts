import type { StatBucket, TradingMode, TrainingBar } from './api'
import type { EquityPoint } from './indicators'

export const BUY_TAGS = ['突破放量', '回踩均价线', '均线支撑', '弱转强', '低吸试错', '情绪追高'] as const
export const SELL_TAGS = ['计划止盈', '触发止损', '破位离场', '冲高减仓', '恐慌卖飞'] as const

export type TriggerType =
  | 'manual'
  | 'limit_buy'
  | 'limit_sell'
  | 'stop_loss'
  | 'gap_stop'
  | 'take_profit'
export type SizeBasis = 'equity' | 'cash'

export interface PendingOrder {
  id: string
  side: 'BUY' | 'SELL'
  limitPrice: number
  shares: number
  validDayIdx: number | null // minute mode: bar.day_idx; daily mode: target barIdx
  createdBarIdx: number
  createdStamp: string
  tag?: string
  stopLossPrice?: number | null
  takeProfitPrice?: number | null
  trailingPct?: number | null
  reservedCash: number
}

export interface LimitOrderOutcome {
  ok: boolean
  order?: PendingOrder
  message: string
  tone: 'buy' | 'sell' | 'warn' | 'neutral'
}

export interface TradeRecord {
  barIdx: number
  dayNum: number
  dayIdx?: number | null
  hhmm?: string | null
  side: 'BUY' | 'SELL'
  price: number
  shares: number
  amount: number
  fee: number
  pnl: number | null
  pnlPct?: number
  costBasis?: number
  tag?: string
  triggerType?: TriggerType
  maePct?: number | null
  mfePct?: number | null
  postExit10Pct?: number | null
  indicatorNote: string
}

export interface RiskPlan {
  stopLossPrice: number | null
  takeProfitPrice: number | null
  trailingPct: number | null
  highestSinceEntry: number
}

export interface ExecutionConfig {
  tradingMode: TradingMode
  feeRate: number
  stampDuty: number
  slippageBps: number
  lotSize: number
  isMinute: boolean
}

export interface PositionState {
  cash: number
  totalShares: number
  sellableShares: number
  lockedShares: number
  lockedDayIdx: number | null
  avgCost: number
  totalFees: number
  entryBarIdx: number | null
  minLowHeld: number | null
  maxHighHeld: number | null
  riskPlan: RiskPlan
}

export interface OrderOutcome {
  ok: boolean
  state: PositionState
  trade?: TradeRecord
  message: string
  tone: 'buy' | 'sell' | 'warn' | 'neutral'
}

export interface StepOutcome {
  state: PositionState
  trade?: TradeRecord
  trades: TradeRecord[]
  pendingOrders: PendingOrder[]
  expiredOrders: PendingOrder[]
  unlockedShares: number
  message?: string
  tone: 'sell' | 'warn' | 'neutral'
}

export interface RoundDiagnostics {
  payoffRatio: number | null
  expectancyPct: number | null
  profitFactor: number | null
  feeDragPct: number
  avgMaePct: number | null
  avgMfePct: number | null
  stopLossHits: number
  takeProfitHits: number
  enrichedTrades: TradeRecord[]
  tagStats: Record<string, StatBucket>
  slotStats: Record<string, StatBucket>
  insights: string[]
}

const EMPTY_RISK: RiskPlan = {
  stopLossPrice: null,
  takeProfitPrice: null,
  trailingPct: null,
  highestSinceEntry: 0,
}

export function calcCommission(notional: number, feeRate: number): number {
  if (feeRate <= 0 || notional <= 0) return 0
  return Math.max(5, notional * feeRate)
}

export function calcSellFee(notional: number, feeRate: number, stampDuty: number): number {
  if (notional <= 0) return 0
  const comm = calcCommission(notional, feeRate)
  const duty = stampDuty > 0 ? notional * stampDuty : 0
  return comm + duty
}

export function roundToLot(qty: number, lotSize: number): number {
  if (lotSize <= 1) return Math.max(0, Math.floor(qty))
  return Math.max(0, Math.floor(qty / lotSize) * lotSize)
}

export function isLimitUpBar(bar: TrainingBar): boolean {
  if (bar.limit_up == null || bar.limit_up <= 0) return false
  return bar.close >= bar.limit_up * 0.9985
}

export function isLimitDownBar(bar: TrainingBar): boolean {
  if (bar.limit_down == null || bar.limit_down <= 0) return false
  return bar.close <= bar.limit_down * 1.0015
}

export function classifyTimeSlot(hhmm: string | null | undefined): string {
  if (!hhmm) return '日线/全天'
  if (hhmm <= '10:00') return '09:30-10:00'
  if (hhmm <= '11:30') return '10:00-11:30'
  if (hhmm <= '14:30') return '13:00-14:30'
  return '14:30-15:00'
}

export function initPositionState(
  startCapital: number,
  startBar: TrainingBar | undefined,
  tradingMode: TradingMode,
  lotSize = 100,
): PositionState {
  if (tradingMode === 'base_t' && startBar && startBar.close > 0) {
    const budget = startCapital * 0.5
    let qty = roundToLot(budget / startBar.close, lotSize)
    if (qty <= 0) qty = Math.floor(budget / startBar.close)
    const cost = qty * startBar.close
    return {
      cash: startCapital - cost,
      totalShares: qty,
      sellableShares: qty,
      lockedShares: 0,
      lockedDayIdx: null,
      avgCost: qty > 0 ? startBar.close : 0,
      totalFees: 0,
      entryBarIdx: null,
      minLowHeld: startBar.close,
      maxHighHeld: startBar.close,
      riskPlan: { ...EMPTY_RISK, highestSinceEntry: startBar.close },
    }
  }
  return {
    cash: startCapital,
    totalShares: 0,
    sellableShares: 0,
    lockedShares: 0,
    lockedDayIdx: null,
    avgCost: 0,
    totalFees: 0,
    entryBarIdx: null,
    minLowHeld: null,
    maxHighHeld: null,
    riskPlan: { ...EMPTY_RISK },
  }
}

/**
 * Compute 1R (1% total equity risk) buy quantity rounded to lotSize.
 */
export function compute1RBuyQty(
  equity: number,
  cash: number,
  entryPrice: number,
  stopLossPrice: number | null,
  feeRate: number,
  slippageBps: number,
  lotSize = 100,
): number {
  if (equity <= 0 || cash <= 0 || entryPrice <= 0) return 0
  const fillPrice = entryPrice * (1 + slippageBps / 10_000)
  const riskBudget = equity * 0.01
  const perShareRisk =
    stopLossPrice != null && stopLossPrice > 0 && stopLossPrice < fillPrice
      ? fillPrice - stopLossPrice
      : fillPrice * 0.05
  const byRisk = riskBudget / Math.max(0.01, perShareRisk)
  const maxByCash = (cash - (feeRate > 0 ? 5 : 0)) / (fillPrice * (1 + feeRate))
  const raw = Math.min(byRisk, Math.max(0, maxByCash))
  const lotQty = roundToLot(raw, lotSize)
  return lotQty > 0 ? lotQty : Math.max(0, Math.floor(raw))
}

export function getReservedBuyCash(orders: readonly PendingOrder[]): number {
  return orders.reduce((sum, o) => (o.side === 'BUY' ? sum + o.reservedCash : sum), 0)
}

export function getReservedSellShares(orders: readonly PendingOrder[]): number {
  return orders.reduce((sum, o) => (o.side === 'SELL' ? sum + o.shares : sum), 0)
}

export function scalePendingOrders(orders: readonly PendingOrder[], ratio: number): PendingOrder[] {
  if (ratio <= 0 || !Number.isFinite(ratio)) return [...orders]
  return orders.map((o) => ({
    ...o,
    limitPrice: o.limitPrice * ratio,
    shares: Math.max(1, Math.round(o.shares / ratio)),
    stopLossPrice: o.stopLossPrice != null ? o.stopLossPrice * ratio : o.stopLossPrice,
    takeProfitPrice: o.takeProfitPrice != null ? o.takeProfitPrice * ratio : o.takeProfitPrice,
  }))
}

function computeTargetBuyQty(
  state: PositionState,
  basePrice: number,
  sizeRatio: number,
  sizeBasis: SizeBasis,
  config: ExecutionConfig,
  reservedCash = 0,
): { qty: number; lotRounded: boolean } {
  const availCash = Math.max(0, state.cash - reservedCash)
  if (basePrice <= 0 || availCash <= 0 || sizeRatio <= 0) {
    return { qty: 0, lotRounded: false }
  }
  const fillPrice = basePrice * (1 + config.slippageBps / 10_000)
  const equity = state.cash + state.totalShares * basePrice
  const baseCapital = sizeBasis === 'equity' ? equity : availCash
  const targetNotional = baseCapital * sizeRatio
  const useLot = config.tradingMode !== 't0' ? config.lotSize : 1
  const feeReserve = config.feeRate > 0 ? 5 : 0
  const maxAffordableShares = Math.max(
    0,
    (availCash - feeReserve) / (fillPrice * (1 + config.feeRate)),
  )
  const maxAffordableQty =
    useLot > 1 ? roundToLot(maxAffordableShares, useLot) : Math.floor(maxAffordableShares)
  const idealShares = targetNotional / basePrice

  let qty: number
  let lotRounded = false
  if (useLot > 1) {
    const desiredQty = Math.round(idealShares / useLot) * useLot
    qty = Math.min(desiredQty, maxAffordableQty)
    if (desiredQty !== Math.floor(idealShares)) {
      lotRounded = true
    }
    if (
      qty <= 0 &&
      maxAffordableQty === 0 &&
      availCash >= fillPrice + calcCommission(fillPrice, config.feeRate)
    ) {
      qty = Math.floor(Math.min(targetNotional, Math.max(0, availCash - feeReserve)) / (fillPrice * (1 + config.feeRate)))
    }
  } else {
    qty = Math.min(Math.floor(idealShares), maxAffordableQty)
  }

  while (qty > 0) {
    const notional = qty * fillPrice
    const fee = calcCommission(notional, config.feeRate)
    if (notional + fee <= availCash) break
    qty -= useLot > 1 && qty >= useLot ? useLot : 1
  }
  return { qty: Math.max(0, qty), lotRounded }
}

export function estimateBuyQty(
  state: PositionState,
  bar: TrainingBar | undefined,
  sizeRatio: number,
  sizeBasis: SizeBasis,
  config: ExecutionConfig,
  reservedCash = 0,
): { qty: number; notional: number; fee: number; equityPct: number; lotRounded: boolean } {
  if (!bar || bar.close <= 0 || state.cash <= 0) {
    return { qty: 0, notional: 0, fee: 0, equityPct: 0, lotRounded: false }
  }
  const fillPrice = bar.close * (1 + config.slippageBps / 10_000)
  const { qty, lotRounded } = computeTargetBuyQty(
    state,
    bar.close,
    sizeRatio,
    sizeBasis,
    config,
    reservedCash,
  )
  if (qty <= 0) return { qty: 0, notional: 0, fee: 0, equityPct: 0, lotRounded }
  const notional = qty * fillPrice
  const fee = calcCommission(notional, config.feeRate)
  const equity = state.cash + state.totalShares * bar.close
  const equityPct = equity > 0 ? Number(((notional / equity) * 100).toFixed(1)) : 0
  return { qty, notional, fee, equityPct, lotRounded }
}

export function estimateSellQty(
  state: PositionState,
  sizeRatio: number,
  config: ExecutionConfig,
  reservedSellShares = 0,
): number {
  const availSell = Math.max(0, state.sellableShares - reservedSellShares)
  if (availSell <= 0) return 0
  const raw = availSell * sizeRatio
  let qty =
    config.tradingMode !== 't0' && config.lotSize > 1
      ? roundToLot(raw, config.lotSize)
      : Math.round(raw)
  if (qty <= 0) qty = Math.min(availSell, Math.max(1, Math.round(raw)))
  return Math.min(availSell, qty)
}

export function executeOrderBuy(
  state: PositionState,
  bar: TrainingBar,
  barIdx: number,
  warmupEnd: number,
  opts: {
    sizeRatio?: number
    sizeBasis?: SizeBasis
    explicitQty?: number
    fillPriceOverride?: number
    noSlippage?: boolean
    stopLossPrice?: number | null
    takeProfitPrice?: number | null
    trailingPct?: number | null
    tag?: string
    triggerType?: TriggerType
    indicatorNote: string
  },
  config: ExecutionConfig,
): OrderOutcome {
  if (config.tradingMode !== 't0' && !opts.noSlippage && isLimitUpBar(bar)) {
    return {
      ok: false,
      state,
      message: '当前已封涨停板，A 股实盘规则下无法市价追入成交。',
      tone: 'warn',
    }
  }

  const basePrice = opts.fillPriceOverride ?? bar.close
  const fillPrice = opts.noSlippage ? basePrice : basePrice * (1 + config.slippageBps / 10_000)
  if (fillPrice <= 0) {
    return { ok: false, state, message: '当前价格异常，无法买入。', tone: 'warn' }
  }

  const useLot = config.tradingMode !== 't0' ? config.lotSize : 1
  let qty: number
  if (opts.explicitQty != null && opts.explicitQty > 0) {
    qty = useLot > 1 ? roundToLot(opts.explicitQty, useLot) : Math.floor(opts.explicitQty)
  } else {
    const ratio = opts.sizeRatio ?? 0.5
    const basis: SizeBasis = opts.sizeBasis ?? 'cash'
    qty = computeTargetBuyQty(state, basePrice, ratio, basis, config).qty
  }

  if (qty <= 0) {
    return { ok: false, state, message: '可用资金不足以买入 1 手（或 1 股）。', tone: 'warn' }
  }

  let notional = qty * fillPrice
  let fee = calcCommission(notional, config.feeRate)
  if (notional + fee > state.cash) {
    const affordable = (state.cash - (config.feeRate > 0 ? 5 : 0)) / (fillPrice * (1 + config.feeRate))
    qty = useLot > 1 ? roundToLot(affordable, useLot) : Math.floor(affordable)
    if (qty <= 0) {
      return { ok: false, state, message: '扣除佣金后可用资金不足，无法买入。', tone: 'warn' }
    }
    notional = qty * fillPrice
    fee = calcCommission(notional, config.feeRate)
  }

  const nextTotal = state.totalShares + qty
  const nextAvgCost = (state.avgCost * state.totalShares + notional) / nextTotal
  const isT1Locked = config.tradingMode !== 't0' && config.isMinute
  const nextSellable = isT1Locked ? state.sellableShares : state.sellableShares + qty
  const nextLocked = isT1Locked ? state.lockedShares + qty : state.lockedShares
  const nextLockedDay = isT1Locked ? (bar.day_idx ?? null) : state.lockedDayIdx

  const nextRisk: RiskPlan = {
    stopLossPrice: opts.stopLossPrice !== undefined ? opts.stopLossPrice : state.riskPlan.stopLossPrice,
    takeProfitPrice: opts.takeProfitPrice !== undefined ? opts.takeProfitPrice : state.riskPlan.takeProfitPrice,
    trailingPct: opts.trailingPct !== undefined ? opts.trailingPct : state.riskPlan.trailingPct,
    highestSinceEntry:
      state.totalShares > 0
        ? Math.max(state.riskPlan.highestSinceEntry, fillPrice, bar.high)
        : Math.max(fillPrice, bar.high),
  }

  const nextState: PositionState = {
    cash: state.cash - notional - fee,
    totalShares: nextTotal,
    sellableShares: nextSellable,
    lockedShares: nextLocked,
    lockedDayIdx: nextLockedDay,
    avgCost: nextAvgCost,
    totalFees: state.totalFees + fee,
    entryBarIdx: state.totalShares > 0 ? state.entryBarIdx : barIdx,
    minLowHeld: state.totalShares > 0 ? Math.min(state.minLowHeld ?? bar.low, bar.low) : Math.min(fillPrice, bar.low),
    maxHighHeld: state.totalShares > 0 ? Math.max(state.maxHighHeld ?? bar.high, bar.high) : Math.max(fillPrice, bar.high),
    riskPlan: nextRisk,
  }

  const triggerType = opts.triggerType ?? 'manual'
  const trade: TradeRecord = {
    barIdx,
    dayNum: Math.max(1, barIdx - warmupEnd + 1),
    dayIdx: bar.day_idx,
    hhmm: bar.hhmm,
    side: 'BUY',
    price: fillPrice,
    shares: qty,
    amount: notional,
    fee,
    pnl: null,
    tag: opts.tag,
    triggerType,
    indicatorNote: opts.indicatorNote,
  }

  const trigPrefix = triggerType === 'limit_buy' ? '【挂单成交】' : ''
  const lockHint = isT1Locked ? '（T+1 今买锁定，次日可卖）' : ''
  const feeHint = fee > 0 ? ` · 佣金 ¥${fee.toFixed(1)}` : ''
  return {
    ok: true,
    state: nextState,
    trade,
    message: `${trigPrefix}买入 ${qty} 股 @ ${fillPrice.toFixed(2)}${feeHint}${lockHint}`,
    tone: 'buy',
  }
}

export function executeOrderSell(
  state: PositionState,
  bar: TrainingBar,
  barIdx: number,
  warmupEnd: number,
  opts: {
    sizeRatio?: number
    explicitQty?: number
    closeAll?: boolean
    fillPriceOverride?: number
    noSlippage?: boolean
    tag?: string
    triggerType?: TriggerType
    indicatorNote: string
  },
  config: ExecutionConfig,
): OrderOutcome {
  if (state.totalShares <= 0) {
    return { ok: false, state, message: '当前为空仓状态，没有可卖出的持仓。', tone: 'warn' }
  }
  if (state.sellableShares <= 0) {
    return {
      ok: false,
      state,
      message: `A股 T+1 限制：当前 ${state.lockedShares} 股为今日买入锁定仓位，需推进到下一交易日 09:30 后解锁卖出。`,
      tone: 'warn',
    }
  }
  if (config.tradingMode !== 't0' && !opts.noSlippage && isLimitDownBar(bar) && opts.triggerType !== 'gap_stop') {
    return {
      ok: false,
      state,
      message: '当前已封跌停板，A 股实盘规则下流动性枯竭无法市价卖出。',
      tone: 'warn',
    }
  }

  const ratio = opts.sizeRatio ?? 0.5
  let qty: number
  if (opts.closeAll) {
    qty = state.sellableShares
  } else if (opts.explicitQty != null && opts.explicitQty > 0) {
    qty = Math.min(state.sellableShares, opts.explicitQty)
  } else {
    const raw = state.sellableShares * ratio
    qty = config.tradingMode !== 't0' && config.lotSize > 1 ? roundToLot(raw, config.lotSize) : Math.round(raw)
    if (qty <= 0) qty = Math.min(state.sellableShares, Math.max(1, Math.round(raw)))
  }
  qty = Math.min(state.sellableShares, qty)

  const basePrice = opts.fillPriceOverride ?? bar.close
  const fillPrice = opts.noSlippage ? basePrice : basePrice * (1 - config.slippageBps / 10_000)
  const proceeds = qty * fillPrice
  const fee = calcSellFee(proceeds, config.feeRate, config.stampDuty)
  const costBasis = state.avgCost
  const realizedPnl = (fillPrice - costBasis) * qty - fee
  const pnlPct = costBasis > 0 ? ((fillPrice - costBasis) / costBasis) * 100 : 0

  const maePct =
    costBasis > 0 && state.minLowHeld != null ? ((state.minLowHeld - costBasis) / costBasis) * 100 : null
  const mfePct =
    costBasis > 0 && state.maxHighHeld != null ? ((state.maxHighHeld - costBasis) / costBasis) * 100 : null

  const nextTotal = state.totalShares - qty
  const nextSellable = state.sellableShares - qty
  const isFlat = nextTotal <= 0

  const nextState: PositionState = {
    cash: state.cash + proceeds - fee,
    totalShares: nextTotal,
    sellableShares: nextSellable,
    lockedShares: state.lockedShares,
    lockedDayIdx: nextTotal <= 0 || state.lockedShares <= 0 ? null : state.lockedDayIdx,
    avgCost: isFlat ? 0 : state.avgCost,
    totalFees: state.totalFees + fee,
    entryBarIdx: isFlat ? null : state.entryBarIdx,
    minLowHeld: isFlat ? null : state.minLowHeld,
    maxHighHeld: isFlat ? null : state.maxHighHeld,
    riskPlan: isFlat ? { ...EMPTY_RISK } : state.riskPlan,
  }

  const trade: TradeRecord = {
    barIdx,
    dayNum: Math.max(1, barIdx - warmupEnd + 1),
    dayIdx: bar.day_idx,
    hhmm: bar.hhmm,
    side: 'SELL',
    price: fillPrice,
    shares: qty,
    amount: proceeds,
    fee,
    pnl: realizedPnl,
    pnlPct,
    costBasis,
    tag: opts.tag,
    triggerType: opts.triggerType ?? 'manual',
    maePct,
    mfePct,
    indicatorNote: opts.indicatorNote,
  }

  const sign = realizedPnl >= 0 ? '+' : ''
  const trigLabel =
    opts.triggerType === 'gap_stop'
      ? '【跳空止损】'
      : opts.triggerType === 'stop_loss'
        ? '【自动止损】'
        : opts.triggerType === 'take_profit'
          ? '【自动止盈】'
          : opts.triggerType === 'limit_sell'
            ? '【挂单成交】'
            : ''
  return {
    ok: true,
    state: nextState,
    trade,
    message: `${trigLabel}卖出 ${qty} 股 @ ${fillPrice.toFixed(2)}（${sign}¥${Math.round(realizedPnl)} / ${sign}${pnlPct.toFixed(2)}%，费 ¥${fee.toFixed(1)}）`,
    tone: 'sell',
  }
}

export function placeLimitOrder(
  state: PositionState,
  bar: TrainingBar,
  barIdx: number,
  existingOrders: readonly PendingOrder[],
  opts: {
    side: 'BUY' | 'SELL'
    limitPrice: number
    shares: number
    tag?: string
    stopLossPrice?: number | null
    takeProfitPrice?: number | null
    trailingPct?: number | null
    createdStamp?: string
  },
  config: ExecutionConfig,
): LimitOrderOutcome {
  const limitPrice = Number(opts.limitPrice.toFixed(4))
  if (!Number.isFinite(limitPrice) || limitPrice <= 0) {
    return { ok: false, message: '请输入有效的委托价格。', tone: 'warn' }
  }
  const useLot = config.tradingMode !== 't0' ? config.lotSize : 1
  const shares = useLot > 1 && opts.shares >= useLot ? roundToLot(opts.shares, useLot) : Math.floor(opts.shares)
  if (!Number.isFinite(shares) || shares <= 0) {
    return { ok: false, message: '请输入有效的委托股数（A 股需为 100 股整数倍）。', tone: 'warn' }
  }

  const isAfterClose = config.isMinute && bar.hhmm === '15:00'
  const validDayIdx = config.isMinute
    ? isAfterClose
      ? (bar.day_idx ?? 0) + 1
      : (bar.day_idx ?? 0)
    : barIdx + 1

  // Enforce current-day price limits only when order is valid for the same trading day
  if (config.tradingMode !== 't0' && config.isMinute && !isAfterClose) {
    if (bar.limit_up != null && bar.limit_up > 0 && limitPrice > bar.limit_up * 1.001) {
      return { ok: false, message: `委托价高于今日涨停价 ${bar.limit_up.toFixed(2)}，无法挂单。`, tone: 'warn' }
    }
    if (bar.limit_down != null && bar.limit_down > 0 && limitPrice < bar.limit_down * 0.999) {
      return { ok: false, message: `委托价低于今日跌停价 ${bar.limit_down.toFixed(2)}，无法挂单。`, tone: 'warn' }
    }
  }

  let reservedCash = 0
  if (opts.side === 'BUY') {
    const notional = limitPrice * shares
    const fee = calcCommission(notional, config.feeRate)
    reservedCash = notional + fee
    const availCash = state.cash - getReservedBuyCash(existingOrders)
    if (reservedCash > availCash) {
      return {
        ok: false,
        message: `可用资金不足（含已有挂单冻结）：需 ¥${Math.round(reservedCash).toLocaleString()}，剩余 ¥${Math.round(Math.max(0, availCash)).toLocaleString()}。`,
        tone: 'warn',
      }
    }
  } else {
    const reservedSell = getReservedSellShares(existingOrders)
    const availSell = isAfterClose
      ? Math.max(0, state.totalShares - reservedSell)
      : Math.max(0, state.sellableShares - reservedSell)
    if (availSell <= 0 && !isAfterClose && state.lockedShares > 0) {
      return {
        ok: false,
        message: `A股 T+1 限制：今日买入 ${state.lockedShares} 股已锁定，收盘后可挂次日卖单。`,
        tone: 'warn',
      }
    }
    if (shares > availSell) {
      return {
        ok: false,
        message: `可卖股数不足（含已有卖单冻结）：最多可挂 ${availSell} 股。`,
        tone: 'warn',
      }
    }
  }

  const order: PendingOrder = {
    id: `ord_${barIdx}_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
    side: opts.side,
    limitPrice,
    shares,
    validDayIdx,
    createdBarIdx: barIdx,
    createdStamp:
      opts.createdStamp ??
      (config.isMinute && bar.hhmm ? `D${(bar.day_idx ?? 0) + 1} ${bar.hhmm}` : `Bar ${barIdx + 1}`),
    tag: opts.tag,
    stopLossPrice: opts.stopLossPrice,
    takeProfitPrice: opts.takeProfitPrice,
    trailingPct: opts.trailingPct,
    reservedCash,
  }

  const validityHint = isAfterClose
    ? `次日 D${(validDayIdx ?? 0) + 1} 收盘自动作废`
    : config.isMinute
      ? '当日收盘自动作废'
      : '次日收盘未成自动作废'

  return {
    ok: true,
    order,
    message: `已挂${opts.side === 'BUY' ? '买' : '卖'}单：${shares} 股 @ ${limitPrice.toFixed(2)}（${validityHint}）`,
    tone: opts.side === 'BUY' ? 'buy' : 'sell',
  }
}

export function advanceBarStep(
  state: PositionState,
  prevBar: TrainingBar | undefined,
  nextBar: TrainingBar,
  nextIdx: number,
  warmupEnd: number,
  config: ExecutionConfig,
  indicatorNote: string,
  pendingOrders: readonly PendingOrder[] = [],
): StepOutcome {
  let curr = state
  let unlockedShares = 0
  const filledTrades: TradeRecord[] = []
  const expiredOrders: PendingOrder[] = []
  const notes: string[] = []
  let tone: 'sell' | 'warn' | 'neutral' = 'neutral'

  // 1. Cross-day housekeeping: expire stale orders & unlock T+1 shares
  const crossedDay =
    config.isMinute &&
    prevBar != null &&
    nextBar.day_idx != null &&
    prevBar.day_idx != null &&
    nextBar.day_idx !== prevBar.day_idx

  let activePending: PendingOrder[] = []
  if (crossedDay) {
    for (const o of pendingOrders) {
      if (o.validDayIdx != null && nextBar.day_idx != null && o.validDayIdx < nextBar.day_idx) {
        expiredOrders.push(o)
      } else {
        activePending.push(o)
      }
    }
    if (curr.lockedShares > 0) {
      unlockedShares = curr.lockedShares
      curr = {
        ...curr,
        sellableShares: curr.sellableShares + curr.lockedShares,
        lockedShares: 0,
        lockedDayIdx: null,
      }
      notes.push(`新交易日开盘：昨日锁定 ${unlockedShares} 股已解锁为可卖。`)
    }
  } else {
    activePending = [...pendingOrders]
  }

  // 2. Match eligible limit orders FIFO on nextBar (price improvement on gap opens, 0 slippage)
  const remainingAfterMatch: PendingOrder[] = []
  const isOneWordLimitUp =
    config.tradingMode !== 't0' &&
    nextBar.limit_up != null &&
    nextBar.limit_up > 0 &&
    nextBar.low >= nextBar.limit_up * 0.9985
  const isOneWordLimitDown =
    config.tradingMode !== 't0' &&
    nextBar.limit_down != null &&
    nextBar.limit_down > 0 &&
    nextBar.high <= nextBar.limit_down * 1.0015

  for (const o of activePending) {
    const eligible = config.isMinute
      ? o.validDayIdx == null || o.validDayIdx === nextBar.day_idx
      : o.validDayIdx == null || o.validDayIdx === nextIdx
    if (!eligible) {
      remainingAfterMatch.push(o)
      continue
    }

    if (o.side === 'BUY') {
      if (!isOneWordLimitUp && nextBar.low <= o.limitPrice) {
        const fillP = Math.min(o.limitPrice, nextBar.open)
        const res = executeOrderBuy(
          curr,
          nextBar,
          nextIdx,
          warmupEnd,
          {
            explicitQty: o.shares,
            fillPriceOverride: fillP,
            noSlippage: true,
            stopLossPrice: o.stopLossPrice,
            takeProfitPrice: o.takeProfitPrice,
            trailingPct: o.trailingPct,
            tag: o.tag,
            triggerType: 'limit_buy',
            indicatorNote: indicatorNote ? `限价挂单 · ${indicatorNote}` : '限价挂单成交',
          },
          config,
        )
        if (res.ok && res.trade) {
          curr = res.state
          filledTrades.push(res.trade)
          notes.push(res.message)
          continue
        }
      }
      remainingAfterMatch.push(o)
    } else {
      if (!isOneWordLimitDown && curr.sellableShares > 0 && nextBar.high >= o.limitPrice) {
        const fillP = Math.max(o.limitPrice, nextBar.open)
        const execQty = Math.min(o.shares, curr.sellableShares)
        const res = executeOrderSell(
          curr,
          nextBar,
          nextIdx,
          warmupEnd,
          {
            explicitQty: execQty,
            fillPriceOverride: fillP,
            noSlippage: true,
            tag: o.tag,
            triggerType: 'limit_sell',
            indicatorNote: indicatorNote ? `限价挂单 · ${indicatorNote}` : '限价挂单成交',
          },
          config,
        )
        if (res.ok && res.trade) {
          curr = res.state
          filledTrades.push(res.trade)
          notes.push(res.message)
          tone = 'sell'
          continue
        }
      }
      remainingAfterMatch.push(o)
    }
  }
  activePending = remainingAfterMatch

  // 3. Update MAE/MFE extremes & evaluate bracket stop-loss / take-profit triggers
  if (curr.totalShares > 0) {
    const minLowHeld = curr.minLowHeld != null ? Math.min(curr.minLowHeld, nextBar.low) : nextBar.low
    const maxHighHeld = curr.maxHighHeld != null ? Math.max(curr.maxHighHeld, nextBar.high) : nextBar.high
    let riskPlan = curr.riskPlan
    const highest = Math.max(riskPlan.highestSinceEntry || 0, nextBar.high)
    let sl = riskPlan.stopLossPrice
    if (riskPlan.trailingPct != null && riskPlan.trailingPct > 0) {
      const trailCandidate = highest * (1 - riskPlan.trailingPct / 100)
      sl = sl == null ? trailCandidate : Math.max(sl, trailCandidate)
    }
    riskPlan = { ...riskPlan, highestSinceEntry: highest, stopLossPrice: sl }
    curr = { ...curr, minLowHeld, maxHighHeld, riskPlan }

    const tp = riskPlan.takeProfitPrice
    if (sl != null && sl > 0 && nextBar.low <= sl) {
      if (curr.sellableShares <= 0) {
        notes.push(`盘中跌破止损线 ${sl.toFixed(2)}，但因 T+1 今日买入锁定无法卖出，请注意隔夜风险！`)
        tone = 'warn'
      } else {
        const isGap = nextBar.open <= sl
        const fillOverride = isGap ? nextBar.open : sl
        const res = executeOrderSell(
          curr,
          nextBar,
          nextIdx,
          warmupEnd,
          {
            closeAll: true,
            fillPriceOverride: fillOverride,
            tag: '触发止损',
            triggerType: isGap ? 'gap_stop' : 'stop_loss',
            indicatorNote,
          },
          config,
        )
        if (res.ok && res.trade) {
          curr = res.state
          filledTrades.push(res.trade)
          notes.push(res.message)
          tone = 'sell'
        } else {
          notes.push(res.message)
          tone = 'warn'
        }
      }
    } else if (tp != null && tp > 0 && nextBar.high >= tp && curr.sellableShares > 0) {
      const fillOverride = nextBar.open >= tp ? nextBar.open : tp
      const res = executeOrderSell(
        curr,
        nextBar,
        nextIdx,
        warmupEnd,
        {
          closeAll: true,
          fillPriceOverride: fillOverride,
          tag: '计划止盈',
          triggerType: 'take_profit',
          indicatorNote,
        },
        config,
      )
      if (res.ok && res.trade) {
        curr = res.state
        filledTrades.push(res.trade)
        notes.push(res.message)
        tone = 'sell'
      }
    }
  }

  // If flat, drop any orphaned sell limit orders
  if (curr.totalShares <= 0) {
    activePending = activePending.filter((o) => o.side !== 'SELL')
  }

  // 4. Day-end automatic expiration (交易日结束挂单作废)
  const shouldExpireNow = config.isMinute ? nextBar.hhmm === '15:00' : true
  if (shouldExpireNow && activePending.length > 0) {
    const kept: PendingOrder[] = []
    for (const o of activePending) {
      const isDue = config.isMinute
        ? o.validDayIdx == null || o.validDayIdx <= (nextBar.day_idx ?? 0)
        : o.validDayIdx == null || o.validDayIdx <= nextIdx
      if (isDue) {
        expiredOrders.push(o)
      } else {
        kept.push(o)
      }
    }
    activePending = kept
  }

  if (expiredOrders.length > 0) {
    notes.push(`交易日结束，${expiredOrders.length} 笔未成交挂单已自动作废。`)
    if (tone === 'neutral') tone = 'warn'
  }

  return {
    state: curr,
    trade: filledTrades[0],
    trades: filledTrades,
    pendingOrders: activePending,
    expiredOrders,
    unlockedShares,
    message: notes.length > 0 ? notes.join(' ') : undefined,
    tone,
  }
}

export function scalePositionState(state: PositionState, ratio: number): PositionState {
  if (ratio <= 0 || !Number.isFinite(ratio)) return state
  return {
    ...state,
    totalShares: state.totalShares > 0 ? Math.max(1, Math.round(state.totalShares / ratio)) : 0,
    sellableShares: state.sellableShares > 0 ? Math.max(1, Math.round(state.sellableShares / ratio)) : 0,
    lockedShares: state.lockedShares > 0 ? Math.max(1, Math.round(state.lockedShares / ratio)) : 0,
    avgCost: state.avgCost * ratio,
    minLowHeld: state.minLowHeld != null ? state.minLowHeld * ratio : null,
    maxHighHeld: state.maxHighHeld != null ? state.maxHighHeld * ratio : null,
    riskPlan: {
      stopLossPrice: state.riskPlan.stopLossPrice != null ? state.riskPlan.stopLossPrice * ratio : null,
      takeProfitPrice: state.riskPlan.takeProfitPrice != null ? state.riskPlan.takeProfitPrice * ratio : null,
      trailingPct: state.riskPlan.trailingPct,
      highestSinceEntry: state.riskPlan.highestSinceEntry * ratio,
    },
  }
}

export function computeRoundDiagnostics(
  trades: readonly TradeRecord[],
  bars: readonly TrainingBar[],
  equityCurve: readonly EquityPoint[],
  startEquity: number,
  totalFees: number,
): RoundDiagnostics {
  const enrichedTrades: TradeRecord[] = trades.map((t) => {
    if (t.side !== 'SELL') return t
    const futureIdx = Math.min(bars.length - 1, t.barIdx + 10)
    const futureClose = bars[futureIdx]?.close
    const postExit10Pct =
      futureIdx > t.barIdx && futureClose != null && t.price > 0
        ? ((futureClose - t.price) / t.price) * 100
        : null
    return { ...t, postExit10Pct }
  })

  const sells = enrichedTrades.filter((t) => t.side === 'SELL')
  const wins = sells.filter((t) => (t.pnl ?? 0) > 0)
  const losses = sells.filter((t) => (t.pnl ?? 0) < 0)

  const avgWinPct = wins.length ? wins.reduce((a, b) => a + (b.pnlPct ?? 0), 0) / wins.length : null
  const avgLossPct = losses.length
    ? Math.abs(losses.reduce((a, b) => a + (b.pnlPct ?? 0), 0) / losses.length)
    : null
  const payoffRatio =
    avgWinPct != null && avgLossPct != null && avgLossPct > 0 ? Number((avgWinPct / avgLossPct).toFixed(2)) : null

  const grossProfit = wins.reduce((a, b) => a + Math.max(0, b.pnl ?? 0), 0)
  const grossLoss = Math.abs(losses.reduce((a, b) => a + Math.min(0, b.pnl ?? 0), 0))
  const profitFactor = grossLoss > 0 ? Number((grossProfit / grossLoss).toFixed(2)) : null

  const expectancyPct = sells.length
    ? Number((sells.reduce((a, b) => a + (b.pnlPct ?? 0), 0) / sells.length).toFixed(2))
    : null

  const maeVals = sells.map((t) => t.maePct).filter((v): v is number => v != null && Number.isFinite(v))
  const mfeVals = sells.map((t) => t.mfePct).filter((v): v is number => v != null && Number.isFinite(v))
  const avgMaePct = maeVals.length ? Number((maeVals.reduce((a, b) => a + b, 0) / maeVals.length).toFixed(2)) : null
  const avgMfePct = mfeVals.length ? Number((mfeVals.reduce((a, b) => a + b, 0) / mfeVals.length).toFixed(2)) : null

  const stopLossHits = sells.filter((t) => t.triggerType === 'stop_loss' || t.triggerType === 'gap_stop').length
  const takeProfitHits = sells.filter((t) => t.triggerType === 'take_profit').length
  const feeDragPct = startEquity > 0 ? Number(((totalFees / startEquity) * 100).toFixed(2)) : 0

  const tagStats: Record<string, StatBucket> = {}
  const slotStats: Record<string, StatBucket> = {}
  const addBucket = (map: Record<string, StatBucket>, key: string, pnl: number, retPct: number) => {
    const existing = map[key] ?? { count: 0, wins: 0, total_pnl: 0, avg_ret_pct: 0 }
    const count = existing.count + 1
    const winsN = existing.wins + (pnl > 0 ? 1 : 0)
    const totalPnl = existing.total_pnl + pnl
    const avgRet = (existing.avg_ret_pct * existing.count + retPct) / count
    map[key] = {
      count,
      wins: winsN,
      total_pnl: Number(totalPnl.toFixed(2)),
      avg_ret_pct: Number(avgRet.toFixed(2)),
    }
  }

  for (const s of sells) {
    const slot = classifyTimeSlot(s.hhmm)
    addBucket(slotStats, slot, s.pnl ?? 0, s.pnlPct ?? 0)
    if (s.tag) {
      addBucket(tagStats, s.tag, s.pnl ?? 0, s.pnlPct ?? 0)
    }
  }
  for (const b of enrichedTrades.filter((t) => t.side === 'BUY' && t.tag)) {
    // Pair buy tag with next sell if available for attribution
    const nextSell = sells.find((s) => s.barIdx > b.barIdx)
    if (nextSell) {
      addBucket(tagStats, b.tag!, nextSell.pnl ?? 0, nextSell.pnlPct ?? 0)
    }
  }

  // Generate plain-Chinese behavioral insights
  const insights: string[] = []
  if (sells.length === 0) {
    insights.push('本轮尚未产生平仓记录，建议完成至少 1~2 次完整买卖闭环以评估盈亏比与纪律。')
  } else {
    if (payoffRatio != null && payoffRatio < 1.0) {
      insights.push(`盈亏比仅 ${payoffRatio.toFixed(2)}（亏大赚小），建议严格执行预设止损并让盈利单多拿一段。`)
    } else if (payoffRatio != null && payoffRatio >= 2.0) {
      insights.push(`盈亏比达到 ${payoffRatio.toFixed(2)}，风控与截断亏损执行优异。`)
    }
    if (avgMfePct != null && avgMfePct > 2.5 && expectancyPct != null && expectancyPct < avgMfePct * 0.4) {
      insights.push(`平均持仓最大浮盈（MFE）为 +${avgMfePct.toFixed(2)}%，但单笔期望仅 ${expectancyPct >= 0 ? '+' : ''}${expectancyPct.toFixed(2)}%，存在过早止盈倾向。`)
    }
    if (stopLossHits > 0) {
      insights.push(`本轮自动触发止损 ${stopLossHits} 次，成功守住单笔最大亏损边界。`)
    }
    const postMiss = sells.filter((s) => (s.postExit10Pct ?? 0) > 2.5).length
    if (postMiss >= 1) {
      insights.push(`有 ${postMiss} 笔卖出后 10 根 K 线内上涨超 2.5%，复盘时可在图上点击流水核查是否卖飞。`)
    }
    if (feeDragPct >= 0.3) {
      insights.push(`本轮交易摩擦成本占本金 ${feeDragPct.toFixed(2)}%，高频出手需警惕手续费侵蚀净值。`)
    }
    if (equityCurve.length >= 2) {
      const last = equityCurve[equityCurve.length - 1]
      const alpha = ((last.equity - last.bench) / startEquity) * 100
      if (alpha > 0.5) {
        insights.push(`本轮跑赢同期买入持有基准 +${alpha.toFixed(2)}%，择时/仓位控制产生正超额。`)
      }
    }
  }

  return {
    payoffRatio,
    expectancyPct,
    profitFactor,
    feeDragPct,
    avgMaePct,
    avgMfePct,
    stopLossHits,
    takeProfitHits,
    enrichedTrades,
    tagStats,
    slotStats,
    insights,
  }
}

export function findJumpTargetIdx(
  bars: readonly TrainingBar[],
  currentIdx: number,
  mode: 'lunch' | 'late' | 'close' | 'next_open',
): number {
  const lastIdx = bars.length - 1
  if (currentIdx >= lastIdx) return lastIdx
  const curDay = bars[currentIdx]?.day_idx ?? 0

  for (let i = currentIdx + 1; i <= lastIdx; i++) {
    const b = bars[i]
    const bDay = b.day_idx ?? curDay
    const hhmm = b.hhmm ?? ''
    if (mode === 'next_open') {
      if (bDay > curDay) return i
    } else if (mode === 'close') {
      if (bDay === curDay && hhmm >= '15:00') return i
      if (bDay > curDay) return i - 1
    } else if (mode === 'late') {
      if (bDay === curDay && hhmm >= '14:30') return i
      if (bDay > curDay) return i
    } else if (mode === 'lunch') {
      if (bDay === curDay && hhmm >= '11:30') return i
      if (bDay > curDay) return i
    }
  }
  return lastIdx
}
