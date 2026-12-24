import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { motion } from 'framer-motion'
import { ArrowUpRight, Check, Database, Gauge, GripVertical, Info, Loader2, Play, RefreshCw, RotateCcw, Timer } from 'lucide-react'
import { DatePicker } from '@/components/DatePicker'
import { api, type AlertEvent, type DataStatus } from '@/lib/api'
import { getFrontendExtensionRoutes } from '@/extensions/registry'
import { QK } from '@/lib/queryKeys'
import { DimensionMembersDialog, type DimensionMembersTarget } from '@/components/DimensionMembersDialog'
import { useDataStatus, useCapabilityMatrix, usePreferences } from '@/lib/useSharedQueries'
import { preparationInterval } from '@/lib/refreshPolicy'
import { StockPreviewDialog } from '@/components/StockPreviewDialog'
import type { NavItem } from '@/lib/listNav'
import { useAdjFactorSyncGate } from '@/components/AdjFactorSyncGate'
import { STAGE_LABELS } from '@/components/data/ActiveJobCard'
import { DataPreparationProgress } from '@/components/data/DataPreparationProgress'
import { scoreColor, quoteAge } from '@/components/dashboard/shared'
import { DashboardGrid } from '@/components/dashboard/DashboardGrid'
import { AddWidgetPanel } from '@/components/dashboard/AddWidgetPanel'
import { useDashboardLayout } from '@/components/dashboard/useDashboardLayout'
import { getDefaultDashboardLayout, widgetDef, type DashboardPreviewSource, type WidgetCtx } from '@/components/dashboard/registry'
import { cloneItems, GRID_COLS, type WidgetType } from '@/components/dashboard/layout'

/** 兼容旧后端的预热标志; 同步/自动修复也会使统计暂不可用。 */
export function isDataStatusPending(ds?: DataStatus): boolean {
  return ds?.stats_pending === true || ds?.indicators_ready === false
}

/** 无本地数据判定: enriched/daily 交易日均为 0 才算无数据。
 *  预热/同步/修复期间的 null 是未知态, 必须等真实统计就绪再判。 */
export function resolveHasNoData(ds?: DataStatus): boolean {
  if (!ds) return false
  if (isDataStatusPending(ds)) return false
  return (ds.enriched?.trading_days ?? 0) === 0 && (ds.daily?.trading_days ?? 0) === 0
}

export function Dashboard() {
  const qc = useQueryClient()
  const extensionPaths = useMemo(() => new Set<string>(getFrontendExtensionRoutes().map(route => route.path)), [])
  const [selectedDate, setSelectedDate] = useState<string | undefined>()
  const [manualFetching, setManualFetching] = useState(false)
  const [previewStock, setPreviewStock] = useState<{
    symbol: string
    name?: string
    alert?: AlertEvent
    /** 打开来源榜: 仅高亮来源榜的行 */
    source?: DashboardPreviewSource
    /** 切股导航列表 (来自来源榜) */
    navList?: NavItem[]
  } | null>(null)
  // 板块成分股弹窗 (概念/行业热度卡片行点击)
  const [dimensionTarget, setDimensionTarget] = useState<DimensionMembersTarget | null>(null)
  // 自定义网格布局(持久化 hook: 后端偏好加载 + 本地改动防抖落盘);
  // 注意必须在早退 return 之前 — Hooks 顺序不可随数据加载状态变化。
  const { items: dashItems, setItems: setDashItems } = useDashboardLayout()
  // 布局编辑态: 入口与控制组(添加组件/恢复默认/完成)在头部「重载」右侧
  const [dashEditing, setDashEditing] = useState(false)
  const placedTypes = useMemo(() => new Set(dashItems.map(it => it.t)), [dashItems])
  const resetDashLayout = useCallback(() => {
    setDashItems(cloneItems(getDefaultDashboardLayout()))
  }, [setDashItems])
  /** 追加组件: 放到当前布局最底部; ext-link 用唯一 id 支持多实例 */
  const addDashWidget = useCallback((t: WidgetType, props?: Record<string, string>) => {
    const def = widgetDef(t)
    if (!def) return
    // 内置组件单实例: 已存在则忽略
    if (t !== 'ext-link' && dashItems.some(it => it.t === t)) return
    const maxY = dashItems.reduce((m, it) => Math.max(m, it.y + it.h), 0)
    const id = t === 'ext-link' ? `ext-link-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}` : t
    setDashItems([...dashItems, { i: id, t, x: 0, y: maxY, w: Math.min(def.defW, GRID_COLS), h: def.defH, p: props }])
  }, [dashItems, setDashItems])
  // 统计暂不可用时持续重查, 同步/自动修复结束后恢复真实统计并停止轮询。
  const dataStatus = useDataStatus({
    staleTime: 60_000,
    refetchInterval: (q: any) => (isDataStatusPending(q.state.data) ? 5_000 : false),
  })
  const overview = useQuery({
    queryKey: QK.overviewMarket(selectedDate),
    queryFn: () => api.overviewMarket(selectedDate),
    staleTime: 5_000,
  })
  const overviewPreparation = useQuery({
    queryKey: QK.overviewPrepare(selectedDate),
    queryFn: () => api.overviewPrepare(selectedDate),
    staleTime: 60_000,
    refetchInterval: q => {
      const status = q.state.data?.status
      if (status === 'ready') return false
      return preparationInterval(status) || (q.state.status === 'error' ? 30_000 : false)
    },
    retry: false,
  })
  const snapshot = overview.data
  const needsPublicRankings = !selectedDate && !!snapshot &&
    (!snapshot.turnover_leaders.length || !snapshot.active_leaders.length)
  const publicRankings = useQuery({
    queryKey: QK.overviewPublicRankings,
    queryFn: api.overviewPublicRankings,
    enabled: needsPublicRankings,
    staleTime: 45_000,
    refetchInterval: needsPublicRankings ? 60_000 : false,
    retry: false,
  })
  const fallback = needsPublicRankings ? publicRankings.data : undefined
  const data = snapshot && fallback ? {
    ...snapshot,
    turnover_leaders: snapshot.turnover_leaders.length ? snapshot.turnover_leaders : fallback.turnover_leaders,
    active_leaders: snapshot.active_leaders.length ? snapshot.active_leaders : fallback.active_leaders,
  } : snapshot
  const matrix = useCapabilityMatrix()
  const hasDepth = matrix.data?.capabilities.find(cap => cap.id === 'depth5')?.usable === true
  const sealedReady = !!data?.limit?.sealed_ready
  const isSealedDegrade = !sealedReady
  // 空态引导文案按当前数据源分流: TickFlow 源提"免费服务器", 其他源提"当前数据源",
  // 弱化与默认 TickFlow 的隐式绑定 (None 档/免费 Key 等 TickFlow 概念仅在其被选中时出现)
  const prefs = usePreferences()
  const dataSourceList = useQuery({
    queryKey: QK.dataSources,
    queryFn: api.dataSources,
    staleTime: 60_000,
  })
  const activeProvider = prefs.data?.daily_data_provider || 'public_cn'
  const isTickflowProvider = activeProvider === 'tickflow'
  const providerLabel = [
    ...(dataSourceList.data?.builtin ?? []),
    ...(dataSourceList.data?.plugins ?? []),
    ...(dataSourceList.data?.custom ?? []),
  ].find(s => s.name === activeProvider)?.display_name
    ?.replace(/（.*?）|\(.*?\)/g, '').trim() || activeProvider
  // 无本地数据(enriched/daily 都没有)→ 常驻引导卡片
  // 注: 后端 status 的 rows 为性能刻意返回 0, 用 trading_days 判断是否有数据;
  // 统计暂不可用时不算无数据 (见 resolveHasNoData)
  const ds = dataStatus.data
  const hasNoData = resolveHasNoData(ds)

  // ===== 盘后管道触发(看板内一键获取数据) =====
  const [fetchJobId, setFetchJobId] = useState<string | null>(null)
  const fetchStatus = useQuery({
    queryKey: QK.pipelineJob(fetchJobId ?? ''),
    queryFn: () => api.pipelineJob(fetchJobId!),
    enabled: !!fetchJobId,
    refetchInterval: (q: any) => {
      const j = q.state.data
      return j && (j.status === 'succeeded' || j.status === 'failed') ? false : 1_000
    },
  })
  const startFetch = useMutation({
    mutationFn: api.pipelineRun,
    onSuccess: ({ job_id }) => setFetchJobId(job_id),
  })
  const isFetching = startFetch.isPending
    || fetchStatus.data?.status === 'running'
    || fetchStatus.data?.status === 'pending'
  const fetchFailed = fetchStatus.data?.status === 'failed'
  const fetchSucceeded = fetchStatus.data?.status === 'succeeded'

  const adjGate = useAdjFactorSyncGate()
  useEffect(() => {
    if (overviewPreparation.data?.status === 'ready') {
      void qc.invalidateQueries({ queryKey: QK.overviewMarket(selectedDate) })
    }
  }, [overviewPreparation.data?.status, selectedDate, qc])

  // 同步完成后刷新看板数据
  useEffect(() => {
    if (fetchSucceeded) {
      qc.invalidateQueries({ queryKey: QK.dataStatus })
      qc.invalidateQueries({ queryKey: QK.overviewMarket(undefined) })
    }
  }, [fetchSucceeded, qc])

  // 组件重新挂载时(从其他页面切回)恢复正在运行的同步任务进度。
  // 原因: fetchJobId 是组件内状态, 切走页面时组件卸载、状态丢失, 切回后进度卡片消失。
  // 修复: 挂载时若无本地数据且未跟踪任何 job, 查一次后端是否有 active job, 有则接管。
  const resumeTriedRef = useRef(false)
  useEffect(() => {
    if (resumeTriedRef.current) return
    if (!hasNoData) return
    if (fetchJobId) return
    resumeTriedRef.current = true
    api.pipelineJobs(1).then(({ active_id }) => {
      if (active_id) setFetchJobId(active_id)
    }).catch(() => { /* 查询失败不阻塞, 用户仍可手动点击获取 */ })
  }, [hasNoData, fetchJobId])

  // 手动刷新: 先重建后端 Polars 缓存(解决跨天残留), 再重新拉看板数据
  const handleRefresh = () => {
    setManualFetching(true)
    if (needsPublicRankings) void publicRankings.refetch()
    api.refreshCache()
      .then(() => qc.invalidateQueries({ queryKey: ['overview-market'] }))
      .finally(() => {
        overview.refetch().finally(() => setManualFetching(false))
      })
  }

  if (overview.isLoading && !data) {
    return (
      <div className="flex h-full items-center justify-center bg-base">
        <div className="flex items-center gap-2 text-sm text-muted">
          <Loader2 className="h-4 w-4 animate-spin" /> 加载市场看板…
        </div>
      </div>
    )
  }

  if (!data) {
    return (
      <div className="flex h-full items-center justify-center bg-base p-6">
        <div className="rounded-card border border-border bg-surface p-6 text-center">
          <div className="text-sm text-danger">看板加载失败</div>
          <button onClick={() => overview.refetch()} className="mt-3 rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white">重试</button>
        </div>
      </div>
    )
  }

  const score = data.emotion?.score ?? 50
  const latestDate = dataStatus.data?.enriched?.latest_date ?? null
  const currentDate = selectedDate ?? data.as_of ?? ''
  const quoteRunning = !selectedDate && data.quote_status?.running && !data.quote_status.paused
    && data.quote_status.is_trading_hours === true && data.quote_status.mode === 'full_market'
  // 实时模式: none / watchlist / full_market。
  // watchlist 模式仅自选 ≤5 只实时, 看板呈现的大盘数据实为盘后快照, 需提示避免误读。
  const quoteMode = data.quote_status?.mode as ('none' | 'watchlist' | 'full_market') | undefined

  // 网格组件渲染上下文: 数据切片 + 交互回调统一由页面层供给
  const widgetCtx: WidgetCtx = {
    data,
    asOf: selectedDate,
    score,
    hasDepth,
    sealedReady,
    isSealedDegrade,
    hasExtensionRoute: path => extensionPaths.has(path),
    activeSymbol: source => (previewStock?.source === source ? previewStock.symbol : undefined),
    openStock: (source, symbol, name, navList) =>
      setPreviewStock({ symbol, name, navList, source }),
    openDimension: setDimensionTarget,
    openAlert: (event, navList) => {
      if (event.symbol) setPreviewStock({ symbol: event.symbol, name: event.name ?? undefined, alert: event, source: 'alert', navList })
    },
  }

  return (
    <div className="min-h-full bg-base p-1.5">
      {/* 无本地数据常驻引导卡片 —— 一键触发盘后管道获取数据(无 Key 也可) */}
      {hasNoData && (
        <FetchDataCard
          isFetching={isFetching}
          isStarting={startFetch.isPending}
          fetchFailed={fetchFailed}
          stage={fetchStatus.data?.stage}
          fetchPct={fetchStatus.data?.progress}
          onStart={() => adjGate.guard(() => startFetch.mutate())}
          isTickflowProvider={isTickflowProvider}
          providerLabel={providerLabel}
        />
      )}
      {(overviewPreparation.data?.status === 'loading' || overviewPreparation.data?.status === 'retrying') && (
        <DataPreparationProgress
          compact
          className="mb-1.5"
          status={overviewPreparation.data.status}
          label="正在后台准备核心指数行情"
          retryingLabel="部分指数行情待补齐，后台会自动重试"
          progress={overviewPreparation.data.progress}
        />
      )}
      {/* 无除权因子能力时的同步前置确认 */}
      {adjGate.dialog}
      <div className="relative mb-1.5 max-md:ml-14 flex flex-wrap items-center justify-between gap-2 overflow-hidden rounded-card border border-border bg-gradient-to-r from-surface/90 to-surface/70 px-3 py-1.5 shadow-[0_1px_3px_hsl(var(--border)/0.4)] backdrop-blur-sm">
        <div className="pointer-events-none absolute left-0 top-0 h-full w-1 bg-gradient-to-b from-accent to-accent/20" aria-hidden />
        <div className="flex items-center gap-2">
          <Gauge className="h-4 w-4 text-accent" />
          <h1 className="text-[16px] leading-6 font-semibold text-foreground">市场看板</h1>
          <span
            className="rounded-full border px-2 py-0.5 text-[10px] font-medium"
            style={{
              color: scoreColor(score),
              borderColor: `${scoreColor(score)}40`,
              background: `${scoreColor(score)}14`,
            }}
          >
            {data.emotion.label} · {score}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
          <span>{selectedDate ? '历史回看' : '行情日'}</span>
          {selectedDate && <button className="text-accent" onClick={() => setSelectedDate(undefined)}>回到最新</button>}
          {selectedDate && selectedDate !== data.as_of && <span className="text-warning">实际行情 {data.as_of ?? '时间未知'}</span>}
          {currentDate ? (
            <DatePicker
              value={currentDate}
              onChange={setSelectedDate}
              min={dataStatus.data?.enriched?.earliest_date ?? undefined}
              max={latestDate ?? undefined}
              className="w-32"
            />
          ) : (
            <span className="font-mono text-secondary">时间未知</span>
          )}
          <span className="flex items-center gap-1"><Timer className="h-3 w-3" />{quoteAge(data.quote_status?.quote_age_ms)}</span>
          <span className={quoteRunning ? 'text-accent' : 'text-warning'}>{quoteRunning ? '实时' : data.quote_status?.paused ? '同步暂停' : '非实时'}</span>
          <button
            onClick={handleRefresh}
            disabled={manualFetching}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground disabled:opacity-50"
          >
            <RefreshCw className={`h-3 w-3 ${manualFetching ? 'animate-spin' : ''}`} />重载
          </button>
          {!dashEditing ? (
            <button
              onClick={() => setDashEditing(true)}
              title="拖拽调整组件位置与宽高"
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground hover:border-accent/40"
            >
              <GripVertical className="h-3 w-3" />自定义布局
            </button>
          ) : (
            <>
              <AddWidgetPanel placedTypes={placedTypes} onAdd={addDashWidget} />
              <button
                onClick={resetDashLayout}
                className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground"
              >
                <RotateCcw className="h-3 w-3" />恢复默认
              </button>
              <button
                onClick={() => setDashEditing(false)}
                className="inline-flex items-center gap-1 rounded-btn bg-accent px-2.5 py-1 text-[11px] font-medium text-white transition-colors hover:bg-accent/90"
              >
                <Check className="h-3 w-3" />完成
              </button>
            </>
          )}
        </div>
      </div>

      {/* 自选实时模式提示: 大盘看板为盘后数据, 仅自选实时。避免用户误读为全市场实时。 */}
      {quoteMode === 'watchlist' && (
        <div className="mb-1.5 flex items-start gap-2 rounded-card border border-amber-500/30 bg-amber-500/8 px-3 py-1.5 text-[11px] leading-relaxed">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
          <div className="min-w-0 flex-1 text-secondary">
            当前为「自选实时」模式,看板展示的大盘数据为<strong className="text-foreground">盘后快照</strong>(最新有数据日),并非盘中实时;
            仅自选({data.quote_status?.watchlist_symbol_count ?? 0} 只)支持实时监控。
            <span className="ml-1 text-accent">全市场实时依赖数据源支持</span>
          </div>
        </div>
      )}

      <DashboardGrid ctx={widgetCtx} items={dashItems} onItemsChange={setDashItems} editing={dashEditing} />

      <StockPreviewDialog
        symbol={previewStock?.symbol ?? null}
        name={previewStock?.name}
        triggerInfo={previewStock?.alert ? {
          price: previewStock.alert.price ?? null,
          changePct: previewStock.alert.change_pct ?? null,
          ts: previewStock.alert.ts,
          signals: previewStock.alert.signals,
          message: previewStock.alert.message,
        } : null}
        navList={previewStock?.navList}
        onNavigate={(sym, n) => setPreviewStock(prev => prev ? { ...prev, symbol: sym, name: n, alert: undefined } : prev)}
        onClose={() => setPreviewStock(null)}
      />
      <DimensionMembersDialog
        target={dimensionTarget}
        onClose={() => setDimensionTarget(null)}
        onStockClick={(symbol, name, navList) => {
          setDimensionTarget(null)
          setPreviewStock({ symbol, name, navList })
        }}
      />
    </div>
  )
}

// ===== 无数据常驻引导卡片: 一键触发盘后管道获取行情数据(无 Key 也可) =====
function FetchDataCard({
  isFetching, isStarting, fetchFailed, stage, fetchPct, onStart,
  isTickflowProvider, providerLabel,
}: {
  isFetching: boolean
  isStarting: boolean
  fetchFailed: boolean
  stage?: string
  fetchPct?: number
  onStart: () => void
  isTickflowProvider: boolean
  providerLabel: string
}) {
  const stageText = stage ? (STAGE_LABELS[stage] ?? stage) : '正在同步行情数据…'
  return (
    <div className="mb-3 rounded-card border border-border bg-surface/85 p-3.5">
      <div className="flex items-start gap-3">
        <div className="rounded-lg bg-accent/10 p-2 shrink-0">
          <Database className="h-4 w-4 text-accent" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium text-foreground">当前暂无数据</div>
          <p className="mt-1 text-xs text-secondary leading-relaxed">
            首次使用需获取行情数据后才能查看看板。{isTickflowProvider
              ? '可通过 TickFlow 免费服务器拉取近 1 年全 A 股日K'
              : `将从当前数据源「${providerLabel}」拉取近 1 年全 A 股日K`}(约 5500 只),预计 1-3 分钟,期间可继续浏览其他页面。
          </p>
          <p className="mt-1 text-[11px] text-warning/80 leading-relaxed">
            ⓘ 获取数据后即可进行策略定制、回测验证、策略扫描等本地分析功能。
          </p>
          <p className="mt-1 text-[11px] text-muted leading-relaxed">
            💡 配置 fuyao(同花顺 REST) Key 可解锁财务四表 / 龙虎榜 / 盘前风向标 / 竞价异动:
            <Link to="/settings?tab=data-sources" className="text-accent hover:text-accent/80 transition-colors">前往设置 →</Link>
          </p>

          {isFetching ? (
            <div className="mt-3">
              <div className="flex items-center justify-between text-[11px] text-muted mb-1.5">
                <span className="inline-flex items-center gap-1.5">
                  <Loader2 className="h-3 w-3 animate-spin" />
                  {isStarting ? '正在启动同步任务…' : stageText}
                </span>
                <span className="font-mono tabular">
                  {typeof fetchPct === 'number' ? `${Math.round(fetchPct)}%` : ''}
                </span>
              </div>
              <div className="h-1.5 rounded-full bg-elevated overflow-hidden">
                <motion.div
                  className="h-full bg-accent"
                  initial={{ width: 0 }}
                  animate={{ width: `${Math.max(2, Math.min(100, fetchPct ?? 0))}%` }}
                  transition={{ duration: 0.4, ease: 'easeOut' }}
                />
              </div>
            </div>
          ) : fetchFailed ? (
            <div className="mt-3 flex items-center gap-2">
              <span className="text-xs text-danger">同步失败,请重试</span>
              <button
                onClick={onStart}
                className="inline-flex items-center gap-1.5 px-3 h-8 rounded-btn bg-accent text-white text-xs font-medium hover:bg-accent/90 transition-colors"
              >
                <Play className="h-3.5 w-3.5" />重新获取
              </button>
            </div>
          ) : (
            <div className="mt-3 flex items-center gap-3">
              <button
                onClick={onStart}
                className="inline-flex items-center gap-1.5 px-4 h-8 rounded-btn bg-accent text-white text-xs font-medium hover:bg-accent/90 transition-colors"
              >
                <Play className="h-3.5 w-3.5" />立即获取数据
              </button>
              <Link
                to="/data"
                className="inline-flex items-center gap-0.5 text-xs text-secondary hover:text-accent transition-colors"
              >
                前往数据页
                <ArrowUpRight className="h-3 w-3 self-center" />
              </Link>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
