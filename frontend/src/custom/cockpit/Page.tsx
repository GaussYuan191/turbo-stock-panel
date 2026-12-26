import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  BookOpenCheck,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  Flame,
  Gauge,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Sunrise,
  TrendingUp,
} from 'lucide-react'
import { api, type CockpitSession, type CockpitSnapshot } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { regimeBadgeCls, regimeShortLabel } from '@/lib/strategyRegime'
import { PageHeader } from '@/components/PageHeader'
import { StockPreviewDialog } from '@/components/StockPreviewDialog'
import { toast } from '@/components/Toast'
import { AuctionScanCard } from '@/custom/auction-scan/AuctionScanCard'

const SESSIONS: Array<{ id: CockpitSession; label: string; hint: string }> = [
  { id: 'pre_open', label: '盘前定调', hint: '08:30–09:15' },
  { id: 'auction', label: '集合竞价', hint: '09:15–09:30' },
  { id: 'intraday', label: '盘中风控', hint: '09:30–14:30' },
  { id: 'tail', label: '尾盘决策', hint: '14:30–15:05' },
  { id: 'post_close', label: '盘后复盘', hint: '15:05+' },
]

function HoldingsRiskCard({
  snap,
  onOpenStock,
  title = '持仓风控（含名称 / 距止损线）',
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string) => void
  title?: string
}) {
  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <TrendingUp className="h-4 w-4 text-accent" />
          {title}
        </div>
        <div className="flex items-center gap-3 text-[11px]">
          <Link to="/research/portfolio" className="text-secondary hover:text-accent">持仓总览</Link>
          <Link to="/lots" className="text-accent hover:underline inline-flex items-center gap-0.5">
            管理批次 / 交割单 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>
      {(snap?.holdings.concentration_warnings.length ?? 0) > 0 && (
        <div className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          集中度预警：{snap!.holdings.concentration_warnings.map(w => `${w.name || w.symbol} ${w.weight_pct}%`).join('、')}（超 {snap!.holdings.concentration_warnings[0].threshold_pct}%）
        </div>
      )}
      {!snap || snap.holdings.items.length === 0 ? (
        <div className="py-8 text-center text-xs text-muted">
          暂无登记的实盘持仓。可在「持仓提醒」导入同花顺交割单或从个股「仓位体检」一键记入。
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50 max-h-[360px] overflow-y-auto">
          {snap.holdings.items.slice(0, 12).map(h => {
            const dangerStop = h.dist_to_stop_pct != null && h.dist_to_stop_pct <= 2.0
            const displayName = h.name && h.name !== h.symbol ? h.name : h.symbol
            return (
              <div key={h.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                <button
                  type="button"
                  onClick={() => onOpenStock(h.symbol)}
                  title={`${displayName} (${h.symbol})`}
                  className="flex items-center gap-2 min-w-0 text-left hover:text-accent cursor-pointer"
                >
                  <span className="font-medium text-foreground truncate max-w-44">{displayName}</span>
                  <span className="font-mono text-[10px] text-muted shrink-0">{h.symbol}</span>
                  <span className="text-[10px] text-muted shrink-0">{h.qty}股</span>
                </button>
                <div className="flex items-center gap-3 font-mono tabular-nums shrink-0">
                  {h.last_price != null && (
                    <span className="text-[11px] text-secondary hidden sm:inline">{fmtPrice(h.last_price)}</span>
                  )}
                  <span className={priceColorClass((h.pnl_pct ?? 0) / 100)}>
                    {h.pnl_pct != null ? `${h.pnl_pct >= 0 ? '+' : ''}${h.pnl_pct.toFixed(2)}%` : '—'}
                  </span>
                  <span className={cn('text-[11px] min-w-[78px] text-right', dangerStop ? 'text-danger font-semibold' : 'text-muted')}>
                    {h.dist_to_stop_pct != null ? `距止损 ${h.dist_to_stop_pct.toFixed(1)}%` : '未设止损'}
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

function PlansCard({
  snap,
  onOpenStock,
  onToMonitor,
  pending,
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string) => void
  onToMonitor: (planDate: string, planId: string) => void
  pending: boolean
}) {
  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <ClipboardCheck className="h-4 w-4 text-accent" />
          If-Then 作战预案
        </div>
        <Link to="/journal" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
          去复盘编辑 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>
      {!snap || snap.active_plans.items.length === 0 ? (
        <div className="py-8 text-center text-xs text-muted">
          暂无生效中的明日预案。在「复盘总结」中填写股票代码与触发条件后可一键转盘中预警。
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50">
          {snap.active_plans.items.map(p => (
            <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  {p.symbol ? (
                    <button
                      type="button"
                      onClick={() => onOpenStock(p.symbol!)}
                      className="font-medium text-accent hover:underline cursor-pointer"
                    >
                      {p.name && p.name !== p.symbol ? `${p.name} ` : ''}
                      <span className="font-mono text-[11px]">{p.symbol}</span>
                    </button>
                  ) : (
                    <span className="font-medium text-foreground">{p.target || '大盘/板块'}</span>
                  )}
                  {p.last_price != null && (
                    <span className="font-mono text-[11px] text-secondary">
                      {fmtPrice(p.last_price)}
                      {p.change_pct != null && (
                        <span className={cn('ml-1', priceColorClass(p.change_pct / 100))}>
                          {p.change_pct >= 0 ? '+' : ''}{p.change_pct.toFixed(2)}%
                        </span>
                      )}
                    </span>
                  )}
                </div>
                <div className="mt-0.5 text-[11px] text-secondary">
                  {p.condition || `${p.condition_type ?? ''} ${p.trigger_value ?? ''}`} → {p.action || '执行预案'}
                </div>
              </div>
              {p.linked_rule_id ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-400">
                  <CheckCircle2 className="h-3 w-3" />已建监控
                </span>
              ) : p.symbol && p.condition_type && p.condition_type !== 'text' && p.trigger_value != null && p.plan_date ? (
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => onToMonitor(p.plan_date!, p.id)}
                  className="rounded-btn border border-accent/35 bg-accent/10 px-2 py-1 text-[10px] font-medium text-accent hover:bg-accent/15 cursor-pointer"
                >
                  转盘中预警
                </button>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function EventsAndGuardianCard({ snap }: { snap?: CockpitSnapshot }) {
  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <CalendarClock className="h-4 w-4 text-accent" />
          7日事件排雷 & 策略守护警示
        </div>
        <Link to="/event-calendar" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
          事件日历 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>
      {(snap?.guardian_warnings.length ?? 0) > 0 && (
        <div className="mt-2 space-y-1">
          {snap!.guardian_warnings.map(g => (
            <div key={g.strategy_id} className="flex items-center justify-between gap-2 rounded border border-warning/30 bg-warning/5 px-2.5 py-1 text-[11px]">
              <span className="flex min-w-0 items-center gap-1.5 text-warning">
                <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">
                  策略「{g.name}」{g.status === 'retired' ? '已退役·建议停用' : '观察期·建议降权'}
                  {typeof g.degradation_pct === 'number' ? ` (退化 ${(g.degradation_pct * 100).toFixed(1)}%)` : ''}
                </span>
              </span>
              <Link to="/backtest?tab=robustness" className="shrink-0 text-accent hover:underline">查看</Link>
            </div>
          ))}
        </div>
      )}
      {(snap?.upcoming_events.items.length ?? 0) === 0 ? (
        <div className="py-6 text-center text-xs text-muted">
          {snap?.upcoming_events.cache_ready ? '持仓与预案标的未来 7 日无已缓存重大事件。' : '尚未缓存事件日历，前往「事件日历」刷新一次即可同步。'}
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50">
          {snap!.upcoming_events.items.slice(0, 6).map((ev, i) => (
            <div key={`${ev.symbol}-${ev.date}-${i}`} className="flex items-center justify-between gap-2 py-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <span className="font-mono text-[11px] text-warning">{ev.date}</span>
                <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-secondary">{ev.kind}</span>
                <span className="truncate text-foreground">{ev.name} · {ev.title}</span>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function AlertsCard({ snap }: { snap?: CockpitSnapshot }) {
  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <Bell className="h-4 w-4 text-accent" />
          近 24 小时监控告警
        </div>
        <Link to="/monitor" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
          监控中心 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>
      {(snap?.recent_alerts.length ?? 0) === 0 ? (
        <div className="py-6 text-center text-xs text-muted">近 24 小时无触发告警。</div>
      ) : (
        <div className="mt-2 divide-y divide-border/50 max-h-[260px] overflow-y-auto">
          {snap!.recent_alerts.slice(0, 8).map((a, idx) => (
            <div key={`${a.ts}-${idx}`} className="py-2 text-xs">
              <div className="text-foreground truncate" title={a.message}>{a.message}</div>
              <div className="mt-0.5 text-[10px] text-muted">{new Date(a.ts * 1000).toLocaleTimeString('zh-CN', { hour12: false })}</div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function ClosedTodayCard({ snap }: { snap?: CockpitSnapshot }) {
  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <Activity className="h-4 w-4 text-accent" />
          今日已平仓台账 & 交割对账
        </div>
        <Link to="/lots" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
          导入同花顺交割单 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>
      {(snap?.closed_today.items.length ?? 0) === 0 ? (
        <div className="py-6 text-center text-xs text-muted">今日暂无平仓记录。可前往「持仓提醒」导入同花顺交割单。</div>
      ) : (
        <div className="mt-2 divide-y divide-border/50">
          {snap!.closed_today.items.map(t => (
            <div key={t.id} className="flex items-center justify-between gap-2 py-2 text-xs">
              <div className="min-w-0 truncate">
                <span className="font-medium text-foreground">{t.name && t.name !== t.symbol ? t.name : t.symbol}</span>
                <span className="ml-1.5 font-mono text-[10px] text-muted">{t.symbol}</span>
                <span className="ml-2 text-secondary">{t.qty}股 @ {fmtPrice(t.sell_price)}</span>
              </div>
              <span className={cn('font-mono tabular-nums shrink-0', priceColorClass(t.realized_pnl ?? 0))}>
                {t.realized_pnl != null ? `¥${t.realized_pnl.toLocaleString()}` : '未配对'}
                {t.realized_pnl_pct != null && ` (${fmtPct(t.realized_pnl_pct / 100)})`}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export function CockpitPage() {
  const qc = useQueryClient()
  const [manualSession, setManualSession] = useState<CockpitSession | undefined>(undefined)
  const [previewSymbol, setPreviewSymbol] = useState<string | null>(null)

  const query = useQuery({
    queryKey: QK.cockpitSnapshot(manualSession),
    queryFn: () => api.cockpitSnapshot(manualSession),
    staleTime: 15_000,
  })
  const snap = query.data
  const activeSession = manualSession ?? snap?.auto_session ?? 'pre_open'

  // 按时段按需加载对应最核心界面的数据 (避免无关请求)
  const regimePhasesQuery = useQuery({
    queryKey: ['cockpit-regime-phases'],
    queryFn: () => api.regimePhases(),
    enabled: activeSession === 'pre_open',
    staleTime: 60_000,
  })
  const ladderQuery = useQuery({
    queryKey: ['cockpit-limit-ladder'],
    queryFn: () => api.limitLadder(undefined, undefined, 'up'),
    enabled: activeSession === 'auction',
    staleTime: 60_000,
  })
  const abnormalQuery = useQuery({
    queryKey: ['cockpit-abnormal-intraday'],
    queryFn: () => api.abnormalIntraday(60),
    enabled: activeSession === 'intraday',
    staleTime: 30_000,
  })
  const screenerQuery = useQuery({
    queryKey: ['cockpit-screener-cached'],
    queryFn: () => api.screenerCached(),
    enabled: activeSession === 'tail',
    staleTime: 60_000,
  })
  const strategiesQuery = useQuery({
    queryKey: ['cockpit-strategies-meta'],
    queryFn: () => api.screenerStrategies(undefined, 'all'),
    enabled: activeSession === 'tail',
    staleTime: 5 * 60_000,
  })
  const closingQuery = useQuery({
    queryKey: ['cockpit-closing-session'],
    queryFn: () => api.researchClosingSession(),
    enabled: activeSession === 'tail',
    staleTime: 60_000,
    retry: false,
  })
  const recapQuery = useQuery({
    queryKey: ['cockpit-review-reports'],
    queryFn: () => api.reviewReportsList(),
    enabled: activeSession === 'post_close',
    staleTime: 60_000,
  })

  const toMonitor = useMutation({
    mutationFn: ({ planDate, planId }: { planDate: string; planId: string }) =>
      api.journalPlanToMonitor(planDate, planId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.cockpitSnapshot(manualSession) })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      toast('已生成盘中监控规则', 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const quickLinks =
    activeSession === 'auction'
      ? [
          { label: '早盘集合竞价', to: '/research/morning-auction' },
          { label: '连板梯队', to: '/limit-ladder' },
          { label: '异动监控', to: '/abnormal' },
        ]
      : activeSession === 'intraday'
        ? [
            { label: '持仓提醒', to: '/lots' },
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
                { label: '导入同花顺交割单', to: '/lots' },
                { label: '写今日复盘', to: '/journal' },
                { label: 'AI 大盘复盘', to: '/review' },
              ]
            : [
                { label: '市场环境', to: '/regime' },
                { label: '策略选股', to: '/screener' },
                { label: '事件日历', to: '/event-calendar' },
              ]

  const strategyMetaMap = new Map(
    (strategiesQuery.data?.presets ?? []).map(p => [p.id, p]),
  )

  const screenerHighlights = (() => {
    const raw = screenerQuery.data?.results ?? {}
    const mapped = Object.entries(raw)
      .map(([id, item]) => {
        const meta = strategyMetaMap.get(id)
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
    return chosen.sort((a, b) => b.count - a.count).slice(0, 8)
  })()

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        title="今日作战室"
        subtitle={snap ? `北京时间 ${snap.beijing_time} · 当前自动时段「${SESSIONS.find(s => s.id === snap.auto_session)?.label ?? ''}」` : '按交易时间线直接展示各时段核心工作台'}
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
              onClick={() => void query.refetch()}
              className="inline-flex h-7 items-center gap-1 rounded-btn border border-border bg-surface px-2.5 text-[11px] text-secondary hover:text-foreground cursor-pointer"
            >
              <RefreshCw className={cn('h-3 w-3', query.isFetching && 'animate-spin')} />
              刷新
            </button>
          </div>
        }
      />

      <div className="flex-1 overflow-auto px-5 py-4 space-y-4">
        {/* 5 时段切换条 */}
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

        {/* 顶部 KPI 条 */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">市场环境 / 建议仓位</div>
            <div className="mt-1 text-base font-semibold text-foreground">
              {snap?.market_regime.ready ? snap.market_regime.label : '暂无数据'}
            </div>
            <div className="mt-0.5 text-[10px] text-muted">
              {snap?.market_regime.suggested_cap_pct != null ? `建议总仓 ≤ ${snap.market_regime.suggested_cap_pct}%` : '可在数据页补算环境'}
              {snap?.market_regime.as_of ? ` · ${snap.market_regime.as_of}` : ''}
            </div>
          </div>
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">当前持仓批次</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {snap?.holdings.count ?? 0} 批 / {snap?.holdings.symbol_count ?? 0} 只
            </div>
            <div className={cn('mt-0.5 font-mono text-[10px]', priceColorClass((snap?.holdings.est_pnl_pct ?? 0) / 100))}>
              {snap?.holdings.est_pnl_pct != null ? `浮盈估算 ${snap.holdings.est_pnl_pct >= 0 ? '+' : ''}${snap.holdings.est_pnl_pct.toFixed(2)}%` : '暂无估值'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">生效 If-Then 预案</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">{snap?.active_plans.count ?? 0} 条</div>
            <div className="mt-0.5 text-[10px] text-muted">
              {snap?.active_plans.plan_date ? `来自 ${snap.active_plans.plan_date} 复盘` : '尚未编写明日预案'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">今日已平仓盈亏</div>
            <div className={cn('mt-1 font-mono text-base font-semibold', priceColorClass(snap?.closed_today.summary.total_realized_pnl ?? 0))}>
              {snap?.closed_today.summary.total_realized_pnl != null
                ? `¥${snap.closed_today.summary.total_realized_pnl.toLocaleString()}`
                : '—'}
            </div>
            <div className="mt-0.5 text-[10px] text-muted">{snap?.closed_today.count ?? 0} 笔平仓归档</div>
          </div>
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-[11px] text-muted">7日事件 / 退化提醒</div>
            <div className="mt-1 font-mono text-base font-semibold text-foreground">
              {snap?.upcoming_events.items.length ?? 0} / {snap?.guardian_warnings.length ?? 0}
            </div>
            <div className="mt-0.5 text-[10px] text-muted">
              {snap?.upcoming_events.cache_ready ? '本地事件缓存已就绪' : '事件缓存暂未取数'}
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
              <PlansCard snap={snap} onOpenStock={setPreviewSymbol} onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })} pending={toMonitor.isPending} />
              <EventsAndGuardianCard snap={snap} />
            </div>
            <HoldingsRiskCard snap={snap} onOpenStock={setPreviewSymbol} />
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
              <AuctionScanCard onOpenStock={symbol => setPreviewSymbol(symbol)} />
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
                              onClick={() => setPreviewSymbol(st.symbol)}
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
              <HoldingsRiskCard snap={snap} onOpenStock={setPreviewSymbol} />
            </div>
          </div>
        )}

        {activeSession === 'intraday' && (
          <div className="space-y-4">
            <HoldingsRiskCard snap={snap} onOpenStock={setPreviewSymbol} title="盘中持仓风控主表（名称 / 现价 / 盈亏 / 距止损）" />
            <div className="grid gap-4 lg:grid-cols-2">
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
                  <div className="mt-2 divide-y divide-border/40 max-h-[260px] overflow-y-auto">
                    {(abnormalQuery.data?.rows ?? []).slice(0, 12).map(row => (
                      <div key={row.symbol} className="flex items-center justify-between gap-2 py-2 text-xs">
                        <button
                          type="button"
                          onClick={() => setPreviewSymbol(row.symbol)}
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
              <AlertsCard snap={snap} />
            </div>
            <PlansCard snap={snap} onOpenStock={setPreviewSymbol} onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })} pending={toMonitor.isPending} />
          </div>
        )}

        {activeSession === 'tail' && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-2">
              <section className="rounded-card border border-border bg-surface p-4">
                <div className="flex items-center justify-between pb-2 border-b border-border/60">
                  <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
                    <Sparkles className="h-4 w-4 text-accent" />
                    策略选股最新命中前排
                  </div>
                  <Link to="/screener" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
                    进入策略选股 <ArrowUpRight className="h-3 w-3" />
                  </Link>
                </div>
                {screenerQuery.isLoading ? (
                  <div className="py-6 text-center text-xs text-muted">加载策略命中…</div>
                ) : screenerHighlights.length === 0 ? (
                  <div className="py-6 text-center text-xs text-muted">暂无策略缓存结果，点击右上角进入策略选股页运行。</div>
                ) : (
                  <div className="mt-2 divide-y divide-border/40 max-h-[320px] overflow-y-auto">
                    {screenerHighlights.map(s => (
                      <div key={s.id} className="py-2 text-xs space-y-1">
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="font-medium text-foreground truncate" title={`${s.name} (${s.id})`}>{s.name}</span>
                            {s.regimeLabel && (
                              <span className={cn('shrink-0 rounded border px-1 py-0 text-[10px] leading-4', regimeBadgeCls(s.regimeLabel))}>
                                {regimeShortLabel(s.regimeLabel)}
                              </span>
                            )}
                            {s.archived && (
                              <span className="shrink-0 rounded border border-border bg-elevated px-1 py-0 text-[10px] leading-4 text-muted">
                                已归档
                              </span>
                            )}
                          </div>
                          <span className="font-mono text-[11px] text-accent shrink-0">{s.count} 只</span>
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {s.rows.map((r: { symbol?: string; name?: string }) => r.symbol ? (
                            <button
                              key={r.symbol}
                              type="button"
                              onClick={() => setPreviewSymbol(r.symbol!)}
                              className="rounded border border-border bg-base px-1.5 py-0.5 text-[11px] hover:border-accent/40 hover:text-accent cursor-pointer"
                            >
                              {r.name || r.symbol}
                            </button>
                          ) : null)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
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
                          onClick={() => setPreviewSymbol(item.symbol)}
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
            <HoldingsRiskCard snap={snap} onOpenStock={setPreviewSymbol} title="尾盘持仓止损核查（名称 / 盈亏 / 距止损）" />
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
              <PlansCard snap={snap} onOpenStock={setPreviewSymbol} onToMonitor={(planDate, planId) => toMonitor.mutate({ planDate, planId })} pending={toMonitor.isPending} />
              <HoldingsRiskCard snap={snap} onOpenStock={setPreviewSymbol} title="收盘持仓复核（名称 / 盈亏 / 距止损）" />
            </div>
          </div>
        )}
      </div>

      <StockPreviewDialog
        symbol={previewSymbol}
        onNavigate={sym => setPreviewSymbol(sym)}
        onClose={() => setPreviewSymbol(null)}
      />
    </div>
  )
}
