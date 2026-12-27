import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  ArrowUpRight,
  BookOpenCheck,
  Flame,
  Gauge,
  RefreshCw,
  Sunrise,
  Wallet,
} from 'lucide-react'
import {
  api,
  type CockpitActionItem,
  type CockpitHoldingItem,
  type CockpitSession,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPct, priceColorClass } from '@/lib/format'
import type { NavItem } from '@/lib/listNav'
import { PageHeader } from '@/components/PageHeader'
import { StockPreviewDialog } from '@/components/StockPreviewDialog'
import type { PreviewView } from '@/components/StockPreviewDialogContent'
import { toast } from '@/components/Toast'
import { AuctionScanCard } from '@/custom/auction-scan/AuctionScanCard'
import { quantWatchApi } from '@/custom/quant-watch/api'
import {
  ActionQueueStrip,
  AlertsCard,
  ClosedTodayCard,
  EventsAndGuardianCard,
  HoldingsRiskCard,
  MarketPulseStrip,
  PlansCard,
  QuantWatchCard,
  SessionChecklistBar,
  TailResonanceCard,
  type ResonanceCandidate,
  type ScreenerHighlightStrategy,
} from './components/CockpitCards'
import {
  AccountCashModal,
  QuickCloseModal,
  QuickStopModal,
} from './components/CockpitModals'

const SESSIONS: Array<{ id: CockpitSession; label: string; hint: string }> = [
  { id: 'pre_open', label: '盘前定调', hint: '08:30–09:15' },
  { id: 'auction', label: '集合竞价', hint: '09:15–09:30' },
  { id: 'intraday', label: '盘中风控', hint: '09:30–14:30' },
  { id: 'tail', label: '尾盘决策', hint: '14:30–15:05' },
  { id: 'post_close', label: '盘后复盘', hint: '15:05+' },
]

export function CockpitPage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [manualSession, setManualSession] = useState<CockpitSession | undefined>(undefined)
  const [previewState, setPreviewState] = useState<{
    symbol: string
    name?: string
    initialView?: PreviewView
    navList?: NavItem[]
  } | null>(null)
  const [stopModalLot, setStopModalLot] = useState<CockpitHoldingItem | null>(null)
  const [closeModalLot, setCloseModalLot] = useState<CockpitHoldingItem | null>(null)
  const [cashModalOpen, setCashModalOpen] = useState(false)

  const openStock = (symbol: string, name?: string, navList?: NavItem[]) => {
    setPreviewState({ symbol, name, initialView: 'daily', navList })
  }
  const openRiskCheck = (symbol: string, name?: string) => {
    setPreviewState({ symbol, name, initialView: 'extension:pre-trade-risk' })
  }

  const query = useQuery({
    queryKey: QK.cockpitSnapshot(manualSession),
    queryFn: () => api.cockpitSnapshot(manualSession),
    staleTime: 15_000,
    placeholderData: keepPreviousData,
  })
  const snap = query.data
  const activeSession = manualSession ?? snap?.auto_session ?? 'pre_open'

  // 按时段按需加载对应最核心工作台数据，全部复用全局 QK 查询键避免重复请求
  const regimePhasesQuery = useQuery({
    queryKey: QK.regimePhases(),
    queryFn: () => api.regimePhases(),
    enabled: activeSession === 'pre_open',
    staleTime: 60_000,
  })
  const ladderQuery = useQuery({
    queryKey: [...QK.limitLadder(undefined), undefined, 'up'],
    queryFn: () => api.limitLadder(undefined, undefined, 'up'),
    enabled: activeSession === 'auction',
    staleTime: 60_000,
  })
  const abnormalQuery = useQuery({
    queryKey: QK.abnormalIntraday(60),
    queryFn: () => api.abnormalIntraday(60),
    enabled: activeSession === 'intraday',
    staleTime: 30_000,
  })
  const quantWatchQuery = useQuery({
    queryKey: QK.quantWatchSnapshot('personal', ''),
    queryFn: () => quantWatchApi.snapshot('personal', [], false),
    enabled: activeSession === 'intraday' || activeSession === 'tail',
    staleTime: 30_000,
    retry: false,
  })
  const screenerQuery = useQuery({
    queryKey: QK.screenerCached(),
    queryFn: () => api.screenerCached(),
    enabled: activeSession === 'tail',
    staleTime: 60_000,
  })
  const strategiesQuery = useQuery({
    queryKey: QK.screenerStrategies(undefined, 'all'),
    queryFn: () => api.screenerStrategies(undefined, 'all'),
    enabled: activeSession === 'tail',
    staleTime: 5 * 60_000,
  })
  const closingQuery = useQuery({
    queryKey: QK.researchClosingSession(),
    queryFn: () => api.researchClosingSession(),
    enabled: activeSession === 'tail',
    staleTime: 60_000,
    retry: false,
  })
  const recapQuery = useQuery({
    queryKey: QK.reviewReports,
    queryFn: () => api.reviewReportsList(),
    enabled: activeSession === 'post_close',
    staleTime: 60_000,
  })

  const toMonitor = useMutation({
    mutationFn: ({ planDate, planId }: { planDate: string; planId: string }) =>
      api.journalPlanToMonitor(planDate, planId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cockpit-snapshot'] })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      toast('已生成盘中监控规则', 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const handleAction = (item: CockpitActionItem) => {
    if (item.action_kind === 'edit_stop' && item.target_lot_id) {
      const lot = snap?.holdings.items.find(h => h.id === item.target_lot_id)
      if (lot) { setStopModalLot(lot); return }
    }
    if (item.action_kind === 'close_lot' && item.target_lot_id) {
      const lot = snap?.holdings.items.find(h => h.id === item.target_lot_id)
      if (lot) { setCloseModalLot(lot); return }
    }
    if (item.action_kind === 'open_cash') {
      setCashModalOpen(true)
      return
    }
    if (item.action_kind === 'open_stock' && item.target_symbol) {
      openStock(item.target_symbol)
      return
    }
    if (item.action_kind === 'scroll_events') {
      document.getElementById('cockpit-events-section')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return
    }
    if (item.action_kind === 'scroll_plans') {
      document.getElementById('cockpit-plans-section')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return
    }
    if (item.action_kind === 'navigate' && item.target_route) {
      navigate(item.target_route)
    }
  }

  const quickLinks =
    activeSession === 'auction'
      ? [
          { label: '早盘集合竞价', to: '/research/morning-auction' },
          { label: '连板梯队', to: '/limit-ladder' },
          { label: '异动监控', to: '/abnormal' },
        ]
      : activeSession === 'intraday'
        ? [
            { label: '量化盯盘', to: '/quant-watch' },
            { label: '异动监控', to: '/abnormal' },
            { label: '监控中心', to: '/monitor' },
          ]
        : activeSession === 'tail'
          ? [
              { label: '策略选股', to: '/screener' },
              { label: '尾盘行为', to: '/research/closing-behavior' },
              { label: '持仓提醒', to: '/lots' },
            ]
          : activeSession === 'post_close'
            ? [
                { label: '导入交割单', to: '/lots' },
                { label: '写今日复盘', to: '/journal' },
                { label: 'AI 大盘复盘', to: '/review' },
              ]
            : [
                { label: '市场环境', to: '/regime' },
                { label: '策略选股', to: '/screener' },
                { label: '事件日历', to: '/event-calendar' },
              ]

  const { screenerHighlights, resonanceCandidates } = useMemo(() => {
    const metaMap = new Map((strategiesQuery.data?.presets ?? []).map(p => [p.id, p]))
    const raw = screenerQuery.data?.results ?? {}
    const mapped: ScreenerHighlightStrategy[] = Object.entries(raw)
      .map(([id, item]) => {
        const meta = metaMap.get(id)
        return {
          id,
          name: meta?.name || id,
          regimeLabel: meta?.regime_label ?? null,
          archived: Boolean(meta?.library?.archived),
          count: item?.total ?? item?.rows?.length ?? 0,
          rows: (item?.rows ?? []).slice(0, 5),
        }
      })
      .filter(s => s.count > 0)

    const activeOnly = mapped.filter(s => !s.archived)
    const chosen = activeOnly.length > 0 ? activeOnly : mapped
    const bySymbol = new Map<string, ResonanceCandidate>()
    for (const s of chosen) {
      const fullRows = raw[s.id]?.rows ?? []
      for (const r of fullRows as Array<{ symbol?: string; name?: string }>) {
        if (!r?.symbol) continue
        let entry = bySymbol.get(r.symbol)
        if (!entry) {
          entry = { symbol: r.symbol, name: r.name || r.symbol, strategies: [] }
          bySymbol.set(r.symbol, entry)
        }
        if (!entry.strategies.some(x => x.id === s.id)) {
          entry.strategies.push({ id: s.id, name: s.name, regimeLabel: s.regimeLabel })
        }
      }
    }
    const res = Array.from(bySymbol.values())
      .filter(c => c.strategies.length >= 2)
      .sort((a, b) => b.strategies.length - a.strategies.length)

    return {
      screenerHighlights: chosen.sort((a, b) => b.count - a.count).slice(0, 8),
      resonanceCandidates: res,
    }
  }, [screenerQuery.data, strategiesQuery.data])

  const accountNames = useMemo(() => {
    return Array.from(new Set((snap?.holdings.items ?? []).map(h => h.account || '默认账户')))
  }, [snap?.holdings.items])

  const linkedPlanCount = useMemo(
    () => (snap?.active_plans.items ?? []).filter(p => Boolean(p.linked_rule_id)).length,
    [snap?.active_plans.items],
  )
  const triggeredPlanCount = useMemo(
    () => (snap?.active_plans.items ?? []).filter(p => Boolean(p.triggered_now)).length,
    [snap?.active_plans.items],
  )

  const capPct = snap?.market_regime.suggested_cap_pct ?? null
  const posPct = snap?.holdings.position_pct ?? null
  const posRatio = capPct && posPct != null ? Math.min(100, Math.round((posPct / Math.max(capPct, 1)) * 100)) : 0

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="今日作战室"
        subtitle={
          snap
            ? `北京时间 ${snap.beijing_time}${snap.is_trading_day === false ? ' · 非交易日' : ''} · 当前自动时段「${SESSIONS.find(s => s.id === snap.auto_session)?.label ?? ''}」`
            : '按交易时间线直接执行各时段核心决策'
        }
        right={
          <div className="flex items-center gap-2">
            {quickLinks.map(lk => (
              <Link
                key={lk.to}
                to={lk.to}
                className="hidden sm:inline-flex h-7 items-center gap-1 rounded-btn border border-border bg-base px-2.5 text-[11px] text-secondary hover:border-accent/40 hover:text-accent"
              >
                {lk.label}
                <ArrowUpRight className="h-3 w-3" />
              </Link>
            ))}
            <button
              type="button"
              onClick={() => setCashModalOpen(true)}
              className="inline-flex h-7 items-center gap-1 rounded-btn border border-border bg-base px-2.5 text-[11px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
            >
              <Wallet className="h-3 w-3" />
              现金
            </button>
            <button
              type="button"
              onClick={() => void query.refetch()}
              className="inline-flex h-7 items-center gap-1 rounded-btn border border-border bg-surface px-2.5 text-[11px] text-secondary hover:text-foreground cursor-pointer"
            >
              <RefreshCw className={cn('h-3 w-3', query.isFetching && 'animate-spin')} />
              刷新
            </button>
          </div>
        }
      />

      <div className="flex-1 overflow-auto px-5 py-4 space-y-3.5">
        {/* 顶部大盘脉冲条 */}
        <MarketPulseStrip snap={snap} onOpenStock={openStock} />

        {/* 5 时段切换条 + 执行清单 */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex flex-wrap items-center gap-1 rounded-full border border-border bg-base/70 p-0.5">
            {SESSIONS.map(s => {
              const selected = activeSession === s.id
              const isAuto = snap?.auto_session === s.id
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => setManualSession(s.id === snap?.auto_session ? undefined : s.id)}
                  className={cn(
                    'rounded-full px-3 py-1 text-xs font-medium transition-colors cursor-pointer',
                    selected ? 'bg-accent/15 text-accent' : 'text-secondary hover:text-foreground',
                  )}
                >
                  {s.label}
                  <span className="ml-1 text-[10px] opacity-70">{isAuto ? '当前' : s.hint}</span>
                </button>
              )
            })}
          </div>
          {manualSession && (
            <button
              type="button"
              onClick={() => setManualSession(undefined)}
              className="text-[11px] text-accent hover:underline cursor-pointer"
            >
              回到当前时段
            </button>
          )}
        </div>

        <SessionChecklistBar session={activeSession} tradeDate={snap?.trade_date} snap={snap} />

        {/* 优先级待办动作条 */}
        <ActionQueueStrip items={snap?.action_items ?? []} onAction={handleAction} />

        {/* 顶部 5 个交易员核心 KPI 卡 */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          {/* 1. 仓位纪律 */}
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="flex items-center justify-between text-[11px] text-muted">
              <span>仓位纪律</span>
              <button
                type="button"
                onClick={() => setCashModalOpen(true)}
                className="text-[10px] text-accent hover:underline cursor-pointer"
              >
                {snap?.holdings.cash_configured ? '调整现金' : '录入现金'}
              </button>
            </div>
            <div className="mt-1 flex items-baseline gap-1 font-mono text-base font-semibold text-foreground">
              {posPct != null ? (
                <span className={snap?.holdings.over_regime_cap ? 'text-danger' : 'text-foreground'}>
                  {posPct.toFixed(1)}%
                </span>
              ) : (
                <span className="text-sm text-muted">未录现金</span>
              )}
              {capPct != null && <span className="text-xs font-normal text-muted">/ ≤{capPct}%</span>}
            </div>
            {posPct != null && capPct != null && (
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-elevated">
                <div
                  className={cn('h-full transition-all', snap?.holdings.over_regime_cap ? 'bg-danger' : 'bg-accent')}
                  style={{ width: `${posRatio}%` }}
                />
              </div>
            )}
            <div className="mt-1 text-[10px] text-muted truncate">
              {snap?.holdings.over_regime_cap
                ? '超环境建议上限，注意降仓'
                : snap?.holdings.available_budget_yuan != null
                  ? `合规可加仓 ¥${Math.round(snap.holdings.available_budget_yuan).toLocaleString()}`
                  : snap?.market_regime.ready
                    ? `环境「${snap.market_regime.label}」· ${snap.market_regime.as_of ?? ''}`
                    : '暂无环境数据'}
            </div>
          </div>

          {/* 2. 持仓市值 & 今日盈亏 */}
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">持仓市值 / 今日盈亏</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              ¥{Math.round(snap?.holdings.total_market_value ?? 0).toLocaleString()}
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 font-mono text-[10px]">
              <span className={priceColorClass(snap?.holdings.today_pnl_yuan ?? 0)}>
                今日 {snap?.holdings.today_pnl_yuan != null
                  ? `${snap.holdings.today_pnl_yuan >= 0 ? '+' : ''}¥${Math.round(snap.holdings.today_pnl_yuan).toLocaleString()}`
                  : '—'}
              </span>
              <span className={priceColorClass((snap?.holdings.est_pnl_pct ?? 0) / 100)}>
                总 {snap?.holdings.est_pnl_pct != null ? `${snap.holdings.est_pnl_pct >= 0 ? '+' : ''}${snap.holdings.est_pnl_pct.toFixed(1)}%` : '—'}
              </span>
            </div>
          </div>

          {/* 3. 止损防线 & 风险敞口 */}
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">止损防线 / 风险敞口</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {snap?.holdings.total_risk_to_stop_yuan != null
                ? `¥${Math.round(snap.holdings.total_risk_to_stop_yuan).toLocaleString()}`
                : '—'}
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[10px]">
              {(snap?.holdings.breached_stop_count ?? 0) + (snap?.holdings.near_stop_count ?? 0) > 0 && (
                <span className="text-danger font-medium">
                  告警 {(snap?.holdings.breached_stop_count ?? 0) + (snap?.holdings.near_stop_count ?? 0)} 批
                </span>
              )}
              <span className={(snap?.holdings.unprotected_count ?? 0) > 0 ? 'text-warning font-medium' : 'text-muted'}>
                未设止损 {snap?.holdings.unprotected_count ?? 0} 批
              </span>
            </div>
          </div>

          {/* 4. If-Then 预案执行 */}
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">If-Then 预案</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {snap?.active_plans.count ?? 0} 条
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[10px] text-muted">
              <span>已监控 {linkedPlanCount}</span>
              {triggeredPlanCount > 0 && <span className="text-warning font-medium">已触发 {triggeredPlanCount}</span>}
              {snap?.active_plans.plan_date && triggeredPlanCount === 0 && (
                <span>{snap.active_plans.plan_date.slice(5)} 预案</span>
              )}
            </div>
          </div>

          {/* 5. 今日平仓 & 事件排雷 */}
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">今日平仓 / 事件排雷</div>
            <div className={cn('mt-1 font-mono text-base font-semibold', priceColorClass(snap?.closed_today.summary.total_realized_pnl ?? 0))}>
              {snap?.closed_today.summary.total_realized_pnl != null
                ? `¥${snap.closed_today.summary.total_realized_pnl.toLocaleString()}`
                : `${snap?.closed_today.count ?? 0} 笔`}
            </div>
            <div className="mt-0.5 text-[10px] text-muted">
              持仓事件 {snap?.upcoming_events.holding_event_count ?? 0} · 宏观 {snap?.upcoming_events.macro_event_count ?? 0}
              {(snap?.guardian_warnings.length ?? 0) > 0 ? ` · 守护${snap!.guardian_warnings.length}` : ''}
            </div>
          </div>
        </div>

        {/* === 时段专属主工作台 === */}
        {activeSession === 'pre_open' && (
          <div className="space-y-4">
            <section className="rounded-card border border-border bg-surface p-4">
              <div className="flex items-center justify-between pb-2 border-b border-border/60">
                <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                  <Gauge className="h-4 w-4 text-accent" />
                  市场环境与情绪周期（盘前定调）
                </div>
                <Link to="/regime" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                  进入市场环境完整页 <ArrowUpRight className="h-3 w-3" />
                </Link>
              </div>
              {regimePhasesQuery.isLoading ? (
                <div className="py-6 text-center text-xs text-muted">加载情绪周期…</div>
              ) : (regimePhasesQuery.data?.segments?.length ?? 0) === 0 ? (
                <div className="py-6 text-center text-xs text-muted">暂无情绪周期数据，可前往「市场环境」页补算。</div>
              ) : (
                <div className="mt-3 flex flex-wrap gap-2">
                  {regimePhasesQuery.data!.segments.slice(-8).map(seg => (
                    <div key={`${seg.start}-${seg.phase}`} className="rounded-lg border border-border bg-base/60 px-2.5 py-1.5 text-[11px]">
                      <div className="font-mono text-[10px] text-muted">{seg.start.slice(5)}~{seg.end.slice(5)} ({seg.days}日)</div>
                      <div className="font-medium text-foreground">{seg.label || seg.phase || '—'}</div>
                    </div>
                  ))}
                </div>
              )}
            </section>
            <div className="grid gap-4 lg:grid-cols-2">
              <PlansCard
                snap={snap}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
                onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })}
                pending={toMonitor.isPending}
              />
              <EventsAndGuardianCard snap={snap} onOpenStock={openStock} />
            </div>
            <HoldingsRiskCard
              snap={snap}
              onOpenStock={openStock}
              onOpenRiskCheck={openRiskCheck}
              onEditStop={setStopModalLot}
              onCloseLot={setCloseModalLot}
            />
          </div>
        )}

        {activeSession === 'auction' && (
          <div className="space-y-4">
            <section className="rounded-card border border-border bg-surface p-4">
              <div className="flex items-center justify-between pb-2 mb-3 border-b border-border/60">
                <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                  <Sunrise className="h-4 w-4 text-accent" />
                  早盘集合竞价核心面板
                </div>
                <div className="flex items-center gap-3 text-[11px]">
                  <Link to="/abnormal" className="text-secondary hover:text-accent">异动监控</Link>
                  <Link to="/research/morning-auction" className="text-accent hover:underline inline-flex items-center gap-0.5">
                    进入集合竞价完整页 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
              </div>
              <AuctionScanCard onOpenStock={symbol => openStock(symbol)} />
            </section>
            <div className="grid gap-4 lg:grid-cols-2">
              <section className="rounded-card border border-border bg-surface p-4">
                <div className="flex items-center justify-between pb-2 border-b border-border/60">
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <Flame className="h-4 w-4 text-accent" />
                    连板梯队摘要
                  </div>
                  <Link to="/limit-ladder" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                    进入连板梯队 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
                {ladderQuery.isLoading ? (
                  <div className="py-6 text-center text-xs text-muted">加载连板梯队…</div>
                ) : !ladderQuery.data?.as_of ? (
                  <div className="py-6 text-center text-xs text-muted">暂无连板梯队数据。</div>
                ) : (
                  <div className="mt-2 space-y-2 text-xs">
                    <div className="flex items-center gap-3 text-[11px] text-muted">
                      <span>基准日 {ladderQuery.data.as_of}</span>
                      <span className="text-bull">涨停 {ladderQuery.data.counts?.up ?? 0}</span>
                      <span className="text-bear">跌停 {ladderQuery.data.counts?.down ?? 0}</span>
                    </div>
                    <div className="divide-y divide-border/40">
                      {(ladderQuery.data.tiers ?? []).slice(0, 4).map(tier => (
                        <div key={tier.boards} className="flex flex-wrap items-center gap-1.5 py-1.5">
                          <span className="w-12 font-mono font-semibold text-bull">{tier.boards}板</span>
                          {(tier.stocks ?? []).slice(0, 6).map(st => (
                            <button
                              key={st.symbol}
                              type="button"
                              onClick={() => openStock(st.symbol, st.name ?? undefined)}
                              className="rounded border border-border bg-base px-1.5 py-0.5 text-[11px] hover:border-accent/40 hover:text-accent cursor-pointer"
                            >
                              {st.name || st.symbol}
                            </button>
                          ))}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </section>
              <PlansCard
                snap={snap}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
                onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })}
                pending={toMonitor.isPending}
              />
            </div>
            <HoldingsRiskCard
              snap={snap}
              onOpenStock={openStock}
              onOpenRiskCheck={openRiskCheck}
              onEditStop={setStopModalLot}
              onCloseLot={setCloseModalLot}
            />
          </div>
        )}

        {activeSession === 'intraday' && (
          <div className="space-y-4">
            <HoldingsRiskCard
              snap={snap}
              onOpenStock={openStock}
              onOpenRiskCheck={openRiskCheck}
              onEditStop={setStopModalLot}
              onCloseLot={setCloseModalLot}
              title="盘中持仓风控主表（按风险紧急度排序）"
            />
            <div className="grid gap-4 lg:grid-cols-2">
              <QuantWatchCard
                data={quantWatchQuery.data}
                isLoading={quantWatchQuery.isLoading}
                isError={quantWatchQuery.isError}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
              />
              <section className="rounded-card border border-border bg-surface p-4">
                <div className="flex items-center justify-between pb-2 border-b border-border/60">
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <Flame className="h-4 w-4 text-accent" />
                    盘中异动信号流
                  </div>
                  <Link to="/abnormal" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                    进入异动监控 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
                {abnormalQuery.isLoading ? (
                  <div className="py-6 text-center text-xs text-muted">加载盘中异动…</div>
                ) : (abnormalQuery.data?.rows?.length ?? 0) === 0 ? (
                  <div className="py-6 text-center text-xs text-muted">当前暂无盘中异动命中。</div>
                ) : (
                  <div className="mt-2 divide-y divide-border/40 max-h-[300px] overflow-y-auto">
                    {(abnormalQuery.data?.rows ?? []).slice(0, 12).map(row => (
                      <div key={row.symbol} className="flex items-center justify-between gap-2 py-2 text-xs">
                        <button
                          type="button"
                          onClick={() => openStock(row.symbol, row.name ?? undefined)}
                          className="flex items-center gap-2 min-w-0 hover:text-accent cursor-pointer"
                        >
                          <span className="font-medium text-foreground truncate">{row.name || row.symbol}</span>
                          <span className="font-mono text-[10px] text-muted">{row.symbol}</span>
                        </button>
                        <div className="flex items-center gap-2 shrink-0">
                          {(row.signals ?? []).slice(0, 2).map(sig => (
                            <span key={sig} className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-secondary">{sig}</span>
                          ))}
                          <span className={cn('font-mono tabular-nums', priceColorClass(row.change_pct ?? 0))}>
                            {row.change_pct != null ? fmtPct(row.change_pct) : '—'}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <PlansCard
                snap={snap}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
                onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })}
                pending={toMonitor.isPending}
              />
              <AlertsCard snap={snap} />
            </div>
          </div>
        )}

        {activeSession === 'tail' && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <TailResonanceCard
                isLoading={screenerQuery.isLoading}
                strategies={screenerHighlights}
                resonance={resonanceCandidates}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
              />
              <section className="rounded-card border border-border bg-surface p-4">
                <div className="flex items-center justify-between pb-2 border-b border-border/60">
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <Activity className="h-4 w-4 text-accent" />
                    尾盘行为精选
                  </div>
                  <Link to="/research/closing-behavior" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                    进入尾盘行为 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
                {closingQuery.isLoading ? (
                  <div className="py-6 text-center text-xs text-muted">加载尾盘行为…</div>
                ) : closingQuery.isError || (closingQuery.data?.items?.length ?? 0) === 0 ? (
                  <div className="py-6 text-center text-xs text-muted">暂无当日尾盘分钟数据，可点击右上角进入尾盘行为页查看。</div>
                ) : (
                  <div className="mt-2 divide-y divide-border/40 max-h-[320px] overflow-y-auto">
                    {closingQuery.data!.items.slice(0, 10).map(item => (
                      <div key={item.symbol} className="flex items-center justify-between gap-2 py-2 text-xs">
                        <button
                          type="button"
                          onClick={() => openStock(item.symbol, item.name ?? undefined)}
                          className="flex items-center gap-2 min-w-0 hover:text-accent cursor-pointer"
                        >
                          <span className="font-medium text-foreground truncate">{item.name || item.symbol}</span>
                          <span className="font-mono text-[10px] text-muted">{item.symbol}</span>
                        </button>
                        <div className="flex items-center gap-2 font-mono shrink-0">
                          <span className="rounded bg-elevated px-1.5 py-0.5 font-sans text-[10px] text-secondary">
                            {item.tier === 'active' ? '主动' : item.tier === 'retreat' ? '撤退' : item.tier === 'confirm' ? '确认' : '观察'}
                          </span>
                          <span className={priceColorClass(item.late_return ?? 0)}>
                            {item.late_return != null ? fmtPct(item.late_return) : '—'}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
            <HoldingsRiskCard
              snap={snap}
              onOpenStock={openStock}
              onOpenRiskCheck={openRiskCheck}
              onEditStop={setStopModalLot}
              onCloseLot={setCloseModalLot}
              title="尾盘持仓止损与 T+1 核查"
              showT1Filter
            />
            <QuantWatchCard
              data={quantWatchQuery.data}
              isLoading={quantWatchQuery.isLoading}
              isError={quantWatchQuery.isError}
              onOpenStock={openStock}
              onOpenRiskCheck={openRiskCheck}
            />
          </div>
        )}

        {activeSession === 'post_close' && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <ClosedTodayCard snap={snap} />
              <section className="rounded-card border border-border bg-surface p-4">
                <div className="flex items-center justify-between pb-2 border-b border-border/60">
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <BookOpenCheck className="h-4 w-4 text-accent" />
                    最新 AI 大盘复盘摘要
                  </div>
                  <Link to="/review" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                    进入 AI 复盘 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
                {recapQuery.isLoading ? (
                  <div className="py-6 text-center text-xs text-muted">加载复盘报告…</div>
                ) : (recapQuery.data?.reports?.length ?? 0) === 0 ? (
                  <div className="py-6 text-center text-xs text-muted">暂无历史大盘复盘报告，点击右上角进入「AI 大盘复盘」生成。</div>
                ) : (
                  <div className="mt-2 divide-y divide-border/40">
                    {recapQuery.data!.reports.slice(0, 3).map(r => (
                      <div key={r.id} className="py-2 text-xs space-y-1">
                        <div className="flex items-center gap-2 text-[11px] text-muted">
                          <span className="font-mono text-foreground">{r.as_of}</span>
                          <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px]">{r.slot || '盘后'}</span>
                        </div>
                        <p className="text-secondary line-clamp-2 leading-relaxed">{(r.summary || r.content || '').replace(/[#*>`]/g, '').trim()}</p>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <PlansCard
                snap={snap}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
                onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })}
                pending={toMonitor.isPending}
                showVerify
              />
              <HoldingsRiskCard
                snap={snap}
                onOpenStock={openStock}
                onOpenRiskCheck={openRiskCheck}
                onEditStop={setStopModalLot}
                onCloseLot={setCloseModalLot}
                title="收盘持仓复核与明日止损线"
              />
            </div>
          </div>
        )}
      </div>

      <StockPreviewDialog
        symbol={previewState?.symbol ?? null}
        name={previewState?.name}
        initialView={previewState?.initialView}
        navList={previewState?.navList}
        onNavigate={(sym, nm) => setPreviewState(prev => ({ ...prev, symbol: sym, name: nm }))}
        onClose={() => setPreviewState(null)}
      />

      <QuickStopModal lot={stopModalLot} onClose={() => setStopModalLot(null)} />
      <QuickCloseModal lot={closeModalLot} defaultDate={snap?.trade_date ?? ''} onClose={() => setCloseModalLot(null)} />
      <AccountCashModal
        open={cashModalOpen}
        accounts={accountNames}
        initialCashMap={snap?.holdings.account_cash ?? {}}
        onClose={() => setCashModalOpen(false)}
      />
    </div>
  )
}
