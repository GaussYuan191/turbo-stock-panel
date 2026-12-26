import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bird,
  ChevronDown,
  ChevronUp,
  LayoutGrid,
  List,
  Plus,
  RefreshCw,
  Search,
  Send,
  SlidersHorizontal,
  Sparkles,
  Star,
  X,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Modal } from '@/components/Modal'
import { toast } from '@/components/Toast'
import { openStockPreview } from '@/extensions/stockPreview'
import { api } from '@/lib/api'
import { cn } from '@/lib/cn'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { quantToPetSignal } from '@/custom/desktop-watch/pet/signalHub'
import {
  publishWebPetSignal,
  updateWebPetState,
  useWebPetState,
} from '@/custom/desktop-watch/pet/webPetStore'
import {
  quantWatchApi,
  type QuantAction,
  type QuantSignalItem,
  type QuantVerdict,
  type QuantWatchItem,
  type QuantWatchScope,
  type QuantWatchSparkPoint,
} from './api'

const STRATEGY_STORAGE_KEY = 'tsp-quant-watch-strategies-v1'
const SCOPE_OPTIONS: Array<{ id: QuantWatchScope; label: string }> = [
  { id: 'personal', label: '持仓 + 主动盯盘' },
  { id: 'focused', label: '仅主动盯盘' },
  { id: 'holdings', label: '仅持仓' },
]

const VERDICT_META: Record<QuantVerdict, { label: string; cls: string }> = {
  buy: { label: '共振买点', cls: 'border-bull/35 bg-bull/10 text-bull' },
  watch: { label: '量化观察', cls: 'border-accent/35 bg-accent/10 text-accent' },
  hold: { label: '持仓跟踪', cls: 'border-border bg-elevated text-secondary' },
  sell: { label: '卖点提示', cls: 'border-warning/35 bg-warning/10 text-warning' },
  risk_warn: { label: '风控预警', cls: 'border-danger/35 bg-danger/10 text-danger' },
  insufficient: { label: '样本不足', cls: 'border-border bg-elevated text-muted' },
}

const DIM_LABELS: Record<string, { label: string; max: number }> = {
  trend: { label: '趋势结构', max: 25 },
  volume_price: { label: '量价突破', max: 25 },
  momentum: { label: '动量股性', max: 20 },
  intraday: { label: '盘中微观', max: 15 },
  risk: { label: '安全边际', max: 15 },
}

function loadSavedStrategies(): string[] {
  try {
    const raw = localStorage.getItem(STRATEGY_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.filter((s): s is string => typeof s === 'string') : []
  } catch {
    return []
  }
}

function saveStrategies(ids: string[]) {
  try {
    localStorage.setItem(STRATEGY_STORAGE_KEY, JSON.stringify(ids))
  } catch {
    // ignore storage errors
  }
}

function MiniSparkline({ points, up }: { points: QuantWatchSparkPoint[]; up: boolean }) {
  if (points.length < 2) {
    return <span className="text-[10px] text-muted">暂无分时</span>
  }
  const w = 104
  const h = 30
  const vals = points.flatMap((p) => [p.price, p.vwap])
  const min = Math.min(...vals)
  const max = Math.max(...vals)
  const span = max - min || 1
  const toX = (i: number) => (i / (points.length - 1)) * w
  const toY = (v: number) => h - 3 - ((v - min) / span) * (h - 6)
  const pricePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${toX(i).toFixed(1)},${toY(p.price).toFixed(1)}`).join(' ')
  const vwapPath = points.map((p, i) => `${i === 0 ? 'M' : 'L'}${toX(i).toFixed(1)},${toY(p.vwap).toFixed(1)}`).join(' ')
  const stroke = up ? '#ef4444' : '#10b981'
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="overflow-visible" aria-hidden="true">
      <path d={vwapPath} fill="none" stroke="#eab308" strokeWidth={1} strokeDasharray="2 2" opacity={0.8} />
      <path d={pricePath} fill="none" stroke={stroke} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function scoreColor(score: number | null): string {
  if (score == null) return 'bg-elevated text-muted'
  if (score >= 75) return 'bg-bull/15 text-bull'
  if (score >= 60) return 'bg-accent/15 text-accent'
  if (score >= 45) return 'bg-warning/15 text-warning'
  return 'bg-bear/15 text-bear'
}

export function QuantWatchPage() {
  const qc = useQueryClient()
  const webPet = useWebPetState()
  const [scope, setScope] = useState<QuantWatchScope>('personal')
  const [selectedStrategies, setSelectedStrategies] = useState<string[]>(loadSavedStrategies)
  const [actionFilter, setActionFilter] = useState<'all' | 'buy' | 'watch' | 'risk'>('all')
  const [viewMode, setViewMode] = useState<'card' | 'table'>('card')
  const [expandedSymbol, setExpandedSymbol] = useState<string | null>(null)
  const [manageOpen, setManageOpen] = useState(false)
  const [strategyOpen, setStrategyOpen] = useState(false)
  const [watchSearch, setWatchSearch] = useState('')
  const [feedFilter, setFeedFilter] = useState<'all' | QuantAction>('all')
  const seenPetKeysRef = useRef<Set<string>>(new Set())

  const strategiesKey = selectedStrategies.slice().sort().join(',')
  const snapshotQuery = useQuery({
    queryKey: QK.quantWatchSnapshot(scope, strategiesKey),
    queryFn: () => quantWatchApi.snapshot(scope, selectedStrategies, false),
    refetchInterval: (query) => (query.state.data?.is_trading_hours ? 15_000 : 60_000),
    placeholderData: (prev) => prev,
  })

  const snap = snapshotQuery.data
  const items = snap?.items ?? []
  const navList = useMemo(
    () => items.map((it) => ({ symbol: it.symbol, name: it.name })),
    [items],
  )

  const filteredItems = useMemo(() => {
    if (actionFilter === 'all') return items
    if (actionFilter === 'buy') return items.filter((it) => it.verdict === 'buy')
    if (actionFilter === 'watch') return items.filter((it) => it.verdict === 'watch' || it.verdict === 'hold')
    return items.filter((it) => it.verdict === 'sell' || it.verdict === 'risk_warn')
  }, [items, actionFilter])

  const filteredFeed = useMemo(() => {
    const list = snap?.signals ?? []
    if (feedFilter === 'all') return list
    return list.filter((s) => s.action === feedFilter)
  }, [snap?.signals, feedFilter])

  // 自动将新出现的高强度量化信号推送给网页桌宠（仅初次去重后播报新事件）
  const initializedRef = useRef(false)
  useEffect(() => {
    if (!snap?.items.length) return
    const now = Date.now()
    if (!initializedRef.current) {
      initializedRef.current = true
      for (const it of snap.items) {
        seenPetKeysRef.current.add(`${it.symbol}:${it.primary_signal.signal_id}`)
      }
      return
    }
    if (!webPet.enabled || webPet.dnd) return
    for (const it of snap.items) {
      const sig = it.primary_signal
      if (sig.strength < webPet.minStrength) continue
      if (sig.action !== 'buy' && sig.action !== 'sell' && sig.action !== 'risk_warn') continue
      const key = `${it.symbol}:${sig.signal_id}`
      if (seenPetKeysRef.current.has(key)) continue
      seenPetKeysRef.current.add(key)
      publishWebPetSignal(
        quantToPetSignal(
          {
            signalId: sig.signal_id,
            symbol: it.symbol,
            name: it.name,
            action: sig.action,
            strength: sig.strength,
            title: sig.title,
            reason: sig.reason,
            held: it.qty > 0,
          },
          now,
        ),
      )
      break
    }
  }, [snap, webPet.enabled, webPet.dnd, webPet.minStrength])

  const toggleFocus = useMutation({
    mutationFn: ({ symbol, focused }: { symbol: string; focused: boolean }) =>
      api.setPersonalWatchFocus(symbol, focused),
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: QK.personalWatch }),
        qc.invalidateQueries({ queryKey: QK.quantWatchRoot }),
      ])
    },
    onError: () => toast('盯盘标记保存失败，请重试', 'error'),
  })

  const sendToPet = (item: QuantWatchItem) => {
    if (!webPet.enabled) {
      updateWebPetState({ enabled: true })
    }
    const sig = item.primary_signal
    publishWebPetSignal(
      quantToPetSignal(
        {
          signalId: `${sig.signal_id}:manual:${Date.now()}`,
          symbol: item.symbol,
          name: item.name,
          action: sig.action,
          strength: Math.max(sig.strength, 75),
          title: sig.title,
          reason: sig.reason,
          held: item.qty > 0,
          cooldownMs: 0,
        },
        Date.now(),
      ),
    )
    toast(`已推送「${item.name}」信号到桌宠`, 'success')
  }

  const handleTestPet = async () => {
    if (!webPet.enabled) updateWebPetState({ enabled: true })
    const sample = items[0]
    try {
      await quantWatchApi.testPet({
        symbol: sample?.symbol ?? '600519.SH',
        name: sample?.name ?? '贵州茅台',
        action: sample?.primary_signal.action === 'risk_warn' ? 'risk_warn' : 'buy',
        strength: 86,
        title: sample?.primary_signal.title ?? '量化平台放量突破',
        reason: sample?.primary_signal.reason ?? '测试播报：10日箱体收敛后放量突破前高',
        held: Boolean(sample && sample.qty > 0),
      })
      toast('已发送桌宠测试播报', 'success')
    } catch {
      toast('测试播报发送失败', 'error')
    }
  }

  // 管理盯盘标的弹窗数据
  const watchlistQuery = useQuery({
    queryKey: QK.watchlist,
    queryFn: api.watchlistList,
    enabled: manageOpen,
  })
  const personalQuery = useQuery({
    queryKey: QK.personalWatch,
    queryFn: () => api.personalWatch(false),
    enabled: manageOpen,
  })
  const focusedSet = useMemo(
    () => new Set(personalQuery.data?.targets.filter((t) => t.focused).map((t) => t.symbol)),
    [personalQuery.data?.targets],
  )
  const manageCandidates = useMemo(() => {
    const kw = watchSearch.trim().toUpperCase()
    const rows = watchlistQuery.data?.symbols ?? []
    if (!kw) return rows
    return rows.filter(
      (r) => r.symbol.toUpperCase().includes(kw) || (r.name ?? '').toUpperCase().includes(kw),
    )
  }, [watchlistQuery.data?.symbols, watchSearch])

  const effectiveStrategyIds =
    selectedStrategies.length > 0 ? selectedStrategies : snap?.selected_strategies ?? []

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        title="量化盯盘"
        subtitle="基于内置回测策略与盘中微观共振的实时盯盘信号台"
        right={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setManageOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-elevated"
            >
              <Plus className="h-3.5 w-3.5 text-accent" />
              管理盯盘标的
            </button>
            <button
              type="button"
              onClick={() => setStrategyOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-elevated"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 text-accent" />
              内置策略 ({effectiveStrategyIds.length})
            </button>
            <button
              type="button"
              onClick={() => updateWebPetState({ enabled: !webPet.enabled })}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn border px-2.5 py-1.5 text-xs font-medium',
                webPet.enabled
                  ? 'border-accent/40 bg-accent/10 text-accent hover:bg-accent/20'
                  : 'border-border bg-base text-secondary hover:text-foreground',
              )}
            >
              <Bird className="h-3.5 w-3.5" />
              {webPet.enabled ? '桌宠已开启' : '唤出桌宠'}
            </button>
            <button
              type="button"
              onClick={() => void handleTestPet()}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-secondary hover:bg-elevated hover:text-foreground"
            >
              <Sparkles className="h-3.5 w-3.5" />
              测试播报
            </button>
            <button
              type="button"
              onClick={() => void snapshotQuery.refetch()}
              disabled={snapshotQuery.isFetching}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-secondary hover:bg-elevated hover:text-foreground disabled:opacity-50"
            >
              <RefreshCw className={cn('h-3.5 w-3.5', snapshotQuery.isFetching && 'animate-spin')} />
              刷新
            </button>
          </div>
        }
      />

      <div className="flex-1 min-h-0 overflow-y-auto px-5 py-4">
        <div className="mx-auto flex max-w-[1600px] flex-col gap-4">
          {/* 顶部范围与能力提示 */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="inline-flex items-center rounded-btn border border-border bg-surface p-0.5 text-xs">
              {SCOPE_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setScope(opt.id)}
                  className={cn(
                    'rounded px-3 py-1.5 font-medium transition-colors',
                    scope === opt.id
                      ? 'bg-accent/15 text-accent'
                      : 'text-secondary hover:text-foreground',
                  )}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              {snap && (
                <span
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1',
                    snap.minute_capable
                      ? 'border-bull/30 bg-bull/10 text-bull'
                      : 'border-warning/30 bg-warning/10 text-warning',
                  )}
                >
                  <Activity className="h-3 w-3" />
                  {snap.minute_note}
                </span>
              )}
              {snap?.strategy_notes?.map((note) => (
                <span key={note} className="rounded-full border border-border bg-surface px-2.5 py-1 text-secondary">
                  {note}
                </span>
              ))}
              {snap && !snap.minute_capable && (
                <Link
                  to="/settings?tab=data-sources"
                  className="rounded-btn border border-warning/30 bg-warning/10 px-2 py-1 text-[11px] font-medium text-warning hover:bg-warning/20"
                >
                  配置数据源
                </Link>
              )}
              <Link
                to="/kline-training"
                className="inline-flex items-center gap-1 rounded-btn border border-border bg-surface px-2.5 py-1 text-[11px] text-secondary hover:text-accent"
              >
                去 K 线训练实操
                <ArrowUpRight className="h-3 w-3" />
              </Link>
            </div>
          </div>

          {/* KPI 汇总行 */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-card border border-border bg-surface px-4 py-3">
              <div className="text-[11px] text-secondary">盯盘标的</div>
              <div className="mt-1 flex items-baseline gap-2 num">
                <span className="text-xl font-bold text-foreground">{snap?.summary.total ?? 0}</span>
                <span className="text-[11px] text-muted">
                  持仓 {snap?.summary.holdings_count ?? 0} · 关注 {snap?.summary.focused_count ?? 0}
                </span>
              </div>
            </div>
            <div className="rounded-card border border-border bg-surface px-4 py-3">
              <div className="text-[11px] text-secondary">共振买点</div>
              <div className="mt-1 text-xl font-bold text-bull num">{snap?.summary.buy_count ?? 0}</div>
            </div>
            <div className="rounded-card border border-border bg-surface px-4 py-3">
              <div className="text-[11px] text-secondary">卖点 / 风控预警</div>
              <div className="mt-1 text-xl font-bold text-warning num">{snap?.summary.risk_count ?? 0}</div>
            </div>
            <div className="rounded-card border border-border bg-surface px-4 py-3">
              <div className="text-[11px] text-secondary">池内平均共振分</div>
              <div className="mt-1 text-xl font-bold text-foreground num">
                {snap?.summary.avg_score != null ? snap.summary.avg_score.toFixed(1) : '--'}
              </div>
            </div>
          </div>

          {snapshotQuery.isError && (
            <ErrorState
              title="量化盯盘数据加载失败"
              onRetry={() => void snapshotQuery.refetch()}
            />
          )}

          {/* 主内容：左侧标的信号矩阵 + 右侧信号流水 */}
          {!snapshotQuery.isError && (
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
              <section className="flex min-w-0 flex-col gap-3 xl:col-span-8">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5 text-xs">
                    {(
                      [
                        ['all', '全部'],
                        ['buy', '买点'],
                        ['watch', '观察/持仓'],
                        ['risk', '卖点/风控'],
                      ] as const
                    ).map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => setActionFilter(id)}
                        className={cn(
                          'rounded-btn border px-2.5 py-1',
                          actionFilter === id
                            ? 'border-accent/40 bg-accent/10 font-medium text-accent'
                            : 'border-border bg-surface text-secondary hover:text-foreground',
                        )}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="inline-flex rounded-btn border border-border bg-surface p-0.5">
                    <button
                      type="button"
                      onClick={() => setViewMode('card')}
                      className={cn('rounded p-1.5', viewMode === 'card' ? 'bg-accent/15 text-accent' : 'text-muted hover:text-foreground')}
                      aria-label="卡片视图"
                    >
                      <LayoutGrid className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('table')}
                      className={cn('rounded p-1.5', viewMode === 'table' ? 'bg-accent/15 text-accent' : 'text-muted hover:text-foreground')}
                      aria-label="表格视图"
                    >
                      <List className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {snapshotQuery.isPending && items.length === 0 ? (
                  <div className="rounded-card border border-border bg-surface p-10 text-center text-xs text-muted">
                    正在计算盯盘池量化共振信号…
                  </div>
                ) : filteredItems.length === 0 ? (
                  <div className="rounded-card border border-border bg-surface p-8">
                    <EmptyState
                      title={items.length === 0 ? '当前范围暂无盯盘标的' : '当前筛选无匹配标的'}
                      hint={
                        items.length === 0
                          ? '在自选中点击「加入盯盘」，或登记持仓后即可自动进入量化盯盘。'
                          : '切换上方方向筛选或标的池范围查看全部。'
                      }
                      action={
                        items.length === 0 ? (
                          <button
                            type="button"
                            onClick={() => setManageOpen(true)}
                            className="rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:opacity-90"
                          >
                            从自选加入盯盘
                          </button>
                        ) : undefined
                      }
                    />
                  </div>
                ) : viewMode === 'card' ? (
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {filteredItems.map((item) => {
                      const vm = VERDICT_META[item.verdict]
                      const expanded = expandedSymbol === item.symbol
                      const up = (item.change_pct ?? 0) >= 0
                      return (
                        <article
                          key={item.symbol}
                          className="rounded-card border border-border bg-surface p-3.5 transition-colors hover:border-accent/40"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => openStockPreview({ symbol: item.symbol, name: item.name, navList })}
                              className="min-w-0 text-left hover:text-accent"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="truncate text-sm font-semibold text-foreground">{item.name}</span>
                                <span className="font-mono text-[11px] text-muted">{item.symbol}</span>
                                {item.watch_roles.includes('holdings') && (
                                  <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-600 dark:text-amber-400">
                                    持仓
                                  </span>
                                )}
                                {item.watch_roles.includes('focused') && (
                                  <span className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-medium text-accent">
                                    盯盘
                                  </span>
                                )}
                              </div>
                              <div className="mt-1 flex items-baseline gap-2 font-mono tabular-nums">
                                <span className="text-base font-bold text-foreground">{fmtPrice(item.price)}</span>
                                <span className={cn('text-xs font-semibold', priceColorClass(item.change_pct))}>
                                  {fmtPct(item.change_pct)}
                                </span>
                                {item.pnl_pct != null && (
                                  <span className={cn('text-[11px]', priceColorClass(item.pnl_pct))}>
                                    浮盈 {fmtPct(item.pnl_pct)}
                                  </span>
                                )}
                              </div>
                            </button>

                            <div className="flex flex-col items-end gap-1.5">
                              <div className="flex items-center gap-1.5">
                                <span className={cn('rounded-full border px-2 py-0.5 text-[10px] font-semibold', vm.cls)}>
                                  {vm.label}
                                </span>
                                <span className={cn('rounded px-1.5 py-0.5 font-mono text-xs font-bold num', scoreColor(item.score))}>
                                  {item.score != null ? item.score : '--'}
                                </span>
                              </div>
                              <MiniSparkline points={item.sparkline} up={up} />
                            </div>
                          </div>

                          <div className="mt-2.5 rounded-btn border border-border/60 bg-base/70 px-2.5 py-2 text-xs">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-medium text-foreground">{item.primary_signal.title}</span>
                              <span className="font-mono text-[10px] text-muted">{item.primary_signal.timeframe}</span>
                            </div>
                            <p className="mt-0.5 line-clamp-2 text-[11px] leading-relaxed text-secondary">
                              {item.primary_signal.reason}
                            </p>
                          </div>

                          {item.signals.length > 1 && (
                            <div className="mt-2 flex flex-wrap gap-1">
                              {item.signals.slice(1, 4).map((sig) => (
                                <span
                                  key={sig.signal_id}
                                  className={cn(
                                    'rounded border px-1.5 py-0.5 text-[10px]',
                                    sig.action === 'buy'
                                      ? 'border-bull/25 bg-bull/5 text-bull'
                                      : sig.action === 'risk_warn' || sig.action === 'sell'
                                        ? 'border-warning/25 bg-warning/5 text-warning'
                                        : 'border-border bg-elevated text-secondary',
                                  )}
                                >
                                  {sig.title}
                                </span>
                              ))}
                            </div>
                          )}

                          <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border/60 pt-2 text-[11px]">
                            <button
                              type="button"
                              onClick={() => setExpandedSymbol(expanded ? null : item.symbol)}
                              className="inline-flex items-center gap-1 text-secondary hover:text-foreground"
                            >
                              {expanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                              {expanded ? '收起依据' : '展开依据与参考位'}
                            </button>
                            <div className="flex items-center gap-2">
                              <button
                                type="button"
                                onClick={() => sendToPet(item)}
                                className="inline-flex items-center gap-1 text-secondary hover:text-accent"
                                title="推送到桌宠气泡"
                              >
                                <Send className="h-3 w-3" />
                                推桌宠
                              </button>
                              {item.watch_roles.includes('focused') && (
                                <button
                                  type="button"
                                  disabled={toggleFocus.isPending}
                                  onClick={() => toggleFocus.mutate({ symbol: item.symbol, focused: false })}
                                  className="inline-flex items-center gap-1 text-muted hover:text-danger"
                                >
                                  <Star className="h-3 w-3 fill-current" />
                                  取消盯盘
                                </button>
                              )}
                            </div>
                          </div>

                          {expanded && (
                            <div className="mt-2.5 space-y-2 border-t border-border/60 pt-2.5 text-[11px]">
                              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5">
                                {Object.entries(DIM_LABELS).map(([key, meta]) => {
                                  const val = item.score_breakdown[key as keyof typeof item.score_breakdown]
                                  const missing = item.missing_dims.includes(key)
                                  return (
                                    <div key={key} className="space-y-0.5">
                                      <div className="flex justify-between text-[10px]">
                                        <span className="text-secondary">{meta.label}</span>
                                        <span className="font-mono text-muted">
                                          {missing ? '缺数据' : `${val ?? 0}/${meta.max}`}
                                        </span>
                                      </div>
                                      <div className="h-1.5 overflow-hidden rounded-full bg-elevated">
                                        {!missing && val != null && (
                                          <div
                                            className="h-full rounded-full bg-accent"
                                            style={{ width: `${Math.min(100, (val / meta.max) * 100)}%` }}
                                          />
                                        )}
                                      </div>
                                    </div>
                                  )
                                })}
                              </div>
                              <div className="grid grid-cols-3 gap-2 rounded-btn bg-elevated/60 p-2 font-mono text-[10px] num">
                                <div>
                                  <span className="text-muted">MA20 </span>
                                  <span>{fmtPrice(item.references.ma20)}</span>
                                </div>
                                <div>
                                  <span className="text-muted">前10高 </span>
                                  <span>{fmtPrice(item.references.prior_high_10d)}</span>
                                </div>
                                <div>
                                  <span className="text-muted">VWAP </span>
                                  <span>{fmtPrice(item.references.vwap)}</span>
                                </div>
                                <div>
                                  <span className="text-muted">止损参考 </span>
                                  <span className="text-bear">{fmtPrice(item.references.stop_loss_ref)}</span>
                                </div>
                                <div>
                                  <span className="text-muted">止盈参考 </span>
                                  <span className="text-bull">{fmtPrice(item.references.take_profit_ref)}</span>
                                </div>
                                <div>
                                  <span className="text-muted">量比 </span>
                                  <span>{item.references.vol_ratio_5d != null ? `${item.references.vol_ratio_5d.toFixed(2)}x` : '--'}</span>
                                </div>
                              </div>
                            </div>
                          )}
                        </article>
                      )
                    })}
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-card border border-border bg-surface">
                    <table className="w-full min-w-[780px] text-xs">
                      <thead className="border-b border-border bg-elevated/50 text-left text-[11px] text-secondary">
                        <tr>
                          <th className="px-3 py-2">标的</th>
                          <th className="px-3 py-2 text-right">现价 / 涨跌</th>
                          <th className="px-3 py-2 text-center">共振分</th>
                          <th className="px-3 py-2">判定 / 主信号</th>
                          <th className="px-3 py-2">分时</th>
                          <th className="px-3 py-2 text-right">止损参考</th>
                          <th className="px-3 py-2 text-right">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {filteredItems.map((item) => {
                          const vm = VERDICT_META[item.verdict]
                          return (
                            <tr key={item.symbol} className="hover:bg-elevated/40">
                              <td className="px-3 py-2">
                                <button
                                  type="button"
                                  onClick={() => openStockPreview({ symbol: item.symbol, name: item.name, navList })}
                                  className="text-left hover:text-accent"
                                >
                                  <div className="font-medium text-foreground">{item.name}</div>
                                  <div className="font-mono text-[10px] text-muted">{item.symbol}</div>
                                </button>
                              </td>
                              <td className="px-3 py-2 text-right font-mono tabular-nums">
                                <div className="font-semibold text-foreground">{fmtPrice(item.price)}</div>
                                <div className={cn('text-[10px]', priceColorClass(item.change_pct))}>
                                  {fmtPct(item.change_pct)}
                                </div>
                              </td>
                              <td className="px-3 py-2 text-center">
                                <span className={cn('inline-block rounded px-1.5 py-0.5 font-mono text-xs font-bold', scoreColor(item.score))}>
                                  {item.score ?? '--'}
                                </span>
                              </td>
                              <td className="px-3 py-2">
                                <span className={cn('mr-1.5 rounded-full border px-1.5 py-0.5 text-[10px] font-medium', vm.cls)}>
                                  {vm.label}
                                </span>
                                <span className="text-foreground">{item.primary_signal.title}</span>
                              </td>
                              <td className="px-3 py-2">
                                <MiniSparkline points={item.sparkline} up={(item.change_pct ?? 0) >= 0} />
                              </td>
                              <td className="px-3 py-2 text-right font-mono text-bear">
                                {fmtPrice(item.references.stop_loss_ref)}
                              </td>
                              <td className="px-3 py-2 text-right">
                                <button
                                  type="button"
                                  onClick={() => sendToPet(item)}
                                  className="text-[11px] text-accent hover:underline"
                                >
                                  推桌宠
                                </button>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              {/* 右侧：实时量化信号流 */}
              <aside className="flex flex-col gap-3 xl:col-span-4">
                <section className="rounded-card border border-border bg-surface p-3.5">
                  <div className="mb-2 flex items-center justify-between gap-2 border-b border-border/60 pb-2">
                    <h2 className="text-sm font-semibold text-foreground">实时量化信号流</h2>
                    <div className="flex items-center gap-1 text-[10px]">
                      {(
                        [
                          ['all', '全部'],
                          ['buy', '买'],
                          ['sell', '卖'],
                          ['risk_warn', '警'],
                        ] as const
                      ).map(([id, label]) => (
                        <button
                          key={id}
                          type="button"
                          onClick={() => setFeedFilter(id)}
                          className={cn(
                            'rounded px-1.5 py-0.5',
                            feedFilter === id ? 'bg-accent/15 font-medium text-accent' : 'text-muted hover:text-foreground',
                          )}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                  {filteredFeed.length === 0 ? (
                    <div className="py-8 text-center text-xs text-muted">暂无匹配的量化信号</div>
                  ) : (
                    <ul className="max-h-[560px] space-y-2 overflow-y-auto pr-1">
                      {filteredFeed.map((sig: QuantSignalItem, idx) => (
                        <li key={`${sig.symbol}-${sig.signal_id}-${idx}`}>
                          <button
                            type="button"
                            onClick={() => {
                              if (sig.symbol) {
                                openStockPreview({ symbol: sig.symbol, name: sig.name, navList })
                              }
                            }}
                            className="w-full rounded-btn border border-border/60 bg-base/70 p-2.5 text-left transition-colors hover:border-accent/40 hover:bg-elevated"
                          >
                            <div className="flex items-center justify-between gap-2 text-[11px]">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span
                                  className={cn(
                                    'shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold',
                                    sig.action === 'buy'
                                      ? 'bg-bull/15 text-bull'
                                      : sig.action === 'risk_warn'
                                        ? 'bg-danger/15 text-danger'
                                        : sig.action === 'sell'
                                          ? 'bg-warning/15 text-warning'
                                          : 'bg-accent/15 text-accent',
                                  )}
                                >
                                  {sig.action === 'buy' ? '买点' : sig.action === 'risk_warn' ? '预警' : sig.action === 'sell' ? '卖点' : '观察'}
                                </span>
                                <span className="truncate font-semibold text-foreground">{sig.name || sig.symbol}</span>
                              </div>
                              <span className="shrink-0 font-mono text-[10px] text-muted">强度 {sig.strength}</span>
                            </div>
                            <div className="mt-1 text-xs font-medium text-foreground">{sig.title}</div>
                            <p className="mt-0.5 text-[11px] leading-relaxed text-secondary">{sig.reason}</p>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="rounded-card border border-border bg-surface p-3.5 text-xs text-secondary">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-foreground">
                    <AlertTriangle className="h-3.5 w-3.5 text-accent" />
                    信号源说明（内置）
                  </div>
                  <p className="leading-relaxed text-[11px]">
                    当前信号由内置回测策略（含
                    <strong className="mx-0.5 text-foreground">量化盯盘·趋势平台共振</strong>
                    ，2021–2026 回测年化 +26.97% / 回撤 -18.72% / 夏普 1.13 / 2018–2020 OOS +20.12%）与盘中微观共振实时生成。
                    数据模型已预留 <code className="rounded bg-elevated px-1">source</code> / <code className="rounded bg-elevated px-1">provider</code> 字段，后续可直接扩展外部量化推送（Qlib / vn.py / 缠论 / Webhook）。
                  </p>
                </section>
              </aside>
            </div>
          )}
        </div>
      </div>

      {/* 管理盯盘标的弹窗 */}
      {manageOpen && (
        <Modal
          onClose={() => setManageOpen(false)}
          ariaLabel="管理盯盘标的"
          panelClassName="w-[92vw] max-w-lg rounded-card border border-border bg-surface p-4"
        >
          <div className="mb-3 flex items-center justify-between border-b border-border/60 pb-2">
            <h3 className="text-sm font-semibold text-foreground">从自选勾选盯盘标的</h3>
            <button type="button" onClick={() => setManageOpen(false)} className="text-muted hover:text-foreground">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="relative mb-2.5">
            <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-muted" />
            <input
              type="text"
              value={watchSearch}
              onChange={(e) => setWatchSearch(e.target.value)}
              placeholder="搜索代码或名称…"
              className="w-full rounded-btn border border-border bg-base py-1.5 pl-8 pr-3 text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </div>
          <div className="max-h-72 divide-y divide-border/60 overflow-y-auto">
            {manageCandidates.length === 0 ? (
              <div className="py-8 text-center text-xs text-muted">
                {watchlistQuery.isPending ? '正在读取自选股…' : '暂无匹配的自选标的，请先在「自选」页添加股票。'}
              </div>
            ) : (
              manageCandidates.map((entry) => {
                const isFocused = focusedSet.has(entry.symbol)
                return (
                  <div key={entry.symbol} className="flex items-center justify-between gap-2 py-2 text-xs">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-foreground">{entry.name || entry.symbol}</div>
                      <div className="font-mono text-[10px] text-muted">{entry.symbol}</div>
                    </div>
                    <button
                      type="button"
                      disabled={toggleFocus.isPending}
                      onClick={() => toggleFocus.mutate({ symbol: entry.symbol, focused: !isFocused })}
                      className={cn(
                        'inline-flex items-center gap-1 rounded-btn border px-2.5 py-1 text-[11px] font-medium',
                        isFocused
                          ? 'border-accent/40 bg-accent/15 text-accent'
                          : 'border-border bg-base text-secondary hover:text-foreground',
                      )}
                    >
                      <Star className={cn('h-3 w-3', isFocused && 'fill-current')} />
                      {isFocused ? '已盯盘' : '加入盯盘'}
                    </button>
                  </div>
                )
              })
            )}
          </div>
        </Modal>
      )}

      {/* 内置量化策略配置弹窗 */}
      {strategyOpen && (
        <Modal
          onClose={() => setStrategyOpen(false)}
          ariaLabel="选择内置量化策略"
          panelClassName="w-[92vw] max-w-2xl rounded-card border border-border bg-surface p-4"
        >
          <div className="mb-3 flex items-center justify-between border-b border-border/60 pb-2">
            <div>
              <h3 className="text-sm font-semibold text-foreground">内置量化策略共振池</h3>
              <p className="text-[11px] text-secondary">勾选参与量化盯盘共振提示的策略，展示值为本地实测回测业绩</p>
            </div>
            <button type="button" onClick={() => setStrategyOpen(false)} className="text-muted hover:text-foreground">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
            {(snap?.strategy_catalog ?? []).slice(0, 20).map((st) => {
              const checked = effectiveStrategyIds.includes(st.id)
              const vs = st.validation_summary
              return (
                <label
                  key={st.id}
                  className={cn(
                    'flex cursor-pointer items-start gap-2.5 rounded-btn border p-2.5 text-xs transition-colors',
                    checked ? 'border-accent/40 bg-accent/5' : 'border-border bg-base hover:bg-elevated/60',
                  )}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => {
                      const next = checked
                        ? effectiveStrategyIds.filter((id) => id !== st.id)
                        : [...effectiveStrategyIds, st.id]
                      setSelectedStrategies(next)
                      saveStrategies(next)
                    }}
                    className="mt-0.5 rounded border-border accent-[var(--accent)]"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">
                        {st.name}
                        {st.is_default && (
                          <span className="ml-1.5 rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-normal text-accent">
                            推荐
                          </span>
                        )}
                      </span>
                      {vs?.annual_return_pct != null && (
                        <span className="font-mono text-[11px] num">
                          <span className={vs.annual_return_pct >= 0 ? 'text-bull font-semibold' : 'text-bear'}>
                            年化 {vs.annual_return_pct >= 0 ? '+' : ''}{vs.annual_return_pct.toFixed(1)}%
                          </span>
                          {vs.sharpe != null && <span className="ml-2 text-muted">夏普 {vs.sharpe.toFixed(2)}</span>}
                          {vs.max_drawdown_pct != null && <span className="ml-2 text-muted">回撤 {vs.max_drawdown_pct.toFixed(1)}%</span>}
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 text-[11px] text-secondary">{st.description}</p>
                  </div>
                </label>
              )
            })}
          </div>
          <div className="mt-3 flex items-center justify-between border-t border-border/60 pt-2.5 text-xs">
            <Link to="/backtest" className="text-accent hover:underline inline-flex items-center gap-1">
              前往回测中心自行验证
              <ArrowUpRight className="h-3 w-3" />
            </Link>
            <button
              type="button"
              onClick={() => setStrategyOpen(false)}
              className="rounded-btn bg-accent px-3 py-1.5 font-medium text-white hover:opacity-90"
            >
              完成
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}
