import { Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { motion, AnimatePresence } from 'framer-motion'
import { X, RefreshCw, LineChart, Star, RadioTower, Maximize2, Minimize2, Activity, Settings } from 'lucide-react'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { cnSignal } from '@/lib/signals'
import { useCustomSignalNames } from '@/lib/useCustomSignalNames'
import { fmtPct, cnDateFromUtc, fmtAssetPrice } from '@/lib/format'
import { StockPanel } from '@/components/StockPanel'
import { DatePicker } from '@/components/DatePicker'
import { StockInfoBarCustomizer } from '@/components/StockInfoBarCustomizer'
import { StockPreviewSettingsDialog } from '@/components/StockPreviewSettingsDialog'
import { NavPager, NavWrapToast } from '@/components/NavPager'
import { WatchlistAddMenu } from '@/components/WatchlistAddMenu'
import { StockMessages } from '@/components/StockMessages'
import { useDialogState as useStockAnalysisDialogState } from '@/lib/stockAnalysisStore'
import { RuleEditor } from '@/components/monitor/RuleEditor'
import { PriceAlertDialog } from '@/components/stock-analysis/PriceAlertDialog'
import { buildMonitorPriceLines } from '@/lib/price-alerts'
import { usePreferences } from '@/lib/useSharedQueries'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { storage } from '@/lib/storage'
import { navItemKey, type NavItem } from '@/lib/listNav'
import { useListNav } from '@/lib/useListNav'
import { cnToday, klineDateRange } from '@/lib/kline'
import { KLINE_PERIODS, type KlinePeriod } from '@/lib/kline-periods'
import { useQuoteClock } from '@/lib/useQuoteClock'
import { ExtensionSlot } from '@/extensions/ExtensionSlot'
import { ExtensionBoundary } from '@/extensions/ExtensionBoundary'
import { getFrontendExtensionRoutes, getFrontendSlotRegistrations } from '@/extensions/registry'
import { IconStockFocus } from '@/components/BrandIcons'
import { stockAnalysisSearch } from '@/lib/stockAnalysisSearch'

export interface Props {
  symbol: string | null
  name?: string
  onClose: () => void
  /** 可选初始视图 (如从作战室直达 'extension:pre-trade-risk') */
  initialView?: PreviewView
  /** 触发信息 (来自监控触发记录, 有值时在顶栏下方显示) */
  triggerInfo?: {
    price?: number | null
    changePct?: number | null
    ts?: number
    signals?: string[]
    message?: string
  } | null
  /** 有序候选列表: 提供后支持左右键/顶栏按钮切股, 标题栏显示 n/N */
  navList?: NavItem[]
  /** 切股回调: 收到目标 symbol/name, 由调用方更新预览状态 */
  onNavigate?: (symbol: string, name?: string) => void
}

// ===== 板块标识（与 Screener 列表一致）=====

const DEFAULT_DAILY_VISIBLE_BARS = 60

const CHART_TABS = [
  ...KLINE_PERIODS.map(([key, label]) => ({ key, label, icon: key === 'daily' ? LineChart : null })),
] as const
export type PreviewView = KlinePeriod | 'messages' | `extension:${string}`
interface PriceAlertDraft {
  id: number
  targetPrice: number
  currentPrice: number
}
function boardTag(symbol: string): { label: string; color: string } | null {
  if (/^(300|301)/.test(symbol)) return { label: '创', color: 'text-[#f97316] bg-[#f97316]/12 border-[#f97316]/25' }
  if (/^688/.test(symbol))       return { label: '科', color: 'text-purple-400 bg-purple-400/12 border-purple-400/25' }
  if (/^[48]/.test(symbol))      return { label: '北', color: 'text-cyan-400 bg-cyan-400/12 border-cyan-400/25' }
  return null
}

// ===== 异动边缘 (与异动页同口径) =====

const AB_STATUS_META: Record<string, { label: string; cls: string; bar: string; icon: string }> = {
  triggered: { label: '已触发', cls: 'bg-danger/20 text-danger font-semibold', bar: 'border-b border-danger/30 bg-danger/[0.08]', icon: 'text-danger' },
  edge: { label: '异动边缘', cls: 'bg-warning/20 text-warning font-semibold', bar: 'border-b border-warning/30 bg-warning/[0.07]', icon: 'text-warning' },
  watch: { label: '观察', cls: 'bg-elevated text-secondary font-semibold', bar: 'border-b border-border bg-surface', icon: 'text-secondary' },
}

/** 异动引擎计算时间 (服务端 asof 秒级时间戳 → 月-日 时:分:秒) */
function fmtAbnormalCalcTime(asofSec: number): string {
  const d = new Date(asofSec * 1000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}


export function StockPreviewDialogContent({ symbol, name, onClose, initialView, triggerInfo, navList: navListSource, onNavigate }: Props) {
  const [view, setView] = useState<PreviewView>(initialView ?? 'daily')
  const initialViewRef = useRef<PreviewView>(initialView ?? 'daily')
  initialViewRef.current = initialView ?? 'daily'
  const analysisDialog = useStockAnalysisDialogState()
  const panelId = useId()
  const extensionTabs = getFrontendSlotRegistrations('stock-preview.tabs')
  const analysisPath = getFrontendExtensionRoutes().find(route => route.id === 'stock-analysis')?.path
  const tabs = [
    ...CHART_TABS,
    ...extensionTabs.map(tab => ({ key: `extension:${tab.id}` as const, label: tab.label, icon: null })),
  ]
  const candlePeriod = KLINE_PERIODS.find(([key]) => key === view)?.[0]
  const isChartView = !!candlePeriod
  const selectedTab = isChartView ? undefined : extensionTabs.find(tab => view === `extension:${tab.id}`)
  const TabContent = selectedTab?.component
  const clock = useQuoteClock()
  const today = cnToday(new Date(clock))
  const defaultRange = useMemo(() => klineDateRange(undefined, today), [today])
  const [customRange, setCustomRange] = useState<typeof defaultRange>()
  const [draftRange, setDraftRange] = useState<typeof defaultRange>()
  const dateRange = customRange ?? defaultRange
  const draft = draftRange ?? dateRange
  const canApplyRange = Boolean(draft.start && draft.end && draft.start <= draft.end && draft.end <= today
    && (draft.start !== dateRange.start || draft.end !== dateRange.end))
  const [showMonitorEditor, setShowMonitorEditor] = useState(false)
  const [settingsDialog, setSettingsDialog] = useState<'defaults' | 'info-bar' | null>(null)
  const customNames = useCustomSignalNames()
  const [priceAlertDraft, setPriceAlertDraft] = useState<PriceAlertDraft | null>(null)
  const [assetInfo, setAssetInfo] = useState<{ symbol: string; type: 'stock' | 'etf' | 'index' } | null>(null)
  const assetType = assetInfo?.symbol === symbol ? assetInfo.type : undefined
  const handleAssetType = useCallback((type: 'stock' | 'etf' | 'index') => {
    if (symbol) setAssetInfo({ symbol, type })
  }, [symbol])
  const [maximized, setMaximized] = useState(false)
  const dialogRef = useRef<HTMLDivElement>(null)
  const [dailyMinHeight, setDailyMinHeight] = useState(640)
  const [weeklyHeight, setWeeklyHeight] = useState<number>()
  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog || view !== 'daily' || maximized) return
    const measure = () => {
      const height = dialog.offsetHeight
      if (height) setDailyMinHeight(previous => Math.max(previous, height))
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(dialog)
    return () => observer.disconnect()
  }, [symbol, view, maximized])
  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog || view !== 'week' || maximized) return
    const measure = () => { if (dialog.offsetHeight) setWeeklyHeight(dialog.offsetHeight) }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(dialog)
    return () => observer.disconnect()
  }, [symbol, view, maximized])
  const qc = useQueryClient()
  const backdrop = useDialogBackdrop(onClose)

  const watchlist = useQuery({
    queryKey: QK.watchlist,
    queryFn: api.watchlistList,
    enabled: !!symbol,
  })
  const monitorRules = useQuery({
    queryKey: QK.monitorRules,
    queryFn: api.monitorRulesList,
    enabled: !!symbol,
  })
  // 异动边缘: 与异动页同 queryKey 共享缓存; 该股处于观察/边缘/触发状态时在图表上方显示信息条。
  // 尊重异动页「主开关默认关闭, 关闭时零计算」的设计 — 开关关闭时弹窗不触发全市场计算
  const abnormal = useQuery({
    queryKey: QK.abnormalOverview(0.5, 300),
    queryFn: () => api.abnormalOverview(0.5, 300),
    enabled: !!symbol && storage.abnormalEnabled.get(false),
  })
  const abRow = symbol
    ? abnormal.data?.rows.find(r => r.symbol === symbol)
    : undefined
  // 接近度最高的窗口 (信息条中高亮)
  const abDominantWindow = abRow
    ? Object.entries(abRow.windows).reduce(
        (best, [k, w]) => (!best || w.closeness > best[1].closeness ? [k, w] as const : best),
        undefined as undefined | readonly [string, { value: number; threshold: number; closeness: number }],
      )
    : undefined
  const monitorPriceLines = useMemo(
    () => symbol ? buildMonitorPriceLines(monitorRules.data?.rules ?? [], symbol) : [],
    [monitorRules.data?.rules, symbol],
  )
  const watchlistEntry = useMemo(
    () => (watchlist.data?.symbols ?? []).find(s => s.symbol === symbol),
    [watchlist.data, symbol],
  )
  const inWatchlist = !!watchlistEntry
  // 加入自选日 (北京时间)。该日不在当前K线区间内或恰是非交易日时竖线不画, 由工具栏文字兜底。
  const addedDate = useMemo(
    () => cnDateFromUtc(watchlistEntry?.added_at) || null,
    [watchlistEntry],
  )

  const toggleWatchlist = useMutation({
    mutationFn: ({
      action,
      groupId,
    }: {
      action: 'add' | 'remove'
      groupId?: string | null
    }) => action === 'remove'
      ? api.watchlistRemove(symbol!)
      : api.watchlistAdd(symbol!, '', groupId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.watchlist })
      qc.invalidateQueries({ queryKey: ['watchlist-enriched'] })
    },
  })

  // ===== 切股导航 =====
  // onClose 只有 ESC 用; onNavigate 由 useListNav 内部承接 (支持内联 lambda)
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  const nav = useListNav<NavItem>({
    items: navListSource ?? [],
    keyOf: navItemKey,
    currentKey: symbol,
    onNavigate: n => onNavigate?.(n.symbol, n.name),
    // 在点位监控、规则编辑和详情设置中操作时，方向键不切股。
    blocked: () => !!priceAlertDraft || showMonitorEditor || settingsDialog !== null || (!!analysisDialog.taskId && !analysisDialog.minimized),
    wrapHints: { head: '已到榜首', tail: '已到末尾' },
  })

  // 邻股只预取默认日 K 窗口，避免翻看长历史时同时补多只。
  const prefetchSymbols = useMemo(() => nav.neighbors.map(n => n.symbol), [nav.neighbors])

  // ESC 关闭 (左右键切股由 useListNav 接管)
  useEffect(() => {
    if (!symbol) return
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !priceAlertDraft && settingsDialog === null && (!analysisDialog.taskId || analysisDialog.minimized)) onCloseRef.current()
    }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [symbol, priceAlertDraft, settingsDialog, analysisDialog])

  // 弹窗内切股时保留当前视图；
  // 仅当弹窗首次打开 (symbol 从 null 变非空) 时重置为日K。
  const prevSymbolRef = useRef<string | null>(null)
  useEffect(() => {
    if (!symbol) {
      setSettingsDialog(null)
    } else if (prevSymbolRef.current == null) setView(initialViewRef.current)
    prevSymbolRef.current = symbol
    setPriceAlertDraft(null)
  }, [symbol])

  // StockPanel owns the quote lease and focused SSE updates, including cleanup.

  // 分时图实时轮询: 详情打开即独立轮询, 不再依赖自选列表的「分时刷新」开关
  // 与实时行情运行状态 (打开详情就是要看实时分时); 间隔沿用偏好, 默认 6s。
  // 最新一根K由后端 live 参数直接实时拉取, 与行情列表节奏一致。
  const { data: prefs, isPending: preferencesLoading } = usePreferences()
  const dailyVisibleBars = prefs?.stock_preview_daily_bars ?? DEFAULT_DAILY_VISIBLE_BARS
  const intradayRefetchMs = (prefs?.minute_intraday_refresh_interval ?? 6) * 1000

  const handleRefresh = () => {
    if (!symbol) return
    if (view === 'daily') {
      qc.invalidateQueries({ queryKey: ['kline', symbol] })
    } else if (candlePeriod) {
      qc.invalidateQueries({ queryKey: QK.klinePeriod(symbol, candlePeriod, dateRange.end, dateRange.start) })
    }
  }

  const openInfoBarSettings = () => setSettingsDialog('info-bar')

  const openPriceAlert = (targetPrice: number, currentPrice: number) => {
    setPriceAlertDraft({ id: Date.now(), targetPrice, currentPrice })
  }

  return (
    <AnimatePresence>
      {symbol && (
        <div className="fixed inset-0 z-50 flex items-center justify-center">
          {/* 遮罩 */}
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            className="absolute inset-0 bg-black/60 backdrop-blur-sm"
            {...backdrop}
          />

          {/* 弹窗主体 */}
          <motion.div
            ref={dialogRef}
            initial={{ opacity: 0, scale: 0.95, y: 12 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.97, y: 8 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            className={cn(
              'relative rounded-dialog border border-border bg-surface shadow-2xl shadow-black/50 overflow-hidden flex flex-col transition-all duration-200 ease-smooth',
              maximized ? 'w-screen h-screen max-w-none max-h-none' : 'w-[96vw] max-w-[1360px] max-h-[95vh] sm:w-[94vw]',
            )}
            style={!maximized ? { minHeight: `min(95vh, ${dailyMinHeight}px)`, ...(view === 'messages' ? { height: `min(95vh, ${weeklyHeight ?? dailyMinHeight}px)` } : {}) } : undefined}
            role="dialog"
            aria-modal="true"
            aria-label={`${symbol} 个股详情`}
          >
            {/* 宽屏将视图、区间和窗口操作排在顶栏右侧，窄屏为图表控件保留换行空间。 */}
            <div className="shrink-0 border-b border-border/60 bg-elevated/30">
              <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 px-4 py-2.5 sm:px-5 min-[1152px]:grid-cols-[minmax(12rem,1fr)_minmax(0,auto)_auto]">
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                {(() => {
                  const board = symbol ? boardTag(symbol) : null
                  return board ? (
                    <span className={`inline-flex items-center justify-center w-[18px] h-[18px] rounded text-[9px] font-bold leading-none border ${board.color}`}>
                      {board.label}
                    </span>
                  ) : null
                })()}
                <span className="shrink-0 font-mono text-[15px] font-semibold tracking-tight text-foreground">{symbol}</span>
                {name && <span className="max-w-48 truncate text-xs text-secondary" title={name}>{name}</span>}

                {/* 切股导航: 上一只 / n·N / 下一只 */}
                <NavPager nav={nav} prevLabel="上一只" nextLabel="下一只" />
              </div>

              <div className="col-start-2 row-start-1 flex shrink-0 items-center gap-1 min-[1152px]:col-start-3">
                {/* 自选 */}
                {inWatchlist ? (
                  <button
                    type="button"
                    onClick={() => toggleWatchlist.mutate({ action: 'remove' })}
                    disabled={toggleWatchlist.isPending}
                    className="rounded-btn p-1.5 text-[#FACC15] transition-colors cursor-pointer hover:bg-elevated disabled:opacity-50"
                    title="移出自选"
                    aria-label={`将 ${symbol} 移出自选`}
                  >
                    <Star className="h-4 w-4" />
                  </button>
                ) : (
                  <WatchlistAddMenu
                    onSelect={groupId => toggleWatchlist.mutate({ action: 'add', groupId })}
                    disabled={toggleWatchlist.isPending}
                    triggerClassName="rounded-btn p-1.5 text-muted transition-colors cursor-pointer hover:bg-elevated hover:text-foreground disabled:opacity-50"
                    ariaLabel={`将 ${symbol} 加入自选`}
                  >
                    <Star className="h-4 w-4" />
                  </WatchlistAddMenu>
                )}
                {/* 加监控 */}
                <button
                  onClick={() => setShowMonitorEditor(true)}
                  className="p-1.5 rounded-btn text-amber-400 hover:bg-amber-400/10 transition-colors cursor-pointer"
                  title="加监控"
                >
                  <RadioTower className="h-4 w-4" />
                </button>

                {/* 刷新 */}
                {isChartView && (
                  <button
                    onClick={handleRefresh}
                    className="p-1.5 rounded-btn text-secondary hover:text-foreground hover:bg-elevated transition-colors"
                    title="刷新"
                  >
                    <RefreshCw className="h-4 w-4" />
                  </button>
                )}

                {/* 放大 / 缩小 */}
                <button
                  onClick={() => setMaximized(v => !v)}
                  className="p-1.5 rounded-btn text-secondary hover:text-foreground hover:bg-elevated transition-colors"
                  title={maximized ? '缩小' : '放大'}
                >
                  {maximized ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
                </button>

                <button
                  type="button"
                  onClick={() => setSettingsDialog('defaults')}
                  disabled={preferencesLoading}
                  className="shrink-0 rounded-btn p-1.5 text-secondary transition-colors hover:bg-elevated hover:text-foreground disabled:opacity-50"
                  title="默认配置"
                  aria-label="个股详情设置"
                  aria-haspopup="dialog"
                >
                  <Settings className="h-4 w-4" />
                </button>

                <button
                  onClick={onClose}
                  className="shrink-0 rounded-btn p-1.5 text-secondary transition-colors hover:bg-danger/15 hover:text-danger"
                  aria-label="关闭个股详情"
                  title="关闭"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="col-span-full row-start-2 flex min-w-0 flex-wrap items-center gap-2.5 border-t border-border/50 pt-2 min-[1152px]:col-[2/3] min-[1152px]:row-start-1 min-[1152px]:justify-end min-[1152px]:border-t-0 min-[1152px]:pt-0">
                <div role="tablist" aria-label="图表视图" className="inline-flex max-w-full flex-wrap items-center rounded border border-border/60 bg-base/60 p-0.5">
                  {tabs.map(({ key, label, icon: Icon }) => (
                    <button
                      key={key}
                      id={`${panelId}-${key}`}
                      type="button"
                      role="tab"
                      aria-selected={view === key}
                      aria-controls={panelId}
                      onClick={() => setView(key)}
                      className={`inline-flex h-6 max-w-full items-center gap-1 rounded px-2.5 text-[11px] transition-colors ${
                        view === key ? 'bg-accent/20 text-accent font-medium' : 'text-muted hover:text-secondary hover:bg-elevated/60'
                      }`}
                    >
                      {Icon && <Icon className="h-3 w-3" />}
                      <span className="truncate">{label}</span>
                    </button>
                  ))}
                </div>
                <div role="tablist" aria-label="消息视图"><button type="button" role="tab" id={`${panelId}-messages`} aria-selected={view === 'messages'} aria-controls={panelId} onClick={() => setView('messages')}
                  className={`h-7 rounded border border-border/60 px-3 text-xs ${view === 'messages' ? 'bg-accent/20 text-accent' : 'text-muted hover:text-secondary'}`}>消息</button>
                </div>
                {analysisPath && (
                  <Link
                    to={{ pathname: analysisPath, search: stockAnalysisSearch(symbol) }}
                    state={{ symbol, name }}
                    onClick={event => {
                      if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) onClose()
                    }}
                    className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-btn border border-accent/30 bg-accent/10 px-2.5 text-xs font-medium text-accent transition-colors hover:border-accent/50 hover:bg-accent/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
                  >
                    <IconStockFocus className="h-3.5 w-3.5" aria-hidden="true" />
                    个股分析
                  </Link>
                )}
              </div>

              </div>
              {isChartView && (
                <form aria-label="K 线日期范围"
                  className="flex flex-wrap items-center gap-2 border-t border-border/50 px-4 py-2 text-xs sm:px-5"
                  onSubmit={event => {
                    event.preventDefault()
                    if (!canApplyRange) return
                    setCustomRange(draft)
                    setDraftRange(undefined)
                  }}>
                  <span className="text-muted">K 线日期</span>
                  <DatePicker
                    editable
                    required
                    ariaLabel="K 线开始日期"
                    align="left"
                    max={draft.end || today}
                    value={draft.start}
                    onChange={start => setDraftRange({ ...draft, start })}
                    buttonClassName="h-7 w-32 bg-base text-xs"
                  />
                  <span className="text-muted">至</span>
                  <DatePicker
                    editable
                    required
                    ariaLabel="K 线结束日期"
                    align="left"
                    min={draft.start || undefined}
                    max={today}
                    value={draft.end}
                    onChange={end => setDraftRange({ ...draft, end })}
                    buttonClassName="h-7 w-32 bg-base text-xs"
                  />
                  <button type="submit" disabled={!canApplyRange}
                    className="rounded-btn border border-accent/30 px-2 py-1 text-accent disabled:opacity-40">应用</button>
                  <button type="button" className="rounded-btn px-2 py-1 text-muted hover:bg-elevated hover:text-foreground"
                    onClick={() => { setCustomRange(undefined); setDraftRange(undefined) }}>近一年</button>
                </form>
              )}
            </div>

            {/* 触发信息条 (来自监控触发记录) */}
            {triggerInfo && (
              <div className="flex items-center gap-4 border-b border-amber-400/20 bg-amber-400/[0.06] px-5 py-2 shrink-0">
                {/* 左: 触发标记 + 时间 */}
                <div className="flex items-center gap-2 shrink-0">
                  <span className="text-[10px] font-semibold text-amber-400">⚡ 触发</span>
                  {triggerInfo.ts && (
                    <span className="text-[11px] text-secondary font-mono">
                      {new Date(triggerInfo.ts).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}
                    </span>
                  )}
                </div>

                {/* 中: 价格 + 涨跌幅 */}
                <div className="flex items-center gap-2 shrink-0">
                  {triggerInfo.price != null && (
                    <span className="text-[11px] font-mono text-foreground/80">{fmtAssetPrice(triggerInfo.price, assetType)}</span>
                  )}
                  {triggerInfo.changePct != null && (
                    <span className={`text-[11px] font-mono font-medium ${triggerInfo.changePct >= 0 ? 'text-danger' : 'text-bear'}`}>
                      {triggerInfo.changePct >= 0 ? '+' : ''}{(triggerInfo.changePct * 100).toFixed(2)}%
                    </span>
                  )}
                </div>

                {/* 右: 消息 + 信号标签 */}
                <div className="flex items-center gap-2 flex-wrap min-w-0">
                  {triggerInfo.message && (
                    <span className="text-[11px] text-foreground/70 truncate">{triggerInfo.message}</span>
                  )}
                  {triggerInfo.signals && triggerInfo.signals.length > 0 && (
                    <div className="flex items-center gap-1 flex-wrap">
                      {triggerInfo.signals.map((s, j) => (
                        <span key={j} className="rounded bg-accent/10 px-1.5 py-0.5 text-[9px] text-accent/80">{cnSignal(s, customNames)}</span>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* 异动边缘信息条 (与异动页同源; 该股无异动数据时不显示)。整条按状态着色提升辨识度 */}
            {abRow && (() => {
              const meta = AB_STATUS_META[abRow.status] ?? AB_STATUS_META.watch
              return (
                <div className={`flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2 shrink-0 ${meta.bar}`}>
                  <span className="flex shrink-0 items-center gap-1.5">
                    <Activity className={`h-3.5 w-3.5 ${meta.icon}`} />
                    <span className={`text-[11px] font-bold ${meta.icon}`}>异动</span>
                    <span className={`rounded px-1.5 py-0.5 text-[10px] ${meta.cls}`}>
                      {meta.label}
                    </span>
                  </span>
                  {Object.entries(abRow.windows)
                    .sort((a, b) => parseInt(a[0], 10) - parseInt(b[0], 10))
                    .map(([w, info]) => {
                      const dominant = abDominantWindow?.[0] === w
                      return (
                        <span
                          key={w}
                          title={`近${parseInt(w, 10)}日累计偏离(含实时) / 交易所规则阈值 · 接近度=|偏离|/阈值`}
                          className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[11px] ${
                            dominant
                              ? 'border-border bg-elevated font-semibold text-foreground'
                              : 'border-border/60 bg-base/40 text-secondary'
                          }`}
                        >
                          {parseInt(w, 10)}日{' '}
                          <span className={info.value >= 0 ? 'text-bull' : 'text-bear'}>{fmtPct(info.value)}</span>
                          <span className="text-muted"> / ±{(info.threshold * 100).toFixed(0)}%</span>
                          <span className="text-muted"> · 接近{(info.closeness * 100).toFixed(0)}%</span>
                        </span>
                      )
                    })}
                  <span
                    className="ml-auto shrink-0 font-mono text-[10px] text-muted"
                    title="异动引擎上次计算时间"
                  >
                    计算于 {fmtAbnormalCalcTime(abnormal.data?.asof ?? 0)}
                  </span>
                </div>
              )
            })()}

            <div role="tabpanel" id={panelId} aria-labelledby={`${panelId}-${view}`} className={cn('min-h-0 flex-1 p-3 sm:px-4 sm:py-3', view === 'messages' ? 'flex flex-col overflow-hidden' : 'overflow-auto')}>
              {candlePeriod ? (
                <StockPanel
                  key={`${dateRange.start}/${dateRange.end}`}
                  showAdvice
                  onAssetType={handleAssetType}
                  symbol={symbol}
                  renderer="lightweight"
                  showQuoteIdentity={!name}
                  showInfoBarCustomizer={!preferencesLoading}
                  onCustomizeInfoBar={openInfoBarSettings}
                  customIndicators
                  height={420}
                  showIntraday
                  period={candlePeriod}
                  periodStart={dateRange.start}
                  periodEnd={dateRange.end}
                  dateRange={dateRange}
                  visibleBars={dailyVisibleBars}
                  priceLines={monitorPriceLines}
                  onPriceDoubleClick={openPriceAlert}
                  refetchIntervalMs={intradayRefetchMs}
                  prefetchSymbols={!customRange && view === 'daily' ? prefetchSymbols : undefined}
                  addedDate={addedDate}
                />
              ) : view === 'messages' ? <StockMessages symbol={symbol} name={name} /> : selectedTab && TabContent && (
                <ExtensionBoundary key={`${selectedTab.id}:${symbol}`} extensionId={selectedTab.extensionId}>
                  <Suspense fallback={<div role="status" className="text-xs text-muted">加载中…</div>}>
                    <TabContent symbol={symbol} name={name ?? null} />
                  </Suspense>
                </ExtensionBoundary>
              )}
            </div>

            {/* 扩展插槽: 对话框底部二开区 (无注册时不渲染) */}
            {isChartView && (
              <div className="shrink-0">
                <ExtensionSlot
                  name="stock-preview.footer"
                  context={{ symbol, name: name ?? null, view: 'daily' }}
                />
              </div>
            )}

            {/* 加监控编辑器弹层 */}
            <AnimatePresence>
              {showMonitorEditor && symbol && (
                <motion.div
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="absolute inset-0 z-20 flex items-start justify-center overflow-auto bg-black/40 p-4"
                  onClick={() => setShowMonitorEditor(false)}
                >
                  <div className="mt-8 w-full max-w-2xl" onClick={e => e.stopPropagation()}>
                    <RuleEditor
                      rule={null}
                      simple
                      preset={{
                        scope: 'symbols',
                        symbols: [symbol],
                        type: 'signal',
                        logic: 'or',
                      }}
                      onClose={() => setShowMonitorEditor(false)}
                      onSaved={() => setShowMonitorEditor(false)}
                    />
                  </div>
                </motion.div>
              )}
            </AnimatePresence>

            {/* 首↔尾循环弱提示 */}
            <NavWrapToast message={nav.wrapMsg} />
          </motion.div>
        </div>
      )}
      {symbol && settingsDialog === 'defaults' && (
        <StockPreviewSettingsDialog
          key="default-settings"
          dailyVisibleBars={dailyVisibleBars}
          onCustomizeInfoBar={openInfoBarSettings}
          onClose={() => setSettingsDialog(null)}
        />
      )}
      {symbol && settingsDialog === 'info-bar' && (
        <StockInfoBarCustomizer key="info-bar-settings" onClose={() => setSettingsDialog(null)} />
      )}
      {symbol && priceAlertDraft && (
        <PriceAlertDialog
          assetType={assetType}
          key={`${symbol}-${priceAlertDraft.id}`}
          symbol={symbol}
          name={name ?? ''}
          initialTarget={priceAlertDraft.targetPrice}
          initialCurrentPrice={priceAlertDraft.currentPrice}
          onClose={() => setPriceAlertDraft(null)}
        />
      )}
    </AnimatePresence>
  )
}
