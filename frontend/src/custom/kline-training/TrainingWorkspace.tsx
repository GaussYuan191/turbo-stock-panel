import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronDown, ChevronUp, Loader2, RefreshCw } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { cn } from '@/lib/cn'
import {
  drawBlindBox,
  useSaveTrainingRound,
  type BlindBoxPayload,
  type DataSourceMode,
  type IndicatorConfig,
  type TrainingSessionRecord,
} from './api'
import {
  buildWeeklySeries,
  computeDailySeries,
  getSignalSummary,
  type EquityPoint,
  type SignalTone,
  type TradeRecord,
} from './indicators'
import {
  getChartWindowRange,
  MacdCanvas,
  MainKlineCanvas,
  VolCanvas,
} from './KlineTrainingCharts'
import { RoundReviewModal, type RoundReviewMetrics } from './RoundReviewModal'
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

type FeedbackTone = 'neutral' | 'buy' | 'sell' | 'warn'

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

  const roundStartCash = useMemo(() => {
    if (session.rounds.length === 0) return session.initial_cash
    return session.rounds[session.rounds.length - 1].end_equity
  }, [session.initial_cash, session.rounds])

  const [roundNum, setRoundNum] = useState(() => session.rounds.length + 1)
  const [sourceOverride, setSourceOverride] = useState<DataSourceMode | null>(null)
  const [blindBox, setBlindBox] = useState<BlindBoxPayload | null>(null)
  const [loadingBox, setLoadingBox] = useState(true)
  const [boxError, setBoxError] = useState<string | null>(null)

  const [currentIdx, setCurrentIdx] = useState(0)
  const [timeframe, setTimeframe] = useState<'daily' | 'weekly'>('daily')
  const [normalizePrice, setNormalizePrice] = useState(session.default_normalize)
  const [indicators, setIndicators] = useState<IndicatorConfig>({ ...session.default_indicators })
  const [sizePreset, setSizePreset] = useState(0.5)
  const [hoverIdx, setHoverIdx] = useState<number | null>(null)

  const [cash, setCash] = useState(roundStartCash)
  const [shares, setShares] = useState(0)
  const [avgCost, setAvgCost] = useState(0)
  const [trades, setTrades] = useState<TradeRecord[]>([])
  const [equityCurve, setEquityCurve] = useState<EquityPoint[]>([])

  const [isFinished, setIsFinished] = useState(false)
  const [roundSaved, setRoundSaved] = useState(false)
  const [autoPlaying, setAutoPlaying] = useState(false)
  const [logExpanded, setLogExpanded] = useState(false)
  const [feedback, setFeedback] = useState<{ msg: string; tone: FeedbackTone }>({
    msg: '观察指标信号后下单，或点击下方推进 K 线。',
    tone: 'neutral',
  })

  const [reviewOpen, setReviewOpen] = useState(false)
  const [reviewMetrics, setReviewMetrics] = useState<RoundReviewMetrics | null>(null)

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

      if (extraExclude && !excludedKeysRef.current.includes(extraExclude)) {
        excludedKeysRef.current.push(extraExclude)
      }

      try {
        const box = await drawBlindBox({
          data_source: mode,
          exclude_keys: excludedKeysRef.current,
        })
        if (!excludedKeysRef.current.includes(box.scenario_key)) {
          excludedKeysRef.current.push(box.scenario_key)
        }
        const series = computeDailySeries(box.bars, box.warmup_end, normalizePrice)
        const startClose = series.bars[box.warmup_end]?.close ?? 100
        setBlindBox(box)
        setRoundNum(targetRoundNum)
        setCurrentIdx(box.warmup_end)
        setCash(startCapital)
        setShares(0)
        setAvgCost(0)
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
        const carryNote =
          targetRoundNum > 1
            ? `已承接上轮结余资金 ¥${Math.round(startCapital).toLocaleString()}，继续验证策略。`
            : `初始资金 ¥${Math.round(startCapital).toLocaleString()}，对照策略纪律观察信号后下单。`
        setFeedback({ msg: `第 ${targetRoundNum} 轮盲盒已就绪：${carryNote}`, tone: 'neutral' })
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
    [normalizePrice],
  )

  const initialLoadedRef = useRef(false)
  useEffect(() => {
    if (initialLoadedRef.current) return
    initialLoadedRef.current = true
    void loadBlindBox(session.rounds.length + 1, roundStartCash, session.data_source)
  }, [loadBlindBox, roundStartCash, session.data_source, session.rounds.length])

  const dailySeries = useMemo(() => {
    if (!blindBox) return computeDailySeries([], 0, normalizePrice)
    return computeDailySeries(blindBox.bars, blindBox.warmup_end, normalizePrice)
  }, [blindBox, normalizePrice])

  const weeklySeries = useMemo(() => {
    if (timeframe !== 'weekly' || dailySeries.bars.length === 0) return null
    return buildWeeklySeries(dailySeries.bars, currentIdx)
  }, [timeframe, dailySeries.bars, currentIdx])

  const activeRange = useMemo(() => {
    if (!blindBox) return null
    if (timeframe === 'weekly' && weeklySeries) {
      return getChartWindowRange(
        weeklySeries,
        Math.max(0, weeklySeries.bars.length - 1),
        Math.floor(blindBox.warmup_end / 5),
        true,
      )
    }
    return getChartWindowRange(dailySeries, currentIdx, blindBox.warmup_end, false)
  }, [blindBox, timeframe, weeklySeries, dailySeries, currentIdx])

  const maxBar = blindBox ? blindBox.bars.length - 1 : 0
  const warmupEnd = blindBox ? blindBox.warmup_end : 0
  const currentBar = dailySeries.bars[currentIdx]
  const currentPrice = currentBar?.close ?? 0

  const appendEquityPoint = useCallback(
    (
      curve: EquityPoint[],
      barIdx: number,
      nextCash: number,
      nextShares: number,
    ): EquityPoint[] => {
      const b = dailySeries.bars[barIdx]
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
    [dailySeries.bars, roundStartCash],
  )

  const finishRound = useCallback(
    (curveOverride?: EquityPoint[]) => {
      if (!blindBox) return
      setAutoPlaying(false)
      setIsFinished(true)

      const finalCurve = appendEquityPoint(
        curveOverride ?? equityCurve,
        currentIdx,
        cash,
        shares,
      )
      setEquityCurve(finalCurve)

      const lastPt = finalCurve[finalCurve.length - 1] ?? {
        equity: roundStartCash,
        bench: roundStartCash,
      }
      const endEquity = Math.round(lastPt.equity)
      const stratRet = ((lastPt.equity - roundStartCash) / roundStartCash) * 100
      const benchRet = ((lastPt.bench - roundStartCash) / roundStartCash) * 100
      const sells = trades.filter((t) => t.side === 'SELL')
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

      const metrics: RoundReviewMetrics = {
        roundNum,
        stratRet: Number(stratRet.toFixed(2)),
        benchRet: Number(benchRet.toFixed(2)),
        winRate,
        sellCount: sells.length,
        maxDDPct,
        startEquity: Math.round(roundStartCash),
        endEquity,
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
            trade_count: trades.length,
            max_dd: maxDDPct,
          },
        })
      }
    },
    [
      appendEquityPoint,
      blindBox,
      cash,
      currentIdx,
      equityCurve,
      roundNum,
      roundSaved,
      roundStartCash,
      saveRound,
      session.id,
      shares,
      trades,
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

  const stepBars = useCallback(
    (n: number) => {
      if (!blindBox || loadingBox) return
      if (isFinished) {
        handleStartNextRound()
        return
      }
      const target = Math.min(maxBar, currentIdx + n)
      let nextCurve = equityCurve
      for (let idx = currentIdx + 1; idx <= target; idx++) {
        nextCurve = appendEquityPoint(nextCurve, idx, cash, shares)
      }
      setCurrentIdx(target)
      setEquityCurve(nextCurve)
      if (target >= maxBar) {
        finishRound(nextCurve)
      }
    },
    [
      appendEquityPoint,
      blindBox,
      cash,
      currentIdx,
      equityCurve,
      finishRound,
      handleStartNextRound,
      isFinished,
      loadingBox,
      maxBar,
      shares,
    ],
  )

  // Auto-play timer
  useEffect(() => {
    if (!autoPlaying || isFinished || loadingBox) return
    const id = window.setInterval(() => {
      stepBars(1)
    }, 550)
    return () => window.clearInterval(id)
  }, [autoPlaying, isFinished, loadingBox, stepBars])

  // Keyboard shortcuts (ArrowRight -> +1 bar, Space -> toggle auto-play)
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
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [isFinished, loadingBox, reviewOpen, stepBars])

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
    if (shares > 0 && ratio > 0) {
      setAvgCost((c) => c * ratio)
      setShares((s) => Math.max(1, Math.round(s / ratio)))
    }
    setTrades((prev) => prev.map((t) => ({ ...t, price: t.price * ratio })))
    setNormalizePrice(checked)
  }

  const executeBuy = () => {
    if (isFinished || !currentPrice) return
    const budget = cash * sizePreset
    const qty = Math.floor(budget / currentPrice)
    if (qty <= 0) {
      setFeedback({ msg: '可用资金不足，无法按当前比例买入。', tone: 'warn' })
      return
    }
    const cost = qty * currentPrice
    const nextShares = shares + qty
    const nextAvgCost = (avgCost * shares + cost) / nextShares
    const nextCash = cash - cost
    const sigNote = getSignalSummary(dailySeries, currentIdx)
      .slice(0, 2)
      .map((s) => `${s.label}:${s.text}`)
      .join('；')

    const nextTrades: TradeRecord[] = [
      ...trades,
      {
        barIdx: currentIdx,
        dayNum: currentIdx - warmupEnd + 1,
        side: 'BUY',
        price: currentPrice,
        shares: qty,
        amount: cost,
        pnl: null,
        indicatorNote: sigNote,
      },
    ]
    setAvgCost(nextAvgCost)
    setShares(nextShares)
    setCash(nextCash)
    setTrades(nextTrades)
    setEquityCurve((prev) => appendEquityPoint(prev, currentIdx, nextCash, nextShares))

    const pctLabel = sizePreset === 1 ? '100%' : `${Math.round(sizePreset * 100)}%`
    setFeedback({
      msg: `已按可用资金 ${pctLabel} 买入 ${qty} 股 @ ${currentPrice.toFixed(2)}`,
      tone: 'buy',
    })
  }

  const executeSell = (closeAll = false) => {
    if (isFinished || !currentPrice) return
    if (shares <= 0) {
      setFeedback({ msg: '当前为空仓状态，没有可卖出的持仓。', tone: 'warn' })
      return
    }
    const qty = closeAll
      ? shares
      : Math.max(1, Math.min(shares, Math.round(shares * sizePreset)))
    const costBasis = avgCost
    const proceeds = qty * currentPrice
    const realizedPnl = (currentPrice - costBasis) * qty
    const pnlPct = costBasis > 0 ? ((currentPrice - costBasis) / costBasis) * 100 : 0
    const nextShares = shares - qty
    const nextCash = cash + proceeds
    const sigNote = getSignalSummary(dailySeries, currentIdx)
      .slice(0, 2)
      .map((s) => `${s.label}:${s.text}`)
      .join('；')

    const nextTrades: TradeRecord[] = [
      ...trades,
      {
        barIdx: currentIdx,
        dayNum: currentIdx - warmupEnd + 1,
        side: 'SELL',
        price: currentPrice,
        shares: qty,
        amount: proceeds,
        pnl: realizedPnl,
        pnlPct,
        costBasis,
        indicatorNote: sigNote,
      },
    ]
    setCash(nextCash)
    setShares(nextShares)
    if (nextShares === 0) setAvgCost(0)
    setTrades(nextTrades)
    setEquityCurve((prev) => appendEquityPoint(prev, currentIdx, nextCash, nextShares))

    const sign = realizedPnl >= 0 ? '+' : ''
    setFeedback({
      msg: `已卖出 ${qty} 股 @ ${currentPrice.toFixed(2)}（单次 ${sign}¥${realizedPnl.toFixed(0)} / ${sign}${pnlPct.toFixed(2)}%）`,
      tone: 'sell',
    })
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

  const posValue = shares * currentPrice
  const equity = cash + posValue
  const totalRet = roundStartCash > 0 ? ((equity - roundStartCash) / roundStartCash) * 100 : 0
  const cumRet =
    session.initial_cash > 0 ? ((equity - session.initial_cash) / session.initial_cash) * 100 : 0
  const unrealPnl = shares > 0 ? (currentPrice - avgCost) * shares : 0
  const unrealPct = shares > 0 && avgCost > 0 ? ((currentPrice - avgCost) / avgCost) * 100 : 0
  const posPct = equity > 0 ? Math.round((posValue / equity) * 100) : 0
  const estBuyQty = currentPrice > 0 ? Math.floor((cash * sizePreset) / currentPrice) : 0
  const estSellQty =
    shares > 0 ? Math.max(1, Math.min(shares, Math.round(shares * sizePreset))) : 0

  const signals = getSignalSummary(dailySeries, currentIdx)
  const stepNow = Math.max(1, currentIdx - warmupEnd + 1)
  const totalSteps = Math.max(1, maxBar - warmupEnd + 1)
  const hasSubChart = indicators.vol || indicators.macd

  return (
    <div className="flex h-full min-h-0 flex-col bg-base">
      {/* ZONE 1: TOP CONTROL BAR */}
      <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2.5 border-b border-border bg-surface px-3 py-2.5 sm:px-5">
        <div className="flex flex-wrap items-center gap-2 sm:gap-2.5">
          <button
            type="button"
            onClick={onBackToList}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2.5 py-1 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            <span>训练列表</span>
          </button>

          <div className="flex items-center gap-1.5">
            <span className="max-w-[180px] truncate text-sm font-semibold text-foreground sm:max-w-[260px]">
              {session.title}
            </span>
            <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-xs font-semibold text-accent num">
              第 {roundNum} / {Math.max(session.planned_rounds, roundNum)} 轮
            </span>
          </div>

          <span className="hidden h-4 w-px bg-border md:inline-block" />

          <div className="inline-flex items-center gap-1.5 rounded-full border border-border bg-elevated px-2.5 py-1 text-xs font-medium text-secondary">
            <span
              className={cn(
                'h-2 w-2 rounded-full',
                isFinished ? 'bg-bear' : 'bg-warning',
              )}
            />
            <span>
              {blindBox
                ? isFinished
                  ? `已揭晓：${blindBox.reveal.title}`
                  : `${blindBox.blind_box_label}（标的与日期已隐藏）`
                : '抽取盲盒中...'}
            </span>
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
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2.5 py-1 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-50"
          >
            <RefreshCw className={cn('h-3 w-3', loadingBox && 'animate-spin')} />
            <span>重抽本轮盲盒</span>
          </button>

          <label className="inline-flex cursor-pointer items-center gap-1.5 pl-1 text-xs text-secondary select-none">
            <input
              type="checkbox"
              checked={normalizePrice}
              onChange={(e) => handleToggleNormalize(e.target.checked)}
              className="rounded border-border text-accent focus:ring-accent"
            />
            <span>价格归一化(100)</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
          <div
            className="flex items-center rounded-btn bg-elevated p-0.5 text-xs font-medium"
            title="切换日线与周线视图（周线随当前进度动态合成，无未来函数）"
          >
            {(['daily', 'weekly'] as const).map((tf) => (
              <button
                key={tf}
                type="button"
                onClick={() => {
                  setTimeframe(tf)
                  setHoverIdx(null)
                }}
                className={cn(
                  'rounded px-2.5 py-1 transition-colors',
                  timeframe === tf
                    ? 'bg-surface font-semibold text-foreground shadow-sm'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                {tf === 'daily' ? '日K' : '周K'}
              </button>
            ))}
          </div>

          <div className="flex items-center rounded-btn bg-elevated p-0.5 text-xs font-medium">
            {(
              [
                ['ma', 'MA'],
                ['boll', 'BOLL'],
                ['vol', 'VOL'],
                ['macd', 'MACD'],
              ] as const
            ).map(([key, label]) => {
              const on = indicators[key]
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setIndicators((prev) => ({ ...prev, [key]: !prev[key] }))}
                  className={cn(
                    'rounded px-2.5 py-1 transition-colors',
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

          <button
            type="button"
            disabled={!blindBox || loadingBox}
            onClick={() => finishRound()}
            className="rounded-btn bg-foreground px-3 py-1 text-xs font-medium text-[hsl(var(--base))] transition-opacity hover:opacity-90 disabled:opacity-40"
          >
            结束本轮复盘
          </button>
        </div>
      </header>

      {/* MAIN CONTENT */}
      {loadingBox ? (
        <div className="flex flex-1 items-center justify-center p-6">
          <div className="flex items-center gap-2.5 rounded-card border border-border bg-surface px-5 py-4 text-sm text-secondary">
            <Loader2 className="h-4 w-4 animate-spin text-accent" />
            <span>正在抽取历史盲盒行情...</span>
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
                  改用内置模拟样本
                </button>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="mx-auto grid w-full max-w-[1600px] flex-1 grid-cols-1 gap-3 overflow-y-auto p-3 lg:grid-cols-12">
          {/* LEFT COLUMN: ZONE 2 & ZONE 3 */}
          <div className="flex min-w-0 flex-col gap-3 lg:col-span-9">
            {/* ZONE 2: MAIN K-LINE CHART */}
            <section className="flex flex-col overflow-hidden rounded-card border border-border bg-surface">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2 sm:gap-3">
                  <span className="font-semibold text-foreground num">
                    {activeRange.isWeekly
                      ? readoutIdx < activeRange.warmupEnd
                        ? `预热W-${activeRange.warmupEnd - readoutIdx}`
                        : `周K · W${readoutIdx - activeRange.warmupEnd + 1}${
                            readoutIdx === activeRange.endIdx &&
                            'daysCount' in (readoutBar ?? {}) &&
                            (readoutBar as { daysCount: number }).daysCount < 5
                              ? ` (形成中 ${(readoutBar as { daysCount: number }).daysCount}/5日)`
                              : ''
                          }`
                      : readoutIdx < activeRange.warmupEnd
                        ? `预热-${activeRange.warmupEnd - readoutIdx}`
                        : `日K · Day ${readoutIdx - activeRange.warmupEnd + 1}`}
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

                <div className="flex flex-wrap items-center gap-2 text-[11px] num">
                  {indicators.ma && (
                    <>
                      {activeRange.series.ma5[readoutIdx] != null && (
                        <span className="text-amber-600 dark:text-amber-500">
                          MA5:{activeRange.series.ma5[readoutIdx]!.toFixed(2)}
                        </span>
                      )}
                      {activeRange.series.ma10[readoutIdx] != null && (
                        <span className="text-violet-600 dark:text-violet-400">
                          MA10:{activeRange.series.ma10[readoutIdx]!.toFixed(2)}
                        </span>
                      )}
                      {activeRange.series.ma20[readoutIdx] != null && (
                        <span className="text-accent">
                          MA20:{activeRange.series.ma20[readoutIdx]!.toFixed(2)}
                        </span>
                      )}
                      {activeRange.series.ma60[readoutIdx] != null && (
                        <span className="text-teal-600 dark:text-teal-400">
                          MA60:{activeRange.series.ma60[readoutIdx]!.toFixed(2)}
                        </span>
                      )}
                    </>
                  )}
                  {indicators.boll && activeRange.series.boll.mid[readoutIdx] != null && (
                    <span className="text-accent">
                      BOLL({activeRange.series.boll.upper[readoutIdx]!.toFixed(1)}/
                      {activeRange.series.boll.mid[readoutIdx]!.toFixed(1)}/
                      {activeRange.series.boll.lower[readoutIdx]!.toFixed(1)})
                    </span>
                  )}
                </div>
              </div>

              <div className="relative h-[300px] w-full sm:h-[360px]">
                <MainKlineCanvas
                  range={activeRange}
                  indicators={indicators}
                  shares={shares}
                  avgCost={avgCost}
                  currentClose={currentPrice}
                  trades={trades}
                  hoverIdx={hoverIdx}
                  onHoverIdx={setHoverIdx}
                />
              </div>
            </section>

            {/* ZONE 3: SUB-CHART INDICATOR DECK */}
            {hasSubChart && (
              <section className="flex flex-col overflow-hidden rounded-card border border-border bg-surface">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-1.5 text-xs">
                  <span className="font-medium text-foreground">
                    {activeRange.isWeekly ? '周线 · ' : '日线 · '}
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
                        <span className="text-amber-600 dark:text-amber-500">
                          DEA: {(activeRange.series.macd.dea[readoutIdx] ?? 0).toFixed(2)}
                        </span>
                        <span>
                          柱: {(activeRange.series.macd.hist[readoutIdx] ?? 0).toFixed(2)}
                        </span>
                      </>
                    )}
                  </div>
                </div>
                {indicators.vol && (
                  <div
                    className={cn(
                      'relative h-[100px] w-full',
                      indicators.macd && 'border-b border-border/70',
                    )}
                  >
                    <VolCanvas range={activeRange} hoverIdx={hoverIdx} onHoverIdx={setHoverIdx} />
                  </div>
                )}
                {indicators.macd && (
                  <div className="relative h-[125px] w-full">
                    <MacdCanvas range={activeRange} hoverIdx={hoverIdx} onHoverIdx={setHoverIdx} />
                  </div>
                )}
              </section>
            )}
          </div>

          {/* RIGHT COLUMN: ZONE 4 TRADING & POSITION CONSOLE */}
          <aside className="flex flex-col justify-between gap-3.5 rounded-card border border-border bg-surface p-4 lg:col-span-3">
            <div className="flex flex-col gap-3.5">
              {/* Strategy Discipline Reminder */}
              <div className="rounded-btn border border-accent/25 bg-accent/10 p-2.5">
                <div className="mb-1 text-[11px] font-semibold text-accent">本局验证策略纪律</div>
                <p className="line-clamp-3 text-xs leading-relaxed text-foreground">
                  {session.description || '未填写策略简介'}
                </p>
              </div>

              <div className="flex items-center justify-between border-b border-border pb-2">
                <h2 className="text-sm font-semibold text-foreground">模拟交易面板</h2>
                <span className="text-xs text-muted num">市价即时撮合</span>
              </div>

              {/* Account Summary */}
              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <div className="text-xs text-secondary">账户总权益</div>
                  <div className="mt-0.5 text-lg font-bold text-foreground num">
                    ¥{Math.round(equity).toLocaleString()}
                  </div>
                  <div className="text-[11px] text-muted num">
                    本轮期初 ¥{Math.round(roundStartCash).toLocaleString()}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-secondary">持仓盈亏</div>
                  <div
                    className={cn(
                      'mt-0.5 text-lg font-bold num',
                      totalRet >= 0 ? 'text-bull' : 'text-bear',
                    )}
                  >
                    {totalRet >= 0 ? '+' : ''}
                    {totalRet.toFixed(2)}%
                  </div>
                  <div
                    className={cn(
                      'text-[11px] num',
                      cumRet >= 0 ? 'text-bull' : 'text-bear',
                    )}
                  >
                    策略累计 {cumRet >= 0 ? '+' : ''}
                    {cumRet.toFixed(2)}%
                  </div>
                </div>
                <div>
                  <div className="text-xs text-secondary">可用资金</div>
                  <div className="mt-0.5 text-sm font-semibold text-foreground num">
                    ¥{Math.round(cash).toLocaleString()}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-secondary">当前收益</div>
                  <div
                    className={cn(
                      'mt-0.5 text-sm font-semibold num',
                      unrealPnl > 0 ? 'text-bull' : unrealPnl < 0 ? 'text-bear' : 'text-foreground',
                    )}
                  >
                    {unrealPnl >= 0 ? '+' : ''}¥{Math.round(unrealPnl).toLocaleString()} (
                    {unrealPct >= 0 ? '+' : ''}
                    {unrealPct.toFixed(2)}%)
                  </div>
                </div>
              </div>

              {/* Position Bar */}
              <div className="rounded-btn border border-border bg-elevated/60 p-2.5">
                <div className="mb-1.5 flex justify-between text-xs">
                  <span className="text-secondary">
                    当前仓位：<strong className="text-foreground num">{posPct}%</strong>
                  </span>
                  <span className="text-secondary">
                    均价：
                    <strong className="text-foreground num">
                      {shares > 0 ? avgCost.toFixed(2) : '--'}
                    </strong>
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-border">
                  <div
                    className="h-full bg-accent transition-all duration-200"
                    style={{ width: `${Math.min(100, posPct)}%` }}
                  />
                </div>
                <div className="mt-1.5 flex justify-between text-[11px] text-secondary num">
                  <span>持仓：{shares.toLocaleString()} 股</span>
                  <span>现价：{currentPrice.toFixed(2)}</span>
                </div>
              </div>

              {/* 6-Preset Position Sizing Selector */}
              <div>
                <div className="mb-1.5 flex items-center justify-between text-xs text-secondary">
                  <span>快捷操作比例</span>
                  <span className="text-[11px] text-muted num">
                    买 {estBuyQty} / 卖 {estSellQty} 股
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-1.5">
                  {SIZE_PRESETS.map((preset) => {
                    const active = Math.abs(sizePreset - preset.value) < 0.001
                    return (
                      <button
                        key={preset.label}
                        type="button"
                        onClick={() => setSizePreset(preset.value)}
                        className={cn(
                          'rounded-btn border py-1.5 text-xs transition-colors',
                          active
                            ? 'border-accent bg-accent/15 font-semibold text-accent'
                            : 'border-border bg-base font-medium text-secondary hover:bg-elevated hover:text-foreground',
                        )}
                      >
                        {preset.label}{' '}
                        <span className={cn('text-[10px]', !active && 'text-muted')}>
                          {preset.hint}
                        </span>
                      </button>
                    )
                  })}
                </div>
                <div className="mt-1 text-[11px] text-muted">
                  买入按可用资金比例，卖出按当前持仓股数比例
                </div>
              </div>

              {/* Action Buttons */}
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={isFinished}
                  onClick={executeBuy}
                  className="rounded-btn bg-bull py-2.5 text-sm font-semibold text-white shadow-sm transition-all hover:opacity-90 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  市价买入
                </button>
                <button
                  type="button"
                  disabled={isFinished}
                  onClick={() => executeSell(false)}
                  className="rounded-btn bg-bear py-2.5 text-sm font-semibold text-white shadow-sm transition-all hover:opacity-90 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  市价卖出
                </button>
              </div>
              <button
                type="button"
                disabled={isFinished || shares <= 0}
                onClick={() => executeSell(true)}
                className="w-full rounded-btn border border-border bg-base py-1.5 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
              >
                一键清仓
              </button>

              {/* Current Bar Technical Snapshot */}
              <div className="border-t border-border pt-2.5">
                <div className="mb-1.5 text-xs font-semibold text-foreground">当根指标状态快照</div>
                <ul className="space-y-1 text-xs">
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
                'flex min-h-[30px] items-center rounded-btn border px-2.5 py-1.5 text-xs',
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
      <footer className="sticky bottom-0 z-20 border-t border-border bg-surface px-3 py-2.5 sm:px-5">
        <div className="mx-auto flex max-w-[1600px] flex-col gap-2">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={loadingBox || !blindBox}
                onClick={() => stepBars(1)}
                className={cn(
                  'rounded-btn px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors disabled:opacity-40 sm:text-sm',
                  isFinished
                    ? 'bg-bear hover:opacity-90'
                    : 'bg-accent hover:bg-accent/90',
                )}
              >
                {isFinished ? `进入第 ${roundNum + 1} 轮 →` : '下一根 (+1)'}
              </button>
              <button
                type="button"
                disabled={loadingBox || !blindBox}
                onClick={() => (isFinished ? finishRound() : stepBars(5))}
                className="rounded-btn border border-border bg-base px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated disabled:opacity-40 sm:text-sm"
              >
                {isFinished ? '查看本轮复盘' : '快进 (+5)'}
              </button>
              <button
                type="button"
                disabled={loadingBox || !blindBox || isFinished}
                onClick={() => setAutoPlaying((v) => !v)}
                className={cn(
                  'rounded-btn border px-3 py-1.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-40 sm:text-sm',
                  autoPlaying
                    ? 'border-accent bg-accent/15 text-accent'
                    : 'border-border bg-base text-foreground hover:bg-elevated',
                )}
              >
                {autoPlaying ? '暂停播放' : '自动播放'}
              </button>
              <span className="hidden pl-1 text-[11px] text-muted md:inline">
                快捷键：→ 单步 / Space 播放
              </span>
            </div>

            <div className="flex min-w-[160px] max-w-xs flex-1 items-center gap-3">
              <div className="h-2 w-full overflow-hidden rounded-full bg-elevated">
                <div
                  className="h-full bg-foreground transition-all duration-150"
                  style={{ width: `${Math.round((stepNow / totalSteps) * 100)}%` }}
                />
              </div>
              <span className="whitespace-nowrap text-xs text-secondary num">
                {isFinished ? `${stepNow} / ${totalSteps} 根（已满）` : `${stepNow} / ${totalSteps} 根`}
              </span>
            </div>

            <button
              type="button"
              onClick={() => setLogExpanded((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-elevated px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:border-accent/40"
            >
              <span>本轮流水 ({trades.length})</span>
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
                    <th className="py-1 pr-3 font-medium">相对周期</th>
                    <th className="py-1 pr-3 font-medium">方向</th>
                    <th className="py-1 pr-3 font-medium">成交价</th>
                    <th className="py-1 pr-3 font-medium">数量</th>
                    <th className="py-1 pr-3 font-medium">单次交易收益率 / 盈亏</th>
                    <th className="py-1 font-medium">当时指标状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60 num">
                  {trades.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="py-3 text-center font-sans text-muted">
                        暂无成交记录
                      </td>
                    </tr>
                  ) : (
                    [...trades].reverse().map((t, i) => {
                      let retLabel = ''
                      let retClass = 'text-secondary'
                      if (t.side === 'BUY') {
                        const livePct = t.price > 0 ? ((currentPrice - t.price) / t.price) * 100 : 0
                        const livePnl = (currentPrice - t.price) * t.shares
                        const sign = livePct >= 0 ? '+' : ''
                        retClass = livePct >= 0 ? 'text-bull' : 'text-bear'
                        retLabel = `${sign}${livePct.toFixed(2)}% (${sign}¥${Math.round(livePnl)} 实时)`
                      } else {
                        const pct = t.pnlPct ?? 0
                        const pnl = t.pnl ?? 0
                        const sign = pct >= 0 ? '+' : ''
                        retClass = pnl >= 0 ? 'text-bull' : 'text-bear'
                        retLabel = `${sign}${pct.toFixed(2)}% (${sign}¥${Math.round(pnl)} 已平)`
                      }
                      return (
                        <tr key={`${t.barIdx}-${t.side}-${i}`}>
                          <td className="py-1.5 pr-3 text-foreground">Day {t.dayNum}</td>
                          <td
                            className={cn(
                              'py-1.5 pr-3 font-semibold',
                              t.side === 'BUY' ? 'text-bull' : 'text-bear',
                            )}
                          >
                            {t.side === 'BUY' ? '买入' : '卖出'}
                          </td>
                          <td className="py-1.5 pr-3 text-foreground">{t.price.toFixed(2)}</td>
                          <td className="py-1.5 pr-3 text-foreground">{t.shares}</td>
                          <td className={cn('py-1.5 pr-3 font-semibold', retClass)}>{retLabel}</td>
                          <td className="py-1.5 font-sans text-secondary">{t.indicatorNote}</td>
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
