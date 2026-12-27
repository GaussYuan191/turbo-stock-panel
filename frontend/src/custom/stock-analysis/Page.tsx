import { useState, useEffect, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate, useNavigationType, useSearchParams } from 'react-router-dom'
import { Sparkles, LineChart, History as HistoryIcon, Loader2, ExternalLink, Bell, AlertTriangle, X } from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState } from '@/components/EmptyState'
import { StockFinancialSearch } from '@/components/financials/StockFinancialSearch'
import { StockPreviewDialog } from '@/components/StockPreviewDialog'
import { AnalysisKChart, type PriceLevel, type LevelType } from '@/components/stock-analysis/AnalysisKChart'
import { ChartIndicatorControls, useChartIndicators } from '@/components/charts/CustomChart'
import { KlinePeriodControls } from '@/components/charts/KlinePeriodControls'
import { PeriodicKlineChart } from '@/components/charts/PeriodicKlineChart'
import type { KlinePeriod } from '@/lib/kline-periods'
import { PriceAlertDialog } from '@/components/stock-analysis/PriceAlertDialog'
import { api, type KlineRow } from '@/lib/api'
import { useDailyHistoryRetry } from '@/lib/kline'
import { useLastStock, type StockRef } from '@/lib/useLastStock'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { stockAnalysisSearch, stockAnalysisSymbol } from '@/lib/stockAnalysisSearch'
import { storage } from '@/lib/storage'
import { QK } from '@/lib/queryKeys'
import { toast } from '@/components/Toast'
import {
  startAnalysis, findTodayReport, useHistoryReports,
  deleteReport, openHistoryReport, loadHistory,
} from '@/lib/stockAnalysisStore'
import { ResearchScore } from './ResearchScore'
import { ResearchPanels } from './ResearchPanels'

function loadSearchHistory(last: StockRef | null) {
  const saved = storage.stockAnalysisHistory.get(null)
  const stocks = Array.isArray(saved) ? saved : last ? [last] : []
  return stocks.filter(stock => typeof stock?.symbol === 'string' && stockAnalysisSymbol(stock.symbol)
    && typeof stock.name === 'string')
}

/**
 * 个股分析页 —— 日 K + 关键价位(压力/支撑/密集区/枢轴/前高前低)+ AI 四维分析。
 *
 * 与财务分析页的区别:
 *  - 以【行情 + 关键价位】为视觉主体(专用日 K 图表,不复用个股对话框图表)
 *  - AI 分析输出客观技术状态与风险提示(非买卖建议、非财务质量评级)
 *  - 报告胶囊用蓝色系,与财务分析(紫色)并存
 */
export function StockAnalysis() {
  const location = useLocation()
  const navigate = useNavigate()
  const navigationType = useNavigationType()
  const [params] = useSearchParams()
  const { last: lastStock, remember: rememberStock } = useLastStock('stock-analysis')
  const [history, setHistory] = useState(() => loadSearchHistory(lastStock))
  const [initialStock] = useState(() => lastStock ?? history[0])
  const handledNavigation = useRef<string | null>(null)
  const routeSymbol = stockAnalysisSymbol(params.get('symbol'))
  const symbol = routeSymbol || stockAnalysisSymbol(initialStock?.symbol ?? null)
  const small = useMediaQuery('(min-width: 640px)')
  const large = useMediaQuery('(min-width: 1024px)')
  const wide = useMediaQuery('(min-width: 1536px)')
  const historyColumns = wide ? 8 : large ? 6 : small ? 4 : 2
  const historyLimit = historyColumns * 2
  const routeStock = location.state as Partial<StockRef> | null
  const knownName = (routeStock?.symbol === symbol && typeof routeStock.name === 'string' ? routeStock.name : '')
    || history.find(stock => stock.symbol === symbol)?.name
    || (lastStock?.symbol === symbol ? lastStock.name : '') || ''
  const instrumentNames = useQuery({
    queryKey: QK.instrumentNames([symbol]),
    queryFn: () => api.instrumentNames([symbol]),
    enabled: !!symbol && (!knownName || knownName === symbol),
    staleTime: 60_000,
  })
  const name = (knownName !== symbol ? knownName : '') || instrumentNames.data?.names[symbol] || symbol
  const [checking, setChecking] = useState(false)
  const [confirmReport, setConfirmReport] = useState<{ id: string; created_at: string; focus: string } | null>(null)
  const [previewSymbol, setPreviewSymbol] = useState<string | null>(null)
  const [showPriceAlerts, setShowPriceAlerts] = useState(false)

  // 进入页面立即加载历史报告(供右侧常驻列表)。store 内部有 historyLoaded 去重, 重复调用安全。
  useEffect(() => { loadHistory() }, [])

  useEffect(() => {
    // 刷新、回退、异步补全名称和窗口缩放都不能恢复刚删除的记录。
    if (!routeSymbol || navigationType !== 'PUSH' || handledNavigation.current === location.key) return
    handledNavigation.current = location.key
    setHistory(previous => previous.some(stock => stock.symbol === routeSymbol)
      ? previous
      : [{ symbol: routeSymbol, name }, ...previous].slice(0, historyLimit))
  }, [routeSymbol, name, navigationType, location.key, historyLimit])

  useEffect(() => {
    if (!symbol) return
    rememberStock(symbol, name)
    if (name === symbol) return
    setHistory(previous => previous.some(stock => stock.symbol === symbol && stock.name !== name)
      ? previous.map(stock => stock.symbol === symbol ? { ...stock, name } : stock)
      : previous)
  }, [symbol, name, rememberStock])
  useEffect(() => { storage.stockAnalysisHistory.set(history) }, [history])

  useEffect(() => {
    setConfirmReport(null)
    setShowPriceAlerts(false)
    setPreviewSymbol(null)
  }, [symbol])

  const onSelect = (sym: string, nm: string) => {
    if (sym === symbol && nm === name && history.some(stock => stock.symbol === sym)) return
    void navigate({ pathname: location.pathname, search: stockAnalysisSearch(sym) }, {
      state: { symbol: sym, name: nm },
    })
  }

  const removeSearch = (sym: string) => {
    setHistory(previous => previous.filter(stock => stock.symbol !== sym))
  }

  const handleAnalyze = async () => {
    if (!symbol || checking) return
    setChecking(true)
    try {
      // 当日已分析过 → 二次确认(查看今日报告 / 重新分析)
      const today = await findTodayReport(symbol)
      if (today) {
        setConfirmReport({ id: today.id, created_at: today.created_at, focus: today.focus })
      } else {
        await doAnalysis()
      }
    } catch {
      await doAnalysis()
    } finally {
      setChecking(false)
    }
  }

  const doAnalysis = async (mode: 'auto' | 'full' | 'incremental' = 'auto') => {
    const r = await startAnalysis(symbol, name, '', mode)
    if (r.error) toast(r.error, 'error')
  }

  return (
    <>
      <PageHeader
        title="个股分析"
        subtitle="日 K · 关键价位 · AI 四维分析(技术 / 基本面 / 财务 / 消息面)"
      />

      <div className="w-full space-y-6 px-3 py-5 sm:px-6 xl:px-8">
        {/* 搜索栏 */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <div className="w-80 max-w-full">
              <StockFinancialSearch onSelect={onSelect} assetTypes="stock,index,etf" />
            </div>
            {symbol && (
              <>
                <button
                  onClick={() => setPreviewSymbol(symbol)}
                  title="查看个股日 K 详情"
                  className="group flex items-center gap-2 text-sm rounded-md px-1.5 py-0.5 -mx-1.5 hover:bg-elevated transition-colors"
                >
                  <span className="text-foreground font-medium group-hover:text-sky-600 dark:group-hover:text-sky-300 transition-colors">{name}</span>
                  <span className="text-[10px] font-mono text-muted">{symbol}</span>
                  <ExternalLink className="h-3 w-3 text-muted opacity-0 group-hover:opacity-100 transition-opacity" />
                </button>
                <button
                  onClick={handleAnalyze}
                  disabled={checking}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-btn bg-gradient-to-r from-sky-500/20 to-blue-500/15 border border-sky-500/35 text-sky-700 dark:text-sky-300 text-xs font-medium hover:from-sky-500/30 hover:to-blue-500/25 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  {checking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  AI 个股分析
                </button>
                <button
                  onClick={() => setShowPriceAlerts(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-btn border border-sky-500/30 bg-sky-500/[0.08] text-sky-700 dark:text-sky-300 text-xs font-medium hover:border-sky-500/45 hover:bg-sky-500/[0.14] transition-all"
                  title="设置价格点位提醒"
                >
                  <Bell className="h-3.5 w-3.5" />
                  点位提醒
                </button>
              </>
            )}
          </div>
          {history.length > 0 && (
            <section aria-label="历史搜索" className="max-w-5xl space-y-1.5">
              <h2 className="flex items-center gap-1.5 text-xs font-medium text-muted">
                <HistoryIcon className="h-3.5 w-3.5" aria-hidden="true" />
                历史搜索
              </h2>
              <ul className="grid gap-1.5" style={{ gridTemplateColumns: `repeat(${historyColumns}, minmax(0, 1fr))` }}>
                {history.slice(0, historyLimit).map(stock => (
                  <li key={stock.symbol} className="group relative min-w-0">
                    <button
                      type="button"
                      onClick={() => onSelect(stock.symbol, stock.name)}
                      aria-current={stock.symbol === symbol ? 'true' : undefined}
                      title={`${stock.name} ${stock.symbol}`}
                      className="flex w-full min-w-0 flex-col items-start gap-0.5 rounded-btn border border-border/60 bg-surface px-2.5 py-1.5 text-left transition-colors hover:border-accent/40 hover:bg-accent/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 aria-[current=true]:border-accent/40 aria-[current=true]:bg-accent/10"
                    >
                      <span className="max-w-full truncate text-xs font-medium text-foreground">{stock.name}</span>
                      <span className="font-mono text-[10px] leading-3 text-muted">{stock.symbol}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => removeSearch(stock.symbol)}
                      aria-label={`删除历史记录：${stock.name}`}
                      title="删除"
                      className="absolute bottom-0.5 right-1 grid h-6 w-6 place-items-center rounded text-muted transition-colors hover:bg-danger/15 hover:text-danger focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 [@media(hover:hover)]:pointer-events-none [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:pointer-events-auto [@media(hover:hover)]:group-hover:opacity-100 [@media(hover:hover)]:focus-visible:opacity-100"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>

        {/* 主体:左侧当前个股看板 + 右侧常驻历史报告 */}
        <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,1fr)_288px]">
          <div className="min-w-0 space-y-4">
            {!symbol ? (
              <EmptyState
                icon={LineChart}
                title="选择一只股票开始分析"
                hint="搜索代码或名称,查看日 K 与关键价位,并可让 AI 进行技术面 / 基本面 / 财务面 / 消息面四维综合分析。"
              />
            ) : (
              <>
                <StockAnalysisBoard symbol={symbol} />
                <ResearchScore key={'score-' + symbol} symbol={symbol} />
                <ResearchPanels key={symbol} symbol={symbol} />
              </>
            )}
          </div>
          <HistorySidebar />
        </div>
      </div>

      {/* 二次确认:已有历史报告 */}
      {confirmReport && (
        <ConfirmModal
          report={confirmReport}
          onView={() => { openHistoryReport(confirmReport.id); setConfirmReport(null) }}
          onIncremental={async () => { setConfirmReport(null); await doAnalysis('incremental') }}
          onRedo={async () => { setConfirmReport(null); await doAnalysis('full') }}
          onClose={() => setConfirmReport(null)}
        />
      )}

      {/* 个股日 K 详情对话框(点击名称/代码打开) */}
      <StockPreviewDialog
        symbol={previewSymbol}
        name={previewSymbol === symbol ? name : undefined}
        triggerInfo={null}
        onClose={() => setPreviewSymbol(null)}
      />

      {showPriceAlerts && symbol && (
        <PriceAlertDialog
          key={symbol}
          symbol={symbol}
          name={name}
          onClose={() => setShowPriceAlerts(false)}
        />
      )}
    </>
  )
}

// ===== 分析看板:日 K + 关键价位 =====
const EMPTY_KLINE: KlineRow[] = []

function StockAnalysisBoard({ symbol }: { symbol: string }) {
  const [period, setPeriod] = useState<KlinePeriod>('daily')
  return <div className="space-y-2">
    <KlinePeriodControls value={period} onChange={setPeriod} />
    {period === 'daily' ? <DailyStockAnalysis symbol={symbol} /> : (
      <div className="overflow-hidden rounded-card border border-border/60 bg-surface/40">
        <PeriodicKlineChart symbol={symbol} period={period} height={480} customIndicators allowChan />
      </div>
    )}
  </div>
}

function DailyStockAnalysis({ symbol }: { symbol: string }) {
  const kline = useQuery({
    // QK 集中键 (start/end 空串 = 滚动最近窗口, 无日期边界)。收益: 键进集中
    // 管理, 且 useQuoteStream 的焦点股增量合并对无边界键生效 — 此前私拼 3 元
    // 键永远修补不到; 注意合并依赖 _focusSymbol (预览弹窗设置焦点), 看板单独
    // 打开时仍靠 60s staleTime 重拉, 与其他日K入口的键 (带真实日期) 不共享。
    queryKey: QK.kline(symbol, '', ''),
    queryFn: () => api.klineDaily(symbol),
    enabled: !!symbol,
    staleTime: 60_000,
    placeholderData: (prev: any, prevQuery: any) =>
      (prevQuery?.queryKey as readonly unknown[] | undefined)?.[1] === symbol ? prev : undefined,
  })

  const levelsQ = useQuery({
    queryKey: QK.stockLevels(symbol, 365),
    queryFn: () => api.stockAnalysisLevels(symbol, 365),
    enabled: !!symbol,
    staleTime: 60_000,
  })

  const rows = kline.data?.rows ?? EMPTY_KLINE
  const indicators = useChartIndicators(symbol, 'daily', rows, undefined, true)
  const repair = useDailyHistoryRetry()
  const retry = <button type="button" disabled={kline.isFetching || repair.isPending}
    onClick={() => repair.mutate({ symbol }, { onSuccess: () => { void levelsQ.refetch() } })}
    className="rounded-btn bg-elevated px-3 py-1.5 text-xs text-accent">{repair.isPending ? '获取中…' : '重新获取'}</button>

  if (kline.isLoading) {
    return <div className="flex items-center justify-center py-20"><Loader2 className="h-5 w-5 animate-spin text-muted" /></div>
  }

  if (kline.isError && rows.length === 0) {
    return (
      <div className="space-y-2 text-center"><EmptyState
        icon={AlertTriangle}
        title="日 K 数据加载失败"
        hint="请检查网络或数据源配置后重试。"
      />{retry}</div>
    )
  }

  if (rows.length === 0) {
    return <div className="space-y-2 text-center"><EmptyState icon={LineChart} title="暂无日 K 数据" />{retry}</div>
  }

  const levels = (levelsQ.data?.levels ?? {}) as Record<LevelType, PriceLevel[]>

  // 涨跌色:最后一根 K 线收 vs 前一根收(无前日则按开收判断)
  const last = rows[rows.length - 1]
  const prev = rows[rows.length - 2]
  const curClose = levelsQ.data?.close
  const isUp = prev ? (last.close >= prev.close) : (last.close >= last.open)

  return (
    <div className="rounded-card border border-border/60 bg-surface/40 overflow-hidden">
      <div className="px-4 py-3 border-b border-border/40">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <LineChart className="h-4 w-4 text-sky-600 dark:text-sky-400 shrink-0" />
            <span className="text-sm font-medium text-foreground">关键价位分析</span>
          </div>
          <div className="flex items-baseline gap-2 shrink-0">
            <span className="text-[10px] text-muted">{rows.length} 个交易日</span>
            <span className="text-[10px] text-muted/60">·</span>
            <span className="text-[10px] text-muted">当前价</span>
            <span className={`text-[16px] leading-6 font-mono font-bold ${isUp ? 'text-bull' : 'text-bear'}`}>
              {curClose?.toFixed(2) ?? '—'}
            </span>
          </div>
        </div>
      </div>
      <div className="p-3">
        {kline.data?.history_incomplete && <div className="mb-2 flex items-center gap-2 text-xs text-muted">部分交易日暂未补齐 {retry}</div>}
        <AnalysisKChart
          rows={rows}
          levels={levels}
          series={levelsQ.data?.series}
          seriesDates={levelsQ.data?.dates}
          defaultLevelTypes={['sr', 'pivot', 'keltner_s']}
          scopeKey={symbol}
          sharedIndicators={!!indicators.library.data}
          indicatorValues={indicators.result}
          indicatorControls={<ChartIndicatorControls symbol={symbol} view="daily" rows={rows} state={indicators} />}
          height={480}
        />
      </div>
    </div>
  )
}

// ===== 左侧常驻:历史报告侧栏(所有股票,按时间倒序平铺) =====
function HistorySidebar() {
  const { reports, loaded } = useHistoryReports()

  return (
    <aside className="self-start sticky top-0">
      <div className="rounded-card border border-border/60 bg-surface/40 overflow-hidden">
        <div className="px-3 py-2.5 border-b border-border/40 flex items-center gap-2">
          <HistoryIcon className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400 shrink-0" />
          <span className="text-xs font-medium text-foreground">历史报告</span>
          {loaded && reports.length > 0 && (
            <span className="ml-auto text-[10px] text-muted">{reports.length}</span>
          )}
        </div>

        {!loaded ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="h-4 w-4 animate-spin text-muted" />
          </div>
        ) : reports.length === 0 ? (
          <div className="px-3 py-10 text-center">
            <p className="text-xs text-muted">还没有任何个股分析报告</p>
            <p className="text-[10px] text-muted/60 mt-1">选一只股票,点「AI 个股分析」生成</p>
          </div>
        ) : (
          <div className="max-h-[calc(100vh-220px)] overflow-y-auto p-2 space-y-1.5">
            {reports.map(r => (
              <div
                key={r.id}
                className="group rounded-lg border border-border/40 bg-elevated/20 p-2.5 hover:border-border hover:bg-elevated/40 transition-colors"
              >
                <div className="flex items-center justify-between gap-2">
                  <button
                    onClick={() => openHistoryReport(r.id)}
                    className="flex-1 text-left min-w-0"
                  >
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="text-xs font-medium text-foreground truncate">{r.name || r.symbol}</span>
                      <span className="text-[10px] font-mono text-muted shrink-0">{r.symbol}</span>
                      {r.analysis_mode === 'incremental' && (
                        <span className="shrink-0 rounded border border-sky-500/35 bg-sky-500/10 px-1 py-0 text-[9px] text-sky-700 dark:text-sky-300">
                          增量
                        </span>
                      )}
                      {r.state_tag && (
                        <span className="shrink-0 rounded border border-border/60 bg-elevated px-1 py-0 text-[9px] text-secondary">
                          {r.state_tag}
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 text-[10px] text-muted">
                      <span>{fmtRelative(r.created_at)}</span>
                      {r.close != null && <span className="font-mono">价 {r.close.toFixed(2)}</span>}
                      {r.focus && <span className="text-sky-700/80 dark:text-sky-300/70 truncate">关注: {r.focus}</span>}
                    </div>
                    {r.summary && (
                      <div className="mt-1 text-[11px] text-muted truncate">{r.summary}</div>
                    )}
                  </button>
                  <button
                    onClick={() => { deleteReport(r.id); toast('已删除', 'success') }}
                    className="shrink-0 text-[10px] text-muted/60 hover:text-danger transition-colors px-1 py-0.5 opacity-0 group-hover:opacity-100"
                    title="删除"
                  >
                    删除
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  )
}

// ===== 二次确认弹窗 =====
function ConfirmModal({ report, onView, onIncremental, onRedo, onClose }: {
  report: { id: string; created_at: string; focus: string }
  onView: () => void
  onIncremental: () => void
  onRedo: () => void
  onClose: () => void
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4" onClick={onClose}>
      <div
        className="w-full max-w-sm bg-surface border border-border rounded-dialog p-5 shadow-2xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center gap-2 mb-2">
          <HistoryIcon className="h-4 w-4 text-sky-600 dark:text-sky-400" />
          <span className="text-sm font-medium text-foreground">该个股已有分析报告</span>
        </div>
        <p className="text-xs text-secondary leading-relaxed mb-1">
          最近一次报告生成于 <span className="text-foreground">{fmtRelative(report.created_at)}</span>。
        </p>
        {report.focus && <p className="text-xs text-muted mb-1">关注点: {report.focus}</p>}
        <p className="text-xs text-muted mb-4">可直接查看并追问历史报告，或基于上次结论做增量连续分析。</p>
        <div className="flex flex-wrap gap-2">
          <button onClick={onView}
            className="flex-1 min-w-[84px] h-8 rounded-lg bg-elevated border border-border text-xs text-secondary hover:text-foreground transition-colors">
            查看/追问
          </button>
          <button onClick={onIncremental}
            className="flex-1 min-w-[96px] h-8 rounded-lg bg-gradient-to-r from-sky-500/20 to-blue-500/15 border border-sky-500/35 text-xs text-sky-700 dark:text-sky-300 hover:from-sky-500/30 transition-all">
            增量分析
          </button>
          <button onClick={onRedo}
            className="h-8 px-3 rounded-lg bg-elevated/60 border border-border/70 text-xs text-muted hover:text-foreground transition-colors">
            全量重跑
          </button>
        </div>
      </div>
    </div>
  )
}

function fmtRelative(iso: string): string {
  try {
    const t = new Date(iso).getTime()
    const diff = Date.now() - t
    if (diff < 60_000) return '刚刚'
    if (diff < 3600_000) return `${Math.floor(diff / 60_000)} 分钟前`
    if (diff < 86400_000) return `${Math.floor(diff / 3600_000)} 小时前`
    if (diff < 7 * 86400_000) return `${Math.floor(diff / 86400_000)} 天前`
    return new Date(iso).toLocaleDateString('zh-CN')
  } catch { return iso }
}
