import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, Bird, ChevronDown, ChevronUp, GripVertical, Loader2, Radar, RefreshCw, RotateCcw, ShieldAlert, X, ZoomIn, ZoomOut } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/cn'
import {
  drawBlindBox,
  INTERVAL_LABELS,
  SCENARIO_FILTER_LABELS,
  SYMBOL_POOL_LABELS,
  TRADING_MODE_LABELS,
  useSaveTrainingRound,
  type BarInterval,
  type BlindBoxPayload,
  type DataSourceMode,
  type IndicatorConfig,
  type TrainingSessionRecord,
} from './api'
import { buildCallAuctionScenario, type CallAuctionScenario } from './auction'
import {
  advanceBarStep,
  BUY_TAGS,
  compute1RBuyQty,
  computeRoundDiagnostics,
  estimateBuyQty,
  estimateSellQty,
  executeOrderBuy,
  executeOrderSell,
  findJumpTargetIdx,
  getReservedBuyCash,
  getReservedSellShares,
  initPositionState,
  placeLimitOrder,
  scalePendingOrders,
  scalePositionState,
  SELL_TAGS,
  type ExecutionConfig,
  type PendingOrder,
  type PositionState,
  type SizeBasis,
  type TradeRecord,
} from './engine'
import {
  computeDailySeries,
  getNormalizationFactor,
  getPrecomputedSeriesAt,
  getSignalSummary,
  normalizeContextBars,
  precomputeMTFStore,
  type EquityPoint,
  type SignalTone,
} from './indicators'
import {
  CallAuctionMiniCanvas,
  getChartWindowRange,
  MacdCanvas,
  MainKlineCanvas,
  VolCanvas,
} from './KlineTrainingCharts'
import { RoundReviewModal, type RoundReviewMetrics } from './RoundReviewModal'
import { TrainingPetCompanion } from './TrainingPetCompanion'
import {
  computeQuantAlignmentSummary,
  detectEdgeQuantSignals,
  evaluateTrainingQuantAt,
  type TrainingQuantMarker,
} from './quantWatch'
import { quantToPetSignal } from '@/custom/desktop-watch/pet/signalHub'
import type { PetSignal } from '@/custom/desktop-watch/pet/contracts'
import { SortableTable } from '@/components/SortableTable'

interface Props {
  session: TrainingSessionRecord
  onBackToList: () => void
  onOpenSummary: (session: TrainingSessionRecord) => void
}

const SIZE_PRESETS = [
  { value: 0.1, label: '10%', hint: '试仓' },
  { value: 0.2, label: '20%', hint: '1/5' },
  { value: 0.25, label: '25%', hint: '1/4' },
  { value: 0.3333, label: '33%', hint: '1/3' },
  { value: 0.5, label: '50%', hint: '1/2' },
  { value: 1, label: '100%', hint: '全仓' },
] as const

const SPEED_OPTIONS = [
  { label: '0.5x', ms: 3000, hint: '3.0秒/根' },
  { label: '1x', ms: 1800, hint: '1.8秒/根' },
  { label: '2x', ms: 900, hint: '0.9秒/根' },
  { label: '4x', ms: 450, hint: '0.45秒/根' },
] as const

type StopLossPreset = 'off' | '3' | '5' | 'atr2'
type TakeProfitPreset = 'off' | '10' | '2r' | '3r'
type FeedbackTone = 'neutral' | 'buy' | 'sell' | 'warn'
type ViewTimeframe = '1m' | '5m' | '15m' | '30m' | '60m' | 'daily' | 'weekly'
type PanelId = 'main' | 'sub2' | 'sub3'
type LayoutSlot = 'topLeft' | 'topRight' | 'bottomWide'

const DEFAULT_PANEL_SLOTS: Record<LayoutSlot, PanelId> = {
  topLeft: 'sub2',
  topRight: 'sub3',
  bottomWide: 'main',
}

function getAllowedViewTimeframes(baseInterval: BarInterval): ViewTimeframe[] {
  switch (baseInterval) {
    case '1m':
      return ['1m', '5m', '15m', '30m', '60m', 'daily']
    case '5m':
      return ['5m', '15m', '30m', '60m', 'daily']
    case '15m':
      return ['15m', '30m', '60m', 'daily']
    case '30m':
      return ['30m', '60m', 'daily']
    case '60m':
      return ['60m', 'daily']
    default:
      return ['daily', 'weekly']
  }
}

function getDefaultPanel2Tf(baseInterval: BarInterval): ViewTimeframe {
  if (baseInterval === '1m' || baseInterval === '5m' || baseInterval === '15m') return '30m'
  if (baseInterval === '30m') return '60m'
  return 'daily'
}

function viewTimeframeLabel(tf: ViewTimeframe): string {
  if (tf === 'daily') return '日K'
  if (tf === 'weekly') return '周K'
  return tf
}

function signalToneClass(tone: SignalTone): string {
  switch (tone) {
    case 'bull':
      return 'text-bull font-medium'
    case 'bear':
      return 'text-bear font-medium'
    case 'warn':
      return 'text-warning font-medium'
    case 'accent':
      return 'text-accent font-medium'
    default:
      return 'text-secondary'
  }
}

export function TrainingWorkspace({ session, onBackToList, onOpenSummary }: Props) {
  const saveRound = useSaveTrainingRound()
  const baseInterval: BarInterval = session.bar_interval ?? '1d'
  const isMinuteSession = baseInterval !== '1d'
  const tradingMode = session.trading_mode ?? 't1'

  const allowedViews = useMemo(() => getAllowedViewTimeframes(baseInterval), [baseInterval])
  const defaultView: ViewTimeframe = isMinuteSession ? (baseInterval as ViewTimeframe) : 'daily'

  const roundStartCash = useMemo(() => {
    if (session.rounds.length === 0) return session.initial_cash
    return session.rounds[session.rounds.length - 1].end_equity
  }, [session.initial_cash, session.rounds])

  const execConfig: ExecutionConfig = useMemo(
    () => ({
      tradingMode,
      feeRate: session.fee_rate ?? 0.00025,
      stampDuty: session.stamp_duty ?? 0.0005,
      slippageBps: session.slippage_bps ?? 5.0,
      lotSize: 100,
      isMinute: isMinuteSession,
    }),
    [tradingMode, session.fee_rate, session.stamp_duty, session.slippage_bps, isMinuteSession],
  )

  const [roundNum, setRoundNum] = useState(() => session.rounds.length + 1)
  const [sourceOverride, setSourceOverride] = useState<DataSourceMode | null>(null)
  const [blindBox, setBlindBox] = useState<BlindBoxPayload | null>(null)
  const [loadingBox, setLoadingBox] = useState(true)
  const [boxError, setBoxError] = useState<string | null>(null)

  const [currentIdx, setCurrentIdx] = useState(0)
  const [viewTf, setViewTf] = useState<ViewTimeframe>(defaultView)
  const [layoutMode, setLayoutMode] = useState<'triple' | 'single'>(
    isMinuteSession ? 'triple' : 'single',
  )
  const [panel2Tf, setPanel2Tf] = useState<ViewTimeframe>(() => getDefaultPanel2Tf(baseInterval))
  const [panel3Tf, setPanel3Tf] = useState<ViewTimeframe>('daily')
  const [enabledPanels, setEnabledPanels] = useState({ p2: true, p3: true })
  const [panelSlots, setPanelSlots] = useState<Record<LayoutSlot, PanelId>>(DEFAULT_PANEL_SLOTS)
  const [draggingPanel, setDraggingPanel] = useState<PanelId | null>(null)
  const [dragOverSlot, setDragOverSlot] = useState<LayoutSlot | null>(null)
  const [pauseOnDayCross, setPauseOnDayCross] = useState(isMinuteSession)
  const [dayBanner, setDayBanner] = useState<{
    kind: 'close' | 'new_day'
    title: string
    detail: string
    gapPct?: number
  } | null>(null)
  const [normalizePrice, setNormalizePrice] = useState(session.default_normalize)
  const [indicators, setIndicators] = useState<IndicatorConfig>({
    ...session.default_indicators,
    vwap: session.default_indicators.vwap ?? isMinuteSession,
  })
  const [sizePreset, setSizePreset] = useState(0.5)
  const [sizeBasis, setSizeBasis] = useState<SizeBasis>('equity')
  const [selectedTag, setSelectedTag] = useState<string>('')
  const [auctionState, setAuctionState] = useState<{
    scenario: CallAuctionScenario
    tickIdx: number
    targetBarIdx: number
  } | null>(null)
  const [auctionPlaying, setAuctionPlaying] = useState(false)
  const [enableAuctionDrill] = useState(isMinuteSession)
  const [pendingOrders, setPendingOrders] = useState<PendingOrder[]>([])
  const [orderMode, setOrderMode] = useState<'market' | 'limit'>('market')
  const [limitPriceInput, setLimitPriceInput] = useState('')
  const [limitQtyInput, setLimitQtyInput] = useState('')
  const [slPreset, setSlPreset] = useState<StopLossPreset>(() => {
    const defSl = session.default_stop_loss_pct ?? 5
    if (defSl <= 0) return 'off'
    if (defSl <= 3.5) return '3'
    return '5'
  })
  const [tpPreset, setTpPreset] = useState<TakeProfitPreset>('off')
  const [trailingStop, setTrailingStop] = useState(false)

  const [visibleSlots, setVisibleSlots] = useState<number>(isMinuteSession ? 48 : 56)
  const [panOffset, setPanOffset] = useState(0)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)
  const [hoverIdx2, setHoverIdx2] = useState<number | null>(null)
  const [hoverIdx3, setHoverIdx3] = useState<number | null>(null)
  const [highlightedTradeIdx, setHighlightedTradeIdx] = useState<number | null>(null)

  const [pos, setPos] = useState<PositionState>(() =>
    initPositionState(roundStartCash, undefined, tradingMode, 100),
  )
  const [trades, setTrades] = useState<TradeRecord[]>([])
  const [equityCurve, setEquityCurve] = useState<EquityPoint[]>([])

  const [isFinished, setIsFinished] = useState(false)
  const [roundSaved, setRoundSaved] = useState(false)
  const [autoPlaying, setAutoPlaying] = useState(false)
  const [speedMs, setSpeedMs] = useState(1800)
  const [logExpanded, setLogExpanded] = useState(false)
  const [feedback, setFeedback] = useState<{ msg: string; tone: FeedbackTone }>({
    msg: '观察指标信号后下单，或点击下方推进 K 线。',
    tone: 'neutral',
  })

  const [reviewOpen, setReviewOpen] = useState(false)
  const [reviewMetrics, setReviewMetrics] = useState<RoundReviewMetrics | null>(null)

  const [quantWatchOn, setQuantWatchOn] = useState<boolean>(() => {
    try { return localStorage.getItem('tsp-kt-quant-watch') !== '0' } catch { return true }
  })
  const [petCompanionOn, setPetCompanionOn] = useState<boolean>(() => {
    try { return localStorage.getItem('tsp-kt-pet-companion') !== '0' } catch { return true }
  })
  const [quantSignalLog, setQuantSignalLog] = useState<TrainingQuantMarker[]>([])
  const quantSignalLogRef = useRef<TrainingQuantMarker[]>([])
  const [companionSignal, setCompanionSignal] = useState<PetSignal | null>(null)

  const toggleQuantWatch = () => {
    setQuantWatchOn((prev) => {
      const next = !prev
      try { localStorage.setItem('tsp-kt-quant-watch', next ? '1' : '0') } catch { /* ignore */ }
      return next
    })
  }
  const togglePetCompanion = () => {
    setPetCompanionOn((prev) => {
      const next = !prev
      try { localStorage.setItem('tsp-kt-pet-companion', next ? '1' : '0') } catch { /* ignore */ }
      return next
    })
  }

  const excludedKeysRef = useRef<string[]>(session.rounds.map((r) => r.scenario_key))
  useEffect(() => {
    const known = new Set(excludedKeysRef.current)
    for (const r of session.rounds) known.add(r.scenario_key)
    excludedKeysRef.current = [...known]
  }, [session.rounds])

  const loadBlindBox = useCallback(
    async (
      targetRoundNum: number,
      startCapital: number,
      mode: DataSourceMode,
      extraExclude?: string,
    ) => {
      setAutoPlaying(false)
      setLoadingBox(true)
      setBoxError(null)
      setReviewOpen(false)
      setReviewMetrics(null)
      setHighlightedTradeIdx(null)
      setPanOffset(0)
      setDayBanner(null)
      setAuctionState(null)
      setAuctionPlaying(false)
      setPendingOrders([])
      setLimitPriceInput('')
      setLimitQtyInput('')
      quantSignalLogRef.current = []
      setQuantSignalLog([])
      setCompanionSignal(null)

      if (extraExclude && !excludedKeysRef.current.includes(extraExclude)) {
        excludedKeysRef.current.push(extraExclude)
      }

      try {
        const box = await drawBlindBox({
          data_source: mode,
          bar_interval: baseInterval,
          symbol_pool: mode === 'real' ? (session.symbol_pool ?? 'market') : 'market',
          scenario_filter: session.scenario_filter ?? 'any',
          exclude_keys: excludedKeysRef.current,
        })
        if (!excludedKeysRef.current.includes(box.scenario_key)) {
          excludedKeysRef.current.push(box.scenario_key)
        }
        const series = computeDailySeries(box.bars, box.warmup_end, normalizePrice)
        const startBar = series.bars[box.warmup_end]
        const startClose = startBar?.close ?? 100
        const initState = initPositionState(startCapital, startBar, tradingMode, 100)

        setBlindBox(box)
        setRoundNum(targetRoundNum)
        setCurrentIdx(box.warmup_end)
        setPos(initState)
        setTrades([])
        setHoverIdx(null)
        setIsFinished(false)
        setRoundSaved(false)
        setEquityCurve([
          {
            idx: box.warmup_end,
            equity: startCapital,
            bench: startCapital,
            basePrice: startClose,
          },
        ])
        const modeHint =
          tradingMode === 'base_t'
            ? `已配置 50% 昨日底仓（${initState.sellableShares} 股可卖），专注日内正/倒 T 降成本。`
            : tradingMode === 't1' && isMinuteSession
              ? '已启用 A 股实盘 T+1、100 股一手与涨跌停限制。'
              : `初始资金 ¥${Math.round(startCapital).toLocaleString()}，对照纪律观察信号后下单。`
        setFeedback({ msg: `第 ${targetRoundNum} 轮盲盒已就绪：${modeHint}`, tone: 'neutral' })
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? err.message
            : err instanceof Error
              ? err.message
              : '盲盒样本加载失败，请稍后重试。'
        setBoxError(msg)
      } finally {
        setLoadingBox(false)
      }
    },
    [baseInterval, isMinuteSession, normalizePrice, tradingMode],
  )

  const initialLoadedRef = useRef(false)
  useEffect(() => {
    if (initialLoadedRef.current) return
    initialLoadedRef.current = true
    void loadBlindBox(session.rounds.length + 1, roundStartCash, session.data_source)
  }, [loadBlindBox, roundStartCash, session.data_source, session.rounds.length])

  const normFactor = useMemo(() => {
    if (!blindBox) return 1
    return getNormalizationFactor(blindBox.bars, blindBox.warmup_end, normalizePrice)
  }, [blindBox, normalizePrice])

  const baseSeries = useMemo(() => {
    if (!blindBox) return computeDailySeries([], 0, normalizePrice)
    return computeDailySeries(blindBox.bars, blindBox.warmup_end, normalizePrice)
  }, [blindBox, normalizePrice])

  const normalizedDailyContext = useMemo(() => {
    if (!blindBox?.daily_context?.length) return []
    return normalizeContextBars(blindBox.daily_context, normFactor)
  }, [blindBox?.daily_context, normFactor])

  // Precompute ALL higher timeframes & causal indicators ONCE per blind-box load (zero playback stutter!)
  const mtfStore = useMemo(() => {
    if (baseSeries.bars.length === 0) return {}
    return precomputeMTFStore(baseSeries.bars, normalizedDailyContext, baseInterval)
  }, [baseSeries.bars, normalizedDailyContext, baseInterval])

  const liveDailySeries = useMemo(() => {
    if (!isMinuteSession) return null
    return getPrecomputedSeriesAt(mtfStore.daily, currentIdx)
  }, [isMinuteSession, mtfStore.daily, currentIdx])

  const buildRangeForTf = useCallback(
    (tf: ViewTimeframe, slots: number, pan: number) => {
      if (!blindBox) return null
      if (tf === 'weekly') {
        const wTimeline = mtfStore.weekly
        const wSeries = getPrecomputedSeriesAt(wTimeline, currentIdx)
        if (!wTimeline || !wSeries) return null
        return getChartWindowRange(
          wSeries,
          Math.max(0, wSeries.bars.length - 1),
          Math.floor(blindBox.warmup_end / 5),
          {
            isWeekly: true,
            viewLabel: '周K',
            visibleSlots: Math.min(slots, 72),
            panOffset: pan,
            mapTradeIdx: (baseBarIdx) => wTimeline.baseToBucket[baseBarIdx] ?? 0,
          },
        )
      }
      if (isMinuteSession && tf === 'daily') {
        const dTimeline = mtfStore.daily
        const dSeries = getPrecomputedSeriesAt(dTimeline, currentIdx)
        if (!dTimeline || !dSeries) return null
        return getChartWindowRange(
          dSeries,
          Math.max(0, dSeries.bars.length - 1),
          dTimeline.contextCount,
          {
            isDailyFromMinute: true,
            contextCount: dTimeline.contextCount,
            viewLabel: '日K',
            visibleSlots: slots,
            panOffset: pan,
            mapTradeIdx: (baseBarIdx) => dTimeline.baseToBucket[baseBarIdx] ?? dSeries.bars.length - 1,
          },
        )
      }
      if (isMinuteSession && tf !== baseInterval) {
        const timeline = mtfStore[tf]
        const series = getPrecomputedSeriesAt(timeline, currentIdx)
        if (timeline && series) {
          const warmupBucket = timeline.baseToBucket[Math.min(blindBox.warmup_end, baseSeries.bars.length - 1)] ?? 0
          return getChartWindowRange(
            series,
            Math.max(0, series.bars.length - 1),
            warmupBucket,
            {
              isMinute: true,
              viewLabel: tf,
              visibleSlots: slots,
              panOffset: pan,
              mapTradeIdx: (baseBarIdx) => timeline.baseToBucket[baseBarIdx] ?? series.bars.length - 1,
            },
          )
        }
      }
      return getChartWindowRange(baseSeries, currentIdx, blindBox.warmup_end, {
        isMinute: isMinuteSession,
        viewLabel: isMinuteSession ? baseInterval : '日K',
        visibleSlots: slots,
        panOffset: pan,
      })
    },
    [blindBox, mtfStore, isMinuteSession, baseSeries, currentIdx, baseInterval],
  )

  const activeRange = useMemo(
    () => buildRangeForTf(viewTf, visibleSlots, panOffset),
    [buildRangeForTf, viewTf, visibleSlots, panOffset],
  )

  const range2 = useMemo(
    () => (isMinuteSession && layoutMode === 'triple' && enabledPanels.p2 ? buildRangeForTf(panel2Tf, 36, 0) : null),
    [isMinuteSession, layoutMode, enabledPanels.p2, buildRangeForTf, panel2Tf],
  )

  const range3 = useMemo(
    () => (isMinuteSession && layoutMode === 'triple' && enabledPanels.p3 ? buildRangeForTf(panel3Tf, 42, 0) : null),
    [isMinuteSession, layoutMode, enabledPanels.p3, buildRangeForTf, panel3Tf],
  )

  const isDefaultLayout =
    panelSlots.topLeft === DEFAULT_PANEL_SLOTS.topLeft &&
    panelSlots.topRight === DEFAULT_PANEL_SLOTS.topRight &&
    panelSlots.bottomWide === DEFAULT_PANEL_SLOTS.bottomWide

  const swapPanelIntoSlot = useCallback((sourcePanel: PanelId, targetSlot: LayoutSlot) => {
    setPanelSlots((prev) => {
      const targetPanel = prev[targetSlot]
      if (targetPanel === sourcePanel) return prev
      const sourceSlot = (Object.keys(prev) as LayoutSlot[]).find((s) => prev[s] === sourcePanel)
      if (!sourceSlot) return prev
      return {
        ...prev,
        [sourceSlot]: targetPanel,
        [targetSlot]: sourcePanel,
      }
    })
  }, [])

  const maxBar = blindBox ? blindBox.bars.length - 1 : 0
  const warmupEnd = blindBox ? blindBox.warmup_end : 0
  const currentBar = baseSeries.bars[currentIdx]
  const currentPrice = currentBar?.close ?? 0

  const appendEquityPoint = useCallback(
    (
      curve: EquityPoint[],
      barIdx: number,
      nextCash: number,
      nextShares: number,
    ): EquityPoint[] => {
      const b = baseSeries.bars[barIdx]
      if (!b || curve.length === 0) return curve
      const basePrice = curve[0].basePrice
      const equity = nextCash + nextShares * b.close
      const bench = roundStartCash * (b.close / basePrice)
      const last = curve[curve.length - 1]
      if (last && last.idx === barIdx) {
        return [...curve.slice(0, -1), { idx: barIdx, equity, bench, basePrice }]
      }
      return [...curve, { idx: barIdx, equity, bench, basePrice }]
    },
    [baseSeries.bars, roundStartCash],
  )

  const finishRound = useCallback(
    (
      curveOverride?: EquityPoint[],
      posOverride?: PositionState,
      tradesOverride?: TradeRecord[],
    ) => {
      if (!blindBox) return
      setAutoPlaying(false)
      setIsFinished(true)

      const usePos = posOverride ?? pos
      const useTrades = tradesOverride ?? trades
      const finalCurve = appendEquityPoint(
        curveOverride ?? equityCurve,
        currentIdx,
        usePos.cash,
        usePos.totalShares,
      )
      setEquityCurve(finalCurve)

      const lastPt = finalCurve[finalCurve.length - 1] ?? {
        equity: roundStartCash,
        bench: roundStartCash,
      }
      const endEquity = Math.round(lastPt.equity)
      const stratRet = ((lastPt.equity - roundStartCash) / roundStartCash) * 100
      const benchRet = ((lastPt.bench - roundStartCash) / roundStartCash) * 100
      const sells = useTrades.filter((t) => t.side === 'SELL')
      const wins = sells.filter((t) => (t.pnl ?? 0) > 0).length
      const winRate = sells.length > 0 ? Math.round((wins / sells.length) * 100) : 0

      let peak = roundStartCash
      let maxDD = 0
      for (const pt of finalCurve) {
        if (pt.equity > peak) peak = pt.equity
        const dd = peak > 0 ? (peak - pt.equity) / peak : 0
        if (dd > maxDD) maxDD = dd
      }
      const maxDDPct = Number((maxDD * 100).toFixed(2))

      const diag = computeRoundDiagnostics(
        useTrades,
        baseSeries.bars,
        finalCurve,
        roundStartCash,
        usePos.totalFees,
      )
      setTrades(diag.enrichedTrades)

      const quantSummary = computeQuantAlignmentSummary(
        quantSignalLogRef.current,
        useTrades,
        baseSeries,
        warmupEnd,
        Math.max(warmupEnd, currentIdx),
        roundStartCash,
        execConfig,
      )

      const metrics: RoundReviewMetrics = {
        roundNum,
        stratRet: Number(stratRet.toFixed(2)),
        benchRet: Number(benchRet.toFixed(2)),
        winRate,
        sellCount: sells.length,
        maxDDPct,
        startEquity: Math.round(roundStartCash),
        endEquity,
        payoffRatio: diag.payoffRatio,
        expectancyPct: diag.expectancyPct,
        profitFactor: diag.profitFactor,
        totalFees: Number(usePos.totalFees.toFixed(2)),
        feeDragPct: diag.feeDragPct,
        avgMaePct: diag.avgMaePct,
        avgMfePct: diag.avgMfePct,
        stopLossHits: diag.stopLossHits,
        takeProfitHits: diag.takeProfitHits,
        tagStats: diag.tagStats,
        slotStats: diag.slotStats,
        insights: diag.insights,
        quantSummary,
      }
      setReviewMetrics(metrics)
      setReviewOpen(true)

      if (!roundSaved) {
        setRoundSaved(true)
        saveRound.mutate({
          sessionId: session.id,
          round: {
            round_num: roundNum,
            data_source: blindBox.data_source,
            bar_interval: baseInterval,
            trading_mode: tradingMode,
            scenario_key: blindBox.scenario_key,
            blind_box_label: blindBox.blind_box_label,
            reveal_title: blindBox.reveal.title,
            reveal_desc: blindBox.reveal.desc,
            symbol: blindBox.reveal.symbol,
            stock_name: blindBox.reveal.stock_name,
            start_date: blindBox.reveal.start_date,
            end_date: blindBox.reveal.end_date,
            start_equity: Math.round(roundStartCash),
            end_equity: endEquity,
            strat_ret: metrics.stratRet,
            bench_ret: metrics.benchRet,
            win_rate: winRate,
            trade_count: useTrades.length,
            max_dd: maxDDPct,
            payoff_ratio: diag.payoffRatio,
            expectancy_pct: diag.expectancyPct,
            profit_factor: diag.profitFactor,
            total_fees: Number(usePos.totalFees.toFixed(2)),
            avg_mae_pct: diag.avgMaePct,
            avg_mfe_pct: diag.avgMfePct,
            stop_loss_hits: diag.stopLossHits,
            take_profit_hits: diag.takeProfitHits,
            tag_stats: diag.tagStats,
            slot_stats: diag.slotStats,
          },
        })
      }
    },
    [
      appendEquityPoint,
      baseInterval,
      baseSeries.bars,
      blindBox,
      currentIdx,
      equityCurve,
      pos,
      roundNum,
      roundSaved,
      roundStartCash,
      saveRound,
      session.id,
      trades,
      tradingMode,
    ],
  )

  const handleStartNextRound = useCallback(() => {
    const nextNum = session.rounds.length + 1
    const nextCapital =
      session.rounds.length > 0
        ? session.rounds[session.rounds.length - 1].end_equity
        : session.initial_cash
    const mode = sourceOverride ?? session.data_source
    void loadBlindBox(nextNum, nextCapital, mode)
  }, [loadBlindBox, session.data_source, session.initial_cash, session.rounds, sourceOverride])

  const stepToTarget = useCallback(
    (targetIdx: number) => {
      if (!blindBox || loadingBox) return
      if (isFinished) {
        handleStartNextRound()
        return
      }
      const target = Math.min(maxBar, Math.max(currentIdx + 1, targetIdx))
      let nextPos = pos
      let nextTrades = trades
      let nextCurve = equityCurve
      let nextPending = pendingOrders
      let totalExpiredCount = 0
      let lastMsg: { msg: string; tone: FeedbackTone } | null = null
      let crossedInfo: { dayNum: number; gapPct: number; unlocked: number } | null = null
      let actualTarget = target

      for (let idx = currentIdx + 1; idx <= target; idx++) {
        const prevB = baseSeries.bars[idx - 1]
        const nextB = baseSeries.bars[idx]
        if (!nextB) break
        const sigNote = getSignalSummary(baseSeries, idx)
          .slice(0, 2)
          .map((s) => `${s.label}:${s.text}`)
          .join('；')
        const outcome = advanceBarStep(
          nextPos,
          prevB,
          nextB,
          idx,
          warmupEnd,
          execConfig,
          sigNote,
          nextPending,
        )
        nextPos = outcome.state
        nextPending = outcome.pendingOrders
        totalExpiredCount += outcome.expiredOrders.length
        if (outcome.trades.length > 0) {
          nextTrades = [...nextTrades, ...outcome.trades]
          lastMsg = { msg: outcome.message ?? '触发自动条件单成交', tone: outcome.tone }
        } else if (outcome.message) {
          lastMsg = { msg: outcome.message, tone: outcome.tone === 'warn' ? 'warn' : 'neutral' }
        }
        nextCurve = appendEquityPoint(nextCurve, idx, nextPos.cash, nextPos.totalShares)

        // 零未来函数量化盯盘边沿信号检测 + 陪练桌宠联动
        const prevQ = evaluateTrainingQuantAt(baseSeries, idx - 1, {
          isMinute: isMinuteSession,
          pos: nextPos,
        })
        const currQ = evaluateTrainingQuantAt(baseSeries, idx, {
          isMinute: isMinuteSession,
          pos: nextPos,
        })
        const stamp = isMinuteSession && nextB.hhmm
          ? `D${(nextB.day_idx ?? 0) + 1} ${nextB.hhmm}`
          : `Day ${idx - warmupEnd + 1}`
        const edgeMarkers = detectEdgeQuantSignals(prevQ, currQ, idx, stamp)
        if (edgeMarkers.length > 0) {
          quantSignalLogRef.current = [...quantSignalLogRef.current, ...edgeMarkers].slice(-120)
          const top = edgeMarkers[0]
          if (petCompanionOn) {
            setCompanionSignal(
              quantToPetSignal(
                {
                  signalId: `${top.barIdx}:${top.title}`,
                  name: '训练标的',
                  action: top.action,
                  strength: top.strength,
                  title: top.title,
                  reason: `${stamp} · ${top.reason}`,
                  held: nextPos.totalShares > 0,
                  cooldownMs: 0,
                },
                Date.now(),
              ),
            )
          }
        }

        if (
          isMinuteSession &&
          prevB &&
          nextB.day_idx != null &&
          prevB.day_idx != null &&
          nextB.day_idx !== prevB.day_idx
        ) {
          const gapPct = prevB.close > 0 ? ((nextB.open - prevB.close) / prevB.close) * 100 : 0
          crossedInfo = {
            dayNum: nextB.day_idx + 1,
            gapPct,
            unlocked: outcome.unlockedShares,
          }
          if (autoPlaying && pauseOnDayCross) {
            actualTarget = idx
            break
          }
        }
      }

      setPos(nextPos)
      setTrades(nextTrades)
      setPendingOrders(nextPending)
      setCurrentIdx(actualTarget)
      setEquityCurve(nextCurve)
      setQuantSignalLog(quantSignalLogRef.current)
      setPanOffset(0)
      if (lastMsg) setFeedback(lastMsg)

      const landedBar = baseSeries.bars[actualTarget]
      if (crossedInfo) {
        setDayBanner({
          kind: 'new_day',
          title: `已跨入新交易日 D${crossedInfo.dayNum}（${landedBar?.hhmm ?? '09:35'} 开盘）`,
          detail:
            crossedInfo.unlocked > 0
              ? `隔夜跳空 ${crossedInfo.gapPct >= 0 ? '+' : ''}${crossedInfo.gapPct.toFixed(2)}% · 昨日 T+1 锁定 ${crossedInfo.unlocked} 股已自动解锁可卖`
              : `隔夜跳空 ${crossedInfo.gapPct >= 0 ? '+' : ''}${crossedInfo.gapPct.toFixed(2)}% · 请重新评估日K大势与昨收位置`,
          gapPct: crossedInfo.gapPct,
        })
        if (pauseOnDayCross && autoPlaying) {
          setAutoPlaying(false)
        }
      } else if (isMinuteSession && landedBar?.hhmm === '15:00') {
        const dNum = (landedBar.day_idx ?? 0) + 1
        setDayBanner({
          kind: 'close',
          title: `D${dNum} 今日已收盘（15:00）`,
          detail: `本日交易结束，下一根将跨入 D${dNum + 1} 开盘。${
            totalExpiredCount > 0 ? `已自动作废 ${totalExpiredCount} 笔未成交挂单。` : '可先核对持仓、日K形态与止损位。'
          }`,
        })
        if (pauseOnDayCross && autoPlaying) {
          setAutoPlaying(false)
        }
      } else if (isMinuteSession && landedBar?.hhmm && landedBar.hhmm >= '09:45') {
        setDayBanner(null)
      }

      if (actualTarget >= maxBar) {
        finishRound(nextCurve, nextPos, nextTrades)
      }
    },
    [
      appendEquityPoint,
      baseSeries,
      blindBox,
      currentIdx,
      equityCurve,
      execConfig,
      finishRound,
      handleStartNextRound,
      isFinished,
      isMinuteSession,
      loadingBox,
      maxBar,
      pauseOnDayCross,
      autoPlaying,
      pendingOrders,
      petCompanionOn,
      pos,
      trades,
      warmupEnd,
    ],
  )

  const stepBars = useCallback(
    (n: number) => stepToTarget(currentIdx + n),
    [currentIdx, stepToTarget],
  )

  const handleJump = useCallback(
    (mode: 'lunch' | 'late' | 'close' | 'next_open') => {
      if (!blindBox || loadingBox || isFinished) return
      const target = findJumpTargetIdx(baseSeries.bars, currentIdx, mode)
      if (target > currentIdx) {
        stepToTarget(target)
      }
    },
    [baseSeries.bars, blindBox, currentIdx, isFinished, loadingBox, stepToTarget],
  )

  const computeBracketPrices = useCallback(
    (entryPrice: number) => {
      let slPrice: number | null = null
      let trailingPct: number | null = null
      if (slPreset === '3') {
        slPrice = entryPrice * 0.97
        if (trailingStop) trailingPct = 3
      } else if (slPreset === '5') {
        slPrice = entryPrice * 0.95
        if (trailingStop) trailingPct = 5
      } else if (slPreset === 'atr2') {
        const atr = baseSeries.atr14[currentIdx]
        const dist = atr != null && atr > 0 ? atr * 2 : entryPrice * 0.05
        slPrice = Math.max(0.01, entryPrice - dist)
        if (trailingStop) trailingPct = Math.max(1, (dist / entryPrice) * 100)
      }

      let tpPrice: number | null = null
      const rDist = slPrice != null ? Math.max(entryPrice * 0.01, entryPrice - slPrice) : entryPrice * 0.05
      if (tpPreset === '10') tpPrice = entryPrice * 1.1
      else if (tpPreset === '2r') tpPrice = entryPrice + rDist * 2
      else if (tpPreset === '3r') tpPrice = entryPrice + rDist * 3

      return { slPrice, tpPrice, trailingPct }
    },
    [baseSeries.atr14, currentIdx, slPreset, tpPreset, trailingStop],
  )

  const handleBuy = useCallback(
    (explicitQty?: number) => {
      if (isFinished || !currentBar) return
      const sigNote = getSignalSummary(baseSeries, currentIdx)
        .slice(0, 2)
        .map((s) => `${s.label}:${s.text}`)
        .join('；')
      const { slPrice, tpPrice, trailingPct } = computeBracketPrices(currentBar.close)
      const outcome = executeOrderBuy(
        pos,
        currentBar,
        currentIdx,
        warmupEnd,
        {
          sizeRatio: explicitQty ? undefined : sizePreset,
          sizeBasis,
          explicitQty,
          stopLossPrice: slPrice,
          takeProfitPrice: tpPrice,
          trailingPct,
          tag: selectedTag || undefined,
          indicatorNote: sigNote,
        },
        execConfig,
      )
      setFeedback({ msg: outcome.message, tone: outcome.tone })
      if (!outcome.ok || !outcome.trade) return
      setPos(outcome.state)
      setTrades((prev) => [...prev, outcome.trade!])
      setEquityCurve((prev) =>
        appendEquityPoint(prev, currentIdx, outcome.state.cash, outcome.state.totalShares),
      )
    },
    [
      appendEquityPoint,
      baseSeries,
      computeBracketPrices,
      currentBar,
      currentIdx,
      execConfig,
      isFinished,
      pos,
      selectedTag,
      sizeBasis,
      sizePreset,
      warmupEnd,
    ],
  )

  const handleOpenCallAuction = useCallback(() => {
    if (!blindBox || !isMinuteSession || currentIdx >= maxBar) return
    const nextIdx = currentIdx + 1
    const prevB = baseSeries.bars[currentIdx]
    const nextB = baseSeries.bars[nextIdx]
    if (!prevB || !nextB || prevB.day_idx === nextB.day_idx) return
    setAutoPlaying(false)
    const scenario = buildCallAuctionScenario(
      prevB.close,
      nextB,
      (nextB.day_idx ?? 0) + 1,
      roundNum * 97 + currentIdx,
    )
    setAuctionPlaying(false)
    setAuctionState({ scenario, tickIdx: 0, targetBarIdx: nextIdx })
  }, [baseSeries.bars, blindBox, currentIdx, isMinuteSession, maxBar, roundNum])

  // Auto-step call auction 15s ticks smoothly
  useEffect(() => {
    if (!auctionPlaying || !auctionState) return
    const lastIdx = auctionState.scenario.ticks.length - 1
    if (auctionState.tickIdx >= lastIdx) {
      setAuctionPlaying(false)
      return
    }
    const id = window.setInterval(() => {
      setAuctionState((s) => {
        if (!s) return null
        const maxT = s.scenario.ticks.length - 1
        if (s.tickIdx >= maxT) {
          setAuctionPlaying(false)
          return s
        }
        return { ...s, tickIdx: s.tickIdx + 1 }
      })
    }, 140)
    return () => window.clearInterval(id)
  }, [auctionPlaying, auctionState])

  const reservedBuyCash = useMemo(() => getReservedBuyCash(pendingOrders), [pendingOrders])
  const reservedSellShares = useMemo(() => getReservedSellShares(pendingOrders), [pendingOrders])

  const handlePlaceLimitOrder = useCallback(
    (side: 'BUY' | 'SELL') => {
      if (isFinished || !currentBar) return
      const parsedPrice = Number(limitPriceInput)
      const priceToUse = Number.isFinite(parsedPrice) && parsedPrice > 0 ? parsedPrice : currentBar.close
      const parsedQty = Number(limitQtyInput)
      const defaultQty =
        side === 'BUY'
          ? estimateBuyQty(pos, currentBar, sizePreset, sizeBasis, execConfig, reservedBuyCash).qty
          : estimateSellQty(pos, sizePreset, execConfig, reservedSellShares)
      const qtyToUse = Number.isFinite(parsedQty) && parsedQty > 0 ? parsedQty : defaultQty
      const { slPrice, tpPrice, trailingPct } =
        side === 'BUY' ? computeBracketPrices(priceToUse) : { slPrice: null, tpPrice: null, trailingPct: null }

      const outcome = placeLimitOrder(
        pos,
        currentBar,
        currentIdx,
        pendingOrders,
        {
          side,
          limitPrice: priceToUse,
          shares: qtyToUse,
          tag: selectedTag || undefined,
          stopLossPrice: slPrice,
          takeProfitPrice: tpPrice,
          trailingPct,
        },
        execConfig,
      )
      setFeedback({ msg: outcome.message, tone: outcome.tone })
      if (!outcome.ok || !outcome.order) return
      setPendingOrders((prev) => [...prev, outcome.order!])
    },
    [
      computeBracketPrices,
      currentBar,
      currentIdx,
      execConfig,
      isFinished,
      limitPriceInput,
      limitQtyInput,
      pendingOrders,
      pos,
      reservedBuyCash,
      reservedSellShares,
      selectedTag,
      sizeBasis,
      sizePreset,
    ],
  )

  const handleCancelOrder = useCallback((id: string) => {
    setPendingOrders((prev) => prev.filter((o) => o.id !== id))
    setFeedback({ msg: '已撤销挂单，冻结资金/股数已释放。', tone: 'neutral' })
  }, [])

  const handleCancelAllOrders = useCallback(() => {
    setPendingOrders([])
    setFeedback({ msg: '已全部撤单。', tone: 'neutral' })
  }, [])

  const handleAuctionOrder = useCallback(
    (side: 'buy' | 'sell') => {
      if (!auctionState) return
      const { scenario, targetBarIdx } = auctionState
      const targetBar = baseSeries.bars[targetBarIdx]
      if (!targetBar) return
      const realOpen = scenario.finalOpen
      // Unlock T+1 shares from previous day before 09:25 call auction match
      let workingPos = pos
      if (workingPos.lockedShares > 0) {
        workingPos = {
          ...workingPos,
          sellableShares: workingPos.sellableShares + workingPos.lockedShares,
          lockedShares: 0,
          lockedDayIdx: null,
        }
      }
      const note = `集合竞价09:25定盘(${scenario.scriptLabel})`
      if (side === 'buy') {
        const { slPrice, tpPrice, trailingPct } = computeBracketPrices(realOpen)
        const outcome = executeOrderBuy(
          workingPos,
          targetBar,
          targetBarIdx,
          warmupEnd,
          {
            sizeRatio: sizePreset,
            sizeBasis,
            fillPriceOverride: realOpen,
            stopLossPrice: slPrice,
            takeProfitPrice: tpPrice,
            trailingPct,
            tag: selectedTag || '竞价试仓',
            indicatorNote: note,
          },
          execConfig,
        )
        setFeedback({ msg: outcome.message, tone: outcome.tone })
        if (!outcome.ok || !outcome.trade) return
        setPos(outcome.state)
        setTrades((prev) => [...prev, { ...outcome.trade!, hhmm: '09:25' }])
      } else {
        const outcome = executeOrderSell(
          workingPos,
          targetBar,
          targetBarIdx,
          warmupEnd,
          {
            sizeRatio: sizePreset,
            closeAll: sizePreset >= 0.99,
            fillPriceOverride: realOpen,
            tag: selectedTag || '竞价兑现',
            triggerType: 'manual',
            indicatorNote: note,
          },
          execConfig,
        )
        setFeedback({ msg: outcome.message, tone: outcome.tone })
        if (!outcome.ok || !outcome.trade) return
        setPos(outcome.state)
        setTrades((prev) => [...prev, { ...outcome.trade!, hhmm: '09:25' }])
      }
    },
    [auctionState, baseSeries.bars, computeBracketPrices, execConfig, pos, selectedTag, sizeBasis, sizePreset, warmupEnd],
  )

  const handleSell = useCallback(
    (closeAll = false) => {
      if (isFinished || !currentBar) return
      const sigNote = getSignalSummary(baseSeries, currentIdx)
        .slice(0, 2)
        .map((s) => `${s.label}:${s.text}`)
        .join('；')
      const outcome = executeOrderSell(
        pos,
        currentBar,
        currentIdx,
        warmupEnd,
        {
          sizeRatio: sizePreset,
          closeAll,
          tag: selectedTag || undefined,
          triggerType: 'manual',
          indicatorNote: sigNote,
        },
        execConfig,
      )
      setFeedback({ msg: outcome.message, tone: outcome.tone })
      if (!outcome.ok || !outcome.trade) return
      setPos(outcome.state)
      setTrades((prev) => [...prev, outcome.trade!])
      setEquityCurve((prev) =>
        appendEquityPoint(prev, currentIdx, outcome.state.cash, outcome.state.totalShares),
      )
    },
    [
      appendEquityPoint,
      baseSeries,
      currentBar,
      currentIdx,
      execConfig,
      isFinished,
      pos,
      selectedTag,
      sizePreset,
      warmupEnd,
    ],
  )

  const equity = pos.cash + pos.totalShares * currentPrice
  const oneRStop = useMemo(() => {
    if (!currentBar) return null
    return computeBracketPrices(currentBar.close).slPrice
  }, [computeBracketPrices, currentBar])

  const oneRQty = useMemo(() => {
    if (!currentBar) return 0
    return compute1RBuyQty(
      equity,
      pos.cash,
      currentBar.close,
      oneRStop,
      execConfig.feeRate,
      execConfig.slippageBps,
      execConfig.tradingMode === 't0' ? 1 : 100,
    )
  }, [currentBar, equity, execConfig.feeRate, execConfig.slippageBps, execConfig.tradingMode, oneRStop, pos.cash])

  // Stabilized auto-play timer (never tears down interval per bar!)
  const stepOneRef = useRef<() => void>(() => {})
  stepOneRef.current = () => stepBars(1)

  useEffect(() => {
    if (!autoPlaying || isFinished || loadingBox) return
    const id = window.setInterval(() => {
      stepOneRef.current()
    }, speedMs)
    return () => window.clearInterval(id)
  }, [autoPlaying, isFinished, loadingBox, speedMs])

  // Full trader keyboard shortcuts
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (reviewOpen || loadingBox) return
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return
      if (e.key === 'ArrowRight') {
        e.preventDefault()
        stepBars(1)
      } else if (e.code === 'Space') {
        e.preventDefault()
        if (!isFinished) setAutoPlaying((v) => !v)
      } else if (e.key === 'b' || e.key === 'B') {
        e.preventDefault()
        handleBuy()
      } else if (e.key === 's' || e.key === 'S') {
        e.preventDefault()
        handleSell(false)
      } else if (e.key === 'c' || e.key === 'C') {
        e.preventDefault()
        handleSell(true)
      } else if (e.key === 'm' || e.key === 'M') {
        if (isMinuteSession) {
          e.preventDefault()
          setViewTf((cur) => (cur === 'daily' ? (baseInterval as ViewTimeframe) : 'daily'))
          setPanOffset(0)
          setHoverIdx(null)
        }
      } else if (e.key >= '1' && e.key <= '6') {
        const idx = Number(e.key) - 1
        if (SIZE_PRESETS[idx]) setSizePreset(SIZE_PRESETS[idx].value)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [baseInterval, handleBuy, handleSell, isFinished, isMinuteSession, loadingBox, reviewOpen, stepBars])

  const handleToggleNormalize = (checked: boolean) => {
    if (!blindBox) {
      setNormalizePrice(checked)
      return
    }
    const oldSeries = computeDailySeries(blindBox.bars, blindBox.warmup_end, normalizePrice)
    const newSeries = computeDailySeries(blindBox.bars, blindBox.warmup_end, checked)
    const oldPrice = oldSeries.bars[currentIdx]?.close || 1
    const newPrice = newSeries.bars[currentIdx]?.close || 1
    const ratio = newPrice / oldPrice
    setPos((prev) => scalePositionState(prev, ratio))
    setTrades((prev) => prev.map((t) => ({ ...t, price: t.price * ratio })))
    setPendingOrders((prev) => scalePendingOrders(prev, ratio))
    setNormalizePrice(checked)
  }

  // Readout calculations
  const readoutIdx = useMemo(() => {
    if (!activeRange) return 0
    if (hoverIdx != null && hoverIdx <= activeRange.endIdx) return hoverIdx
    return activeRange.endIdx
  }, [activeRange, hoverIdx])

  const readoutBar = activeRange?.series.bars[readoutIdx]
  const prevReadoutBar = activeRange?.series.bars[Math.max(0, readoutIdx - 1)]
  const readoutChg =
    readoutBar && prevReadoutBar && prevReadoutBar.close > 0
      ? ((readoutBar.close - prevReadoutBar.close) / prevReadoutBar.close) * 100
      : 0

  const posValue = pos.totalShares * currentPrice
  const totalRet = roundStartCash > 0 ? ((equity - roundStartCash) / roundStartCash) * 100 : 0
  const cumRet =
    session.initial_cash > 0 ? ((equity - session.initial_cash) / session.initial_cash) * 100 : 0
  const unrealPnl = pos.totalShares > 0 ? (currentPrice - pos.avgCost) * pos.totalShares : 0
  const unrealPct =
    pos.totalShares > 0 && pos.avgCost > 0 ? ((currentPrice - pos.avgCost) / pos.avgCost) * 100 : 0
  const posPct = equity > 0 ? Math.round((posValue / equity) * 100) : 0

  const signals = getSignalSummary(baseSeries, currentIdx)
  const quantSnap = useMemo(
    () =>
      evaluateTrainingQuantAt(baseSeries, currentIdx, {
        isMinute: isMinuteSession,
        pos,
        liveDailySeries,
      }),
    [baseSeries, currentIdx, isMinuteSession, pos, liveDailySeries],
  )
  const stepNow = Math.max(1, currentIdx - warmupEnd + 1)
  const totalSteps = Math.max(1, maxBar - warmupEnd + 1)
  const hasSubChart = indicators.vol || indicators.macd

  // Daily trend summary strip for minute sessions
  const dailyTrendSnapshot = useMemo(() => {
    if (!liveDailySeries || liveDailySeries.bars.length === 0) return null
    const idx = liveDailySeries.bars.length - 1
    const b = liveDailySeries.bars[idx]
    const ma5 = liveDailySeries.ma5[idx]
    const ma20 = liveDailySeries.ma20[idx]
    const ma60 = liveDailySeries.ma60[idx]
    const dif = liveDailySeries.macd.dif[idx]
    const dea = liveDailySeries.macd.dea[idx]
    const hist = liveDailySeries.macd.hist[idx]
    let maState = '均线交织'
    let maTone: SignalTone = 'neutral'
    if (ma5 != null && ma20 != null && ma60 != null) {
      if (ma5 > ma20 && ma20 > ma60) {
        maState = '日线多头'
        maTone = 'bull'
      } else if (ma5 < ma20 && ma20 < ma60) {
        maState = '日线空头'
        maTone = 'bear'
      }
    } else if (ma5 != null && ma20 != null) {
      maState = ma5 >= ma20 ? 'MA5≥MA20' : 'MA5<MA20'
      maTone = ma5 >= ma20 ? 'bull' : 'bear'
    }
    const dayPct =
      currentBar?.prev_close && currentBar.prev_close > 0
        ? ((currentBar.close - currentBar.prev_close) / currentBar.prev_close) * 100
        : null
    return { maState, maTone, dif, dea, hist, dayPct, barCount: liveDailySeries.bars.length, close: b.close }
  }, [liveDailySeries, currentBar])

  const formatBarStamp = (bar: { day_idx?: number | null; hhmm?: string | null } | undefined, idx: number, warmup: number, isMin: boolean) => {
    if (isMin && bar?.hhmm) return `D${(bar.day_idx ?? 0) + 1} ${bar.hhmm}`
    return idx < warmup ? `预热-${warmup - idx}` : `Day ${idx - warmup + 1}`
  }

  return (
    <div className="flex h-full min-h-0 flex-col bg-base">
      {/* ZONE 1: TOP CONTROL BAR */}
      <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-3 py-2 sm:px-4">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onBackToList}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2.5 py-1 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>列表</span>
          </button>

          <div className="flex items-center gap-1.5">
            <span className="max-w-[160px] truncate text-sm font-semibold text-foreground sm:max-w-[220px]">
              {session.title}
            </span>
            <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent num">
              {INTERVAL_LABELS[baseInterval]} · {TRADING_MODE_LABELS[tradingMode]}
            </span>
            {session.symbol_pool && session.symbol_pool !== 'market' && (
              <span className="rounded-full border border-warning/30 bg-warning/10 px-2 py-0.5 text-[11px] font-medium text-warning">
                {SYMBOL_POOL_LABELS[session.symbol_pool]}
              </span>
            )}
            {session.scenario_filter && session.scenario_filter !== 'any' && (
              <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary">
                {SCENARIO_FILTER_LABELS[session.scenario_filter]}
              </span>
            )}
            <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary num">
              第 {roundNum}/{Math.max(session.planned_rounds, roundNum)} 轮
            </span>
          </div>

          <div className="inline-flex items-center gap-1.5 rounded-full border border-border bg-elevated px-2.5 py-0.5 text-[11px] font-medium text-secondary">
            <span className={cn('h-1.5 w-1.5 rounded-full', isFinished ? 'bg-bear' : 'bg-warning')} />
            <span>
              {blindBox
                ? isFinished
                  ? `已揭晓：${blindBox.reveal.title}`
                  : `${blindBox.blind_box_label}`
                : '抽取盲盒中...'}
            </span>
            {blindBox?.source_note && !isFinished && (
              <span className="hidden text-muted xl:inline">· {blindBox.source_note}</span>
            )}
          </div>

          <button
            type="button"
            disabled={loadingBox}
            onClick={() =>
              void loadBlindBox(
                roundNum,
                roundStartCash,
                sourceOverride ?? session.data_source,
                blindBox?.scenario_key,
              )
            }
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2 py-1 text-[11px] font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3 w-3', loadingBox && 'animate-spin')} />
            <span>重抽</span>
          </button>

          <label className="hidden cursor-pointer items-center gap-1 text-[11px] text-secondary select-none sm:inline-flex">
            <input
              type="checkbox"
              checked={normalizePrice}
              onChange={(e) => handleToggleNormalize(e.target.checked)}
              className="rounded border-border text-accent focus:ring-accent"
            />
            <span>归一化(100)</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {/* Layout Mode Toggle for Minute Sessions */}
          {isMinuteSession && (
            <div className="flex items-center rounded-btn border border-border bg-elevated p-0.5 text-[11px] font-medium">
              <button
                type="button"
                onClick={() => setLayoutMode('triple')}
                className={cn(
                  'rounded px-2 py-1 transition-colors',
                  layoutMode === 'triple'
                    ? 'bg-accent font-semibold text-white'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                三图联动
              </button>
              <button
                type="button"
                onClick={() => setLayoutMode('single')}
                className={cn(
                  'rounded px-2 py-1 transition-colors',
                  layoutMode === 'single'
                    ? 'bg-accent font-semibold text-white'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                单图
              </button>
            </div>
          )}

          {/* Primary Chart Timeframe Switcher */}
          <div
            className="flex items-center rounded-btn bg-elevated p-0.5 text-xs font-medium"
            title="主图周期切换（按 M 键快速切日K大势）"
          >
            {allowedViews.map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => {
                  setViewTf(tf)
                  setPanOffset(0)
                  setHoverIdx(null)
                }}
                className={cn(
                  'rounded px-2 py-1 text-[11px] transition-colors',
                  viewTf === tf
                    ? 'bg-surface font-semibold text-accent shadow-sm'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                {viewTimeframeLabel(tf)}
              </button>
            ))}
          </div>

          {isMinuteSession && layoutMode === 'triple' && (
            <div className="hidden items-center rounded-btn bg-elevated p-0.5 text-[11px] font-medium sm:flex">
              <button
                type="button"
                onClick={() => setEnabledPanels((p) => ({ ...p, p2: !p.p2 }))}
                className={cn(
                  'rounded px-2 py-1 transition-colors',
                  enabledPanels.p2
                    ? 'bg-surface font-semibold text-foreground shadow-sm'
                    : 'text-muted hover:text-foreground',
                )}
                title="显示或隐藏副图 2"
              >
                图2:{viewTimeframeLabel(panel2Tf)}
              </button>
              <button
                type="button"
                onClick={() => setEnabledPanels((p) => ({ ...p, p3: !p.p3 }))}
                className={cn(
                  'rounded px-2 py-1 transition-colors',
                  enabledPanels.p3
                    ? 'bg-surface font-semibold text-foreground shadow-sm'
                    : 'text-muted hover:text-foreground',
                )}
                title="显示或隐藏副图 3"
              >
                图3:{viewTimeframeLabel(panel3Tf)}
              </button>
            </div>
          )}

          <div className="flex items-center rounded-btn bg-elevated p-0.5 text-[11px] font-medium">
            {(
              [
                ['ma', 'MA'],
                ...(isMinuteSession ? ([['vwap', 'VWAP']] as const) : []),
                ['boll', 'BOLL'],
                ['vol', 'VOL'],
                ['macd', 'MACD'],
              ] as Array<[keyof IndicatorConfig, string]>
            ).map(([key, label]) => {
              const on = Boolean(indicators[key])
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setIndicators((prev) => ({ ...prev, [key]: !prev[key] }))}
                  className={cn(
                    'rounded px-2 py-1 transition-colors',
                    on
                      ? 'bg-surface font-semibold text-accent shadow-sm'
                      : 'text-secondary hover:text-foreground',
                  )}
                >
                  {label}
                </button>
              )
            })}
          </div>

          {(panOffset > 0 || visibleSlots !== (isMinuteSession ? 48 : 56)) && (
            <button
              type="button"
              onClick={() => {
                setPanOffset(0)
                setVisibleSlots(isMinuteSession ? 48 : 56)
              }}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
              title="恢复默认缩放并跟随最新 K 线"
            >
              <RotateCcw className="h-3 w-3" />
              <span>复位视图</span>
            </button>
          )}

          {isMinuteSession && layoutMode === 'triple' && !isDefaultLayout && (
            <button
              type="button"
              onClick={() => setPanelSlots(DEFAULT_PANEL_SLOTS)}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
              title="恢复默认布局（30m + 日K 在上，5m 在下）"
            >
              <span>重置布局</span>
            </button>
          )}

          <button
            type="button"
            onClick={toggleQuantWatch}
            className={cn(
              'inline-flex items-center gap-1 rounded-btn border px-2 py-1 text-[11px] font-medium transition-colors',
              quantWatchOn
                ? 'border-violet-500/40 bg-violet-500/15 text-violet-400'
                : 'border-border bg-base text-secondary hover:text-foreground',
            )}
            title="显示或隐藏量化盯盘信号台与主图 Q买/Q卖 标记"
          >
            <Radar className="h-3 w-3" />
            <span>量化盯盘</span>
          </button>

          <button
            type="button"
            onClick={togglePetCompanion}
            className={cn(
              'inline-flex items-center gap-1 rounded-btn border px-2 py-1 text-[11px] font-medium transition-colors',
              petCompanionOn
                ? 'border-accent/40 bg-accent/15 text-accent'
                : 'border-border bg-base text-secondary hover:text-foreground',
            )}
            title="开启或收起右下角陪练桌宠"
          >
            <Bird className="h-3 w-3" />
            <span>桌宠陪练</span>
          </button>

          <button
            type="button"
            disabled={!blindBox || loadingBox}
            onClick={() => finishRound()}
            className="rounded-btn bg-foreground px-2.5 py-1 text-[11px] font-medium text-[hsl(var(--base))] transition-opacity hover:opacity-90 disabled:opacity-40"
          >
            结束复盘
          </button>
        </div>
      </header>

      {/* MAIN CONTENT */}
      {loadingBox ? (
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="flex items-center gap-2.5 rounded-card border border-border bg-surface px-5 py-4 text-sm text-secondary">
            <Loader2 className="h-4 w-4 animate-spin text-accent" />
            <span>正在抽取 {INTERVAL_LABELS[baseInterval]} 盲盒行情{isMinuteSession ? '（优先读取本地缓存，缺失时自动按需拉取）' : ''}...</span>
          </div>
        </div>
      ) : boxError || !blindBox || !activeRange ? (
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="max-w-md rounded-card border border-border bg-surface p-6 text-center">
            <h3 className="text-[15px] font-semibold text-foreground">无法加载本轮盲盒行情</h3>
            <p className="mt-2 text-xs leading-relaxed text-secondary">
              {boxError ?? '盲盒数据异常，请重试或切换数据源。'}
            </p>
            <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={onBackToList}
                className="rounded-btn border border-border bg-base px-3.5 py-1.5 text-xs font-medium text-secondary hover:bg-elevated hover:text-foreground"
              >
                返回训练列表
              </button>
              <button
                type="button"
                onClick={() =>
                  void loadBlindBox(roundNum, roundStartCash, sourceOverride ?? session.data_source)
                }
                className="rounded-btn border border-border bg-base px-3.5 py-1.5 text-xs font-medium text-foreground hover:bg-elevated"
              >
                重新抽取
              </button>
              {(sourceOverride ?? session.data_source) === 'real' && (
                <button
                  type="button"
                  onClick={() => {
                    setSourceOverride('simulated')
                    void loadBlindBox(roundNum, roundStartCash, 'simulated')
                  }}
                  className="rounded-btn bg-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-accent/90"
                >
                  改用内置{isMinuteSession ? '分钟' : ''}模拟剧本
                </button>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="mx-auto grid w-full max-w-[1640px] flex-1 grid-cols-1 gap-2.5 overflow-y-auto p-2.5 lg:grid-cols-12">
          {/* LEFT COLUMN: ZONE 2 & ZONE 3 */}
          <div className="flex min-w-0 flex-col gap-2.5 lg:col-span-9">
            {/* Live Zero-Look-Ahead Daily Context Strip for Minute Sessions */}
            {isMinuteSession && dailyTrendSnapshot && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface px-3 py-1.5 text-xs">
                <div className="flex flex-wrap items-center gap-3 num">
                  <span className="font-semibold text-foreground">日K 大势</span>
                  <span className={signalToneClass(dailyTrendSnapshot.maTone)}>
                    {dailyTrendSnapshot.maState}
                  </span>
                  <span className="text-secondary">
                    日MACD{' '}
                    <span className="text-accent">DIF {(dailyTrendSnapshot.dif ?? 0).toFixed(2)}</span>{' '}
                    <span className="text-amber-600 dark:text-amber-500">
                      DEA {(dailyTrendSnapshot.dea ?? 0).toFixed(2)}
                    </span>{' '}
                    柱 {(dailyTrendSnapshot.hist ?? 0).toFixed(2)}
                  </span>
                  {dailyTrendSnapshot.dayPct != null && (
                    <span
                      className={cn(
                        'font-semibold',
                        dailyTrendSnapshot.dayPct >= 0 ? 'text-bull' : 'text-bear',
                      )}
                    >
                      今日 {dailyTrendSnapshot.dayPct >= 0 ? '+' : ''}
                      {dailyTrendSnapshot.dayPct.toFixed(2)}%
                    </span>
                  )}
                  <span className="text-[11px] text-muted">
                    已对齐 {dailyTrendSnapshot.barCount} 根日K
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setViewTf((cur) => (cur === 'daily' ? (baseInterval as ViewTimeframe) : 'daily'))
                    setPanOffset(0)
                    setHoverIdx(null)
                  }}
                  className="rounded-btn border border-border bg-elevated px-2 py-0.5 text-[11px] font-medium text-accent transition-colors hover:border-accent/50"
                >
                  {viewTf === 'daily' ? `返回 ${baseInterval} (M)` : '看日K全景 (M)'}
                </button>
              </div>
            )}

            {/* Prominent End-of-Day & Next-Trading-Day Rollover Banner */}
            {dayBanner && (
              <div
                className={cn(
                  'flex items-center justify-between gap-2 rounded-card border px-3 py-2 text-xs shadow-sm',
                  dayBanner.kind === 'close'
                    ? 'border-warning/50 bg-warning/15 text-foreground'
                    : (dayBanner.gapPct ?? 0) >= 0
                      ? 'border-bull/45 bg-bull/15 text-foreground'
                      : 'border-bear/45 bg-bear/15 text-foreground',
                )}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={cn(
                      'rounded px-1.5 py-0.5 text-[10px] font-bold text-white',
                      dayBanner.kind === 'close'
                        ? 'bg-warning'
                        : (dayBanner.gapPct ?? 0) >= 0
                          ? 'bg-bull'
                          : 'bg-bear',
                    )}
                  >
                    {dayBanner.kind === 'close' ? '今日收盘' : '跨日开盘'}
                  </span>
                  <span className="font-semibold">{dayBanner.title}</span>
                  <span className="text-secondary">{dayBanner.detail}</span>
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {dayBanner.kind === 'close' && enableAuctionDrill && currentIdx < maxBar && (
                    <button
                      type="button"
                      onClick={handleOpenCallAuction}
                      className="rounded-btn bg-accent px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-accent/90"
                    >
                      进入 D{(currentBar?.day_idx ?? 0) + 2} 集合竞价 (09:15-09:25)
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setDayBanner(null)}
                    className="rounded p-0.5 text-muted hover:text-foreground"
                    aria-label="关闭提醒"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            )}

            {/* Scheme 2 Free Call-Auction Interactive Drill Card (09:15-09:25) */}
            {auctionState && (() => {
              const { scenario, tickIdx, targetBarIdx } = auctionState
              const tk = scenario.ticks[tickIdx]
              const isLocked = tk.phase === 'locked'
              const isDone = tickIdx >= scenario.ticks.length - 1
              return (
                <section className="rounded-card border border-violet-500/50 bg-surface p-3 shadow-md">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="rounded bg-violet-500/20 px-2 py-0.5 text-[11px] font-bold text-violet-400">
                        D{scenario.dayNum} 集合竞价演练
                      </span>
                      <span className="font-mono font-bold text-foreground">{tk.hhmmss}</span>
                      <span
                        className={cn(
                          'rounded-full px-2 py-0.5 text-[10px] font-medium',
                          isLocked
                            ? 'bg-bull/15 text-bull'
                            : 'bg-violet-500/15 text-violet-300',
                        )}
                      >
                        {isLocked ? '09:20-09:25 不可撤单撮合' : '09:15-09:20 可撤单试盘'}
                      </span>
                      <span className="text-[11px] text-secondary">{scenario.scriptLabel}</span>
                    </div>
                    <div className="flex items-center gap-3 text-xs num">
                      <span className="text-secondary">
                        昨收 {scenario.prevClose.toFixed(2)}
                      </span>
                      <span
                        className={cn(
                          'font-bold',
                          tk.pct >= 0 ? 'text-bull' : 'text-bear',
                        )}
                      >
                        匹配 {tk.price.toFixed(2)} ({tk.pct >= 0 ? '+' : ''}
                        {tk.pct.toFixed(2)}%)
                      </span>
                      <span className="hidden text-[11px] text-muted sm:inline">
                        已匹 {tk.matchedLots}手 ·{' '}
                        <span className={tk.unmatchedSide === 'buy' ? 'text-bull' : 'text-bear'}>
                          未匹{tk.unmatchedSide === 'buy' ? '买' : '卖'} {tk.unmatchedLots}手
                        </span>
                      </span>
                    </div>
                  </div>

                  <div className="relative h-[156px] w-full overflow-hidden rounded border border-border/70">
                    <CallAuctionMiniCanvas scenario={scenario} tickIdx={tickIdx} />
                  </div>

                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px]">
                    <span className="text-secondary">{scenario.scriptHint}</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {!isDone && (
                        <>
                          <button
                            type="button"
                            onClick={() => setAuctionPlaying((v) => !v)}
                            className={cn(
                              'rounded-btn border px-2.5 py-1 font-medium transition-colors',
                              auctionPlaying
                                ? 'border-accent bg-accent/15 text-accent'
                                : 'border-border bg-elevated text-foreground hover:border-accent/50',
                            )}
                          >
                            {auctionPlaying ? '暂停' : '自动演练'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setAuctionPlaying(false)
                              setAuctionState((s) =>
                                s
                                  ? { ...s, tickIdx: Math.min(s.scenario.ticks.length - 1, s.tickIdx + 4) }
                                  : null,
                              )
                            }}
                            className="rounded-btn border border-border bg-elevated px-2.5 py-1 font-medium text-foreground hover:border-accent/50"
                          >
                            +1分
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setAuctionPlaying(false)
                              setAuctionState((s) =>
                                s ? { ...s, tickIdx: s.scenario.ticks.length - 1 } : null,
                              )
                            }}
                            className="rounded-btn border border-violet-500/40 bg-violet-500/10 px-2.5 py-1 font-medium text-violet-300 hover:bg-violet-500/20"
                          >
                            直达 09:25 定盘
                          </button>
                        </>
                      )}
                      {isDone && (
                        <>
                          <button
                            type="button"
                            onClick={() => handleAuctionOrder('buy')}
                            className="rounded-btn bg-bull px-2.5 py-1 font-semibold text-white hover:opacity-90"
                          >
                            09:25 竞价买入
                          </button>
                          <button
                            type="button"
                            onClick={() => handleAuctionOrder('sell')}
                            className="rounded-btn bg-bear px-2.5 py-1 font-semibold text-white hover:opacity-90"
                          >
                            09:25 竞价卖出
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setAuctionPlaying(false)
                              setAuctionState(null)
                              stepToTarget(targetBarIdx)
                            }}
                            className="rounded-btn bg-accent px-3 py-1 font-semibold text-white hover:bg-accent/90"
                          >
                            进入 09:35 正式开盘 →
                          </button>
                        </>
                      )}
                      <button
                        type="button"
                        onClick={() => {
                          setAuctionPlaying(false)
                          setAuctionState(null)
                        }}
                        className="rounded-btn border border-border px-2 py-1 text-muted hover:text-foreground"
                      >
                        跳过
                      </button>
                    </div>
                  </div>
                </section>
              )
            })()}

            {/* DRAGGABLE 3-CHART MULTI-TIMEFRAME DECK (Default: 30m + 日K ABOVE 5m) */}
            {(() => {
              const renderMainCard = (isWide: boolean) => (
                <div className="flex flex-col gap-2">
                  <section
                    className={cn(
                      'flex flex-col overflow-hidden rounded-card border border-t-2 border-t-accent bg-surface ring-1 ring-accent/20 transition-colors',
                      draggingPanel === 'main' ? 'border-accent/60 opacity-75' : 'border-border',
                    )}
                  >
                    <div
                      draggable={isMinuteSession && layoutMode === 'triple'}
                      onDragStart={(e) => {
                        setDraggingPanel('main')
                        e.dataTransfer.effectAllowed = 'move'
                      }}
                      onDragEnd={() => {
                        setDraggingPanel(null)
                        setDragOverSlot(null)
                      }}
                      className={cn(
                        'flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-1.5 text-xs',
                        isMinuteSession && layoutMode === 'triple' && 'cursor-move select-none',
                      )}
                      title={isMinuteSession && layoutMode === 'triple' ? '按住标题栏可拖拽互换图表位置' : undefined}
                    >
                      <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
                        {isMinuteSession && layoutMode === 'triple' && (
                          <GripVertical className="h-3.5 w-3.5 shrink-0 text-muted" />
                        )}
                        <span className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-bold text-accent">
                          主操盘 · {activeRange.viewLabel}
                        </span>
                        <span className="font-semibold text-foreground num">
                          {activeRange.isMinute && readoutBar?.hhmm
                            ? `${activeRange.viewLabel} · D${(readoutBar.day_idx ?? 0) + 1} ${readoutBar.hhmm}`
                            : activeRange.isDailyFromMinute
                              ? `日K · ${
                                  readoutIdx < (activeRange.contextCount ?? 0)
                                    ? `背景-${(activeRange.contextCount ?? 0) - readoutIdx}`
                                    : `D${(readoutBar?.day_idx ?? 0) + 1} 盘中`
                                }`
                              : activeRange.isWeekly
                                ? readoutIdx < activeRange.warmupEnd
                                  ? `预热W-${activeRange.warmupEnd - readoutIdx}`
                                  : `周K · W${readoutIdx - activeRange.warmupEnd + 1}`
                                : formatBarStamp(readoutBar, readoutIdx, activeRange.warmupEnd, false)}
                        </span>
                        {readoutBar && (
                          <span className="text-secondary num">
                            开 {readoutBar.open.toFixed(2)} 高 {readoutBar.high.toFixed(2)} 低{' '}
                            {readoutBar.low.toFixed(2)} 收 {readoutBar.close.toFixed(2)}
                          </span>
                        )}
                        <span
                          className={cn(
                            'font-semibold num',
                            readoutChg >= 0 ? 'text-bull' : 'text-bear',
                          )}
                        >
                          {readoutChg >= 0 ? '+' : ''}
                          {readoutChg.toFixed(2)}%
                        </span>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 text-[11px] num">
                        {indicators.vwap && activeRange.isMinute && activeRange.series.vwap[readoutIdx] != null && (
                          <span className="font-medium text-amber-500">
                            VWAP:{activeRange.series.vwap[readoutIdx]!.toFixed(2)}
                          </span>
                        )}
                        {indicators.ma && (
                          <>
                            {activeRange.series.ma5[readoutIdx] != null && (
                              <span className="text-amber-500">
                                MA5:{activeRange.series.ma5[readoutIdx]!.toFixed(2)}
                              </span>
                            )}
                            {activeRange.series.ma20[readoutIdx] != null && (
                              <span className="text-accent">
                                MA20:{activeRange.series.ma20[readoutIdx]!.toFixed(2)}
                              </span>
                            )}
                          </>
                        )}
                        <div className="ml-1 inline-flex items-center gap-0.5 rounded border border-border bg-elevated p-0.5">
                          <button
                            type="button"
                            onClick={() => setVisibleSlots((cur) => Math.max(24, cur - 10))}
                            className="rounded p-0.5 text-secondary hover:text-foreground"
                            title="放大 K 线（也可按 Ctrl+滚轮）"
                            aria-label="放大 K 线"
                          >
                            <ZoomIn className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setVisibleSlots((cur) => Math.min(160, cur + 10))}
                            className="rounded p-0.5 text-secondary hover:text-foreground"
                            title="缩小 K 线（也可按 Ctrl+滚轮）"
                            aria-label="缩小 K 线"
                          >
                            <ZoomOut className="h-3 w-3" />
                          </button>
                        </div>
                      </div>
                    </div>

                    <div className={cn('relative w-full', isWide ? 'h-[300px] sm:h-[330px]' : 'h-[220px]')}>
                      <MainKlineCanvas
                        range={activeRange}
                        indicators={indicators}
                        shares={pos.totalShares}
                        avgCost={pos.avgCost}
                        currentClose={currentPrice}
                        riskPlan={pos.riskPlan}
                        pendingOrders={pendingOrders}
                        trades={trades}
                        quantMarkers={quantWatchOn ? quantSignalLog : undefined}
                        highlightedTradeIdx={highlightedTradeIdx}
                        hoverIdx={hoverIdx}
                        compact={!isWide}
                        watermark={`${activeRange.viewLabel} 主盘`}
                        onHoverIdx={setHoverIdx}
                        onZoomDelta={(delta) =>
                          setVisibleSlots((cur) => Math.max(24, Math.min(160, cur + delta)))
                        }
                        onPanDelta={(deltaBars) =>
                          setPanOffset((cur) => Math.max(0, Math.min(activeRange.latestIdx, cur + deltaBars)))
                        }
                        onResetView={() => {
                          setPanOffset(0)
                          setVisibleSlots(isMinuteSession ? 48 : 56)
                        }}
                      />
                    </div>
                  </section>

                  {hasSubChart && (
                    <section className="flex flex-col overflow-hidden rounded-card border border-border bg-surface">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-1 text-xs">
                        <span className="font-medium text-foreground">
                          {activeRange.viewLabel} ·{' '}
                          {[indicators.vol ? 'VOL 成交量' : '', indicators.macd ? 'MACD (12,26,9)' : '']
                            .filter(Boolean)
                            .join(' + ')}
                        </span>
                        <div className="flex flex-wrap gap-3 text-[11px] text-secondary num">
                          {indicators.vol && readoutBar && (
                            <span>VOL: {(readoutBar.volume / 10000).toFixed(1)}万</span>
                          )}
                          {indicators.macd && (
                            <>
                              <span className="text-accent">
                                DIF: {(activeRange.series.macd.dif[readoutIdx] ?? 0).toFixed(2)}
                              </span>
                              <span className="text-amber-500">
                                DEA: {(activeRange.series.macd.dea[readoutIdx] ?? 0).toFixed(2)}
                              </span>
                              <span>柱: {(activeRange.series.macd.hist[readoutIdx] ?? 0).toFixed(2)}</span>
                            </>
                          )}
                        </div>
                      </div>
                      {indicators.vol && (
                        <div
                          className={cn(
                            'relative w-full',
                            isWide ? 'h-[78px]' : 'h-[60px]',
                            indicators.macd && 'border-b border-border/70',
                          )}
                        >
                          <VolCanvas range={activeRange} hoverIdx={hoverIdx} compact={!isWide} onHoverIdx={setHoverIdx} />
                        </div>
                      )}
                      {indicators.macd && (
                        <div className={cn('relative w-full', isWide ? 'h-[94px]' : 'h-[68px]')}>
                          <MacdCanvas range={activeRange} hoverIdx={hoverIdx} compact={!isWide} onHoverIdx={setHoverIdx} />
                        </div>
                      )}
                    </section>
                  )}
                </div>
              )

              const renderSecondaryCard = (panelId: 'sub2' | 'sub3', isWide: boolean) => {
                const isP2 = panelId === 'sub2'
                const rng = isP2 ? range2 : range3
                if (!rng) return null
                const tf = isP2 ? panel2Tf : panel3Tf
                const setTf = isP2 ? setPanel2Tf : setPanel3Tf
                const hIdx = isP2 ? hoverIdx2 : hoverIdx3
                const setHIdx = isP2 ? setHoverIdx2 : setHoverIdx3
                const pKey = isP2 ? 'p2' : 'p3'
                const label = isP2 ? '副图 2' : '副图 3'

                const rIdx = hIdx != null && hIdx <= rng.endIdx ? hIdx : rng.endIdx
                const rBar = rng.series.bars[rIdx]
                const pBar = rng.series.bars[Math.max(0, rIdx - 1)]
                const rChg =
                  rBar && pBar && pBar.close > 0 ? ((rBar.close - pBar.close) / pBar.close) * 100 : 0

                return (
                  <section
                    className={cn(
                      'flex flex-col overflow-hidden rounded-card border border-t-2 bg-surface transition-colors',
                      isP2 ? 'border-t-amber-500/80' : 'border-t-violet-500/80',
                      draggingPanel === panelId ? 'border-accent/60 opacity-75' : 'border-border',
                    )}
                  >
                    <div
                      draggable
                      onDragStart={(e) => {
                        setDraggingPanel(panelId)
                        e.dataTransfer.effectAllowed = 'move'
                      }}
                      onDragEnd={() => {
                        setDraggingPanel(null)
                        setDragOverSlot(null)
                      }}
                      className="flex cursor-move flex-wrap items-center justify-between gap-1.5 border-b border-border/70 px-2.5 py-1.5 text-[11px] select-none"
                      title="按住标题栏可拖拽互换图表位置"
                    >
                      <div className="flex items-center gap-1.5">
                        <GripVertical className="h-3.5 w-3.5 shrink-0 text-muted" />
                        <span
                          className={cn(
                            'rounded px-1.5 py-0.5 text-[10px] font-bold',
                            isP2
                              ? 'bg-amber-500/15 text-amber-500'
                              : 'bg-violet-500/15 text-violet-400',
                          )}
                        >
                          {isP2 ? '中周期' : '大趋势'}
                        </span>
                        <select
                          value={tf}
                          onChange={(e) => {
                            setTf(e.target.value as ViewTimeframe)
                            setHIdx(null)
                          }}
                          aria-label={`${label}周期选择`}
                          className="rounded border border-border bg-elevated px-1.5 py-0.5 text-center text-[11px] font-semibold text-accent focus:border-accent focus:outline-none"
                        >
                          {allowedViews.map((v) => (
                            <option key={v} value={v}>
                              {viewTimeframeLabel(v)}
                            </option>
                          ))}
                        </select>
                        {rBar && (
                          <span className="text-secondary num">
                            收 {rBar.close.toFixed(2)}{' '}
                            <span className={rChg >= 0 ? 'font-semibold text-bull' : 'font-semibold text-bear'}>
                              {rChg >= 0 ? '+' : ''}
                              {rChg.toFixed(2)}%
                            </span>
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-2 num text-[10px]">
                        {indicators.macd && (
                          <span className="text-muted">
                            DIF{' '}
                            <span className="text-accent">
                              {(rng.series.macd.dif[rIdx] ?? 0).toFixed(2)}
                            </span>{' '}
                            DEA{' '}
                            <span className="text-amber-500">
                              {(rng.series.macd.dea[rIdx] ?? 0).toFixed(2)}
                            </span>
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={() => setEnabledPanels((p) => ({ ...p, [pKey]: false }))}
                          className="rounded border border-border px-1.5 py-0.5 text-[10px] text-muted hover:text-foreground"
                          title="隐藏该副图"
                        >
                          隐藏
                        </button>
                      </div>
                    </div>
                    <div className={cn('relative w-full', isWide ? 'h-[280px]' : 'h-[215px]')}>
                      <MainKlineCanvas
                        range={rng}
                        indicators={indicators}
                        shares={pos.totalShares}
                        avgCost={pos.avgCost}
                        currentClose={currentPrice}
                        riskPlan={pos.riskPlan}
                        trades={trades}
                        highlightedTradeIdx={highlightedTradeIdx}
                        hoverIdx={hIdx}
                        compact={!isWide}
                        watermark={`${viewTimeframeLabel(tf)} ${isP2 ? '中周期' : '大趋势'}`}
                        onHoverIdx={setHIdx}
                      />
                    </div>
                    {indicators.macd && (
                      <div className={cn('relative w-full border-t border-border/70', isWide ? 'h-[88px]' : 'h-[70px]')}>
                        <MacdCanvas
                          range={rng}
                          hoverIdx={hIdx}
                          compact={!isWide}
                          onHoverIdx={setHIdx}
                        />
                      </div>
                    )}
                  </section>
                )
              }

              const renderSlot = (slot: LayoutSlot, isWide: boolean) => {
                const panelId = panelSlots[slot]
                if (panelId === 'sub2' && !range2) return null
                if (panelId === 'sub3' && !range3) return null
                const isOver = dragOverSlot === slot && draggingPanel !== null && draggingPanel !== panelId
                return (
                  <div
                    key={slot}
                    data-slot={slot}
                    data-panel={panelId}
                    onDragOver={(e) => {
                      if (!draggingPanel || draggingPanel === panelId) return
                      e.preventDefault()
                      e.dataTransfer.dropEffect = 'move'
                      setDragOverSlot(slot)
                    }}
                    onDragLeave={() => {
                      if (dragOverSlot === slot) setDragOverSlot(null)
                    }}
                    onDrop={(e) => {
                      e.preventDefault()
                      if (draggingPanel) swapPanelIntoSlot(draggingPanel, slot)
                      setDraggingPanel(null)
                      setDragOverSlot(null)
                    }}
                    className={cn(
                      'rounded-card transition-all',
                      isOver && 'ring-2 ring-accent ring-offset-2 ring-offset-base',
                    )}
                  >
                    {panelId === 'main'
                      ? renderMainCard(isWide)
                      : renderSecondaryCard(panelId, isWide)}
                  </div>
                )
              }

              if (!isMinuteSession || layoutMode !== 'triple') {
                return renderMainCard(true)
              }

              const topLeftEl = renderSlot('topLeft', false)
              const topRightEl = renderSlot('topRight', false)
              const bottomEl = renderSlot('bottomWide', true)

              return (
                <div className="flex flex-col gap-2.5">
                  {(topLeftEl || topRightEl) && (
                    <div
                      className={cn(
                        'grid grid-cols-1 gap-2.5',
                        topLeftEl && topRightEl && 'xl:grid-cols-2',
                      )}
                    >
                      {topLeftEl}
                      {topRightEl}
                    </div>
                  )}
                  {bottomEl}
                </div>
              )
            })()}
          </div>

          {/* RIGHT COLUMN: ZONE 4 TRADING & RISK CONSOLE */}
          <aside className="flex flex-col justify-between gap-2.5 rounded-card border border-border bg-surface p-3.5 lg:col-span-3">
            <div className="flex flex-col gap-2.5">
              {/* Strategy Discipline Reminder */}
              <div className="rounded-btn border border-accent/25 bg-accent/10 px-2.5 py-2">
                <div className="mb-0.5 text-[11px] font-semibold text-accent">策略纪律提醒</div>
                <p className="line-clamp-2 text-[11px] leading-relaxed text-foreground">
                  {session.description || '按计划止损与顺势交易'}
                </p>
              </div>

              {/* Account Summary */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="text-[11px] text-secondary">账户总权益</div>
                  <div className="mt-0.5 text-base font-bold text-foreground num">
                    ¥{Math.round(equity).toLocaleString()}
                  </div>
                  <div className="text-[10px] text-muted num">
                    费 ¥{Math.round(pos.totalFees).toLocaleString()} · 累计 {cumRet >= 0 ? '+' : ''}
                    {cumRet.toFixed(1)}%
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-secondary">本轮收益</div>
                  <div
                    className={cn(
                      'mt-0.5 text-base font-bold num',
                      totalRet >= 0 ? 'text-bull' : 'text-bear',
                    )}
                  >
                    {totalRet >= 0 ? '+' : ''}
                    {totalRet.toFixed(2)}%
                  </div>
                  <div
                    className={cn(
                      'text-[10px] num',
                      unrealPnl > 0 ? 'text-bull' : unrealPnl < 0 ? 'text-bear' : 'text-muted',
                    )}
                  >
                    浮盈 {unrealPnl >= 0 ? '+' : ''}¥{Math.round(unrealPnl)} ({unrealPct >= 0 ? '+' : ''}
                    {unrealPct.toFixed(1)}%)
                  </div>
                </div>
              </div>

              {/* Position Bar with T+1 Lock Split */}
              <div className="rounded-btn border border-border bg-elevated/60 p-2">
                <div className="mb-1 flex justify-between text-[11px]">
                  <span className="text-secondary">
                    仓位 <strong className="text-foreground num">{posPct}%</strong> · 均价{' '}
                    <strong className="text-foreground num">
                      {pos.totalShares > 0 ? pos.avgCost.toFixed(2) : '--'}
                    </strong>
                  </span>
                  <span className="text-secondary num">可用 ¥{Math.round(pos.cash).toLocaleString()}</span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-border">
                  <div
                    className="h-full bg-accent transition-all duration-200"
                    style={{ width: `${Math.min(100, posPct)}%` }}
                  />
                </div>
                <div className="mt-1 flex flex-wrap justify-between gap-1 text-[10px] num">
                  <span className="text-foreground">
                    可卖 <strong>{pos.sellableShares.toLocaleString()}</strong> 股
                  </span>
                  {pos.lockedShares > 0 ? (
                    <span className="font-semibold text-warning">
                      今买锁定 {pos.lockedShares.toLocaleString()} 股 (T+1)
                    </span>
                  ) : (
                    <span className="text-muted">无锁定 · 现价 {currentPrice.toFixed(2)}</span>
                  )}
                </div>
                {(reservedBuyCash > 0 || reservedSellShares > 0) && (
                  <div className="mt-1 flex justify-between text-[10px] text-warning num">
                    <span>
                      挂单冻结 {reservedBuyCash > 0 ? `¥${Math.round(reservedBuyCash).toLocaleString()}` : ''}
                      {reservedBuyCash > 0 && reservedSellShares > 0 ? ' · ' : ''}
                      {reservedSellShares > 0 ? `${reservedSellShares}股` : ''}
                    </span>
                    <span>收盘自动作废</span>
                  </div>
                )}
              </div>

              {/* Risk-First Bracket Plan */}
              <div className="rounded-btn border border-border/80 bg-base p-2">
                <div className="mb-1.5 flex items-center justify-between text-[11px]">
                  <span className="inline-flex items-center gap-1 font-semibold text-foreground">
                    <ShieldAlert className="h-3.5 w-3.5 text-warning" />
                    <span>止损/止盈支架</span>
                  </span>
                  <label className="inline-flex cursor-pointer items-center gap-1 text-[10px] text-secondary select-none">
                    <input
                      type="checkbox"
                      checked={trailingStop}
                      onChange={(e) => setTrailingStop(e.target.checked)}
                      className="rounded border-border text-accent"
                    />
                    <span>移动止损</span>
                  </label>
                </div>
                <div className="grid grid-cols-4 gap-1 text-[10px]">
                  {(
                    [
                      ['off', '止损关'],
                      ['3', '-3%'],
                      ['5', '-5%'],
                      ['atr2', '2ATR'],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setSlPreset(val)}
                      className={cn(
                        'rounded border py-1 font-medium transition-colors',
                        slPreset === val
                          ? 'border-warning/60 bg-warning/15 text-warning'
                          : 'border-border bg-surface text-secondary hover:text-foreground',
                      )}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
                <div className="mt-1 grid grid-cols-4 gap-1 text-[10px]">
                  {(
                    [
                      ['off', '止盈关'],
                      ['10', '+10%'],
                      ['2r', '2R'],
                      ['3r', '3R'],
                    ] as const
                  ).map(([val, lbl]) => (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setTpPreset(val)}
                      className={cn(
                        'rounded border py-1 font-medium transition-colors',
                        tpPreset === val
                          ? 'border-bull/50 bg-bull/10 text-bull'
                          : 'border-border bg-surface text-secondary hover:text-foreground',
                      )}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
                {pos.totalShares > 0 && (pos.riskPlan.stopLossPrice || pos.riskPlan.takeProfitPrice) && (
                  <div className="mt-1 flex justify-between text-[10px] num text-muted">
                    <span>
                      当前止损:{' '}
                      {pos.riskPlan.stopLossPrice ? pos.riskPlan.stopLossPrice.toFixed(2) : '未设'}
                    </span>
                    <span>
                      止盈: {pos.riskPlan.takeProfitPrice ? pos.riskPlan.takeProfitPrice.toFixed(2) : '未设'}
                    </span>
                  </div>
                )}
              </div>

              {/* Position Sizing + Basis Toggle + Live Share Preview + 1R Button */}
              <div>
                <div className="mb-1 flex items-center justify-between gap-1 text-[11px] text-secondary">
                  <div className="inline-flex items-center rounded border border-border bg-base p-0.5 text-[10px]">
                    <button
                      type="button"
                      onClick={() => setSizeBasis('equity')}
                      className={cn(
                        'rounded px-1.5 py-0.5 font-medium transition-colors',
                        sizeBasis === 'equity'
                          ? 'bg-accent text-white'
                          : 'text-secondary hover:text-foreground',
                      )}
                      title="按账户总资产（现金+持仓市值）的比例下单，超过可用资金时自动封顶"
                    >
                      按总资产
                    </button>
                    <button
                      type="button"
                      onClick={() => setSizeBasis('cash')}
                      className={cn(
                        'rounded px-1.5 py-0.5 font-medium transition-colors',
                        sizeBasis === 'cash'
                          ? 'bg-accent text-white'
                          : 'text-secondary hover:text-foreground',
                      )}
                      title="按当前可用现金的比例下单"
                    >
                      按可用
                    </button>
                  </div>
                  <button
                    type="button"
                    disabled={isFinished || oneRQty <= 0}
                    onClick={() => handleBuy(oneRQty)}
                    className="rounded border border-accent/40 bg-accent/10 px-1.5 py-0.5 text-[10px] font-semibold text-accent transition-colors hover:bg-accent/20 disabled:opacity-40 num"
                    title="按总资金 1% 最大亏损 ÷ 止损距离反算股数直接试仓"
                  >
                    1R 定仓 ({oneRQty}股)
                  </button>
                </div>
                <div className="grid grid-cols-3 gap-1">
                  {SIZE_PRESETS.map((preset) => {
                    const active = Math.abs(sizePreset - preset.value) < 0.001
                    return (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => setSizePreset(preset.value)}
                        className={cn(
                          'rounded-btn border py-1 text-[11px] transition-colors',
                          active
                            ? 'border-accent bg-accent/15 font-semibold text-accent'
                            : 'border-border bg-base font-medium text-secondary hover:bg-elevated hover:text-foreground',
                        )}
                      >
                        {preset.label}{' '}
                        <span className={cn('text-[9px]', !active && 'text-muted')}>
                          {preset.hint}
                        </span>
                      </button>
                    )
                  })}
                </div>
                {(() => {
                  const estBuy = estimateBuyQty(pos, currentBar, sizePreset, sizeBasis, execConfig, reservedBuyCash)
                  const estSell = estimateSellQty(pos, sizePreset, execConfig, reservedSellShares)
                  const showLotHint = estBuy.lotRounded && Math.abs(estBuy.equityPct - sizePreset * 100) > 2.5
                  return (
                    <div className="mt-1 text-[10px] text-muted num">
                      预计买 <strong className="text-foreground">{estBuy.qty}</strong> 股
                      {estBuy.notional > 0 ? ` (≈¥${Math.round(estBuy.notional).toLocaleString()} · 占总资产 ${estBuy.equityPct.toFixed(1)}%)` : ''}
                      {' · '}卖 <strong className="text-foreground">{estSell}</strong> 股
                      {showLotHint && <span className="ml-1 text-warning">(1手100股取整)</span>}
                    </div>
                  )
                })()}
              </div>

              {/* Intention Tag Selector */}
              <div>
                <div className="mb-1 flex items-center justify-between text-[10px] text-muted">
                  <span>可选：交易意图标签（复盘归因）</span>
                  {selectedTag && (
                    <button
                      type="button"
                      onClick={() => setSelectedTag('')}
                      className="text-accent hover:underline"
                    >
                      清除
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1">
                  {(pos.sellableShares > 0 ? [...BUY_TAGS.slice(0, 3), ...SELL_TAGS.slice(0, 3)] : BUY_TAGS).map(
                    (tag) => {
                      const active = selectedTag === tag
                      return (
                        <button
                          key={tag}
                          type="button"
                          onClick={() => setSelectedTag(active ? '' : tag)}
                          className={cn(
                            'rounded border px-1.5 py-0.5 text-[10px] transition-colors',
                            active
                              ? 'border-accent bg-accent/15 font-semibold text-accent'
                              : 'border-border bg-base text-secondary hover:text-foreground',
                          )}
                        >
                          {tag}
                        </button>
                      )
                    },
                  )}
                </div>
              </div>

              {/* Order Mode Switcher: 市价成交 | 限价挂单 */}
              <div className="flex items-center rounded-btn border border-border bg-base p-0.5 text-[11px] font-medium">
                <button
                  type="button"
                  onClick={() => setOrderMode('market')}
                  className={cn(
                    'flex-1 rounded py-1 transition-colors',
                    orderMode === 'market'
                      ? 'bg-accent font-semibold text-white'
                      : 'text-secondary hover:text-foreground',
                  )}
                >
                  市价成交
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setOrderMode('limit')
                    if (!limitPriceInput && currentPrice > 0) {
                      setLimitPriceInput(currentPrice.toFixed(2))
                    }
                    if (!limitQtyInput) {
                      const q = estimateBuyQty(pos, currentBar, sizePreset, sizeBasis, execConfig, reservedBuyCash).qty
                      if (q > 0) setLimitQtyInput(String(q))
                    }
                  }}
                  className={cn(
                    'flex-1 rounded py-1 transition-colors',
                    orderMode === 'limit'
                      ? 'bg-accent font-semibold text-white'
                      : 'text-secondary hover:text-foreground',
                  )}
                >
                  限价挂单{pendingOrders.length > 0 ? ` (${pendingOrders.length})` : ''}
                </button>
              </div>

              {orderMode === 'market' ? (
                <>
                  {/* Market Action Buttons */}
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      disabled={isFinished}
                      onClick={() => handleBuy()}
                      className="rounded-btn bg-bull py-2 text-xs font-semibold text-white shadow-sm transition-all hover:opacity-90 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-40 sm:text-sm"
                    >
                      市价买入 (B)
                    </button>
                    <button
                      type="button"
                      disabled={isFinished}
                      onClick={() => handleSell(false)}
                      className="rounded-btn bg-bear py-2 text-xs font-semibold text-white shadow-sm transition-all hover:opacity-90 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-40 sm:text-sm"
                    >
                      市价卖出 (S)
                    </button>
                  </div>
                  <button
                    type="button"
                    disabled={isFinished || pos.sellableShares <= 0}
                    onClick={() => handleSell(true)}
                    className="w-full rounded-btn border border-border bg-base py-1.5 text-[11px] font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    一键清仓可卖 (C)
                  </button>
                </>
              ) : (
                <div className="rounded-btn border border-border bg-base p-2">
                  <div className="grid grid-cols-2 gap-1.5 text-[11px]">
                    <label className="flex flex-col gap-0.5 text-secondary">
                      <span className="text-[10px]">委托价</span>
                      <input
                        type="number"
                        step="0.01"
                        value={limitPriceInput}
                        onChange={(e) => setLimitPriceInput(e.target.value)}
                        placeholder={currentPrice.toFixed(2)}
                        className="w-full rounded border border-border bg-surface px-2 py-1 text-xs font-semibold text-foreground num focus:border-accent focus:outline-none"
                      />
                    </label>
                    <label className="flex flex-col gap-0.5 text-secondary">
                      <span className="text-[10px]">委托股数</span>
                      <input
                        type="number"
                        step={execConfig.tradingMode === 't0' ? 1 : 100}
                        min={execConfig.tradingMode === 't0' ? 1 : 100}
                        value={limitQtyInput}
                        onChange={(e) => setLimitQtyInput(e.target.value)}
                        placeholder="200"
                        className="w-full rounded border border-border bg-surface px-2 py-1 text-xs font-semibold text-foreground num focus:border-accent focus:outline-none"
                      />
                    </label>
                  </div>
                  <div className="mt-1.5 grid grid-cols-5 gap-1 text-[10px]">
                    {(
                      [
                        [-0.03, '-3%'],
                        [-0.01, '-1%'],
                        [0, '现价'],
                        [0.01, '+1%'],
                        [0.03, '+3%'],
                      ] as const
                    ).map(([offset, lbl]) => (
                      <button
                        key={lbl}
                        type="button"
                        onClick={() => {
                          if (currentPrice > 0) {
                            setLimitPriceInput((currentPrice * (1 + offset)).toFixed(2))
                          }
                        }}
                        className="rounded border border-border bg-surface py-0.5 text-secondary hover:border-accent/50 hover:text-foreground num"
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  {(() => {
                    const pVal = Number(limitPriceInput) || currentPrice
                    const qVal = Number(limitQtyInput) || 0
                    const estNotional = pVal * qVal
                    const isAfterClose = isMinuteSession && currentBar?.hhmm === '15:00'
                    return (
                      <div className="mt-1.5 text-[10px] text-muted num">
                        委托金额 ≈¥{Math.round(estNotional).toLocaleString()} ·{' '}
                        {isAfterClose ? '次日有效·次日收盘作废' : '当日收盘自动作废'}
                      </div>
                    )
                  })()}
                  <div className="mt-2 grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      disabled={isFinished}
                      onClick={() => handlePlaceLimitOrder('BUY')}
                      className="rounded-btn bg-bull py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-40"
                    >
                      挂买单
                    </button>
                    <button
                      type="button"
                      disabled={isFinished}
                      onClick={() => handlePlaceLimitOrder('SELL')}
                      className="rounded-btn bg-bear py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-40"
                    >
                      挂卖单
                    </button>
                  </div>
                </div>
              )}

              {/* Active Pending Limit Orders List */}
              {pendingOrders.length > 0 && (
                <div className="rounded-btn border border-warning/40 bg-warning/5 p-2">
                  <div className="mb-1 flex items-center justify-between text-[11px]">
                    <span className="font-semibold text-foreground">
                      当前挂单 ({pendingOrders.length})
                    </span>
                    <button
                      type="button"
                      onClick={handleCancelAllOrders}
                      className="text-[10px] text-muted hover:text-bear"
                    >
                      全撤
                    </button>
                  </div>
                  <div className="space-y-1">
                    {pendingOrders.map((ord) => (
                      <div
                        key={ord.id}
                        className="flex items-center justify-between gap-1 rounded border border-border/70 bg-surface px-1.5 py-1 text-[10px] num"
                      >
                        <div className="flex items-center gap-1">
                          <span
                            className={cn(
                              'rounded px-1 py-0.5 font-bold text-white',
                              ord.side === 'BUY' ? 'bg-bull' : 'bg-bear',
                            )}
                          >
                            {ord.side === 'BUY' ? '买' : '卖'}
                          </span>
                          <span className="font-semibold text-foreground">
                            @{ord.limitPrice.toFixed(2)}
                          </span>
                          <span className="text-secondary">{ord.shares}股</span>
                          <span className="text-muted">
                            {isMinuteSession && ord.validDayIdx != null
                              ? `D${ord.validDayIdx + 1}`
                              : '次日'}
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleCancelOrder(ord.id)}
                          className="rounded border border-border px-1.5 py-0.5 text-[10px] text-secondary hover:border-bear/50 hover:text-bear"
                        >
                          撤单
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Quant Watch Signal Desk (zero look-ahead) */}
              {quantWatchOn && (
                <div className="rounded-btn border border-violet-500/30 bg-violet-500/5 p-2.5">
                  <div className="mb-1.5 flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-foreground">
                      <Radar className="h-3 w-3 text-violet-400" />
                      量化盯盘信号台
                    </span>
                    <div className="flex items-center gap-1.5 num">
                      <span
                        className={cn(
                          'rounded px-1.5 py-0.5 text-[10px] font-semibold',
                          quantSnap.verdict === 'buy'
                            ? 'bg-bull/15 text-bull'
                            : quantSnap.verdict === 'risk_warn'
                              ? 'bg-danger/15 text-danger'
                              : quantSnap.verdict === 'sell'
                                ? 'bg-warning/15 text-warning'
                                : 'bg-elevated text-secondary',
                        )}
                      >
                        {quantSnap.verdict === 'buy'
                          ? '共振买点'
                          : quantSnap.verdict === 'risk_warn'
                            ? '风控预警'
                            : quantSnap.verdict === 'sell'
                              ? '卖点提示'
                              : quantSnap.verdict === 'hold'
                                ? '持仓跟踪'
                                : '观望'}
                      </span>
                      <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[11px] font-bold text-foreground">
                        {quantSnap.score}
                      </span>
                    </div>
                  </div>
                  <div className="mb-1.5 text-[11px] font-medium text-foreground">
                    {quantSnap.headline}
                  </div>
                  {quantSnap.signals[0]?.reason && (
                    <div className="mb-1.5 text-[10px] leading-relaxed text-secondary">
                      {quantSnap.signals[0].reason}
                    </div>
                  )}
                  <div className="mb-1.5 grid grid-cols-3 gap-1 rounded bg-surface/70 p-1.5 font-mono text-[9px] num">
                    <div>
                      <span className="text-muted">MA20 </span>
                      <span>{quantSnap.references.ma20 != null ? quantSnap.references.ma20.toFixed(2) : '--'}</span>
                    </div>
                    <div>
                      <span className="text-muted">止损 </span>
                      <span className="text-bear">
                        {quantSnap.references.atrStopPrice != null ? quantSnap.references.atrStopPrice.toFixed(2) : '--'}
                      </span>
                    </div>
                    <div>
                      <span className="text-muted">前高 </span>
                      <span>{quantSnap.references.priorHigh10 != null ? quantSnap.references.priorHigh10.toFixed(2) : '--'}</span>
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-2 text-[10px]">
                    <span className="text-muted num">
                      本轮已触发 {quantSignalLog.length} 次信号
                    </span>
                    {slPreset !== 'atr2' && (
                      <button
                        type="button"
                        onClick={() => setSlPreset('atr2')}
                        className="rounded border border-accent/35 bg-accent/10 px-1.5 py-0.5 text-accent hover:bg-accent/20"
                      >
                        按量化ATR止损设保护
                      </button>
                    )}
                  </div>
                  {quantSignalLog.length > 0 && (
                    <ul className="mt-1.5 max-h-24 space-y-0.5 overflow-y-auto border-t border-border/50 pt-1 text-[10px]">
                      {quantSignalLog.slice(-4).reverse().map((m, i) => (
                        <li key={`${m.barIdx}-${m.title}-${i}`} className="flex items-center justify-between gap-1">
                          <span className={cn(
                            'truncate font-medium',
                            m.action === 'buy' ? 'text-bull' : m.action === 'risk_warn' ? 'text-danger' : 'text-warning',
                          )}>
                            {m.action === 'buy' ? '▲' : '▼'} {m.title}
                          </span>
                          <span className="shrink-0 font-mono text-muted">{m.stamp}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {/* Current Bar Technical Snapshot */}
              <div className="border-t border-border pt-2">
                <div className="mb-1 text-[11px] font-semibold text-foreground">当根指标状态快照</div>
                <ul className="space-y-0.5 text-[11px]">
                  {signals.map((sig) => (
                    <li key={sig.label} className="flex items-center justify-between gap-2">
                      <span className="text-secondary">{sig.label}</span>
                      <span className={signalToneClass(sig.tone)}>{sig.text}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            {/* Live Feedback Area */}
            <div
              className={cn(
                'flex min-h-[28px] items-center rounded-btn border px-2 py-1 text-[11px] leading-snug',
                feedback.tone === 'buy'
                  ? 'border-bull/30 bg-bull/10 text-bull'
                  : feedback.tone === 'sell'
                    ? 'border-bear/30 bg-bear/10 text-bear'
                    : feedback.tone === 'warn'
                      ? 'border-warning/30 bg-warning/10 text-warning'
                      : 'border-border bg-elevated/70 text-secondary',
              )}
            >
              {feedback.msg}
            </div>
          </aside>
        </div>
      )}

      {/* ZONE 5: BOTTOM PLAYBACK & TRADE LOG BAR */}
      <footer className="sticky bottom-0 z-20 border-t border-border bg-surface px-3 py-2 sm:px-4">
        <div className="mx-auto flex max-w-[1640px] flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={loadingBox || !blindBox}
                onClick={() => stepBars(1)}
                className={cn(
                  'rounded-btn px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors disabled:opacity-40',
                  isFinished ? 'bg-bear hover:opacity-90' : 'bg-accent hover:bg-accent/90',
                )}
              >
                {isFinished ? `进入第 ${roundNum + 1} 轮 →` : '下一根 (+1)'}
              </button>
              <button
                type="button"
                disabled={loadingBox || !blindBox}
                onClick={() => (isFinished ? finishRound() : stepBars(5))}
                className="rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated disabled:opacity-40"
              >
                {isFinished ? '查看复盘' : '+5'}
              </button>
              <button
                type="button"
                disabled={loadingBox || !blindBox || isFinished}
                onClick={() => setAutoPlaying((v) => !v)}
                className={cn(
                  'rounded-btn border px-2.5 py-1.5 text-xs font-medium transition-colors disabled:opacity-40',
                  autoPlaying
                    ? 'border-accent bg-accent/15 text-accent'
                    : 'border-border bg-base text-foreground hover:bg-elevated',
                )}
              >
                {autoPlaying ? '暂停' : '播放'}
              </button>

              <div className="flex items-center rounded-btn border border-border bg-base p-0.5 text-[10px]">
                {SPEED_OPTIONS.map((sp) => (
                  <button
                    key={sp.label}
                    type="button"
                    title={sp.hint}
                    onClick={() => setSpeedMs(sp.ms)}
                    className={cn(
                      'rounded px-1.5 py-0.5 font-medium num transition-colors',
                      speedMs === sp.ms
                        ? 'bg-accent text-white'
                        : 'text-secondary hover:text-foreground',
                    )}
                  >
                    {sp.label}
                  </button>
                ))}
              </div>
              <span className="hidden text-[10px] text-muted num sm:inline">
                {(speedMs / 1000).toFixed(1)}秒/根
              </span>

              {isMinuteSession && (
                <label className="hidden cursor-pointer items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[10px] text-secondary select-none lg:inline-flex">
                  <input
                    type="checkbox"
                    checked={pauseOnDayCross}
                    onChange={(e) => setPauseOnDayCross(e.target.checked)}
                    className="rounded border-border text-accent"
                  />
                  <span>跨日自动暂停</span>
                </label>
              )}

              {isMinuteSession && !isFinished && (
                <div className="hidden items-center gap-1 pl-1 md:flex">
                  {(
                    [
                      ['lunch', '午盘'],
                      ['late', '尾盘'],
                      ['close', '收盘'],
                      ['next_open', '次日开盘'],
                    ] as const
                  ).map(([mode, lbl]) => (
                    <button
                      key={mode}
                      type="button"
                      disabled={loadingBox || !blindBox}
                      onClick={() => handleJump(mode)}
                      className="rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:border-accent/40 hover:text-foreground disabled:opacity-40"
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="flex min-w-[140px] max-w-[260px] flex-1 items-center gap-2">
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-elevated">
                <div
                  className="h-full bg-foreground transition-all duration-150"
                  style={{ width: `${Math.round((stepNow / totalSteps) * 100)}%` }}
                />
              </div>
              <span className="whitespace-nowrap text-[11px] text-secondary num">
                {stepNow}/{totalSteps}
              </span>
            </div>

            <button
              type="button"
              onClick={() => setLogExpanded((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-elevated px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:border-accent/40"
            >
              <span>流水 ({trades.length})</span>
              {logExpanded ? (
                <ChevronDown className="h-3.5 w-3.5 text-secondary" />
              ) : (
                <ChevronUp className="h-3.5 w-3.5 text-secondary" />
              )}
            </button>
          </div>

          {logExpanded && (
            <div className="max-h-40 border-t border-border pt-2 table-scroll">
              <SortableTable className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-secondary">
                    <th className="py-1 pr-3 font-medium">相对时刻</th>
                    <th className="py-1 pr-3 font-medium">方向 / 触发</th>
                    <th className="py-1 pr-3 font-medium">成交价</th>
                    <th className="py-1 pr-3 font-medium">数量</th>
                    <th className="py-1 pr-3 font-medium">手续费</th>
                    <th className="py-1 pr-3 font-medium">收益 / 盈亏</th>
                    <th className="py-1 pr-3 font-medium">MAE / MFE</th>
                    <th className="py-1 font-medium">标签 / 指标</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60 num">
                  {trades.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="py-3 text-center font-sans text-muted">
                        暂无成交记录（点击记录可高亮图上对应位置）
                      </td>
                    </tr>
                  ) : (
                    [...trades].reverse().map((t, revIdx) => {
                      const origIdx = trades.length - 1 - revIdx
                      const isHl = highlightedTradeIdx === origIdx
                      let retLabel = ''
                      let retClass = 'text-secondary'
                      if (t.side === 'BUY') {
                        const livePct = t.price > 0 ? ((currentPrice - t.price) / t.price) * 100 : 0
                        const livePnl = (currentPrice - t.price) * t.shares
                        const sign = livePct >= 0 ? '+' : ''
                        retClass = livePct >= 0 ? 'text-bull' : 'text-bear'
                        retLabel = `${sign}${livePct.toFixed(2)}% (${sign}¥${Math.round(livePnl)})`
                      } else {
                        const pct = t.pnlPct ?? 0
                        const pnl = t.pnl ?? 0
                        const sign = pct >= 0 ? '+' : ''
                        retClass = pnl >= 0 ? 'text-bull' : 'text-bear'
                        retLabel = `${sign}${pct.toFixed(2)}% (${sign}¥${Math.round(pnl)})`
                      }
                      const trigText =
                        t.triggerType === 'gap_stop'
                          ? '跳空止损'
                          : t.triggerType === 'stop_loss'
                            ? '自动止损'
                            : t.triggerType === 'take_profit'
                              ? '自动止盈'
                              : t.triggerType === 'limit_buy'
                                ? '限价买'
                                : t.triggerType === 'limit_sell'
                                  ? '限价卖'
                                  : ''
                      return (
                        <tr
                          key={`${t.barIdx}-${t.side}-${origIdx}`}
                          onClick={() => setHighlightedTradeIdx(isHl ? null : origIdx)}
                          className={cn(
                            'cursor-pointer transition-colors hover:bg-elevated/60',
                            isHl && 'bg-accent/10',
                          )}
                        >
                          <td className="py-1.5 pr-3 text-foreground">
                            {t.hhmm ? `D${(t.dayIdx ?? 0) + 1} ${t.hhmm}` : `Day ${t.dayNum}`}
                          </td>
                          <td
                            className={cn(
                              'py-1.5 pr-3 font-semibold',
                              t.side === 'BUY' ? 'text-bull' : 'text-bear',
                            )}
                          >
                            {t.side === 'BUY' ? '买入' : '卖出'}
                            {trigText && (
                              <span className="ml-1 rounded bg-warning/15 px-1 py-0.5 text-[10px] font-medium text-warning">
                                {trigText}
                              </span>
                            )}
                          </td>
                          <td className="py-1.5 pr-3 text-foreground">{t.price.toFixed(2)}</td>
                          <td className="py-1.5 pr-3 text-foreground">{t.shares}</td>
                          <td className="py-1.5 pr-3 text-secondary">¥{t.fee.toFixed(1)}</td>
                          <td className={cn('py-1.5 pr-3 font-semibold', retClass)}>{retLabel}</td>
                          <td className="py-1.5 pr-3 text-muted">
                            {t.side === 'SELL' && (t.maePct != null || t.mfePct != null)
                              ? `${t.maePct?.toFixed(1) ?? '--'}% / +${t.mfePct?.toFixed(1) ?? '--'}%`
                              : '--'}
                          </td>
                          <td className="py-1.5 font-sans text-secondary">
                            {t.tag && (
                              <span className="mr-1.5 rounded bg-elevated px-1 py-0.5 text-[10px] text-accent">
                                {t.tag}
                              </span>
                            )}
                            {t.indicatorNote}
                          </td>
                        </tr>
                      )
                    })
                  )}
                </tbody>
              </SortableTable>
            </div>
          )}
        </div>
      </footer>

      <TrainingPetCompanion
        active={petCompanionOn}
        signal={companionSignal}
        onClose={togglePetCompanion}
      />

      <RoundReviewModal
        open={reviewOpen}
        session={session}
        blindBox={blindBox}
        metrics={reviewMetrics}
        equityCurve={equityCurve}
        onClose={() => setReviewOpen(false)}
        onBackToList={() => {
          setReviewOpen(false)
          onBackToList()
        }}
        onOpenSummary={() => {
          setReviewOpen(false)
          onOpenSummary(session)
        }}
        onNextRound={() => {
          setReviewOpen(false)
          handleStartNextRound()
        }}
      />
    </div>
  )
}
