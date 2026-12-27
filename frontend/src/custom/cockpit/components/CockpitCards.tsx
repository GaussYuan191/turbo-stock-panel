import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  CalendarClock,
  CheckCircle2,
  CheckSquare,
  ClipboardCheck,
  Crosshair,
  Plus,
  Scissors,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  TrendingUp,
  Zap,
} from 'lucide-react'
import {
  api,
  type CockpitActionItem,
  type CockpitHoldingItem,
  type CockpitPlanItem,
  type CockpitSession,
  type CockpitSnapshot,
  type JournalPlanVerdict,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { regimeBadgeCls, regimeShortLabel } from '@/lib/strategyRegime'
import { toast } from '@/components/Toast'
import type { NavItem } from '@/lib/listNav'
import type { QuantWatchSnapshot } from '@/custom/quant-watch/api'

const CHECKLIST_DEF: Record<CockpitSession, Array<{ id: string; label: string; autoKey?: string }>> = {
  pre_open: [
    { id: 'regime', label: '确认市场环境与仓位上限', autoKey: 'regime_ready' },
    { id: 'events', label: '排查持仓 7 日财报/解禁雷区' },
    { id: 'plans', label: '确认今日 If-Then 预案已转监控', autoKey: 'plans_linked' },
    { id: 'stops', label: '确认持仓均已设止损线', autoKey: 'all_protected' },
  ],
  auction: [
    { id: 'auction_scan', label: '核查集合竞价高开/低开异常' },
    { id: 'plan_open', label: '对照预案验证真抢筹 vs 诱多' },
    { id: 'ladder', label: '观察连板梯队晋级与高标反馈' },
  ],
  intraday: [
    { id: 'stops_watch', label: '盯紧逼近/破位止损批次', autoKey: 'no_breach' },
    { id: 'discipline', label: '开仓前必做 1R 仓位体检' },
    { id: 'alerts', label: '跟进已触发监控告警与异动' },
  ],
  tail: [
    { id: 'resonance', label: '筛选跨策略共振候选' },
    { id: 't1_check', label: '核查 T+1 可卖持仓去留' },
    { id: 'closing_flow', label: '对照尾盘主动承接/撤退信号' },
  ],
  post_close: [
    { id: 'import_csv', label: '对账并归档今日交割单/平仓' },
    { id: 'verify_plan', label: '执行昨日预案自动验真' },
    { id: 'journal', label: '记录今日复盘与明日预案', autoKey: 'journal_written' },
  ],
}

const VERDICT_META: Record<string, { label: string; cls: string }> = {
  matched: { label: '符合预期', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400' },
  exceeded: { label: '超预期', cls: 'border-bull/30 bg-bull/10 text-bull' },
  missed: { label: '不及预期', cls: 'border-bear/30 bg-bear/10 text-bear' },
  untriggered: { label: '未触发', cls: 'border-border bg-elevated text-muted' },
  pending: { label: '待核验', cls: 'border-warning/30 bg-warning/10 text-warning' },
}

export function MarketPulseStrip({
  snap,
  onOpenStock,
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string, name?: string, navList?: NavItem[]) => void
}) {
  const indices = snap?.core_indices ?? []
  const regime = snap?.market_regime
  const idxNav: NavItem[] = indices.map(i => ({ symbol: i.symbol, name: i.name }))

  return (
    <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-card border border-border bg-surface px-3.5 py-2">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        {indices.length === 0 ? (
          <span className="text-[11px] text-muted">核心指数缓存暂未就绪</span>
        ) : (
          indices.map(idx => (
            <button
              key={idx.symbol}
              type="button"
              onClick={() => onOpenStock(idx.symbol, idx.name, idxNav)}
              className="inline-flex items-baseline gap-1.5 text-left hover:text-accent cursor-pointer"
            >
              <span className="text-[11px] font-medium text-secondary">{idx.name}</span>
              <span className="font-mono text-xs font-semibold tabular-nums text-foreground">
                {idx.price != null ? idx.price.toFixed(2) : '—'}
              </span>
              {idx.change_pct != null && (
                <span className={cn('font-mono text-[11px] font-medium tabular-nums', priceColorClass(idx.change_pct / 100))}>
                  {fmtPct(idx.change_pct / 100)}
                </span>
              )}
              {idx.is_live && <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" title="实时快照" />}
            </button>
          ))
        )}
      </div>

      {regime?.ready && (
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <Link
            to="/regime"
            className="inline-flex items-center gap-1 rounded-full border border-border bg-base px-2 py-0.5 font-medium text-foreground hover:border-accent/40 hover:text-accent"
          >
            <span>{regime.label}</span>
            {regime.score != null && <span className="font-mono text-accent">{regime.score}分</span>}
          </Link>
          {regime.phase_label && (
            <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent">
              周期·{regime.phase_label}
            </span>
          )}
          {regime.breadth_up_pct != null && (
            <span className="font-mono tabular-nums text-secondary">
              上涨 <span className={regime.breadth_up_pct >= 50 ? 'text-bull font-medium' : 'text-bear font-medium'}>{regime.breadth_up_pct.toFixed(1)}%</span>
              {regime.up_count != null && regime.down_count != null && (
                <span className="ml-1 text-[10px] text-muted">({regime.up_count}/{regime.down_count})</span>
              )}
            </span>
          )}
          {regime.limit_up != null && regime.limit_down != null && (
            <span className="font-mono tabular-nums text-[11px]">
              <span className="text-bull">涨停{regime.limit_up}</span>
              <span className="mx-1 text-muted">/</span>
              <span className="text-bear">跌停{regime.limit_down}</span>
            </span>
          )}
          {regime.seal_rate_pct != null && (
            <span className="hidden xl:inline font-mono text-[10px] text-muted">封板率 {regime.seal_rate_pct.toFixed(0)}%</span>
          )}
          {regime.max_consecutive != null && regime.max_consecutive > 0 && (
            <span className="hidden xl:inline font-mono text-[10px] text-muted">最高{regime.max_consecutive}板</span>
          )}
        </div>
      )}
    </div>
  )
}

export function SessionChecklistBar({
  session,
  tradeDate,
  snap,
}: {
  session: CockpitSession
  tradeDate?: string
  snap?: CockpitSnapshot
}) {
  const storageKey = `tsp.cockpit.checklist.${tradeDate ?? 'today'}.${session}`
  const [checkedMap, setCheckedMap] = useState<Record<string, boolean>>({})

  useEffect(() => {
    try {
      const raw = localStorage.getItem(storageKey)
      setCheckedMap(raw ? JSON.parse(raw) : {})
    } catch {
      setCheckedMap({})
    }
  }, [storageKey])

  const items = CHECKLIST_DEF[session]
  const autoDone = (autoKey?: string): boolean => {
    if (!autoKey || !snap) return false
    if (autoKey === 'regime_ready') return Boolean(snap.market_regime.ready)
    if (autoKey === 'all_protected') return snap.holdings.count > 0 && (snap.holdings.unprotected_count ?? 0) === 0
    if (autoKey === 'no_breach') return (snap.holdings.breached_stop_count ?? 0) === 0
    if (autoKey === 'journal_written') return Boolean(snap.today_journal_written)
    if (autoKey === 'plans_linked') {
      const structured = snap.active_plans.items.filter(
        p => p.symbol && p.condition_type && p.condition_type !== 'text' && p.trigger_value != null,
      )
      return structured.length > 0 && structured.every(p => Boolean(p.linked_rule_id))
    }
    return false
  }

  const toggle = (id: string) => {
    setCheckedMap(prev => {
      const next = { ...prev, [id]: !prev[id] }
      try {
        localStorage.setItem(storageKey, JSON.stringify(next))
      } catch {
        // ignore storage quota errors
      }
      return next
    })
  }

  const doneCount = items.filter(it => checkedMap[it.id] || autoDone(it.autoKey)).length

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-card border border-border/70 bg-base/40 px-3 py-1.5 text-[11px]">
      <span className="font-medium text-secondary shrink-0">
        本时段检查清单
        <span className="ml-1.5 rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-accent">
          {doneCount}/{items.length}
        </span>
      </span>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {items.map(it => {
          const isAuto = autoDone(it.autoKey)
          const done = Boolean(checkedMap[it.id]) || isAuto
          return (
            <button
              key={it.id}
              type="button"
              onClick={() => toggle(it.id)}
              className={cn(
                'inline-flex items-center gap-1 transition-colors cursor-pointer',
                done ? 'text-emerald-600 dark:text-emerald-400 line-through decoration-emerald-500/40' : 'text-secondary hover:text-foreground',
              )}
            >
              {done ? <CheckSquare className="h-3.5 w-3.5 shrink-0" /> : <Square className="h-3.5 w-3.5 shrink-0 text-muted" />}
              <span>{it.label}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

export function ActionQueueStrip({
  items,
  onAction,
}: {
  items: CockpitActionItem[]
  onAction: (item: CockpitActionItem) => void
}) {
  if (!items || items.length === 0) return null
  return (
    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
      {items.map(item => {
        const toneCls =
          item.severity === 'danger'
            ? 'border-danger/35 bg-danger/[0.06]'
            : item.severity === 'warn'
              ? 'border-warning/35 bg-warning/[0.06]'
              : 'border-accent/25 bg-accent/[0.05]'
        const iconCls =
          item.severity === 'danger' ? 'text-danger' : item.severity === 'warn' ? 'text-warning' : 'text-accent'
        return (
          <div
            key={item.id}
            className={cn('flex items-center justify-between gap-2 rounded-card border px-3 py-2 text-xs', toneCls)}
          >
            <div className="flex min-w-0 items-start gap-2">
              {item.severity === 'danger' ? (
                <AlertTriangle className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', iconCls)} />
              ) : (
                <Zap className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', iconCls)} />
              )}
              <div className="min-w-0">
                <div className="font-medium text-foreground truncate">{item.title}</div>
                <div className="text-[10px] text-secondary truncate">{item.detail}</div>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onAction(item)}
              className={cn(
                'shrink-0 rounded-btn border px-2 py-1 text-[10px] font-medium cursor-pointer transition-colors',
                item.severity === 'danger'
                  ? 'border-danger/40 bg-danger/10 text-danger hover:bg-danger/15'
                  : item.severity === 'warn'
                    ? 'border-warning/40 bg-warning/10 text-warning hover:bg-warning/15'
                    : 'border-accent/35 bg-accent/10 text-accent hover:bg-accent/15',
              )}
            >
              {item.cta_label}
            </button>
          </div>
        )
      })}
    </div>
  )
}

export function HoldingsRiskCard({
  snap,
  onOpenStock,
  onOpenRiskCheck,
  onEditStop,
  onCloseLot,
  title = '持仓风控（按紧急度排序）',
  showT1Filter = false,
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string, name?: string, navList?: NavItem[]) => void
  onOpenRiskCheck: (symbol: string, name?: string) => void
  onEditStop: (lot: CockpitHoldingItem) => void
  onCloseLot: (lot: CockpitHoldingItem) => void
  title?: string
  showT1Filter?: boolean
}) {
  const [onlySellable, setOnlySellable] = useState(false)
  const rawItems = snap?.holdings.items ?? []
  const items = onlySellable ? rawItems.filter(h => h.t1_locked !== true) : rawItems
  const navList: NavItem[] = items.map(h => ({ symbol: h.symbol, name: h.name }))

  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <TrendingUp className="h-4 w-4 text-accent" />
          {title}
          {snap && snap.holdings.weight_basis === 'holdings_only' && snap.holdings.count > 0 && (
            <span className="rounded border border-border bg-elevated px-1.5 py-0.5 text-[10px] font-normal text-muted">
              按持仓市值口径
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2.5 text-[11px]">
          {showT1Filter && (
            <div className="inline-flex rounded-full border border-border bg-base p-0.5 text-[10px]">
              <button
                type="button"
                onClick={() => setOnlySellable(false)}
                className={cn('rounded-full px-2 py-0.5 cursor-pointer', !onlySellable ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
              >
                全部
              </button>
              <button
                type="button"
                onClick={() => setOnlySellable(true)}
                className={cn('rounded-full px-2 py-0.5 cursor-pointer', onlySellable ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
              >
                仅可卖(T+1)
              </button>
            </div>
          )}
          <Link to="/research/portfolio" className="text-secondary hover:text-accent">持仓总览</Link>
          <Link to="/lots" className="text-accent hover:underline inline-flex items-center gap-0.5">
            批次 / 交割单 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>

      {(snap?.holdings.concentration_warnings.length ?? 0) > 0 && (
        <div className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            集中度预警：{snap!.holdings.concentration_warnings.map(w => `${w.name || w.symbol} ${w.weight_pct}%`).join('、')}
            （超 {snap!.holdings.concentration_warnings[0].threshold_pct}%
            {snap!.holdings.cash_configured ? '' : '，尚未录入账户现金'}）
          </span>
        </div>
      )}

      {!snap || items.length === 0 ? (
        <div className="py-8 text-center text-xs text-muted">
          {onlySellable
            ? '当前无 T+1 可卖持仓。'
            : '暂无登记的实盘持仓。可在「持仓提醒」导入同花顺交割单或从个股「仓位体检」一键记入。'}
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50 max-h-[420px] overflow-y-auto">
          {items.slice(0, 20).map(h => {
            const breached = h.dist_to_stop_pct != null && h.dist_to_stop_pct <= 0
            const dangerStop = h.dist_to_stop_pct != null && h.dist_to_stop_pct <= 2.0
            const displayName = h.name && h.name !== h.symbol ? h.name : h.symbol
            return (
              <div key={h.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <button
                    type="button"
                    onClick={() => onOpenStock(h.symbol, displayName, navList)}
                    title={`${displayName} (${h.symbol})`}
                    className="flex flex-col min-w-0 text-left hover:text-accent cursor-pointer"
                  >
                    <div className="flex items-center gap-1.5">
                      <span className="font-medium text-foreground truncate max-w-44">{displayName}</span>
                      <span className="font-mono text-[10px] text-muted shrink-0">{h.symbol}</span>
                      {h.asset_type === 'etf' ? (
                        <span className="rounded border border-border bg-elevated px-1 text-[9px] leading-4 text-secondary">ETF</span>
                      ) : h.t1_locked === true ? (
                        <span className="rounded border border-warning/35 bg-warning/10 px-1 text-[9px] leading-4 text-warning">T+1锁定</span>
                      ) : h.t1_locked === false ? (
                        <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1 text-[9px] leading-4 text-emerald-600 dark:text-emerald-400">可卖</span>
                      ) : null}
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[10px] text-muted font-mono tabular-nums">
                      <span>{h.qty}股 · 成本{fmtPrice(h.cost_price)}</span>
                      {h.weight_pct != null && <span>占比{h.weight_pct.toFixed(1)}%</span>}
                      {h.stop_type_label && (
                        <span className="rounded bg-elevated px-1 font-sans text-secondary">
                          {h.stop_type_label} {h.stop_price != null ? `¥${fmtPrice(h.stop_price)}` : ''}
                        </span>
                      )}
                      {h.target_price != null && h.dist_to_target_pct != null && (
                        <span className="text-secondary">距止盈 {h.dist_to_target_pct.toFixed(1)}%</span>
                      )}
                    </div>
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2.5 font-mono tabular-nums shrink-0">
                  <div className="text-right min-w-[68px]">
                    <div className="text-foreground">{h.last_price != null ? fmtPrice(h.last_price) : '—'}</div>
                    {h.change_pct != null && (
                      <div className={cn('text-[10px]', priceColorClass(h.change_pct / 100))}>
                        {h.change_pct >= 0 ? '+' : ''}{h.change_pct.toFixed(2)}%
                      </div>
                    )}
                  </div>

                  <div className="text-right min-w-[74px]">
                    <div className={cn('font-medium', priceColorClass((h.pnl_pct ?? 0) / 100))}>
                      {h.pnl_pct != null ? `${h.pnl_pct >= 0 ? '+' : ''}${h.pnl_pct.toFixed(2)}%` : '—'}
                    </div>
                    {h.unrealized_pnl_yuan != null && (
                      <div className={cn('text-[10px]', priceColorClass(h.unrealized_pnl_yuan))}>
                        {h.unrealized_pnl_yuan >= 0 ? '+' : ''}¥{Math.round(h.unrealized_pnl_yuan).toLocaleString()}
                      </div>
                    )}
                  </div>

                  <div className="text-right min-w-[82px]">
                    {h.dist_to_stop_pct != null ? (
                      <>
                        <div className={cn('text-[11px]', breached ? 'text-danger font-bold' : dangerStop ? 'text-danger font-semibold' : 'text-secondary')}>
                          {breached ? `破位 ${h.dist_to_stop_pct.toFixed(1)}%` : `距止损 ${h.dist_to_stop_pct.toFixed(1)}%`}
                        </div>
                        {h.risk_to_stop_yuan != null && h.risk_to_stop_yuan > 0 && (
                          <div className="text-[10px] text-muted">风险¥{Math.round(h.risk_to_stop_yuan).toLocaleString()}</div>
                        )}
                      </>
                    ) : (
                      <span className="inline-flex items-center gap-0.5 rounded border border-warning/40 bg-warning/10 px-1.5 py-0.5 font-sans text-[10px] text-warning">
                        未设止损
                      </span>
                    )}
                  </div>

                  <div className="flex items-center gap-1 font-sans">
                    <button
                      type="button"
                      onClick={() => onEditStop(h)}
                      title="快捷设置静态/移动/保本止损"
                      className="inline-flex items-center gap-0.5 rounded-btn border border-border bg-base px-1.5 py-1 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
                    >
                      <ShieldCheck className="h-3 w-3" />设止损
                    </button>
                    <button
                      type="button"
                      onClick={() => onCloseLot(h)}
                      title="快捷减仓或平仓归档"
                      className="inline-flex items-center gap-0.5 rounded-btn border border-border bg-base px-1.5 py-1 text-[10px] text-secondary hover:border-danger/40 hover:text-danger cursor-pointer"
                    >
                      <Scissors className="h-3 w-3" />减仓
                    </button>
                    <button
                      type="button"
                      onClick={() => onOpenRiskCheck(h.symbol, displayName)}
                      title="打开 1R 仓位体检"
                      className="hidden sm:inline-flex items-center gap-0.5 rounded-btn border border-border bg-base px-1.5 py-1 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
                    >
                      <Crosshair className="h-3 w-3" />1R
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

export function PlansCard({
  snap,
  onOpenStock,
  onOpenRiskCheck,
  onToMonitor,
  pending,
  showVerify = false,
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string, name?: string) => void
  onOpenRiskCheck: (symbol: string, name?: string) => void
  onToMonitor: (planDate: string, planId: string) => void
  pending: boolean
  showVerify?: boolean
}) {
  const qc = useQueryClient()
  const [showAdd, setShowAdd] = useState(false)
  const [symbol, setSymbol] = useState('')
  const [ctype, setCtype] = useState<'price_above' | 'price_below' | 'pct_above' | 'pct_below' | 'text'>('price_above')
  const [triggerVal, setTriggerVal] = useState('')
  const [actionText, setActionText] = useState('')
  const [createMonitor, setCreateMonitor] = useState(true)
  const [verdicts, setVerdicts] = useState<Record<string, JournalPlanVerdict>>({})

  const addPlan = useMutation({
    mutationFn: () => {
      const sym = symbol.trim().toUpperCase()
      const tv = triggerVal.trim() !== '' ? Number(triggerVal) : null
      if (ctype !== 'text' && (tv == null || !Number.isFinite(tv))) {
        throw new Error('请填写有效的触发阈值')
      }
      if (!sym && !actionText.trim()) {
        throw new Error('请填写证券代码或执行动作')
      }
      return api.cockpitQuickPlan({
        symbol: sym,
        condition_type: ctype,
        trigger_value: tv,
        action: actionText.trim() || '执行预案',
        trade_date: snap?.trade_date,
        create_monitor: Boolean(createMonitor && sym && ctype !== 'text' && tv != null),
      })
    },
    onSuccess: res => {
      qc.invalidateQueries({ queryKey: ['cockpit-snapshot'] })
      if (res.rule) qc.invalidateQueries({ queryKey: QK.monitorRules })
      setSymbol('')
      setTriggerVal('')
      setActionText('')
      setShowAdd(false)
      toast(res.rule ? '已添加预案并同步生成盘中监控规则' : '已添加 If-Then 预案', 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const verifyPlans = useMutation({
    mutationFn: () => api.journalVerifyPlans(snap?.trade_date || ''),
    onSuccess: res => {
      const map: Record<string, JournalPlanVerdict> = {}
      for (const v of res.verdicts ?? []) {
        map[v.plan_id] = v
      }
      setVerdicts(map)
      toast(
        res.verified_count > 0 ? `已完成 ${res.verified_count} 条预案盘后自动初判` : '暂无可自动验真的结构化预案',
        'success',
      )
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const items: CockpitPlanItem[] = snap?.active_plans.items ?? []

  return (
    <section id="cockpit-plans-section" className="rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <ClipboardCheck className="h-4 w-4 text-accent" />
          If-Then 作战预案
          {items.length > 0 && (
            <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] font-normal text-secondary">
              {items.length}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 text-[11px]">
          {showVerify && snap?.trade_date && (
            <button
              type="button"
              disabled={verifyPlans.isPending}
              onClick={() => verifyPlans.mutate()}
              className="rounded-btn border border-border bg-base px-2 py-0.5 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
            >
              {verifyPlans.isPending ? '验真中…' : '一键验真'}
            </button>
          )}
          <button
            type="button"
            onClick={() => setShowAdd(v => !v)}
            className="inline-flex items-center gap-0.5 rounded-btn border border-accent/35 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent hover:bg-accent/15 cursor-pointer"
          >
            <Plus className="h-3 w-3" />记预案
          </button>
          <Link to="/journal" className="text-accent hover:underline inline-flex items-center gap-0.5">
            复盘页 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>

      {showAdd && (
        <div className="mt-2.5 rounded-lg border border-accent/25 bg-base/70 p-2.5 space-y-2 text-xs">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <input
              type="text"
              value={symbol}
              onChange={e => setSymbol(e.target.value)}
              placeholder="代码如 600519.SH"
              className="rounded-btn border border-border bg-surface px-2 py-1 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none"
            />
            <select
              value={ctype}
              onChange={e => setCtype(e.target.value as typeof ctype)}
              className="rounded-btn border border-border bg-surface px-2 py-1 text-[11px] text-foreground focus:border-accent focus:outline-none"
            >
              <option value="price_above">突破价格 ≥</option>
              <option value="price_below">跌破价格 ≤</option>
              <option value="pct_above">涨幅 ≥ (%)</option>
              <option value="pct_below">跌幅 ≤ (%)</option>
              <option value="text">纯文本备忘</option>
            </select>
            <input
              type="number"
              step="0.01"
              disabled={ctype === 'text'}
              value={triggerVal}
              onChange={e => setTriggerVal(e.target.value)}
              placeholder={ctype.startsWith('pct_') ? '阈值 %' : '触发价 ¥'}
              className="rounded-btn border border-border bg-surface px-2 py-1 font-mono text-[11px] text-foreground focus:border-accent focus:outline-none disabled:opacity-50"
            />
            <input
              type="text"
              value={actionText}
              onChange={e => setActionText(e.target.value)}
              placeholder="动作如 试仓1R / 止盈半仓"
              className="rounded-btn border border-border bg-surface px-2 py-1 text-[11px] text-foreground focus:border-accent focus:outline-none"
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex items-center gap-1.5 text-[11px] text-secondary cursor-pointer">
              <input
                type="checkbox"
                checked={createMonitor}
                onChange={e => setCreateMonitor(e.target.checked)}
                disabled={ctype === 'text'}
              />
              同时生成盘中预警规则
            </label>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setShowAdd(false)}
                className="rounded-btn border border-border px-2 py-0.5 text-[10px] text-secondary cursor-pointer"
              >
                取消
              </button>
              <button
                type="button"
                disabled={addPlan.isPending}
                onClick={() => addPlan.mutate()}
                className="rounded-btn bg-accent px-2.5 py-0.5 text-[10px] font-medium text-white hover:bg-accent/90 disabled:opacity-60 cursor-pointer"
              >
                {addPlan.isPending ? '保存中…' : '保存预案'}
              </button>
            </div>
          </div>
        </div>
      )}

      {items.length === 0 ? (
        <div className="py-8 text-center text-xs text-muted">
          暂无生效中的明日预案。点击右上角「+ 记预案」可直接录入并同步盘中预警。
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50">
          {items.map(p => {
            const v = verdicts[p.id]
            const vMeta = v ? VERDICT_META[v.verdict] || VERDICT_META.pending : null
            return (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {p.symbol ? (
                      <button
                        type="button"
                        onClick={() => onOpenStock(p.symbol!, p.name)}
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
                    {p.triggered_now ? (
                      <span className="rounded-full border border-warning/40 bg-warning/15 px-1.5 py-0 text-[10px] font-semibold text-warning">
                        已触发
                      </span>
                    ) : p.distance_pct != null ? (
                      <span className="font-mono text-[10px] text-muted">
                        距触发 {p.distance_pct >= 0 ? '+' : ''}{p.distance_pct.toFixed(1)}%
                      </span>
                    ) : null}
                    {vMeta && (
                      <span className={cn('rounded-full border px-1.5 py-0 text-[10px] font-medium', vMeta.cls)}>
                        {vMeta.label}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 text-[11px] text-secondary">
                    {p.condition || `${p.condition_type ?? ''} ${p.trigger_value ?? ''}`} → {p.action || '执行预案'}
                  </div>
                  {v?.note && <div className="mt-0.5 text-[10px] text-muted">{v.note}</div>}
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  {p.symbol && (
                    <button
                      type="button"
                      onClick={() => onOpenRiskCheck(p.symbol!, p.name)}
                      className="rounded-btn border border-border bg-base px-1.5 py-0.5 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
                    >
                      1R体检
                    </button>
                  )}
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
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

export function EventsAndGuardianCard({
  snap,
  onOpenStock,
}: {
  snap?: CockpitSnapshot
  onOpenStock: (symbol: string, name?: string) => void
}) {
  const allItems = snap?.upcoming_events.items ?? []
  const holdingItems = allItems.filter(ev => ev.scope === 'holding' || ev.scope === 'plan')
  const [scopeTab, setScopeTab] = useState<'holding' | 'all'>(holdingItems.length > 0 ? 'holding' : 'all')

  useEffect(() => {
    if (holdingItems.length > 0) setScopeTab('holding')
  }, [holdingItems.length])

  const shown = scopeTab === 'holding' ? holdingItems : allItems

  return (
    <section id="cockpit-events-section" className="rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <CalendarClock className="h-4 w-4 text-accent" />
          7日事件排雷 & 策略守护
        </div>
        <div className="flex items-center gap-2 text-[11px]">
          <div className="inline-flex rounded-full border border-border bg-base p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => setScopeTab('holding')}
              className={cn('rounded-full px-2 py-0.5 cursor-pointer', scopeTab === 'holding' ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
            >
              持仓/预案 ({holdingItems.length})
            </button>
            <button
              type="button"
              onClick={() => setScopeTab('all')}
              className={cn('rounded-full px-2 py-0.5 cursor-pointer', scopeTab === 'all' ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
            >
              全部 ({allItems.length})
            </button>
          </div>
          <Link to="/event-calendar" className="text-accent hover:underline inline-flex items-center gap-0.5">
            日历 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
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

      {shown.length === 0 ? (
        <div className="py-6 text-center text-xs text-muted">
          {scopeTab === 'holding'
            ? (snap?.upcoming_events.cache_ready ? '持仓与预案标的未来 7 日无已缓存公司事件。' : '尚未缓存事件日历，前往「事件日历」刷新一次即可同步。')
            : (snap?.upcoming_events.cache_ready ? '未来 7 日无已缓存事件。' : '尚未缓存事件日历，前往「事件日历」刷新一次即可同步。')}
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/50 max-h-[260px] overflow-y-auto">
          {shown.slice(0, 12).map((ev, i) => (
            <div key={`${ev.symbol}-${ev.date}-${i}`} className="flex items-center justify-between gap-2 py-2 text-xs">
              <div className="flex items-center gap-2 min-w-0">
                <span className="font-mono text-[11px] text-warning shrink-0">{ev.date.slice(5)}</span>
                <span className={cn(
                  'rounded px-1.5 py-0.5 text-[10px] shrink-0',
                  ev.scope === 'holding' ? 'bg-danger/10 text-danger' : ev.scope === 'plan' ? 'bg-accent/10 text-accent' : 'bg-elevated text-secondary',
                )}>
                  {ev.kind}
                </span>
                {ev.symbol ? (
                  <button
                    type="button"
                    onClick={() => onOpenStock(ev.symbol, ev.name)}
                    className="truncate text-foreground hover:text-accent cursor-pointer"
                  >
                    {ev.name} · {ev.title}
                  </button>
                ) : (
                  <span className="truncate text-secondary">{ev.name} · {ev.title}</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

export function QuantWatchCard({
  data,
  isLoading,
  isError,
  onOpenStock,
  onOpenRiskCheck,
}: {
  data?: QuantWatchSnapshot
  isLoading: boolean
  isError: boolean
  onOpenStock: (symbol: string, name?: string, navList?: NavItem[]) => void
  onOpenRiskCheck: (symbol: string, name?: string) => void
}) {
  const items = data?.items ?? []
  const navList: NavItem[] = items.map(i => ({ symbol: i.symbol, name: i.name }))
  const verdictMeta: Record<string, { label: string; cls: string }> = {
    risk_warn: { label: '风控', cls: 'border-danger/35 bg-danger/10 text-danger' },
    sell: { label: '卖出', cls: 'border-bear/35 bg-bear/10 text-bear' },
    buy: { label: '买点', cls: 'border-bull/35 bg-bull/10 text-bull' },
    watch: { label: '观察', cls: 'border-warning/35 bg-warning/10 text-warning' },
    hold: { label: '持有', cls: 'border-border bg-elevated text-secondary' },
    insufficient: { label: '待补', cls: 'border-border bg-base text-muted' },
  }

  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
          <Crosshair className="h-4 w-4 text-accent" />
          量化盯盘信号流
          {data?.summary && (
            <span className="flex items-center gap-1.5 font-mono text-[10px] font-normal">
              {data.summary.risk_count > 0 && <span className="text-danger">风控{data.summary.risk_count}</span>}
              {data.summary.buy_count > 0 && <span className="text-bull">买点{data.summary.buy_count}</span>}
              <span className="text-muted">观察{data.summary.watch_count}</span>
            </span>
          )}
        </div>
        <Link to="/quant-watch" className="text-[11px] text-accent hover:underline inline-flex items-center gap-0.5">
          进入量化盯盘 <ArrowUpRight className="h-3 w-3" />
        </Link>
      </div>

      {isLoading ? (
        <div className="py-6 text-center text-xs text-muted">计算盯盘共振信号…</div>
      ) : isError ? (
        <div className="py-6 text-center text-xs text-muted">量化盯盘暂不可用，可点击右上角进入完整页查看。</div>
      ) : items.length === 0 ? (
        <div className="py-6 text-center text-xs text-muted">盯盘池暂无标的。登记持仓或将自选股加入「量化盯盘」即可联动。</div>
      ) : (
        <div className="mt-2 divide-y divide-border/40 max-h-[300px] overflow-y-auto">
          {items.slice(0, 8).map(item => {
            const vm = verdictMeta[item.verdict] || verdictMeta.hold
            return (
              <div key={item.symbol} className="flex items-center justify-between gap-2 py-2 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <span className={cn('rounded border px-1 py-0 text-[9px] leading-4 font-medium shrink-0', vm.cls)}>
                      {vm.label}
                    </span>
                    <button
                      type="button"
                      onClick={() => onOpenStock(item.symbol, item.name, navList)}
                      className="font-medium text-foreground truncate hover:text-accent cursor-pointer"
                    >
                      {item.name}
                    </button>
                    {item.score != null && (
                      <span className="font-mono text-[10px] text-accent shrink-0">{Math.round(item.score)}分</span>
                    )}
                    {/* quantWatchApi 返回小数制 change_pct / pnl_pct */}
                    {item.change_pct != null && (
                      <span className={cn('font-mono text-[10px] shrink-0', priceColorClass(item.change_pct))}>
                        {fmtPct(item.change_pct)}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 text-[10px] text-muted truncate" title={item.primary_signal?.reason}>
                    {item.primary_signal?.title}
                    {item.primary_signal?.reason ? ` · ${item.primary_signal.reason}` : ''}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onOpenRiskCheck(item.symbol, item.name)}
                  className="shrink-0 rounded-btn border border-border bg-base px-1.5 py-0.5 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
                >
                  1R
                </button>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

export interface ScreenerHighlightStrategy {
  id: string
  name: string
  regimeLabel: string | null
  archived: boolean
  count: number
  rows: Array<{ symbol?: string; name?: string }>
}

export interface ResonanceCandidate {
  symbol: string
  name: string
  strategies: Array<{ id: string; name: string; regimeLabel: string | null }>
}

export function TailResonanceCard({
  isLoading,
  strategies,
  resonance,
  onOpenStock,
  onOpenRiskCheck,
}: {
  isLoading: boolean
  strategies: ScreenerHighlightStrategy[]
  resonance: ResonanceCandidate[]
  onOpenStock: (symbol: string, name?: string, navList?: NavItem[]) => void
  onOpenRiskCheck: (symbol: string, name?: string) => void
}) {
  const [tab, setTab] = useState<'resonance' | 'strategy'>(resonance.length > 0 ? 'resonance' : 'strategy')

  useEffect(() => {
    if (resonance.length > 0) setTab('resonance')
  }, [resonance.length])

  const resNav: NavItem[] = resonance.map(r => ({ symbol: r.symbol, name: r.name }))

  return (
    <section className="rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-border/60">
        <div className="flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <Sparkles className="h-4 w-4 text-accent" />
          尾盘选股与跨策略共振
        </div>
        <div className="flex items-center gap-2 text-[11px]">
          <div className="inline-flex rounded-full border border-border bg-base p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => setTab('resonance')}
              className={cn('rounded-full px-2 py-0.5 cursor-pointer', tab === 'resonance' ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
            >
              共振榜 ({resonance.length})
            </button>
            <button
              type="button"
              onClick={() => setTab('strategy')}
              className={cn('rounded-full px-2 py-0.5 cursor-pointer', tab === 'strategy' ? 'bg-accent/15 text-accent font-medium' : 'text-muted')}
            >
              按策略
            </button>
          </div>
          <Link to="/screener" className="text-accent hover:underline inline-flex items-center gap-0.5">
            策略选股 <ArrowUpRight className="h-3 w-3" />
          </Link>
        </div>
      </div>

      {isLoading ? (
        <div className="py-6 text-center text-xs text-muted">加载策略命中…</div>
      ) : strategies.length === 0 ? (
        <div className="py-6 text-center text-xs text-muted">暂无策略缓存结果，点击右上角进入策略选股页运行。</div>
      ) : tab === 'resonance' && resonance.length > 0 ? (
        <div className="mt-2 divide-y divide-border/40 max-h-[320px] overflow-y-auto">
          {resonance.slice(0, 12).map(item => (
            <div key={item.symbol} className="py-2 text-xs space-y-1">
              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => onOpenStock(item.symbol, item.name, resNav)}
                  className="flex items-center gap-1.5 min-w-0 hover:text-accent cursor-pointer"
                >
                  <span className="font-medium text-foreground truncate">{item.name}</span>
                  <span className="font-mono text-[10px] text-muted">{item.symbol}</span>
                  <span className="rounded-full bg-accent/15 px-1.5 py-0 font-mono text-[10px] font-semibold text-accent">
                    {item.strategies.length}策略共振
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => onOpenRiskCheck(item.symbol, item.name)}
                  className="shrink-0 rounded-btn border border-border bg-base px-1.5 py-0.5 text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
                >
                  1R体检
                </button>
              </div>
              <div className="flex flex-wrap gap-1">
                {item.strategies.map(st => (
                  <span
                    key={st.id}
                    className={cn(
                      'rounded border px-1.5 py-0 text-[10px] leading-4',
                      st.regimeLabel ? regimeBadgeCls(st.regimeLabel) : 'border-border bg-elevated text-secondary',
                    )}
                  >
                    {st.name}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-2 divide-y divide-border/40 max-h-[320px] overflow-y-auto">
          {tab === 'resonance' && resonance.length === 0 && (
            <div className="py-2 text-[11px] text-muted">当前缓存无 ≥2 策略同时命中的标的，以下展示各策略前排结果：</div>
          )}
          {strategies.map(s => (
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
                {s.rows.map(r => r.symbol ? (
                  <button
                    key={r.symbol}
                    type="button"
                    onClick={() => onOpenStock(r.symbol!, r.name)}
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
  )
}

export function AlertsCard({ snap }: { snap?: CockpitSnapshot }) {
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

export function ClosedTodayCard({ snap }: { snap?: CockpitSnapshot }) {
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
        <div className="py-6 text-center text-xs text-muted">今日暂无平仓记录。可点击持仓「减仓」或前往「持仓提醒」导入交割单。</div>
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
