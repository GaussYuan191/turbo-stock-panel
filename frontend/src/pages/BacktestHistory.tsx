import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ChevronRight,
  Download,
  ExternalLink,
  History,
  Loader2,
  Play,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Square,
  Trash2,
  X,
} from 'lucide-react'
import {
  api,
  REGIME_STATE_LABELS,
  type BacktestPrepareProgress,
  type BacktestRequirementAssessment,
  type HistoryBacktestCacheEntry,
  type HistoryBacktestStockItem,
  type HistoryBacktestStrategyItem,
  type StrategyBacktestTrade,
} from '@/lib/api'
import { DataPrepareConfirmDialog } from '@/components/backtest/DataPrepareConfirmDialog'
import { QK } from '@/lib/queryKeys'
import { PageHeader } from '@/components/PageHeader'
import { DatePicker } from '@/components/DatePicker'
import { EmptyState } from '@/components/EmptyState'
import { DailyResultStaleNotice } from '@/components/data/DailyDataHealthNotice'
import { useDataStatus } from '@/lib/useSharedQueries'
import { TradeKlineModal } from '@/pages/backtest/components/TradeKlineModal'
import { PicksSymbolKlineModal } from '@/pages/backtest/components/PicksSymbolKlineModal'
import { buildTradeKeyMap, buildTradesNavItems, type TradeNavItem } from '@/pages/backtest/tradeNav'
import {
  hydrateHistoryBacktestResult,
  startHistoryBacktest,
  stopHistoryBacktest,
  useHistoryBacktestTask,
} from '@/lib/historyBacktestTask'
import { periodStartBoundary } from '@/lib/periodReturns'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { cn } from '@/lib/cn'
import { SortableTable } from '@/components/SortableTable'
import { toast } from '@/components/Toast'
import { regimeBadgeCls, regimeShortLabel } from '@/lib/strategyRegime'
import { toNavItems } from '@/lib/listNav'

type SortKey =
  | 'name'
  | 'day'
  | 'week'
  | 'month'
  | 'total_return'
  | 'max_drawdown'
  | 'win_rate'
  | 'total_trades'
  | 'holding_count'

type RowFilter = 'all' | 'day_pos' | 'week_pos' | 'month_pos' | 'has_trades'
type DetailPeriod = 'all' | 'month' | 'week' | 'day'
type DetailTab = 'stocks' | 'trades'

const REGIME_STATES = Object.entries(REGIME_STATE_LABELS) as [string, string][]

function matchedStatesLabel(item: HistoryBacktestStrategyItem) {
  return item.matched_regime_states?.map(state =>
    REGIME_STATE_LABELS[state as keyof typeof REGIME_STATE_LABELS] ?? state,
  ).join(' / ')
}

// 避免将当天或其他短期收益外推为全年成绩。年化值沿用回测引擎的口径。
function annualReturn(item: HistoryBacktestStrategyItem, independent: boolean) {
  return !independent && (item.stats?.trading_days ?? 0) >= 252 ? item.stats.annual_return : null
}

const EXIT_REASON_LABELS: Record<string, { label: string; cls: string }> = {
  signal: { label: '信号', cls: 'bg-accent/10 text-accent border-accent/30' },
  stop_loss: { label: '止损', cls: 'bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/30' },
  take_profit: { label: '止盈', cls: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30' },
  trailing_stop: { label: '移损', cls: 'bg-orange-500/10 text-orange-700 dark:text-orange-400 border-orange-500/30' },
  trailing_take_profit: { label: '回撤止盈', cls: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30' },
  max_hold: { label: '超期', cls: 'bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30' },
  pending_exit: { label: '待卖', cls: 'bg-orange-500/10 text-orange-700 dark:text-orange-400 border-orange-500/30' },
  end: { label: '期末持仓', cls: 'bg-secondary/10 text-secondary border-border' },
}

function isoDate(d: Date): string {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function daysAgoIso(n: number): string {
  const d = new Date()
  d.setDate(d.getDate() - n)
  return isoDate(d)
}

function monthsAgoIso(n: number): string {
  const d = new Date()
  d.setMonth(d.getMonth() - n)
  return isoDate(d)
}

function fmtCacheTime(ts: number | null | undefined): string {
  if (!ts || !Number.isFinite(ts)) return ''
  const d = new Date(ts)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

function fmtFillLabel(entry?: string | null, exit?: string | null): string {
  const e = entry === 'open_t+1' ? '次开买' : '收盘买'
  const x = exit === 'open_t+1' ? '次开卖' : '收盘卖'
  return `${e}/${x}`
}

function fmtCapitalShort(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—'
  if (val >= 10_000) {
    const wan = val / 10_000
    return Number.isInteger(wan) ? `${wan}万` : `${wan.toFixed(1)}万`
  }
  return `${val.toFixed(0)}元`
}

function yearStartIso(): string {
  return `${new Date().getFullYear()}-01-01`
}

function todayIso(): string {
  return isoDate(new Date())
}

function fmtSignedMoney(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—'
  const sign = val > 0 ? '+' : ''
  const abs = Math.abs(val)
  if (abs >= 1e8) return `${sign}${(val / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${sign}${(val / 1e4).toFixed(2)}万`
  return `${sign}${val.toFixed(0)}`
}

function csvEsc(value: unknown): string {
  const s = value == null ? '' : String(value)
  if (/[",\n\r]/.test(s)) return `"${s.replace(/"/g, '""')}"`
  return s
}

function aggregateStocksFromTrades(trades: readonly StrategyBacktestTrade[]): HistoryBacktestStockItem[] {
  const map = new Map<string, StrategyBacktestTrade[]>()
  for (const t of trades) {
    if (!t.symbol) continue
    const list = map.get(t.symbol) ?? []
    list.push(t)
    map.set(t.symbol, list)
  }
  const rows: HistoryBacktestStockItem[] = []
  for (const [symbol, list] of map.entries()) {
    const sorted = [...list].sort((a, b) =>
      String(a.entry_date ?? '').localeCompare(String(b.entry_date ?? '')),
    )
    const pctVals = sorted.map(t => Number(t.pnl_pct)).filter(Number.isFinite)
    const pnlVals = sorted.map(t => Number(t.pnl_amount)).filter(Number.isFinite)
    const durVals = sorted.map(t => Number(t.duration)).filter(Number.isFinite)
    let compounded: number | null = null
    if (pctVals.length) {
      compounded = pctVals.reduce((acc, p) => acc * (1 + p), 1) - 1
    }
    const last = sorted[sorted.length - 1]
    const first = sorted[0]
    rows.push({
      symbol,
      name: last?.name ?? '',
      n_trades: sorted.length,
      total_return: compounded,
      pnl_amount: pnlVals.length ? pnlVals.reduce((a, b) => a + b, 0) : null,
      win_rate: pctVals.length ? pctVals.filter(p => p > 0).length / pctVals.length : null,
      best: pctVals.length ? Math.max(...pctVals) : null,
      worst: pctVals.length ? Math.min(...pctVals) : null,
      avg_duration: durVals.length ? durVals.reduce((a, b) => a + b, 0) / durVals.length : null,
      first_entry_date: first?.entry_date ? String(first.entry_date).slice(0, 10) : null,
      last_exit_date: last?.exit_date ? String(last.exit_date).slice(0, 10) : null,
      last_exit_reason: last?.exit_reason ?? null,
      is_holding: last?.exit_reason === 'end' || last?.exit_reason === 'pending_exit',
    })
  }
  rows.sort((a, b) => (b.pnl_amount ?? -Infinity) - (a.pnl_amount ?? -Infinity))
  return rows
}

function summarizePeriod(
  items: readonly HistoryBacktestStrategyItem[],
  key: 'day' | 'week' | 'month',
) {
  const valid = items
    .filter(it => it.status === 'ok')
    .map(it => ({ item: it, ret: it.period_returns?.[key]?.return ?? null, pnl: it.period_returns?.[key]?.pnl ?? null }))
    .filter((x): x is { item: HistoryBacktestStrategyItem; ret: number; pnl: number | null } => x.ret != null && Number.isFinite(x.ret))

  if (!valid.length) {
    return { count: 0, pos: 0, neg: 0, avg: null as number | null, best: null as { name: string; ret: number } | null }
  }
  const best = valid.reduce((a, b) => (b.ret > a.ret ? b : a))
  return {
    count: valid.length,
    pos: valid.filter(v => v.ret > 0).length,
    neg: valid.filter(v => v.ret < 0).length,
    avg: valid.reduce((s, v) => s + v.ret, 0) / valid.length,
    best: { name: best.item.strategy_name, ret: best.ret },
  }
}

export function BacktestHistory() {
  const [searchParams, setSearchParams] = useSearchParams()
  const task = useHistoryBacktestTask()
  const isPending = task?.isPending ?? false

  // Condition state (default matches StrategyBacktest: max_positions = 5, open_t+1 / open_t+1)
  const [assetType, setAssetType] = useState<'stock' | 'etf'>('stock')
  const [start, setStart] = useState(() => monthsAgoIso(1))
  const [end, setEnd] = useState(() => todayIso())
  const [maxPositions, setMaxPositions] = useState('5')
  const [initialCapital, setInitialCapital] = useState('1000000')
  const [entryFill, setEntryFill] = useState<'open_t+1' | 'close_t'>('open_t+1')
  const [exitFill, setExitFill] = useState<'open_t+1' | 'close_t'>('open_t+1')
  const [cachesExpanded, setCachesExpanded] = useState(false)
  const [deletingCacheKey, setDeletingCacheKey] = useState<string | null>(null)
  const [commissionBps, setCommissionBps] = useState('2') // 万分之
  const [stampTaxPerMil, setStampTaxPerMil] = useState('1') // 千分之
  const [slippageBps, setSlippageBps] = useState('5')
  const [maxExposurePct, setMaxExposurePct] = useState('100')
  const [positionSizing, setPositionSizing] = useState<'equal' | 'score_weight'>('equal')
  const [mode, setMode] = useState<'position' | 'full'>('position')
  const [holdingDays, setHoldingDays] = useState('5')
  const [priceBasis, setPriceBasis] = useState<'qfq' | 'hfq'>('qfq')
  const [symbolsInput, setSymbolsInput] = useState('')
  const [regimeStates, setRegimeStates] = useState<string[]>([])
  const [regimeMinScore, setRegimeMinScore] = useState('')
  const [matchRegimeLabel, setMatchRegimeLabel] = useState(false)
  const [selectedStrategyIds, setSelectedStrategyIds] = useState<string[]>([])
  const [includeArchived, setIncludeArchived] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [strategyPickerOpen, setStrategyPickerOpen] = useState(false)
  const [pickerSearch, setPickerSearch] = useState('')

  // Table / detail UI state
  const [search, setSearch] = useState('')
  const [rowFilter, setRowFilter] = useState<RowFilter>('all')
  const [sortKey, setSortKey] = useState<SortKey>('day')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')
  const [selectedStrategyId, setSelectedStrategyId] = useState<string | null>(null)
  const [detailPeriod, setDetailPeriod] = useState<DetailPeriod>('all')
  const [detailTab, setDetailTab] = useState<DetailTab>('stocks')
  const [stockSearch, setStockSearch] = useState('')
  const [chartOverlay, setChartOverlay] = useState<
    | { kind: 'trade'; trade: StrategyBacktestTrade }
    | { kind: 'symbol'; symbol: string }
    | null
  >(null)

  const dataStatus = useDataStatus({ staleTime: 5 * 60_000 })

  const strategiesQuery = useQuery({
    queryKey: QK.screenerStrategies(assetType, '1d'),
    queryFn: () => api.screenerStrategies(assetType, '1d'),
    staleTime: 60_000,
  })
  const allDailyStrategies = useMemo(
    () => (strategiesQuery.data?.presets ?? []).filter(s => s.execution_backend !== 'minute_filter'),
    [strategiesQuery.data],
  )
  const requestedStrategiesParam = searchParams.get('strategy')
  useEffect(() => {
    if (!requestedStrategiesParam || strategiesQuery.isPending) return
    const wanted = requestedStrategiesParam.split(',').map(x => x.trim()).filter(Boolean)
    const matched = wanted.filter(id => allDailyStrategies.some(s => s.id === id))
    if (matched.length > 0) {
      setSelectedStrategyIds(matched)
      if (matched.length === 1) setSelectedStrategyId(matched[0])
    }
    const next = new URLSearchParams(searchParams)
    next.delete('strategy')
    setSearchParams(next, { replace: true })
  }, [requestedStrategiesParam, strategiesQuery.isPending, allDailyStrategies, searchParams, setSearchParams])
  const archivedStrategyCount = useMemo(
    () => allDailyStrategies.filter(s => s.library?.archived).length,
    [allDailyStrategies],
  )
  const availableStrategies = useMemo(
    () => (includeArchived
      ? allDailyStrategies
      : allDailyStrategies.filter(s => !s.library?.archived || selectedStrategyIds.includes(s.id))),
    [allDailyStrategies, includeArchived, selectedStrategyIds],
  )
  // 空列表传到服务端会扩大为全部策略（含归档），仅允许发送已确认的名单。
  const strategyIds = selectedStrategyIds.length ? selectedStrategyIds : availableStrategies.map(s => s.id)
  const rangeIssue = strategiesQuery.isPending ? '正在加载策略列表…'
    : strategiesQuery.isError ? '策略列表加载失败'
    : !availableStrategies.length
      ? archivedStrategyCount ? '当前仅有归档策略，请在策略范围勾选「含已归档」' : '暂无可回测的日线策略'
      : selectedStrategyIds.some(id => !availableStrategies.some(s => s.id === id))
        ? '所选策略已失效，请重新选择策略范围' : null
  const filteredPickerStrategies = useMemo(() => {
    const q = pickerSearch.trim().toLowerCase()
    if (!q) return availableStrategies
    return availableStrategies.filter(s =>
      [s.name, s.id, s.description, ...(s.tags ?? [])].join(' ').toLowerCase().includes(q),
    )
  }, [availableStrategies, pickerSearch])

  const cachesQuery = useQuery({
    queryKey: ['history-backtest-caches'],
    queryFn: () => api.historyBacktestCaches(7),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  })
  const recentCaches = cachesQuery.data?.items ?? []

  // Refresh cache list when a run finishes
  const prevPendingRef = useRef(isPending)
  useEffect(() => {
    if (prevPendingRef.current && !isPending && task?.result && !task.error) {
      void cachesQuery.refetch()
    }
    prevPendingRef.current = isPending
  }, [isPending, task?.result, task?.error, cachesQuery])

  const handleLoadCache = async (entry: HistoryBacktestCacheEntry) => {
    try {
      const loaded = await api.historyBacktestCacheLoad(entry.cache_key)
      const cfg = (loaded.config ?? {}) as Record<string, any>
      if (cfg.asset_type === 'stock' || cfg.asset_type === 'etf') setAssetType(cfg.asset_type)
      if (typeof cfg.start === 'string') setStart(cfg.start)
      if (typeof cfg.end === 'string') setEnd(cfg.end)
      if (cfg.max_positions != null) setMaxPositions(String(cfg.max_positions))
      if (cfg.initial_capital != null) setInitialCapital(String(cfg.initial_capital))
      const ef = cfg.entry_fill ?? cfg.matching
      const xf = cfg.exit_fill ?? cfg.matching
      if (ef === 'open_t+1' || ef === 'close_t') setEntryFill(ef)
      if (xf === 'open_t+1' || xf === 'close_t') setExitFill(xf)
      if (cfg.commission_pct != null) setCommissionBps(String(Number((Number(cfg.commission_pct) * 10000).toFixed(4))))
      if (cfg.stamp_tax_pct != null) setStampTaxPerMil(String(Number((Number(cfg.stamp_tax_pct) * 1000).toFixed(4))))
      if (cfg.slippage_bps != null) setSlippageBps(String(cfg.slippage_bps))
      if (cfg.max_exposure_pct != null) setMaxExposurePct(String(Math.round(Number(cfg.max_exposure_pct) * 100)))
      if (cfg.position_sizing === 'equal' || cfg.position_sizing === 'score_weight') setPositionSizing(cfg.position_sizing)
      if (cfg.mode === 'position' || cfg.mode === 'full') setMode(cfg.mode)
      if (cfg.holding_days != null) setHoldingDays(String(cfg.holding_days))
      if (cfg.price_basis === 'qfq' || cfg.price_basis === 'hfq') setPriceBasis(cfg.price_basis)
      if ('symbols' in cfg) {
        setSymbolsInput(Array.isArray(cfg.symbols) ? cfg.symbols.join(',') : '')
      }
      if ('strategy_ids' in cfg) {
        setSelectedStrategyIds(Array.isArray(cfg.strategy_ids) ? cfg.strategy_ids.map(String) : [])
      }
      setMatchRegimeLabel(cfg.match_regime_label === true)
      const rf = cfg.regime_filter
      if (rf && typeof rf === 'object' && !Array.isArray(rf)) {
        setRegimeStates(Array.isArray(rf.states) ? rf.states.map(String) : [])
        setRegimeMinScore(rf.min_score != null ? String(rf.min_score) : '')
      } else {
        setRegimeStates([])
        setRegimeMinScore('')
      }
      hydrateHistoryBacktestResult(loaded)
    } catch { /* ignore */ }
  }

  const handleDeleteCache = async (entry: HistoryBacktestCacheEntry, e: React.MouseEvent) => {
    e.stopPropagation()
    setDeletingCacheKey(entry.cache_key)
    try {
      await api.historyBacktestCacheDelete(entry.cache_key)
      toast('已删除缓存记录', 'success')
      await cachesQuery.refetch()
    } catch (err) {
      toast(`删除缓存失败：${err instanceof Error ? err.message : '请重试'}`, 'error')
    } finally {
      setDeletingCacheKey(null)
    }
  }

  const buildParams = (force = false) => {
    const cleanSymbols = symbolsInput
      .split(/[\s,，]+/)
      .map(s => s.trim())
      .filter(Boolean)
    const regimeFilter =
      regimeStates.length > 0 || regimeMinScore.trim() !== ''
        ? {
            ...(regimeStates.length > 0 ? { states: regimeStates } : {}),
            ...(regimeMinScore.trim() !== '' ? { min_score: Number(regimeMinScore) } : {}),
          }
        : null
    return {
      strategy_ids: strategyIds,
      symbols: cleanSymbols.length > 0 ? cleanSymbols : null,
      start,
      end,
      entry_fill: entryFill,
      exit_fill: exitFill,
      commission_pct: (Number(commissionBps) || 0) / 10000,
      stamp_tax_pct: (Number(stampTaxPerMil) || 0) / 1000,
      slippage_bps: Number(slippageBps) || 0,
      max_positions: Math.max(1, Math.round(Number(maxPositions) || 5)),
      max_exposure_pct: Math.min(1, Math.max(0.05, (Number(maxExposurePct) || 100) / 100)),
      initial_capital: Math.max(10_000, Number(initialCapital) || 1_000_000),
      position_sizing: positionSizing,
      mode,
      holding_days: Math.max(1, Math.round(Number(holdingDays) || 5)),
      asset_type: assetType,
      price_basis: priceBasis,
      regime_filter: matchRegimeLabel ? null : regimeFilter,
      match_regime_label: matchRegimeLabel,
      force,
    }
  }

  const qc = useQueryClient()
  const [prepareDialogOpen, setPrepareDialogOpen] = useState(false)
  const [prepareAssessment, setPrepareAssessment] = useState<BacktestRequirementAssessment | null>(null)
  const [prepareProgress, setPrepareProgress] = useState<BacktestPrepareProgress | null>(null)
  const [preparingData, setPreparingData] = useState(false)
  const [pendingForce, setPendingForce] = useState(false)
  const [watchlistSymbols, setWatchlistSymbols] = useState<string[]>([])
  const prepareTimerRef = useRef<number | null>(null)

  useEffect(() => {
    return () => {
      if (prepareTimerRef.current != null) window.clearTimeout(prepareTimerRef.current)
    }
  }, [])

  const stopPreparePolling = () => {
    if (prepareTimerRef.current != null) {
      window.clearTimeout(prepareTimerRef.current)
      prepareTimerRef.current = null
    }
  }

  const runWithPreparedData = async (force: boolean, overrideSymbols?: string[]) => {
    const params = buildParams(force)
    if (overrideSymbols && overrideSymbols.length > 0) {
      params.symbols = overrideSymbols
    }
    setPrepareDialogOpen(false)
    setPreparingData(false)
    stopPreparePolling()
    await Promise.allSettled([
      qc.invalidateQueries({ queryKey: QK.dataStatus }),
      qc.invalidateQueries({ queryKey: QK.backtestStatus }),
    ])
    startHistoryBacktest(params)
  }

  const pollPrepare = async (payload: {
    asset_type: 'stock' | 'etf'
    strategy_ids: string[]
    start: string
    end: string
    symbols: string[] | null
  }, force: boolean, overrideSymbols?: string[]) => {
    if (typeof api.backtestPrepare !== 'function') return
    try {
      const res = await api.backtestPrepare(payload)
      setPrepareProgress(res.progress)
      setPrepareAssessment(res.assessment)
      if (res.status === 'ready') {
        void runWithPreparedData(force, overrideSymbols)
        return
      }
      if (res.status === 'retrying') {
        setPreparingData(false)
        toast('部分数据暂未就绪，请稍后重试或前往「数据」页查看', 'error')
        return
      }
      prepareTimerRef.current = window.setTimeout(() => {
        void pollPrepare(payload, force, overrideSymbols)
      }, 1500)
    } catch (err) {
      setPreparingData(false)
      toast(`按需补齐失败：${err instanceof Error ? err.message : '请重试'}`, 'error')
    }
  }

  const handleConfirmPrepareFull = () => {
    const params = buildParams(pendingForce)
    setPreparingData(true)
    void pollPrepare(
      {
        asset_type: params.asset_type,
        strategy_ids: params.strategy_ids,
        start: params.start,
        end: params.end,
        symbols: params.symbols,
      },
      pendingForce,
    )
  }

  const handleConfirmPrepareWatchlist = () => {
    if (watchlistSymbols.length === 0) return
    const params = buildParams(pendingForce)
    setPreparingData(true)
    void pollPrepare(
      {
        asset_type: params.asset_type,
        strategy_ids: params.strategy_ids,
        start: params.start,
        end: params.end,
        symbols: watchlistSymbols,
      },
      pendingForce,
      watchlistSymbols,
    )
  }

  const handleRun = async (force = false) => {
    if (rangeIssue) return
    const params = buildParams(force)
    if (typeof api.backtestRequirements === 'function') {
      try {
        const assessment = await api.backtestRequirements({
          asset_type: params.asset_type,
          strategy_ids: params.strategy_ids,
          start: params.start,
          end: params.end,
          symbols: params.symbols,
        })
        if (assessment.status !== 'ready') {
          setPendingForce(force)
          setPrepareAssessment(assessment)
          setPrepareProgress(null)
          setPreparingData(assessment.status === 'preparing')
          if (typeof api.watchlistList === 'function') {
            try {
              const wl = await api.watchlistList()
              setWatchlistSymbols((wl?.symbols ?? []).map((r) => String(r.symbol)).filter(Boolean))
            } catch {
              setWatchlistSymbols([])
            }
          }
          setPrepareDialogOpen(true)
          if (assessment.status === 'preparing') {
            void pollPrepare(
              {
                asset_type: params.asset_type,
                strategy_ids: params.strategy_ids,
                start: params.start,
                end: params.end,
                symbols: params.symbols,
              },
              force,
            )
          }
          return
        }
      } catch {
        // 需求预检异常时不阻断主流程
      }
    }
    startHistoryBacktest(params)
  }

  const handleResetDefaults = () => {
    setAssetType('stock')
    setStart(latestDataDate)
    setEnd(latestDataDate)
    setMaxPositions('5')
    setInitialCapital('1000000')
    setEntryFill('open_t+1')
    setExitFill('open_t+1')
    setCommissionBps('2')
    setStampTaxPerMil('1')
    setSlippageBps('5')
    setMaxExposurePct('100')
    setPositionSizing('equal')
    setMode('position')
    setHoldingDays('5')
    setPriceBasis('qfq')
    setSymbolsInput('')
    setMatchRegimeLabel(false)
    setRegimeStates([])
    setRegimeMinScore('')
    setSelectedStrategyIds([])
    setIncludeArchived(false)
  }

  // 不在进入页面时自动触发 56 策略重计算，避免阻塞后台同步/抢占矩阵锁；由用户点击「开始回测」启动。

  const liveItems = useMemo(
    () => (task?.isPending ? task.items : task?.result?.items ?? task?.items ?? []),
    [task],
  )
  const runConfig = task?.result?.config ?? task?.params
  const appliedMatch = runConfig?.match_regime_label === true
  const independent = runConfig?.mode === 'full'
  const asOf = task?.result?.as_of ?? liveItems.find(it => it.as_of)?.as_of ?? null
  const latestDataDate = (assetType === 'stock'
    ? dataStatus.data?.enriched?.latest_date
    : dataStatus.data?.etf_enriched?.latest_date) || asOf || todayIso()

  const summaryStats = useMemo(() => ({
    day: summarizePeriod(liveItems, 'day'),
    week: summarizePeriod(liveItems, 'week'),
    month: summarizePeriod(liveItems, 'month'),
    succeeded: liveItems.filter(it => it.status === 'ok').length,
    failed: liveItems.filter(it => it.status !== 'ok').length,
    skippedMinute: task?.result?.summary?.skipped_minute ?? 0,
  }), [liveItems, task?.result?.summary?.skipped_minute])

  const getSortValue = (item: HistoryBacktestStrategyItem, key: SortKey): number => {
    if (item.status !== 'ok') return Number.NEGATIVE_INFINITY
    switch (key) {
      case 'name': return 0
      case 'day': return item.period_returns?.day?.return ?? Number.NEGATIVE_INFINITY
      case 'week': return item.period_returns?.week?.return ?? Number.NEGATIVE_INFINITY
      case 'month': return item.period_returns?.month?.return ?? Number.NEGATIVE_INFINITY
      case 'total_return': return item.stats?.total_return ?? Number.NEGATIVE_INFINITY
      case 'max_drawdown': return item.stats?.max_drawdown ?? Number.NEGATIVE_INFINITY
      case 'win_rate': return item.stats?.win_rate ?? Number.NEGATIVE_INFINITY
      case 'total_trades': return item.stats?.total_trades ?? 0
      case 'holding_count': return item.holding_count ?? 0
    }
  }

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase()
    const list = liveItems.filter(item => {
      if (q && !`${item.strategy_name} ${item.strategy_id} ${item.description} ${item.regime_label ?? ''}`.toLowerCase().includes(q)) {
        return false
      }
      if (rowFilter === 'day_pos') return (item.period_returns?.day?.return ?? 0) > 0
      if (rowFilter === 'week_pos') return (item.period_returns?.week?.return ?? 0) > 0
      if (rowFilter === 'month_pos') return (item.period_returns?.month?.return ?? 0) > 0
      if (rowFilter === 'has_trades') return (item.stats?.total_trades ?? 0) > 0
      return true
    })
    const factor = sortDir === 'asc' ? 1 : -1
    list.sort((a, b) => {
      if (sortKey === 'name') {
        return a.strategy_name.localeCompare(b.strategy_name, 'zh-CN') * factor
      }
      const va = getSortValue(a, sortKey)
      const vb = getSortValue(b, sortKey)
      if (va === vb) return a.strategy_name.localeCompare(b.strategy_name, 'zh-CN')
      return (va - vb) * factor
    })
    return list
  }, [liveItems, search, rowFilter, sortKey, sortDir])

  const selectedStrategy = useMemo(() => {
    if (selectedStrategyId) {
      const found = liveItems.find(it => it.strategy_id === selectedStrategyId)
      if (found) return found
    }
    return filteredItems[0] ?? liveItems[0] ?? null
  }, [selectedStrategyId, liveItems, filteredItems])

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortDir(d => (d === 'desc' ? 'asc' : 'desc'))
    else {
      setSortKey(key)
      setSortDir('desc')
    }
  }

  const SortIcon = ({ col }: { col: SortKey }) => {
    if (sortKey !== col) return <ArrowUpDown className="h-3 w-3 opacity-40" />
    return sortDir === 'desc' ? <ArrowDown className="h-3 w-3 text-accent" /> : <ArrowUp className="h-3 w-3 text-accent" />
  }

  // Detail period filtering for selected strategy's stocks and trades
  const detailBoundary = useMemo(
    () => periodStartBoundary(selectedStrategy?.as_of ?? asOf, detailPeriod),
    [selectedStrategy?.as_of, asOf, detailPeriod],
  )
  const detailTrades = useMemo(() => {
    const all = selectedStrategy?.trades ?? []
    if (!detailBoundary) return all
    return all.filter(t => {
      const entry = String(t.entry_date ?? '').slice(0, 10)
      const exit = String(t.exit_date ?? '').slice(0, 10)
      const endRef = selectedStrategy?.as_of ?? asOf ?? exit
      return (exit >= detailBoundary || !exit) && entry <= endRef
    })
  }, [selectedStrategy, detailBoundary, asOf])

  const detailStocks = useMemo(() => {
    const base = detailPeriod === 'all'
      ? (selectedStrategy?.stocks ?? [])
      : aggregateStocksFromTrades(detailTrades)
    const q = stockSearch.trim().toLowerCase()
    if (!q) return base
    return base.filter(st => `${st.symbol} ${st.name}`.toLowerCase().includes(q))
  }, [selectedStrategy, detailPeriod, detailTrades, stockSearch])

  const exportCsv = () => {
    if (!filteredItems.length) return
    const headers = [
      '策略ID', '策略名称', '状态', '截止日',
      '当天收益%', '当天盈亏', '这周收益%', '这周盈亏', '这个月收益%', '这个月盈亏',
      independent ? '区间样本收益%（按退出日聚合）' : '区间总收益%', '最大回撤%', '胜率%', '交易次数', '涉及个股数', '当前持仓数',
      '年化收益%（满252交易日）', '按策略风格过滤开仓', '风格限定环境',
    ]
    const lines = [headers.map(csvEsc).join(',')]
    for (const it of filteredItems) {
      const pct = (v: number | null | undefined) => (v == null ? '' : (v * 100).toFixed(2))
      lines.push([
        it.strategy_id,
        it.strategy_name,
        it.status,
        it.as_of ?? '',
        pct(it.period_returns?.day?.return),
        independent ? '' : it.period_returns?.day?.pnl?.toFixed(2) ?? '',
        pct(it.period_returns?.week?.return),
        independent ? '' : it.period_returns?.week?.pnl?.toFixed(2) ?? '',
        pct(it.period_returns?.month?.return),
        independent ? '' : it.period_returns?.month?.pnl?.toFixed(2) ?? '',
        pct(it.stats?.total_return),
        pct(it.stats?.max_drawdown),
        pct(it.stats?.win_rate),
        it.stats?.total_trades ?? 0,
        it.stock_count,
        it.holding_count,
        pct(annualReturn(it, independent)),
        appliedMatch ? '开启' : '关闭',
        appliedMatch ? matchedStatesLabel(it) || '沿用策略规则' : '',
      ].map(csvEsc).join(','))
    }
    const blob = new Blob([`\uFEFF${lines.join('\n')}`], { type: 'text/csv;charset=utf-8;' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `history-backtest-${runConfig?.start ?? start}_${runConfig?.end ?? end}${appliedMatch ? '-style' : ''}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const prog = task?.progress
  const progPercent =
    prog?.percent != null && Number.isFinite(prog.percent)
      ? Math.min(100, Math.max(0, prog.percent))
      : prog && prog.total > 0
        ? Math.min(100, (prog.done / prog.total) * 100)
        : null

  return (
    <div className="flex min-h-full flex-col bg-base">
      <PageHeader
        title="历史回测"
        subtitle={<span className="hidden md:inline">全部日线策略按默认回测规则批量统计当天 / 这周 / 这个月收益与个股明细</span>}
        className="shrink-0 flex-wrap gap-x-4 gap-y-2 bg-base/95 px-3 lg:flex-nowrap lg:px-5"
        right={(
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleResetDefaults}
              className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              恢复默认
            </button>
            <button
              type="button"
              onClick={exportCsv}
              disabled={!filteredItems.length}
              className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              导出 CSV
            </button>
            {isPending ? (
              <button
                type="button"
                onClick={stopHistoryBacktest}
                className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-danger/40 bg-danger/15 px-3 text-xs font-medium text-danger transition-colors hover:bg-danger/25"
              >
                <Square className="h-3 w-3 fill-current" />
                停止
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => handleRun(true)}
                  disabled={!!rangeIssue}
                  title="跳过今日缓存，重新计算"
                  className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground disabled:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  强制重算
                </button>
                <button
                  type="button"
                  onClick={() => handleRun(false)}
                  disabled={!!rangeIssue}
                  className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white transition-colors hover:bg-accent/90 disabled:opacity-40"
                >
                  <Play className="h-3.5 w-3.5 fill-current" />
                  开始回测
                </button>
              </>
            )}
          </div>
        )}
      />

      <section className="min-h-0 flex-1 space-y-3 p-3 lg:p-4">
        <DailyResultStaleNotice result={task?.result} assetType={assetType} />

        {/* Freely editable conditions panel */}
        <section className="rounded-card border border-border bg-surface/80 p-3 space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">资产类型</label>
              <div className="inline-flex h-8 overflow-hidden rounded-btn border border-border bg-base">
                {(['stock', 'etf'] as const).map(t => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => { setAssetType(t); setSelectedStrategyIds([]) }}
                    className={cn(
                      'px-2.5 text-xs font-medium transition-colors',
                      assetType === t ? 'bg-accent text-white' : 'text-secondary hover:bg-elevated',
                    )}
                  >
                    {t === 'stock' ? '股票' : 'ETF'}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">开始日期</label>
              <DatePicker value={start} onChange={setStart} className="h-8 w-36" />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">结束日期</label>
              <DatePicker value={end} onChange={setEnd} className="h-8 w-36" />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">快捷区间</label>
              <div className="flex flex-wrap items-center gap-1">
                {[
                  { label: '当天', s: latestDataDate, e: latestDataDate, title: '按上一交易日策略信号建仓，展示当日收盘收益' },
                  { label: '近1周', s: daysAgoIso(7), e: todayIso() },
                  { label: '近1月', s: monthsAgoIso(1), e: todayIso() },
                  { label: '近3月', s: monthsAgoIso(3), e: todayIso() },
                  { label: '近6月', s: monthsAgoIso(6), e: todayIso() },
                  { label: '近1年', s: monthsAgoIso(12), e: todayIso() },
                  { label: '近3年', s: monthsAgoIso(36), e: todayIso() },
                  { label: '今年以来', s: yearStartIso(), e: todayIso() },
                ].map(p => {
                  const active = p.label === '当天' ? start === end : (start === p.s && end === p.e)
                  return (
                    <button
                      key={p.label}
                      type="button"
                      title={'title' in p ? p.title : undefined}
                      onClick={() => { setStart(p.s); setEnd(p.e) }}
                      className={cn(
                        'h-8 rounded-btn border px-2 text-[11px] transition-colors',
                        active
                          ? 'border-accent/50 bg-accent/15 font-medium text-accent'
                          : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-accent',
                      )}
                    >
                      {p.label}
                    </button>
                  )
                })}
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">最大持仓 (只)</label>
              <input
                type="number"
                min={1}
                step={1}
                value={maxPositions}
                onChange={e => setMaxPositions(e.target.value)}
                className="h-8 w-20 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">初始资金 (元)</label>
              <input
                type="number"
                min={10000}
                step={50000}
                value={initialCapital}
                onChange={e => setInitialCapital(e.target.value)}
                className="h-8 w-28 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">策略范围</label>
              <button
                type="button"
                onClick={() => setStrategyPickerOpen(v => !v)}
                className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-base px-2.5 text-xs text-secondary transition-colors hover:border-accent/40 hover:text-foreground"
              >
                <span>
                  {selectedStrategyIds.length === 0
                    ? (!includeArchived && archivedStrategyCount > 0
                        ? `在用日线策略 (${availableStrategies.length})`
                        : `全部日线策略 (${availableStrategies.length})`)
                    : `已选 ${selectedStrategyIds.length}/${availableStrategies.length}`}
                </span>
                <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', strategyPickerOpen && 'rotate-180')} />
              </button>
            </div>

            <div className="ml-auto flex items-center gap-2">
              <button
                type="button"
                onClick={() => setAdvancedOpen(v => !v)}
                className="inline-flex h-8 items-center gap-1 rounded-btn border border-border bg-base px-2 text-[11px] font-mono text-secondary transition-colors hover:border-accent/40 hover:text-accent"
                title="点击展开高级条件修改建仓/清仓成交口径"
              >
                <span className="text-muted font-sans">口径</span>
                <span>{fmtFillLabel(entryFill, exitFill)}</span>
              </button>
              <button
                type="button"
                onClick={() => setAdvancedOpen(v => !v)}
                className={cn(
                  'inline-flex h-8 items-center gap-1.5 rounded-btn border px-2.5 text-xs transition-colors',
                  advancedOpen
                    ? 'border-accent/40 bg-accent/10 text-accent'
                    : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground',
                )}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                高级条件
              </button>
            </div>
          </div>

          {rangeIssue && (
            <div role="status" className="text-xs text-secondary">
              {rangeIssue}
              {strategiesQuery.isError && (
                <button type="button" className="ml-2 text-accent" onClick={() => void strategiesQuery.refetch()}>重试</button>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
            <label className="inline-flex items-center gap-1.5 font-medium text-foreground">
              <input
                type="checkbox"
                checked={matchRegimeLabel}
                disabled={isPending}
                onChange={e => setMatchRegimeLabel(e.target.checked)}
                className="accent-[hsl(var(--accent))]"
              />
              按策略风格过滤开仓
            </label>
            <span className="text-muted">
              按信号日前一交易日的市场环境，牛市进攻仅在强势或偏强时开仓，熊市防守仅在弱势或偏弱时开仓。其他策略及卖出规则不变，不保证收益提高。
            </span>
            {liveItems.length > 0 && matchRegimeLabel !== appliedMatch && (
              <span role="status" className="text-warning">风格设置已更改，当前结果仍沿用上次设置，请重新回测。</span>
            )}
          </div>

          {strategyPickerOpen && (
            <div className="rounded-btn border border-border/70 bg-base/50 p-2.5 space-y-2">
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="font-medium text-foreground">勾选要参与批量回测的策略（不勾选默认全部）</span>
                <div className="relative w-full sm:w-52">
                  <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-muted" />
                  <input
                    type="text"
                    value={pickerSearch}
                    onChange={e => setPickerSearch(e.target.value)}
                    placeholder="搜索策略名称 / 标签 / ID..."
                    aria-label="搜索待选策略"
                    className="h-6 w-full rounded-btn border border-border bg-base pl-6 pr-6 text-[11px] text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                  />
                  {pickerSearch && (
                    <button
                      type="button"
                      onClick={() => setPickerSearch('')}
                      aria-label="清除待选策略搜索"
                      className="absolute right-1 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted hover:bg-elevated hover:text-foreground"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  )}
                </div>
                <span className="text-muted tabular-nums">
                  {pickerSearch.trim()
                    ? `匹配 ${filteredPickerStrategies.length}/${availableStrategies.length}`
                    : `共 ${availableStrategies.length}`}
                </span>
                {archivedStrategyCount > 0 && (
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-border/70 bg-surface px-1.5 py-0.5 text-[11px] text-secondary hover:border-accent/40 hover:text-foreground">
                    <input
                      type="checkbox"
                      checked={includeArchived}
                      onChange={e => {
                        setIncludeArchived(e.target.checked)
                        if (!e.target.checked) {
                          setSelectedStrategyIds(prev => prev.filter(id => !allDailyStrategies.some(s => s.id === id && s.library?.archived)))
                        }
                      }}
                      className="accent-[hsl(var(--accent))]"
                    />
                    含已归档 ({archivedStrategyCount})
                  </label>
                )}
                <button
                  type="button"
                  onClick={() => setSelectedStrategyIds([])}
                  className="ml-auto text-accent hover:underline"
                >
                  恢复全部
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedStrategyIds(availableStrategies.map(s => s.id))}
                  className="text-secondary hover:text-foreground hover:underline"
                >
                  全选
                </button>
              </div>
              <div className="grid max-h-48 grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
                {filteredPickerStrategies.length === 0 ? (
                  <div className="col-span-full py-3 text-center text-[11px] text-muted">
                    未找到匹配「{pickerSearch.trim()}」的策略
                  </div>
                ) : filteredPickerStrategies.map(s => {
                  const checked = selectedStrategyIds.includes(s.id)
                  return (
                    <label
                      key={s.id}
                      className={cn(
                        'flex cursor-pointer items-center gap-2 rounded border px-2 py-1 text-[11px] transition-colors',
                        checked ? 'border-accent/40 bg-accent/10 text-foreground' : 'border-border/60 bg-surface text-secondary hover:border-border',
                      )}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => {
                          setSelectedStrategyIds(prev =>
                            prev.includes(s.id) ? prev.filter(id => id !== s.id) : [...prev, s.id],
                          )
                        }}
                        className="accent-[hsl(var(--accent))]"
                      />
                      <span className="truncate">{s.name}</span>
                    </label>
                  )
                })}
              </div>
            </div>
          )}

          {advancedOpen && (
            <div className="grid grid-cols-2 gap-3 border-t border-border/60 pt-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">建仓成交</label>
                <select value={entryFill} onChange={e => setEntryFill(e.target.value as 'open_t+1' | 'close_t')}
                  className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <option value="close_t">买入信号日收盘 (close_t，事后对照)</option>
                  <option value="open_t+1">信号次日开盘 (open_t+1)</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">清仓成交</label>
                <select value={exitFill} onChange={e => setExitFill(e.target.value as 'open_t+1' | 'close_t')}
                  className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <option value="close_t">卖出信号日收盘 (close_t，事后对照)</option>
                  <option value="open_t+1">信号次日开盘 (open_t+1)</option>
                </select>
              </div>
              <div className="col-span-full text-[11px] text-muted">
                日线策略默认「信号次日开盘 (open_t+1)」建仓、清仓，遵守 A 股 T+1。收盘价或当日完整成交量生成的信号无法保证以同一收盘价成交；close_t 仅作事后对照。
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">佣金 (万分之)</label>
                <input type="number" step="0.1" min="0" value={commissionBps} onChange={e => setCommissionBps(e.target.value)}
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">印花税 (千分之)</label>
                <input type="number" step="0.1" min="0" value={stampTaxPerMil} onChange={e => setStampTaxPerMil(e.target.value)}
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">滑点 (bps)</label>
                <input type="number" step="0.5" min="0" value={slippageBps} onChange={e => setSlippageBps(e.target.value)}
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">最大总仓位 (%)</label>
                <input type="number" step="5" min="5" max="100" value={maxExposurePct} onChange={e => setMaxExposurePct(e.target.value)}
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">仓位分配</label>
                <select value={positionSizing} onChange={e => setPositionSizing(e.target.value as 'equal' | 'score_weight')}
                  className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <option value="equal">等权分配</option>
                  <option value="score_weight">评分加权</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">回测模式</label>
                <select value={mode} onChange={e => setMode(e.target.value as 'position' | 'full')}
                  className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <option value="position">仓位模拟</option>
                  <option value="full">全量独立信号</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">兜底持有天数</label>
                <input type="number" step="1" min="1" value={holdingDays} onChange={e => setHoldingDays(e.target.value)}
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">复权方式</label>
                <select value={priceBasis} onChange={e => setPriceBasis(e.target.value as 'qfq' | 'hfq')}
                  className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <option value="qfq">前复权 (qfq)</option>
                  <option value="hfq">后复权 (hfq)</option>
                </select>
              </div>
              <div className="flex flex-col gap-1 col-span-2">
                <label className="text-[11px] text-muted">限定股票池（逗号分隔，留空为全市场）</label>
                <input type="text" value={symbolsInput} onChange={e => setSymbolsInput(e.target.value)}
                  placeholder="例如：600519.SH,000001.SZ"
                  className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs text-foreground" />
              </div>
              <div className="flex flex-col gap-1 col-span-2 sm:col-span-3 md:col-span-4 lg:col-span-6">
                <label className="text-[11px] text-muted">
                  {matchRegimeLabel ? '风格过滤已开启，手动市场环境条件暂不生效' : '市场环境过滤（可选，留空继承各策略默认）'}
                </label>
                <div className="flex flex-wrap items-center gap-2">
                  {REGIME_STATES.map(([key, label]) => {
                    const active = regimeStates.includes(key)
                    return (
                      <button
                        key={key}
                        type="button"
                        disabled={matchRegimeLabel}
                        onClick={() => setRegimeStates(prev => prev.includes(key) ? prev.filter(x => x !== key) : [...prev, key])}
                        className={cn(
                          'h-7 rounded-btn border px-2 text-[11px] transition-colors disabled:opacity-40',
                          active ? 'border-accent/40 bg-accent/15 text-accent font-medium' : 'border-border bg-base text-secondary hover:border-border',
                        )}
                      >
                        {label}
                      </button>
                    )
                  })}
                  <input
                    type="number"
                    placeholder="最低环境分"
                    disabled={matchRegimeLabel}
                    value={regimeMinScore}
                    onChange={e => setRegimeMinScore(e.target.value)}
                    className="h-7 w-24 rounded-btn border border-border bg-base px-2 font-mono text-[11px] text-foreground disabled:opacity-40"
                  />
                </div>
              </div>
            </div>
          )}
        </section>

        {start === end && (
          <div className="rounded-card border border-accent/30 bg-accent/5 px-3 py-1.5 text-[11px] text-secondary">
            <span className="font-medium text-accent">「当天」口径：</span>
            按上一交易日策略信号建仓（<span className="font-mono">open_t+1</span> 为当日开盘买入、<span className="font-mono">close_t</span> 为前日收盘买入），统一按当日收盘核算收益。
          </div>
        )}

        {/* Recent 7-day cache records */}
        {(task?.result?.cache_date || recentCaches.length > 0) && (
          <section className="rounded-card border border-border/70 bg-surface/60 px-3 py-2 space-y-2 text-[11px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-foreground shrink-0">
                缓存记录（今日 / 近一周 · 共 {recentCaches.length} 条）
              </span>
              {task?.result?.cached && task.result.cache_date && (
                <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-emerald-700 dark:text-emerald-400 shrink-0">
                  {task.result.cache_date === todayIso() ? '命中今日缓存' : `已加载 ${task.result.cache_date}`}
                  {task.result.cached_at ? ` · ${fmtCacheTime(task.result.cached_at)}` : ''}
                </span>
              )}
              {recentCaches.length > 6 && (
                <button
                  type="button"
                  onClick={() => setCachesExpanded(v => !v)}
                  className="ml-auto text-accent hover:underline shrink-0"
                >
                  {cachesExpanded ? '收起' : `展开全部 (${recentCaches.length})`}
                </button>
              )}
            </div>
            <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2 xl:grid-cols-3">
              {(cachesExpanded ? recentCaches : recentCaches.slice(0, 6)).map(entry => {
                const isCurrent = task?.result?.cache_key === entry.cache_key
                const cfg = (entry.config ?? {}) as Record<string, any>
                const entryFillCfg = (cfg.entry_fill ?? cfg.matching ?? 'open_t+1') as string
                const exitFillCfg = (cfg.exit_fill ?? cfg.matching ?? 'open_t+1') as string
                const dayLabel = entry.cache_date === todayIso() ? '今日' : entry.cache_date
                const timeStr = fmtCacheTime(entry.cached_at)
                const rangeLabel = entry.start && entry.end
                  ? (entry.start === entry.end ? `当天 ${entry.end}` : `${entry.start} ~ ${entry.end}`)
                  : '—'
                const strategyIds = Array.isArray(cfg.strategy_ids) ? cfg.strategy_ids.map(String) : []
                const strategyScopeLabel = strategyIds.length > 0
                  ? `指定 ${strategyIds.length} 策略`
                  : `全部 ${entry.strategy_count} 策略`
                const strategyNamesHint = (entry.strategy_names?.length
                  ? entry.strategy_names
                  : strategyIds).slice(0, 3).join('、')
                const assetLabel = (entry.asset_type ?? cfg.asset_type) === 'etf' ? 'ETF' : '股票'
                const capLabel = fmtCapitalShort(cfg.initial_capital != null ? Number(cfg.initial_capital) : null)
                const modifiers: string[] = []
                if (cfg.price_basis === 'hfq') modifiers.push('后复权')
                if (cfg.mode === 'full') modifiers.push('全量信号')
                if (cfg.position_sizing === 'score_weight') modifiers.push('评分加权')
                if (cfg.match_regime_label === true) modifiers.push('风格过滤')
                if (Array.isArray(cfg.symbols) && cfg.symbols.length > 0) modifiers.push(`限股池(${cfg.symbols.length})`)
                if (cfg.regime_filter && (cfg.regime_filter.states?.length || cfg.regime_filter.min_score != null)) {
                  modifiers.push('环境过滤')
                }
                const previewLabel = entry.total_return_avg != null
                  ? { label: '区间均', value: entry.total_return_avg }
                  : entry.start === entry.end && entry.day_avg != null
                    ? { label: '当日均', value: entry.day_avg }
                    : entry.month_avg != null
                      ? { label: '月均', value: entry.month_avg }
                      : null
                const isDeleting = deletingCacheKey === entry.cache_key
                return (
                  <div
                    key={entry.cache_key}
                    role="button"
                    tabIndex={0}
                    onClick={() => void handleLoadCache(entry)}
                    onKeyDown={e => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault()
                        void handleLoadCache(entry)
                      }
                    }}
                    title={`点击秒加载 · ${entry.cache_date} ${timeStr} · ${rangeLabel} · ${strategyScopeLabel}${strategyNamesHint ? ` (${strategyNamesHint})` : ''}`}
                    className={cn(
                      'group flex items-start justify-between gap-2 rounded-btn border px-2.5 py-1.5 text-left transition-colors cursor-pointer',
                      isCurrent
                        ? 'border-accent/50 bg-accent/10 text-foreground'
                        : 'border-border bg-base text-secondary hover:border-accent/40 hover:text-foreground',
                    )}
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={cn('font-mono font-medium tabular-nums', isCurrent ? 'text-accent' : 'text-foreground')}>
                          {rangeLabel}
                        </span>
                        <span className="rounded border border-border/70 bg-surface px-1 py-px text-[10px] text-secondary">
                          {assetLabel}
                        </span>
                        <span className="ml-auto font-mono text-[10px] text-muted tabular-nums">
                          {dayLabel}{timeStr ? ` ${timeStr}` : ''}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[10px] text-secondary">
                        <span className="font-mono text-foreground/90">{fmtFillLabel(entryFillCfg, exitFillCfg)}</span>
                        <span>
                          {strategyScopeLabel}
                          <span className="text-muted tabular-nums"> ({entry.succeeded}/{entry.strategy_count})</span>
                        </span>
                        <span className="font-mono tabular-nums">
                          {entry.max_positions ?? cfg.max_positions ?? 5}仓 · {capLabel}
                        </span>
                        {modifiers.map(mod => (
                          <span key={mod} className="rounded border border-border/60 bg-surface px-1 py-px text-[9px] text-muted">
                            {mod}
                          </span>
                        ))}
                        {previewLabel && (
                          <span className={cn('ml-auto font-mono tabular-nums font-medium', priceColorClass(previewLabel.value))}>
                            {previewLabel.label} {fmtPct(previewLabel.value)}
                          </span>
                        )}
                      </div>
                      {strategyNamesHint && (
                        <div className="truncate text-[10px] text-muted">
                          {strategyNamesHint}{strategyIds.length > 3 ? ` 等${strategyIds.length}个` : ''}
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={isDeleting}
                      onClick={e => void handleDeleteCache(entry, e)}
                      aria-label="删除缓存记录"
                      title="删除此缓存记录"
                      className="shrink-0 rounded p-1 text-muted opacity-70 transition-colors hover:bg-danger/10 hover:text-danger hover:opacity-100 disabled:opacity-40"
                    >
                      {isDeleting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
                    </button>
                  </div>
                )
              })}
            </div>
          </section>
        )}

        {/* Live progress banner */}
        {isPending && (
          <div role="status" aria-live="polite" className="rounded-card border border-accent/40 bg-accent/10 px-4 py-2.5 space-y-2">
            <div className="flex items-center gap-2.5">
              <Loader2 className="h-4 w-4 shrink-0 animate-spin text-accent" />
              <div className="min-w-0 flex-1">
                <div className="text-xs font-medium text-accent truncate">
                  {task?.reconnecting ? '连接中断，重试中…' : (prog?.stage || '正在准备历史回测数据…')}
                </div>
                <div className="text-[11px] text-secondary">
                  {prog && prog.total > 0
                    ? `已完成 ${prog.done}/${prog.total} 个策略，结果实时填入下方表格`
                    : '正在准备行情与特征矩阵…'}
                </div>
              </div>
              <span className="shrink-0 font-mono text-sm font-semibold text-accent tabular-nums">
                {progPercent != null ? `${progPercent.toFixed(0)}%` : '准备中'}
              </span>
            </div>
            <div
              className="h-1.5 w-full overflow-hidden rounded-full bg-base/60"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={progPercent != null ? Math.round(progPercent) : undefined}
            >
              <div
                className={cn(
                  'h-full rounded-full bg-accent transition-all duration-300 ease-out',
                  progPercent == null && 'w-2/5 animate-pulse',
                )}
                style={progPercent != null ? { width: `${progPercent}%` } : undefined}
              />
            </div>
          </div>
        )}

        {task?.error && (
          <div role="alert" className="rounded-card border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
            {task.error}
          </div>
        )}

        {independent && liveItems.length > 0 && (
          <div role="note" className="rounded-card border border-border bg-surface px-3 py-2 text-xs text-secondary">
            全量独立信号按退出日聚合样本收益，同日取均值后逐日复利。各样本独立执行，不受资金和仓位限制，曲线不代表账户净值。
          </div>
        )}

        {/* Period summary cards */}
        {liveItems.length > 0 && (
          <section className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-card border border-border bg-surface p-3 space-y-1">
              <div className="text-[11px] text-muted">参与策略 · 本次风格过滤{appliedMatch ? '已开启' : '已关闭'}</div>
              <div className="flex items-baseline gap-2">
                <span className="font-mono text-xl font-semibold text-foreground tabular-nums">{summaryStats.succeeded}</span>
                <span className="text-xs text-muted">/ {liveItems.length}</span>
                {summaryStats.failed > 0 && (
                  <span className="text-[11px] text-warning">失败 {summaryStats.failed}</span>
                )}
              </div>
              <div className="text-[11px] text-secondary">
                {task?.result?.summary?.single_day && task.result.summary.signal_date
                  ? `信号日 ${task.result.summary.signal_date} → 交易日 ${asOf ?? end}`
                  : `统计截止：${asOf ?? '—'}`}
                {summaryStats.skippedMinute > 0 ? ` · 跳过分钟策略 ${summaryStats.skippedMinute}` : ''}
              </div>
            </div>

            {([
              ['day', '当天收益统计'],
              ['week', '这周收益统计'],
              ['month', '这个月收益统计'],
            ] as const).map(([key, title]) => {
              const s = summaryStats[key]
              return (
                <div key={key} className="rounded-card border border-border bg-surface p-3 space-y-1">
                  <div className="flex items-center justify-between text-[11px] text-muted">
                    <span>{title}</span>
                    <span className="font-mono tabular-nums">盈 {s.pos} / 亏 {s.neg}</span>
                  </div>
                  <div className="flex items-baseline gap-2">
                    <span className="text-[11px] text-secondary">均值</span>
                    <span className={cn('font-mono text-xl font-semibold tabular-nums', priceColorClass(s.avg))}>
                      {s.avg != null ? fmtPct(s.avg) : '—'}
                    </span>
                  </div>
                  <div className="truncate text-[11px] text-secondary">
                    {s.best ? (
                      <>
                        最佳：{s.best.name}{' '}
                        <span className={cn('font-mono tabular-nums', priceColorClass(s.best.ret))}>
                          {fmtPct(s.best.ret)}
                        </span>
                      </>
                    ) : '暂无有效样本'}
                  </div>
                </div>
              )
            })}
          </section>
        )}

        {/* Empty state */}
        {!isPending && liveItems.length === 0 && (
          <EmptyState
            icon={History}
            title="暂无历史回测结果"
            hint="默认使用最大持仓 5 只与回测默认参数批量运行全部日线策略，点击右上角「开始回测」启动。"
          />
        )}

        {/* Strategy return comparison table */}
        {liveItems.length > 0 && (
          <section className="rounded-card border border-border bg-surface overflow-hidden">
            <div className="flex flex-wrap items-center gap-2 border-b border-border/60 px-3 py-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
                <input
                  type="text"
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="搜索策略名或 ID…"
                  className="h-7 w-48 rounded-btn border border-border bg-base pl-8 pr-2 text-xs text-foreground focus:border-accent focus:outline-none"
                />
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {([
                  ['all', '全部'],
                  ['day_pos', '当天盈利'],
                  ['week_pos', '这周盈利'],
                  ['month_pos', '本月盈利'],
                  ['has_trades', '有交易'],
                ] as const).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setRowFilter(key)}
                    className={cn(
                      'h-7 rounded-btn border px-2 text-[11px] transition-colors',
                      rowFilter === key
                        ? 'border-accent/40 bg-accent/10 font-medium text-accent'
                        : 'border-transparent text-secondary hover:bg-elevated',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <span className="ml-auto text-[11px] text-muted tabular-nums">
                显示 {filteredItems.length} / {liveItems.length} 个策略 · 点击行查看个股明细
              </span>
            </div>

            <div className="overflow-x-auto max-h-[28rem] overflow-y-auto">
              <table className="w-full min-w-[920px] border-collapse text-xs">
                <thead className="sticky top-0 z-10 bg-surface border-b border-border text-[11px] text-muted">
                  <tr>
                    <th className="px-3 py-2 text-left font-medium">
                      <button type="button" onClick={() => toggleSort('name')} className="inline-flex items-center gap-1 hover:text-foreground">
                        策略 <SortIcon col="name" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('day')} className="inline-flex items-center gap-1 hover:text-foreground">
                        当天收益 <SortIcon col="day" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('week')} className="inline-flex items-center gap-1 hover:text-foreground">
                        这周收益 <SortIcon col="week" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('month')} className="inline-flex items-center gap-1 hover:text-foreground">
                        这个月收益 <SortIcon col="month" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('total_return')} className="inline-flex items-center gap-1 hover:text-foreground">
                        {independent ? '区间样本收益' : '区间总收益'} <SortIcon col="total_return" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('max_drawdown')} className="inline-flex items-center gap-1 hover:text-foreground">
                        最大回撤 <SortIcon col="max_drawdown" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('win_rate')} className="inline-flex items-center gap-1 hover:text-foreground">
                        胜率 <SortIcon col="win_rate" />
                      </button>
                    </th>
                    <th className="px-2 py-2 text-right font-medium">
                      <button type="button" onClick={() => toggleSort('total_trades')} className="inline-flex items-center gap-1 hover:text-foreground">
                        交易 / 个股 <SortIcon col="total_trades" />
                      </button>
                    </th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {filteredItems.map(item => {
                    const active = selectedStrategy?.strategy_id === item.strategy_id
                    const day = item.period_returns?.day
                    const week = item.period_returns?.week
                    const month = item.period_returns?.month
                    const annual = annualReturn(item, independent)
                    return (
                      <tr
                        key={item.strategy_id}
                        onClick={() => setSelectedStrategyId(item.strategy_id)}
                        className={cn(
                          'cursor-pointer transition-colors hover:bg-elevated/60',
                          active && 'bg-accent/10',
                        )}
                      >
                        <td className="px-3 py-2 max-w-[18rem]">
                          <div className="flex items-center gap-1.5">
                            {active ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-accent" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted" />}
                            <span className="truncate font-medium text-foreground">{item.strategy_name}</span>
                            {item.regime_label && (
                              <span className={cn('shrink-0 rounded border px-1 py-px text-[9px]', regimeBadgeCls(item.regime_label))}>
                                {regimeShortLabel(item.regime_label)}
                              </span>
                            )}
                          </div>
                          {item.status === 'error' ? (
                            <div className="ml-5 flex flex-wrap items-center gap-1.5 text-[10px] text-danger" title={item.error ?? ''}>
                              <span className="truncate">失败：{item.error}</span>
                              {item.error && (item.error.includes('财务') || item.error.includes('分红')) && (
                                <Link
                                  to="/financials"
                                  onClick={e => e.stopPropagation()}
                                  className="shrink-0 whitespace-nowrap rounded border border-warning/40 bg-warning/10 px-1.5 py-px text-warning hover:bg-warning/20"
                                >
                                  去财务概况同步 →
                                </Link>
                              )}
                              {item.error && item.error.includes('市场环境') && (
                                <Link
                                  to="/regime"
                                  onClick={e => e.stopPropagation()}
                                  className="shrink-0 whitespace-nowrap rounded border border-accent/40 bg-accent/10 px-1.5 py-px text-accent hover:bg-accent/20"
                                >
                                  去市场环境补算 →
                                </Link>
                              )}
                            </div>
                          ) : (
                            <div className="ml-5 flex gap-1 text-[10px] text-muted">
                              <span className="truncate">{item.strategy_id}</span>
                              {appliedMatch && (
                                <span className="shrink-0 text-secondary">{matchedStatesLabel(item) || '沿用策略规则'}</span>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums">
                          {item.status === 'ok' && day?.return != null ? (
                            <div>
                              <div className={cn('font-medium', priceColorClass(day.return))}>{fmtPct(day.return)}</div>
                              {!independent && <div className="text-[10px] text-muted">{fmtSignedMoney(day.pnl)}</div>}
                            </div>
                          ) : <span className="text-muted">—</span>}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums">
                          {item.status === 'ok' && week?.return != null ? (
                            <div>
                              <div className={cn('font-medium', priceColorClass(week.return))}>{fmtPct(week.return)}</div>
                              {!independent && <div className="text-[10px] text-muted">{fmtSignedMoney(week.pnl)}</div>}
                            </div>
                          ) : <span className="text-muted">—</span>}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums">
                          {item.status === 'ok' && month?.return != null ? (
                            <div>
                              <div className={cn('font-medium', priceColorClass(month.return))}>{fmtPct(month.return)}</div>
                              {!independent && <div className="text-[10px] text-muted">{fmtSignedMoney(month.pnl)}</div>}
                            </div>
                          ) : <span className="text-muted">—</span>}
                        </td>
                        <td className={cn('px-2 py-2 text-right font-mono tabular-nums', priceColorClass(item.stats?.total_return))}>
                          {item.stats?.total_return != null ? fmtPct(item.stats.total_return) : '—'}
                          {annual != null && (
                            <div className="text-[10px] text-muted" title="仅展示至少 252 个交易日的年化收益">
                              年化 {fmtPct(annual)}
                            </div>
                          )}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums text-[hsl(var(--bear))]">
                          {item.stats?.max_drawdown != null ? fmtPct(item.stats.max_drawdown) : '—'}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums text-secondary">
                          {item.stats?.win_rate != null ? fmtPct(item.stats.win_rate) : '—'}
                        </td>
                        <td className="px-2 py-2 text-right font-mono tabular-nums">
                          <span className="text-foreground">{item.stats?.total_trades ?? 0}</span>
                          <span className="text-muted"> / {item.stock_count}只</span>
                          {item.holding_count > 0 && (
                            <div className="text-[10px] text-accent">持仓 {item.holding_count}</div>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right" onClick={e => e.stopPropagation()}>
                          <Link
                            to="/backtest"
                            state={{
                              loadCandidate: {
                                id: item.strategy_id,
                                name: item.strategy_name,
                                kind: 'strategy',
                                config: {
                                  ...runConfig,
                                  ...(item.matched_regime_states?.length
                                    ? { regime_filter: { states: item.matched_regime_states } }
                                    : {}),
                                  strategy_id: item.strategy_id,
                                },
                              },
                            }}
                            className="inline-flex items-center gap-1 rounded border border-border px-1.5 py-0.5 text-[10px] text-secondary transition-colors hover:border-accent/40 hover:text-accent"
                          >
                            详情
                            <ExternalLink className="h-2.5 w-2.5" />
                          </Link>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* Selected strategy stock & trade details */}
        {selectedStrategy && (
          <section className="rounded-card border border-border bg-surface overflow-hidden">
            <div className="flex flex-wrap items-center gap-2.5 border-b border-border/60 px-3 py-2.5">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h2 className="truncate text-sm font-semibold text-foreground">
                    {selectedStrategy.strategy_name} · 个股明细
                  </h2>
                  {selectedStrategy.as_of && (
                    <span className="font-mono text-[10px] text-muted">截止 {selectedStrategy.as_of}</span>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] font-mono tabular-nums">
                  {([
                    ['当天', selectedStrategy.period_returns?.day],
                    ['这周', selectedStrategy.period_returns?.week],
                    ['这个月', selectedStrategy.period_returns?.month],
                  ] as const).map(([label, w]) => (
                    <span key={label} className="rounded border border-border/60 bg-base/50 px-2 py-0.5">
                      <span className="text-muted mr-1">{label}</span>
                      <span className={priceColorClass(w?.return)}>
                        {w?.return != null ? fmtPct(w.return) : '—'}
                      </span>
                    </span>
                  ))}
                </div>
              </div>

              <div className="ml-auto flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-btn border border-border bg-base p-0.5 text-[11px]">
                  {([
                    ['all', '全部区间'],
                    ['month', '这个月'],
                    ['week', '这周'],
                    ['day', '当天'],
                  ] as const).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setDetailPeriod(key)}
                      className={cn(
                        'rounded-[5px] px-2 py-1 transition-colors',
                        detailPeriod === key ? 'bg-accent text-white font-medium' : 'text-secondary hover:bg-elevated',
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <div className="inline-flex rounded-btn border border-border bg-base p-0.5 text-[11px]">
                  {([
                    ['stocks', `个股统计 (${detailStocks.length})`],
                    ['trades', `交易明细 (${detailTrades.length})`],
                  ] as const).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setDetailTab(key)}
                      className={cn(
                        'rounded-[5px] px-2 py-1 transition-colors',
                        detailTab === key ? 'bg-accent/15 text-accent font-medium' : 'text-secondary hover:bg-elevated',
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                <input
                  type="text"
                  value={stockSearch}
                  onChange={e => setStockSearch(e.target.value)}
                  placeholder="筛选代码/名称"
                  className="h-7 w-32 rounded-btn border border-border bg-base px-2 text-[11px] text-foreground focus:border-accent focus:outline-none"
                />
              </div>
            </div>

            {detailPeriod !== 'all' && detailBoundary && (
              <div className="border-b border-border/50 bg-base/40 px-3 py-1 text-[11px] text-muted">
                当前仅统计与周期 <span className="font-mono text-secondary">{detailBoundary} ~ {selectedStrategy.as_of ?? asOf ?? end}</span> 有交集的交易与个股。
              </div>
            )}

            {detailTab === 'stocks' ? (
              <div className="overflow-x-auto max-h-96 overflow-y-auto">
                <SortableTable className="w-full min-w-[780px] border-collapse text-xs">
                  <thead className="sticky top-0 z-10 bg-surface border-b border-border text-[11px] text-muted">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">标的</th>
                      <th className="px-2 py-2 text-left font-medium">状态</th>
                      <th className="px-2 py-2 text-right font-medium">交易次数</th>
                      <th className="px-2 py-2 text-right font-medium">累计收益</th>
                      <th className="px-2 py-2 text-right font-medium">盈亏额</th>
                      <th className="px-2 py-2 text-right font-medium">胜率</th>
                      <th className="px-2 py-2 text-right font-medium">最佳 / 最差</th>
                      <th className="px-2 py-2 text-right font-medium">均持仓</th>
                      <th className="px-3 py-2 text-right font-medium">首买 ~ 末卖</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {detailStocks.length === 0 ? (
                      <tr>
                        <td colSpan={9} className="px-3 py-8 text-center text-muted">该筛选范围内无个股交易记录</td>
                      </tr>
                    ) : (
                      detailStocks.map(st => (
                        <tr
                          key={st.symbol}
                          onClick={() => {
                            const symTrades = detailTrades.filter(t => t.symbol === st.symbol)
                            if (symTrades.length === 1) {
                              setChartOverlay({ kind: 'trade', trade: symTrades[0] })
                            } else {
                              setChartOverlay({ kind: 'symbol', symbol: st.symbol })
                            }
                          }}
                          className="cursor-pointer transition-colors hover:bg-elevated/60"
                        >
                          <td className="px-3 py-2">
                            <span className="font-medium text-foreground">{st.name || st.symbol}</span>
                            <span className="ml-1.5 font-mono text-[10px] text-muted">{st.symbol}</span>
                          </td>
                          <td className="px-2 py-2">
                            <span className={cn(
                              'rounded border px-1.5 py-0.5 text-[10px]',
                              st.is_holding
                                ? 'border-accent/40 bg-accent/10 text-accent'
                                : 'border-border bg-elevated/50 text-secondary',
                            )}>
                              {st.is_holding ? '持仓中' : '已平仓'}
                            </span>
                          </td>
                          <td className="px-2 py-2 text-right font-mono tabular-nums">{st.n_trades}</td>
                          <td className={cn('px-2 py-2 text-right font-mono font-medium tabular-nums', priceColorClass(st.total_return))}>
                            {st.total_return != null ? fmtPct(st.total_return) : '—'}
                          </td>
                          <td className={cn('px-2 py-2 text-right font-mono tabular-nums', priceColorClass(st.pnl_amount))}>
                            {fmtSignedMoney(st.pnl_amount)}
                          </td>
                          <td className="px-2 py-2 text-right font-mono tabular-nums text-secondary">
                            {st.win_rate != null ? fmtPct(st.win_rate) : '—'}
                          </td>
                          <td className="px-2 py-2 text-right font-mono tabular-nums text-[11px]">
                            <span className={priceColorClass(st.best)}>{st.best != null ? fmtPct(st.best) : '—'}</span>
                            <span className="mx-1 text-muted">/</span>
                            <span className={priceColorClass(st.worst)}>{st.worst != null ? fmtPct(st.worst) : '—'}</span>
                          </td>
                          <td className="px-2 py-2 text-right font-mono tabular-nums text-secondary">
                            {st.avg_duration != null ? `${st.avg_duration.toFixed(1)}天` : '—'}
                          </td>
                          <td className="px-3 py-2 text-right font-mono text-[11px] text-muted tabular-nums">
                            {st.first_entry_date ?? '—'} ~ {st.last_exit_date ?? '—'}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </SortableTable>
              </div>
            ) : (
              <div className="overflow-x-auto max-h-96 overflow-y-auto">
                <SortableTable className="w-full min-w-[780px] border-collapse text-xs">
                  <thead className="sticky top-0 z-10 bg-surface border-b border-border text-[11px] text-muted">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">标的</th>
                      <th className="px-2 py-2 text-left font-medium">入场日 / 价</th>
                      <th className="px-2 py-2 text-left font-medium">出场日 / 价</th>
                      <th className="px-2 py-2 text-right font-medium">仓位</th>
                      <th className="px-2 py-2 text-right font-medium">收益率</th>
                      <th className="px-2 py-2 text-right font-medium">盈亏额</th>
                      <th className="px-2 py-2 text-right font-medium">天数</th>
                      <th className="px-3 py-2 text-right font-medium">退出原因</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {detailTrades.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="px-3 py-8 text-center text-muted">该筛选范围内无交易明细</td>
                      </tr>
                    ) : (
                      detailTrades.filter(t => {
                        const q = stockSearch.trim().toLowerCase()
                        return !q || `${t.symbol} ${t.name ?? ''}`.toLowerCase().includes(q)
                      }).map((t, idx) => {
                        const exitMeta = EXIT_REASON_LABELS[t.exit_reason] ?? {
                          label: t.exit_reason || '—',
                          cls: 'bg-elevated text-muted border-border',
                        }
                        return (
                          <tr
                            key={`${t.symbol}-${t.entry_date}-${idx}`}
                            onClick={() => setChartOverlay({ kind: 'trade', trade: t })}
                            className="cursor-pointer transition-colors hover:bg-elevated/60"
                          >
                            <td className="px-3 py-2">
                              <span className="font-medium text-foreground">{t.name || t.symbol}</span>
                              <span className="ml-1.5 font-mono text-[10px] text-muted">{t.symbol}</span>
                            </td>
                            <td className="px-2 py-2 font-mono tabular-nums text-[11px]">
                              <div>{t.entry_date} <span className="text-muted">@{fmtPrice(t.entry_price)}</span></div>
                              {t.entry_signal_date && (
                                <div className="text-[10px] text-muted">信号 {t.entry_signal_date}</div>
                              )}
                            </td>
                            <td className="px-2 py-2 font-mono tabular-nums text-[11px]">
                              <div>{t.exit_date} <span className="text-muted">@{fmtPrice(t.exit_price)}</span></div>
                              {t.exit_signal_date && (
                                <div className="text-[10px] text-muted">信号 {t.exit_signal_date}</div>
                              )}
                            </td>
                            <td className="px-2 py-2 text-right font-mono tabular-nums text-secondary">
                              {t.position_pct != null ? `${(t.position_pct * 100).toFixed(1)}%` : '—'}
                            </td>
                            <td className={cn('px-2 py-2 text-right font-mono font-medium tabular-nums', priceColorClass(t.pnl_pct))}>
                              {t.pnl_pct != null ? fmtPct(t.pnl_pct) : '—'}
                            </td>
                            <td className={cn('px-2 py-2 text-right font-mono tabular-nums', priceColorClass(t.pnl_amount))}>
                              {fmtSignedMoney(t.pnl_amount)}
                            </td>
                            <td className="px-2 py-2 text-right font-mono tabular-nums text-secondary">
                              {t.duration}
                            </td>
                            <td className="px-3 py-2 text-right">
                              <span className={cn('rounded border px-1.5 py-0.5 text-[10px]', exitMeta.cls)}>
                                {exitMeta.label}
                              </span>
                            </td>
                          </tr>
                        )
                      })
                    )}
                  </tbody>
                </SortableTable>
              </div>
            )}
          </section>
        )}
      </section>

      {(() => {
        const filteredTrades = detailTrades.filter(t => {
          const q = stockSearch.trim().toLowerCase()
          return !q || `${t.symbol} ${t.name ?? ''}`.toLowerCase().includes(q)
        })
        const tradeKeyMap = buildTradeKeyMap(filteredTrades)
        const tradeNavItems = buildTradesNavItems(filteredTrades, tradeKeyMap)
        const selectedTrade = chartOverlay?.kind === 'trade' ? chartOverlay.trade : null
        const activeTradeKey = selectedTrade ? (tradeKeyMap.get(selectedTrade) ?? null) : null
        const picksSymbol = chartOverlay?.kind === 'symbol' ? chartOverlay.symbol : null
        const modalPeriodStart = task?.result?.summary?.signal_date || start
        const modalPeriodEnd = asOf ?? end
        const adaptedResult = selectedStrategy
          ? ({
              trades: detailTrades,
              per_symbol_stats: detailStocks,
              config: task?.result?.config ?? {},
            } as any)
          : null
        return (
          <>
            <TradeKlineModal
              trade={selectedTrade}
              priceBasis={priceBasis}
              assetType={assetType}
              navItems={tradeNavItems}
              currentKey={activeTradeKey}
              onNavigate={(item: TradeNavItem) => setChartOverlay({ kind: 'trade', trade: item.trade })}
              onClose={() => setChartOverlay(null)}
            />
            <PicksSymbolKlineModal
              symbol={picksSymbol}
              result={adaptedResult}
              periodStart={modalPeriodStart}
              periodEnd={modalPeriodEnd}
              navList={toNavItems(detailStocks)}
              onNavigate={(sym) => setChartOverlay({ kind: 'symbol', symbol: sym })}
              onClose={() => setChartOverlay(null)}
            />
          </>
        )
      })()}
      <DataPrepareConfirmDialog
        open={prepareDialogOpen}
        title="历史回测数据按需补齐"
        assessment={prepareAssessment}
        preparing={preparingData}
        progress={prepareProgress}
        watchlistSymbols={watchlistSymbols}
        onConfirmFull={handleConfirmPrepareFull}
        onConfirmWatchlist={handleConfirmPrepareWatchlist}
        onClose={() => {
          stopPreparePolling()
          setPrepareDialogOpen(false)
        }}
      />
    </div>
  )
}
