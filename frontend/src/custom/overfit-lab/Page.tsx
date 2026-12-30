import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams, Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  FlaskConical,
  GitBranch,
  Loader2,
  Lock,
  Play,
  Search,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Trash2,
  Unlock,
  XCircle,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { DatePicker } from '@/components/DatePicker'
import { EmptyState } from '@/components/EmptyState'
import { toast } from '@/components/Toast'
import { api } from '@/lib/api'
import { HoldoutVaultBar } from '@/pages/backtest/components/HoldoutVaultBar'
import { fmtPct, priceColorClass } from '@/lib/format'
import { regimeBadgeCls, regimeShortLabel } from '@/lib/strategyRegime'
import { cn } from '@/lib/cn'
import {
  openOverfitLabStream,
  overfitLabApi,
  type HistBin,
  type LabStrategyItem,
  type OverfitLabReport,
  type OverfitRunParams,
} from './api'

type ScalePreset = 'fast' | 'standard' | 'deep'

const SCALE_PRESETS: Record<ScalePreset, {
  label: string
  n_random_windows: number
  n_random_universes: number
  n_placebo_trials: number
  n_synthetic_markets: number
}> = {
  fast: { label: '快速', n_random_windows: 20, n_random_universes: 20, n_placebo_trials: 30, n_synthetic_markets: 10 },
  standard: { label: '标准', n_random_windows: 40, n_random_universes: 40, n_placebo_trials: 60, n_synthetic_markets: 20 },
  deep: { label: '深度', n_random_windows: 100, n_random_universes: 80, n_placebo_trials: 150, n_synthetic_markets: 40 },
}

const SOURCE_BADGE: Record<string, { label: string; cls: string }> = {
  custom: { label: '自定义', cls: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400' },
  ai: { label: 'AI', cls: 'border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-400' },
  composite: { label: '叠加', cls: 'border-teal-500/40 bg-teal-500/10 text-teal-700 dark:text-teal-400' },
  builtin: { label: '内置', cls: 'border-border bg-elevated/60 text-secondary' },
}

const VERDICT_META = {
  insufficient: {
    label: '证据不足 · 暂不评级',
    cls: 'border-border bg-elevated/60 text-secondary',
    stroke: 'stroke-muted',
    icon: AlertTriangle,
  },
  passed: {
    label: '通过严格验证',
    cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
    stroke: 'stroke-emerald-500',
    icon: ShieldCheck,
  },
  watch: {
    label: '需警惕 · 建议观察',
    cls: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400',
    stroke: 'stroke-amber-500',
    icon: AlertTriangle,
  },
  high_risk: {
    label: '高危过拟合',
    cls: 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-400',
    stroke: 'stroke-red-500',
    icon: ShieldAlert,
  },
} as const

const REGIME_CTX_META: Record<string, { label: string; cls: string }> = {
  bull: { label: '牛市周期', cls: 'border-bull/35 bg-bull/10 text-bull' },
  bear: { label: '熊市周期', cls: 'border-bear/35 bg-bear/10 text-bear' },
  range: { label: '震荡周期', cls: 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300' },
}

function isoDate(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function yearsAgoIso(n: number): string {
  const d = new Date()
  d.setFullYear(d.getFullYear() - n)
  return isoDate(d)
}

function fmtSignedMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const sign = v > 0 ? '+' : ''
  return `${sign}${v.toLocaleString('zh-CN', { maximumFractionDigits: 0 })}`
}

function scorePillCls(score: number): string {
  if (score >= 80) return 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
  if (score >= 55) return 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300'
  return 'border-red-500/35 bg-red-500/10 text-red-700 dark:text-red-300'
}

function ScoreRing({ score, status }: { score: number | null; status: keyof typeof VERDICT_META }) {
  const meta = VERDICT_META[status]
  const size = 76
  const strokeW = 7
  const r = (size - strokeW) / 2
  const c = 2 * Math.PI * r
  const pct = status === 'insufficient' ? 0 : Math.max(0, Math.min(100, score ?? 0)) / 100
  return (
    <div className="relative flex h-[76px] w-[76px] shrink-0 items-center justify-center">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={strokeW} className="stroke-border/60" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth={strokeW}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          className={cn(meta.stroke, 'transition-all duration-500')}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center font-mono">
        <span className="text-xl font-bold leading-none tabular-nums text-foreground">{status === 'insufficient' ? '—' : score}</span>
        <span className="mt-0.5 text-[9px] text-muted">/ 100</span>
      </div>
    </div>
  )
}

function MiniHistogram({
  bins,
  marker,
  markerLabel,
  formatVal,
  barColor = 'fill-accent/70',
}: {
  bins: HistBin[]
  marker?: number | null
  markerLabel?: string
  formatVal: (v: number) => string
  barColor?: string
}) {
  if (!bins.length) {
    return <div className="flex h-28 items-center justify-center text-[11px] text-muted">暂无分布数据</div>
  }
  const width = 340
  const height = 114
  const padX = 12
  const padTop = 20
  const padBottom = 20
  const plotW = width - padX * 2
  const plotH = height - padTop - padBottom
  const maxCount = Math.max(1, ...bins.map(b => b.count))
  const minX = bins[0].x0
  const maxX = bins[bins.length - 1].x1
  const spanX = Math.max(1e-6, maxX - minX)
  const barW = plotW / bins.length

  const markerX = marker != null && Number.isFinite(marker)
    ? padX + Math.min(1, Math.max(0, (marker - minX) / spanX)) * plotW
    : null
  const zeroX = minX < 0 && maxX > 0 ? padX + ((0 - minX) / spanX) * plotW : null
  const markerAnchor = markerX == null
    ? 'middle'
    : markerX < padX + 42 ? 'start' : markerX > width - padX - 42 ? 'end' : 'middle'
  const markerTextX = markerX == null
    ? 0
    : markerAnchor === 'start' ? Math.max(padX, markerX) : markerAnchor === 'end' ? Math.min(width - padX, markerX) : markerX

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-28 w-full select-none">
      {[0.25, 0.5, 0.75, 1].map(g => (
        <line
          key={g}
          x1={padX}
          y1={padTop + plotH * (1 - g)}
          x2={width - padX}
          y2={padTop + plotH * (1 - g)}
          className="stroke-border/35"
          strokeWidth={0.75}
          strokeDasharray="2 3"
        />
      ))}
      {bins.map((b, i) => {
        const h = (b.count / maxCount) * plotH
        const x = padX + i * barW + 1
        const y = padTop + plotH - h
        return (
          <rect key={`${b.x0}-${i}`} x={x} y={y} width={Math.max(1.5, barW - 2)} height={h} rx={2} className={barColor}>
            <title>{`${formatVal(b.x0)} ~ ${formatVal(b.x1)}: ${b.count} 次`}</title>
          </rect>
        )
      })}
      {zeroX != null && (
        <line x1={zeroX} y1={padTop} x2={zeroX} y2={padTop + plotH} className="stroke-muted/80" strokeWidth={1} strokeDasharray="3 2" />
      )}
      {markerX != null && (
        <>
          <line x1={markerX} y1={padTop - 4} x2={markerX} y2={padTop + plotH} className="stroke-amber-500" strokeWidth={2} />
          <text x={markerTextX} y={11} textAnchor={markerAnchor} className="fill-amber-600 dark:fill-amber-400 text-[9px] font-mono font-semibold">
            {markerLabel ?? formatVal(marker!)}
          </text>
        </>
      )}
      <line x1={padX} y1={padTop + plotH} x2={width - padX} y2={padTop + plotH} className="stroke-border" strokeWidth={1} />
      <text x={padX} y={height - 5} textAnchor="start" className="fill-muted text-[9px] font-mono">{formatVal(minX)}</text>
      <text x={width / 2} y={height - 5} textAnchor="middle" className="fill-muted text-[9px] font-mono">{formatVal((minX + maxX) / 2)}</text>
      <text x={width - padX} y={height - 5} textAnchor="end" className="fill-muted text-[9px] font-mono">{formatVal(maxX)}</text>
    </svg>
  )
}

function StrategyPicker({
  strategies,
  selectedId,
  archivedCount,
  showArchived,
  onToggleArchived,
  onSelect,
}: {
  strategies: LabStrategyItem[]
  selectedId: string
  archivedCount: number
  showArchived: boolean
  onToggleArchived: (v: boolean) => void
  onSelect: (sid: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const selected = strategies.find(s => s.id === selectedId) ?? null
  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return strategies.filter(s => {
      if (!showArchived && s.archived && s.id !== selectedId) return false
      if (!kw) return true
      return `${s.name} ${s.id} ${s.source} ${s.regime_label ?? ''} ${s.tags.join(' ')}`.toLowerCase().includes(kw)
    })
  }, [strategies, q, showArchived, selectedId])

  return (
    <div ref={rootRef} className="relative min-w-[260px] flex-1 max-w-md">
      <button
        type="button"
        onClick={() => setOpen(v => !v)}
        className="flex h-8 w-full items-center justify-between gap-2 rounded-btn border border-border bg-base px-2.5 text-left text-xs transition-colors hover:border-accent/50 focus:border-accent focus:outline-none"
      >
        <div className="flex min-w-0 items-center gap-1.5">
          {selected ? (
            <>
              {selected.regime_label && (
                <span className={cn('shrink-0 rounded border px-1 py-0 text-[10px] leading-4', regimeBadgeCls(selected.regime_label))}>
                  {regimeShortLabel(selected.regime_label)}
                </span>
              )}
              <span className="truncate font-medium text-foreground">{selected.name}</span>
              {selected.archived && (
                <span className="shrink-0 rounded border border-border bg-elevated px-1 py-0 text-[10px] leading-4 text-muted">
                  已归档
                </span>
              )}
            </>
          ) : (
            <span className="text-muted">选择待验证策略…</span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {selected?.last_report?.score != null && selected.last_report.status !== 'insufficient' && (
            <span className={cn('rounded border px-1.5 py-0 font-mono text-[10px] font-semibold leading-4 tabular-nums', scorePillCls(selected.last_report.score))}>
              {selected.last_report.score}分
            </span>
          )}
          <ChevronDown className={cn('h-3.5 w-3.5 text-muted transition-transform', open && 'rotate-180')} />
        </div>
      </button>

      {open && (
        <div className="absolute left-0 top-9 z-40 w-full min-w-[340px] overflow-hidden rounded-card border border-border bg-surface shadow-2xl">
          <div className="flex items-center gap-2 border-b border-border/70 bg-elevated/40 p-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
              <input
                type="text"
                autoFocus
                value={q}
                onChange={e => setQ(e.target.value)}
                placeholder="搜索策略中文名 / ID / 风格…"
                className="h-7 w-full rounded-btn border border-border bg-base pl-7 pr-2 text-xs text-foreground focus:border-accent focus:outline-none"
              />
            </div>
            {archivedCount > 0 && (
              <label className="inline-flex h-7 shrink-0 cursor-pointer items-center gap-1 rounded-btn border border-border bg-base px-2 text-[10px] text-secondary hover:border-accent/40 hover:text-foreground">
                <input
                  type="checkbox"
                  checked={showArchived}
                  onChange={e => onToggleArchived(e.target.checked)}
                  className="accent-[hsl(var(--accent))]"
                />
                含归档({archivedCount})
              </label>
            )}
          </div>
          <div className="max-h-72 overflow-y-auto divide-y divide-border/40">
            {filtered.length === 0 ? (
              <div className="py-6 text-center text-xs text-muted">无匹配策略</div>
            ) : filtered.map(s => {
              const active = s.id === selectedId
              const src = SOURCE_BADGE[s.source] ?? SOURCE_BADGE.builtin
              const prev = s.last_report?.status === 'insufficient' ? null : s.last_report?.score
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => { onSelect(s.id); setOpen(false) }}
                  className={cn(
                    'flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs transition-colors hover:bg-elevated/70',
                    active && 'bg-accent/10',
                  )}
                >
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className={cn('shrink-0 rounded border px-1 py-0 text-[9px] leading-4', src.cls)}>{src.label}</span>
                    {s.regime_label && (
                      <span className={cn('shrink-0 rounded border px-1 py-0 text-[9px] leading-4', regimeBadgeCls(s.regime_label))}>
                        {regimeShortLabel(s.regime_label)}
                      </span>
                    )}
                    <span className={cn('truncate', active ? 'font-semibold text-accent' : 'text-foreground')}>{s.name}</span>
                    {s.archived && <span className="shrink-0 text-[9px] text-muted">(归档)</span>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {prev != null ? (
                      <span className={cn('rounded border px-1.5 py-0 font-mono text-[10px] font-semibold leading-4 tabular-nums', scorePillCls(prev))}>
                        {prev}分
                      </span>
                    ) : (
                      <span className="text-[10px] text-muted">未测</span>
                    )}
                  </div>
                </button>
              )
            })}
          </div>
        </div>
      )}
    </div>
  )
}

export function OverfitLabPage() {
  const qc = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialSid = searchParams.get('strategy') || ''

  const [selectedStrategyId, setSelectedStrategyId] = useState(initialSid)
  const [showArchived, setShowArchived] = useState(false)
  const [assetType, setAssetType] = useState<'stock' | 'etf'>('stock')
  const [start, setStart] = useState('2021-01-04')
  const [end, setEnd] = useState(() => isoDate(new Date()))
  const [holdoutMode, setHoldoutMode] = useState<'respect_vault' | 'evaluate_holdout'>('respect_vault')
  const [maxPositions, setMaxPositions] = useState('5')
  const [slippageBps, setSlippageBps] = useState('5')
  const [priceBasis, setPriceBasis] = useState<'qfq' | 'hfq'>('qfq')
  const [scalePreset, setScalePreset] = useState<ScalePreset>('standard')
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [nWindows, setNWindows] = useState(String(SCALE_PRESETS.standard.n_random_windows))
  const [nUniverses, setNUniverses] = useState(String(SCALE_PRESETS.standard.n_random_universes))
  const [nPlacebo, setNPlacebo] = useState(String(SCALE_PRESETS.standard.n_placebo_trials))
  const [nSynthetic, setNSynthetic] = useState(String(SCALE_PRESETS.standard.n_synthetic_markets))
  const [enableParamPerturb, setEnableParamPerturb] = useState(true)
  const [purgeBars, setPurgeBars] = useState('5')
  const [subsampleRatio, setSubsampleRatio] = useState('0.5')
  const [seed, setSeed] = useState('42')

  const [isRunning, setIsRunning] = useState(false)
  const [progress, setProgress] = useState<{ phase: string; stage: string; percent: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [report, setReport] = useState<OverfitLabReport | null>(null)
  const esRef = useRef<EventSource | null>(null)
  const reqIdRef = useRef<string | null>(null)

  const vaultQ = useQuery({
    queryKey: ['holdout-vault'],
    queryFn: api.holdoutVaultStatus,
    staleTime: 30_000,
  })
  const vaultEnabled = Boolean(vaultQ.data?.enabled)

  const strategiesQ = useQuery({
    queryKey: ['overfit-lab-strategies'],
    queryFn: () => overfitLabApi.strategies(),
    staleTime: 30_000,
  })
  const strategies = useMemo(() => strategiesQ.data?.items ?? [], [strategiesQ.data])
  const archivedCount = useMemo(() => strategies.filter(s => s.archived).length, [strategies])

  useEffect(() => {
    if (!selectedStrategyId && strategies.length > 0) {
      const target =
        strategies.find(s => s.id === 'quant_watch_resonance')
        ?? strategies.find(s => !s.archived)
        ?? strategies[0]
      setSelectedStrategyId(target.id)
    }
  }, [selectedStrategyId, strategies])

  useEffect(() => {
    if (!selectedStrategyId) return
    let cancelled = false
    setError(null)
    overfitLabApi.latestReport(selectedStrategyId)
      .then(data => { if (!cancelled) setReport(data) })
      .catch(() => { if (!cancelled) setReport(null) })
    return () => { cancelled = true }
  }, [selectedStrategyId])

  useEffect(() => () => { esRef.current?.close() }, [])

  const applyScalePreset = (preset: ScalePreset) => {
    setScalePreset(preset)
    const p = SCALE_PRESETS[preset]
    setNWindows(String(p.n_random_windows))
    setNUniverses(String(p.n_random_universes))
    setNPlacebo(String(p.n_placebo_trials))
    setNSynthetic(String(p.n_synthetic_markets))
  }

  const handleSelectStrategy = (sid: string) => {
    setSelectedStrategyId(sid)
    const next = new URLSearchParams(searchParams)
    if (sid) next.set('strategy', sid)
    else next.delete('strategy')
    setSearchParams(next, { replace: true })
  }

  const startRun = (override?: { start?: string; end?: string; holdoutMode?: 'respect_vault' | 'evaluate_holdout' }) => {
    if (!selectedStrategyId || isRunning) return
    esRef.current?.close()
    const requestId = `ofl_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    reqIdRef.current = requestId
    setIsRunning(true)
    setError(null)
    setProgress({ phase: 'prepare', stage: '正在启动严格 8 维防过拟合验证引擎…', percent: 2 })

    const runStart = override?.start ?? start
    const runEnd = override?.end ?? end
    const runMode = override?.holdoutMode ?? holdoutMode

    const params: OverfitRunParams = {
      strategy_id: selectedStrategyId,
      start: runStart,
      end: runEnd,
      asset_type: assetType,
      max_positions: Math.max(1, Math.round(Number(maxPositions) || 5)),
      initial_capital: 1_000_000,
      commission_pct: 0.0002,
      stamp_tax_pct: 0.001,
      slippage_bps: Math.max(0, Number(slippageBps) || 5),
      price_basis: priceBasis,
      n_random_windows: Math.min(200, Math.max(5, Math.round(Number(nWindows) || 40))),
      n_random_universes: Math.min(200, Math.max(5, Math.round(Number(nUniverses) || 40))),
      universe_subsample_ratio: Math.min(0.85, Math.max(0.2, Number(subsampleRatio) || 0.5)),
      n_placebo_trials: Math.min(300, Math.max(10, Math.round(Number(nPlacebo) || 60))),
      n_synthetic_markets: Math.min(100, Math.max(0, Math.round(Number(nSynthetic) || 20))),
      synthetic_stocks: 80,
      synthetic_bars: 240,
      holdout_mode: runMode,
      enable_param_perturbation: enableParamPerturb,
      purge_bars: Math.min(30, Math.max(0, Math.round(Number(purgeBars) || 5))),
      seed: Math.round(Number(seed) || 42),
    }

    esRef.current = openOverfitLabStream(params, requestId, {
      onProgress: p => setProgress(p),
      onDone: data => {
        setIsRunning(false)
        setProgress(null)
        setReport(data)
        reqIdRef.current = null
        toast('严格 8 维防过拟合验证完成', 'success')
        void strategiesQ.refetch()
        void qc.invalidateQueries({ queryKey: ['holdout-vault'] })
      },
      onError: msg => {
        setIsRunning(false)
        setProgress(null)
        setError(msg)
        reqIdRef.current = null
      },
    })
  }

  const handleStop = () => {
    const rid = reqIdRef.current
    esRef.current?.close()
    esRef.current = null
    if (rid) void overfitLabApi.cancel(rid).catch(() => {})
    setIsRunning(false)
    setProgress(null)
    reqIdRef.current = null
    toast('已取消验证任务')
  }

  const handleClearLedger = async () => {
    if (!selectedStrategyId) return
    try {
      const res = await overfitLabApi.clearLedger(selectedStrategyId)
      toast(`已清理 ${res.deleted} 条实验账本记录`, 'success')
      void strategiesQ.refetch()
      if (report?.strategy_id === selectedStrategyId) {
        const refreshed = await overfitLabApi.ledger(selectedStrategyId)
        setReport(prev => prev ? { ...prev, dsr_ledger: refreshed as any } : prev)
      }
    } catch (err) {
      toast(`清理失败：${err instanceof Error ? err.message : '请重试'}`, 'error')
    }
  }

  const selectedMeta = strategies.find(s => s.id === selectedStrategyId) ?? null
  const verdictMeta = report ? VERDICT_META[report.verdict.status] : null
  const VerdictIcon = verdictMeta?.icon ?? ShieldCheck
  const mktCtx = report?.market_context
  const mktRegMeta = mktCtx ? REGIME_CTX_META[mktCtx.regime] : null

  return (
    <div className="flex min-h-full flex-col bg-base">
      <PageHeader
        title="防过拟合验证实验室"
        subtitle={<span className="hidden md:inline">Holdout IS/OOS · 参数高原/CSCV-PBO · 双轨超额随机检验 · 安慰剂对照 · 零漂移反证 · DSR</span>}
        className="shrink-0 flex-wrap gap-x-4 gap-y-2 bg-base/95 px-3 lg:flex-nowrap lg:px-5"
        right={(
          <div className="flex items-center gap-2">
            {selectedStrategyId && (
              <Link
                to="/backtest"
                state={{
                  loadCandidate: {
                    id: selectedStrategyId,
                    name: selectedMeta?.name ?? selectedStrategyId,
                    kind: 'strategy',
                    config: {
                      strategy_id: selectedStrategyId,
                      asset_type: assetType,
                      start,
                      end,
                      entry_fill: 'open_t+1',
                      exit_fill: 'open_t+1',
                      max_positions: Math.max(1, Math.round(Number(maxPositions) || 5)),
                    },
                  },
                }}
                className="inline-flex h-8 items-center gap-1 rounded-btn border border-border bg-surface px-2.5 text-xs text-secondary hover:border-accent/40 hover:text-accent"
              >
                去回测页
                <ExternalLink className="h-3 w-3" />
              </Link>
            )}
            {isRunning ? (
              <button
                type="button"
                onClick={handleStop}
                className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-danger/40 bg-danger/15 px-3 text-xs font-medium text-danger hover:bg-danger/25"
              >
                <Square className="h-3 w-3 fill-current" />
                停止
              </button>
            ) : (
              <button
                type="button"
                onClick={() => startRun()}
                disabled={!selectedStrategyId}
                className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3.5 text-xs font-medium text-white shadow-sm hover:bg-accent/90 disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                开始验证
              </button>
            )}
          </div>
        )}
      />

      <section className="min-h-0 flex-1 space-y-3 p-3 lg:p-4">
        <HoldoutVaultBar />

        {/* 控制栏 */}
        <section className="rounded-card border border-border bg-surface/90 p-3 space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1 min-w-[260px] flex-1 max-w-md">
              <label className="text-[11px] text-muted">选择待验证策略（自定义 / AI 策略优先排前）</label>
              <StrategyPicker
                strategies={strategies}
                selectedId={selectedStrategyId}
                archivedCount={archivedCount}
                showArchived={showArchived}
                onToggleArchived={setShowArchived}
                onSelect={handleSelectStrategy}
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">验证区间（默认跨牛熊全周期）</label>
              <div className="flex flex-wrap items-center gap-1.5">
                <DatePicker value={start} onChange={setStart} className="h-8 w-[124px]" />
                <span className="text-muted text-xs">~</span>
                <DatePicker value={end} onChange={setEnd} className="h-8 w-[124px]" />
                {[
                  { label: '1年', s: yearsAgoIso(1) },
                  { label: '3年', s: yearsAgoIso(3) },
                  { label: '2021起', s: '2021-01-04' },
                ].map(p => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => { setStart(p.s); setEnd(isoDate(new Date())) }}
                    className={cn(
                      'h-8 rounded-btn border px-2 text-[11px] transition-colors',
                      start === p.s ? 'border-accent/50 bg-accent/15 text-accent font-medium' : 'border-border bg-base text-secondary hover:border-accent/40',
                    )}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">随机规模</label>
              <div className="inline-flex h-8 overflow-hidden rounded-btn border border-border bg-base">
                {(['fast', 'standard', 'deep'] as ScalePreset[]).map(k => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => applyScalePreset(k)}
                    className={cn(
                      'px-2.5 text-xs transition-colors',
                      scalePreset === k ? 'bg-accent text-white font-medium' : 'text-secondary hover:bg-elevated',
                    )}
                  >
                    {SCALE_PRESETS[k].label}
                  </button>
                ))}
              </div>
            </div>

            <button
              type="button"
              onClick={() => setAdvancedOpen(v => !v)}
              className={cn(
                'ml-auto inline-flex h-8 items-center gap-1.5 rounded-btn border px-2.5 text-xs transition-colors',
                advancedOpen ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border bg-base text-secondary hover:border-accent/40',
              )}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              高级参数
            </button>
          </div>

          {vaultEnabled && (
            <div className="flex flex-wrap items-center gap-2 border-t border-border/50 pt-2.5">
              <span className="text-[11px] text-muted">Holdout 联动模式：</span>
              <div className="inline-flex h-7 overflow-hidden rounded-btn border border-border bg-base">
                <button
                  type="button"
                  onClick={() => setHoldoutMode('respect_vault')}
                  className={cn(
                    'inline-flex items-center gap-1 px-2.5 text-[11px] transition-colors',
                    holdoutMode === 'respect_vault' ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-medium' : 'text-secondary hover:bg-elevated',
                  )}
                >
                  <Lock className="h-3 w-3" />
                  研发验证（锁内截断至 {vaultQ.data?.cutoff_date ?? '—'}）
                </button>
                <button
                  type="button"
                  onClick={() => setHoldoutMode('evaluate_holdout')}
                  className={cn(
                    'inline-flex items-center gap-1 px-2.5 text-[11px] transition-colors',
                    holdoutMode === 'evaluate_holdout' ? 'bg-amber-500/15 text-amber-700 dark:text-amber-300 font-medium' : 'text-secondary hover:bg-elevated',
                  )}
                >
                  <Unlock className="h-3 w-3" />
                  拆封盲测验收（IS vs OOS 对照）
                </button>
              </div>
              <span className="text-[10px] text-muted">
                {holdoutMode === 'respect_vault'
                  ? '严格不触碰盲测禁区，自动记入拦截计数'
                  : '用样本内与盲测期做严格 IS→OOS 衰减验收并登记审计'}
              </span>
            </div>
          )}

          {advancedOpen && (
            <div className="grid grid-cols-2 gap-3 border-t border-border/60 pt-3 sm:grid-cols-4 lg:grid-cols-6">
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">资产类型</label>
                <select value={assetType} onChange={e => setAssetType(e.target.value as 'stock' | 'etf')} className="h-8 rounded-btn border border-border bg-base px-2 text-xs">
                  <option value="stock">股票</option>
                  <option value="etf">ETF</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">复权方式</label>
                <select value={priceBasis} onChange={e => setPriceBasis(e.target.value as 'qfq' | 'hfq')} className="h-8 rounded-btn border border-border bg-base px-2 text-xs">
                  <option value="qfq">前复权</option>
                  <option value="hfq">后复权</option>
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">最大持仓</label>
                <input type="number" min={1} max={50} value={maxPositions} onChange={e => setMaxPositions(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">基准滑点(bps)</label>
                <input type="number" min={0} step={1} value={slippageBps} onChange={e => setSlippageBps(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">Purge 隔离日</label>
                <input type="number" min={0} max={30} value={purgeBars} onChange={e => setPurgeBars(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">参数高原/PBO</label>
                <label className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-btn border border-border bg-base px-2 text-xs text-foreground">
                  <input type="checkbox" checked={enableParamPerturb} onChange={e => setEnableParamPerturb(e.target.checked)} className="accent-[hsl(var(--accent))]" />
                  启用邻域扰动
                </label>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">随机窗口数</label>
                <input type="number" min={5} max={200} value={nWindows} onChange={e => setNWindows(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">随机子池数</label>
                <input type="number" min={5} max={200} value={nUniverses} onChange={e => setNUniverses(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">安慰剂次数</label>
                <input type="number" min={10} max={300} value={nPlacebo} onChange={e => setNPlacebo(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">合成随机市场数</label>
                <input type="number" min={0} max={100} value={nSynthetic} onChange={e => setNSynthetic(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">子池抽样比例</label>
                <input type="number" min={0.2} max={0.85} step={0.05} value={subsampleRatio} onChange={e => setSubsampleRatio(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-[11px] text-muted">随机种子</label>
                <input type="number" value={seed} onChange={e => setSeed(e.target.value)} className="h-8 rounded-btn border border-border bg-base px-2 font-mono text-xs" />
              </div>
            </div>
          )}
        </section>

        {/* 进度条 */}
        {isRunning && progress && (
          <div role="status" className="rounded-card border border-accent/40 bg-accent/10 px-4 py-2.5 space-y-2">
            <div className="flex items-center gap-2.5">
              <Loader2 className="h-4 w-4 animate-spin text-accent shrink-0" />
              <span className="text-xs font-medium text-accent truncate flex-1">{progress.stage}</span>
              <span className="font-mono text-sm font-semibold text-accent tabular-nums">{progress.percent.toFixed(0)}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-base/60">
              <div className="h-full rounded-full bg-accent transition-all duration-300" style={{ width: `${progress.percent}%` }} />
            </div>
          </div>
        )}

        {error && (
          <div role="alert" className="rounded-card border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
            {error}
          </div>
        )}

        {!isRunning && !report && (
          <EmptyState
            icon={FlaskConical}
            title="选择策略并点击「开始验证」"
            hint="将运行严格 8 维检验：执行口径与 3× 滑点、Purged 时序 OOS / Holdout、参数高原与 CSCV/PBO、双轨随机时间窗与子池、安慰剂对照、零漂移对偶随机市场反证、DSR 账本。"
          />
        )}

        {report && verdictMeta && (
          <>
            {/* Hero 综合评分卡 */}
            <section className="rounded-card border border-border bg-surface p-4 space-y-3.5">
              <div className="flex flex-wrap items-center gap-4">
                <ScoreRing score={report.verdict.score} status={report.verdict.status} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-semibold text-foreground">{report.strategy_name}</h2>
                    <span className={cn('inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium', verdictMeta.cls)}>
                      <VerdictIcon className="h-3.5 w-3.5" />
                      {verdictMeta.label}
                    </span>
                    <span className={cn('rounded border px-1.5 py-0.5 text-[10px]', SOURCE_BADGE[report.strategy_source]?.cls ?? SOURCE_BADGE.builtin.cls)}>
                      {SOURCE_BADGE[report.strategy_source]?.label ?? report.strategy_source}
                    </span>
                    {mktRegMeta && mktCtx && (
                      <span className={cn('rounded border px-1.5 py-0.5 font-mono text-[10px]', mktRegMeta.cls)}>
                        样本等权 {fmtPct(mktCtx.benchmark_total_return, 1)} · 整段事后归类：{mktRegMeta.label}
                      </span>
                    )}
                    {report.holdout_vault?.evaluated && (
                      <span className="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300">
                        Holdout 盲测验收
                      </span>
                    )}
                    {report.holdout_vault?.clamped && (
                      <span className="rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300">
                        已截断至锁内
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-secondary">{report.verdict.summary}</p>
                  {mktCtx?.prior_regimes && (
                    <div className="text-xs text-secondary">
                      <p>事前分期：以前一收盘为止的 60 个交易日累计涨跌幅划分（±5%）；以下是各期平均每日超额，不是预测。</p>
                      <p>{mktCtx.prior_regimes.rows.map(r =>
                        `${REGIME_CTX_META[r.regime]?.label ?? r.regime}：${r.days} 天，${r.mean_daily_excess == null ? '无样本' : fmtPct(r.mean_daily_excess, 2)}`
                      ).join('　/　')}</p>
                      <p className="text-muted">{mktCtx.benchmark_note}</p>
                    </div>
                  )}
                  <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-[11px] font-mono text-muted">
                    <span>区间 {report.config.start} ~ {report.config.end}</span>
                    <span>矩阵 {report.matrix_shape.bars}日 × {report.matrix_shape.symbols}股</span>
                    <span>耗时 {(report.elapsed_ms / 1000).toFixed(1)}s</span>
                    <span>种子 {report.config.seed}</span>
                  </div>
                </div>
              </div>

              {/* 预警 / 惩罚项 callout */}
              {(report.holdout_vault?.warning || mktCtx?.sample_warning || (report.verdict.penalties?.length ?? 0) > 0) && (
                <div className="space-y-1.5">
                  {report.holdout_vault?.warning && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-btn border border-emerald-500/30 bg-emerald-500/5 px-3 py-1.5 text-[11px] text-emerald-800 dark:text-emerald-200">
                      <span>{report.holdout_vault.warning}</span>
                    </div>
                  )}
                  {mktCtx?.sample_warning && (
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-btn border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-800 dark:text-amber-200">
                      <span>{mktCtx.sample_warning}</span>
                      <button
                        type="button"
                        onClick={() => {
                          const today = isoDate(new Date())
                          setStart('2021-01-04')
                          setEnd(today)
                          const nextMode = vaultEnabled ? 'evaluate_holdout' : 'respect_vault'
                          setHoldoutMode(nextMode)
                          startRun({ start: '2021-01-04', end: today, holdoutMode: nextMode })
                        }}
                        className="shrink-0 rounded border border-amber-500/50 bg-surface px-2 py-0.5 text-[10px] font-medium text-amber-700 hover:bg-amber-500/15 dark:text-amber-300"
                      >
                        {vaultEnabled ? '一键跑 2021起 + Holdout 验收' : '一键跑 2021起跨牛熊验证'}
                      </button>
                    </div>
                  )}
                  {(report.verdict.penalties?.length ?? 0) > 0 && (
                    <div className="flex flex-wrap items-center gap-2 rounded-btn border border-red-500/30 bg-red-500/5 px-3 py-1.5 text-[11px] text-red-700 dark:text-red-300">
                      <span className="font-medium">附加扣分（基础分 {report.verdict.base_score ?? report.verdict.score}）：</span>
                      {report.verdict.penalties!.map(p => (
                        <span key={p.reason} className="rounded border border-red-500/30 bg-surface/80 px-1.5 py-0 font-mono text-[10px]">
                          {p.reason} ({p.points})
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* 8 维严格诊断卡片 */}
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
                {report.verdict.checks.map(chk => {
                  const Icon = chk.status === 'pass' ? CheckCircle2 : chk.status === 'fail' ? XCircle : AlertTriangle
                  const borderLeft = chk.status === 'pass'
                    ? 'border-l-emerald-500 bg-emerald-500/[0.04]'
                    : chk.status === 'fail'
                      ? 'border-l-red-500 bg-red-500/[0.05]'
                      : chk.status === 'warn'
                        ? 'border-l-amber-500 bg-amber-500/[0.04]'
                        : 'border-l-border bg-base/40'
                  const iconCls = chk.status === 'pass'
                    ? 'text-emerald-600 dark:text-emerald-400'
                    : chk.status === 'fail'
                      ? 'text-red-600 dark:text-red-400'
                      : chk.status === 'warn'
                        ? 'text-amber-600 dark:text-amber-400'
                        : 'text-muted'
                  return (
                    <div key={chk.id} className={cn('rounded-btn border border-border/70 border-l-[3px] p-2.5 space-y-1', borderLeft)}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground whitespace-nowrap">
                          <Icon className={cn('h-3.5 w-3.5 shrink-0', iconCls)} />
                          {chk.label}
                        </span>
                      </div>
                      <div className="font-mono text-[11px] font-semibold text-foreground tabular-nums">{chk.metric}</div>
                      <div className="text-[11px] leading-snug text-secondary">{chk.detail}</div>
                      <div className="text-[10px] text-muted">门槛：{chk.threshold}</div>
                    </div>
                  )
                })}
              </div>
            </section>

            {/* 核心双联：Purged 时序 OOS / Holdout 留出 & 参数高原 / CSCV-PBO */}
            <section className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {/* 时序 OOS */}
              <div className="rounded-card border border-border bg-surface p-3.5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Lock className="h-3.5 w-3.5 text-accent" />
                    <h3 className="text-xs font-semibold text-foreground">时序 OOS / Holdout 留出验证</h3>
                  </div>
                  {report.temporal_oos?.status === 'ok' && (
                    <span className="rounded border border-border bg-base px-1.5 py-0.5 font-mono text-[10px] text-secondary">
                      {report.temporal_oos.split_type === 'holdout_vault' ? 'Holdout 切分' : '70/30 自动切分'} · Purge {report.temporal_oos.purge_bars}日
                    </span>
                  )}
                </div>

                {report.temporal_oos?.status === 'ok' && report.temporal_oos.is_window && report.temporal_oos.oos_window ? (
                  <>
                    <div className="overflow-x-auto">
                      <table className="w-full text-[11px] font-mono tabular-nums border-collapse">
                        <thead className="border-b border-border/60 text-muted font-sans">
                          <tr>
                            <th className="py-1.5 text-left font-medium">阶段</th>
                            <th className="py-1.5 text-right font-medium">策略收益</th>
                            <th className="py-1.5 text-right font-medium">等权大盘</th>
                            <th className="py-1.5 text-right font-medium">超额Alpha</th>
                            <th className="py-1.5 text-right font-medium">夏普</th>
                            <th className="py-1.5 text-right font-medium">IR</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/40">
                          {[
                            { tag: `IS (${report.temporal_oos.is_window.start.slice(2)}~${report.temporal_oos.is_window.end.slice(2)})`, w: report.temporal_oos.is_window },
                            { tag: `OOS (${report.temporal_oos.oos_window.start.slice(2)}~${report.temporal_oos.oos_window.end.slice(2)})`, w: report.temporal_oos.oos_window },
                          ].map(row => (
                            <tr key={row.tag}>
                              <td className="py-1.5 font-sans text-foreground whitespace-nowrap">{row.tag}</td>
                              <td className={cn('py-1.5 text-right font-medium', priceColorClass(row.w.total_return))}>{row.w.total_return != null ? fmtPct(row.w.total_return, 1) : '—'}</td>
                              <td className="py-1.5 text-right text-muted">{fmtPct(row.w.benchmark_return, 1)}</td>
                              <td className={cn('py-1.5 text-right font-semibold', priceColorClass(row.w.excess_return))}>{row.w.excess_return != null ? fmtPct(row.w.excess_return, 1) : '—'}</td>
                              <td className="py-1.5 text-right text-foreground">{row.w.sharpe != null ? row.w.sharpe.toFixed(2) : '—'}</td>
                              <td className="py-1.5 text-right text-secondary">{row.w.info_ratio != null ? row.w.info_ratio.toFixed(2) : '—'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>

                    <div className="flex flex-wrap gap-3 text-[11px] font-mono text-secondary">
                      <span>夏普留存率：<strong className="text-foreground">{report.temporal_oos.sharpe_retention != null ? fmtPct(report.temporal_oos.sharpe_retention, 0) : '—'}</strong></span>
                      <span>OOS 安慰剂 p：<strong className="text-foreground">{report.temporal_oos.oos_placebo_p != null ? report.temporal_oos.oos_placebo_p.toFixed(3) : '—'}</strong></span>
                      <span>滚动折跑赢大盘：<strong className="text-foreground">{report.temporal_oos.fold_beat_benchmark_ratio != null ? fmtPct(report.temporal_oos.fold_beat_benchmark_ratio, 0) : '—'}</strong></span>
                    </div>

                    {report.temporal_oos.folds.length > 0 && (
                      <div className="space-y-1.5 border-t border-border/50 pt-2">
                        <div className="text-[10px] text-muted">Purged 滚动折超额收益（策略 − 同期等权基准）</div>
                        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                          {report.temporal_oos.folds.map(f => (
                            <div key={f.fold} className={cn('rounded border px-2 py-1 text-[10px] font-mono', f.beat_benchmark ? 'border-emerald-500/30 bg-emerald-500/5' : 'border-red-500/25 bg-red-500/5')}>
                              <div className="flex items-center justify-between text-muted">
                                <span>F{f.fold}</span>
                                <span>{f.start.slice(2, 7)}</span>
                              </div>
                              <div className={cn('font-semibold tabular-nums', priceColorClass(f.excess_return))}>
                                {f.excess_return != null ? `超额 ${fmtPct(f.excess_return, 1)}` : '—'}
                              </div>
                              <div className="text-[9px] text-muted">SR {f.sharpe?.toFixed(2) ?? '—'} · {f.n_trades}笔</div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="flex h-32 items-center justify-center text-xs text-muted">
                    区间过短或旧版报告暂无时序 OOS 数据，请重新运行验证。
                  </div>
                )}
              </div>

              {/* 参数邻域高原 + CSCV/PBO */}
              <div className="rounded-card border border-border bg-surface p-3.5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <GitBranch className="h-3.5 w-3.5 text-accent" />
                    <h3 className="text-xs font-semibold text-foreground">参数邻域高原与 CSCV / PBO</h3>
                  </div>
                  {report.param_robustness?.status === 'ok' && report.param_robustness.cscv?.pbo != null && (
                    <span className={cn(
                      'rounded border px-1.5 py-0.5 font-mono text-[10px] font-semibold',
                      report.param_robustness.cscv.risk_level === 'low'
                        ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                        : report.param_robustness.cscv.risk_level === 'medium'
                          ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                          : 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300',
                    )}>
                      PBO {(report.param_robustness.cscv.pbo * 100).toFixed(0)}%
                    </span>
                  )}
                </div>

                {report.param_robustness?.status === 'ok' ? (
                  <>
                    <div className="grid grid-cols-3 gap-2 text-center text-[11px] font-mono">
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">高原留存率</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.param_robustness.plateau_survival_ratio != null ? fmtPct(report.param_robustness.plateau_survival_ratio, 0) : '—'}
                        </div>
                      </div>
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">基准 / 邻域中位 SR</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.param_robustness.baseline_sharpe?.toFixed(2) ?? '—'} / {report.param_robustness.median_neighbor_sharpe?.toFixed(2) ?? '—'}
                        </div>
                      </div>
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">CSCV 过拟合概率</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.param_robustness.cscv?.pbo != null ? `${(report.param_robustness.cscv.pbo * 100).toFixed(1)}%` : '—'}
                        </div>
                      </div>
                    </div>

                    {report.param_robustness.cscv?.logit_histogram && report.param_robustness.cscv.logit_histogram.length > 0 && (
                      <div className="space-y-1">
                        <div className="flex items-center justify-between text-[10px] text-muted">
                          <span>CSCV Logit 分布（≤0 红色表示样本外落于中位以下）</span>
                          <span className="font-mono">{report.param_robustness.cscv.n_splits} 次对称切分</span>
                        </div>
                        <div className="flex h-16 items-end gap-1 rounded border border-border/50 bg-base/40 px-2 pb-1.5 pt-2">
                          {(() => {
                            const h = report.param_robustness!.cscv!.logit_histogram!
                            const maxC = Math.max(1, ...h.map(x => x.count))
                            return h.map((b, i) => (
                              <div
                                key={`${b.bin_start}-${i}`}
                                title={`Logit [${b.bin_start}, ${b.bin_end}]: ${b.count} 次`}
                                className={cn('flex-1 rounded-t transition-all', b.is_overfit ? 'bg-red-500/65' : 'bg-emerald-500/65')}
                                style={{ height: `${Math.max(4, (b.count / maxC) * 100)}%` }}
                              />
                            ))
                          })()}
                        </div>
                      </div>
                    )}

                    {(report.param_robustness.neighbors?.length ?? 0) > 0 && (
                      <div className="max-h-36 overflow-y-auto overflow-x-auto border-t border-border/50 pt-1.5">
                        <table className="w-full text-[10px] font-mono tabular-nums border-collapse">
                          <thead className="sticky top-0 bg-surface border-b border-border/60 text-muted font-sans">
                            <tr>
                              <th className="py-1 text-left font-medium">邻域参数扰动 (±15%)</th>
                              <th className="py-1 text-right font-medium">收益</th>
                              <th className="py-1 text-right font-medium">夏普</th>
                              <th className="py-1 text-right font-medium">回撤</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border/40">
                            {report.param_robustness.neighbors!.map(nb => (
                              <tr key={nb.label}>
                                <td className="py-1 font-sans text-secondary truncate max-w-[180px]" title={nb.label}>{nb.label}</td>
                                <td className={cn('py-1 text-right', priceColorClass(nb.total_return))}>{nb.total_return != null ? fmtPct(nb.total_return, 1) : '—'}</td>
                                <td className="py-1 text-right text-foreground">{nb.sharpe != null ? nb.sharpe.toFixed(2) : '—'}</td>
                                <td className="py-1 text-right text-[hsl(var(--bear))]">{nb.max_drawdown != null ? fmtPct(nb.max_drawdown, 1) : '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                ) : (
                  <div className="flex h-32 items-center justify-center px-4 text-center text-xs text-muted">
                    {report.param_robustness?.reason ?? '旧版报告暂无参数扰动与 CSCV/PBO 数据，请重新运行验证。'}
                  </div>
                )}
              </div>
            </section>

            {/* 执行口径与滑点压力表 */}
            <section className="rounded-card border border-border bg-surface overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 px-3.5 py-2">
                <h3 className="text-xs font-semibold text-foreground">执行口径与滑点压力测试</h3>
                <div className="flex items-center gap-3 text-[11px] font-mono text-muted">
                  <span>口径夏普衰减：{report.baselines.fill_sharpe_decay_pct != null ? fmtPct(report.baselines.fill_sharpe_decay_pct) : '—'}</span>
                  <span>高滑点夏普衰减：{report.baselines.slippage_sharpe_decay_pct != null ? fmtPct(report.baselines.slippage_sharpe_decay_pct) : '—'}</span>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[780px] text-xs border-collapse">
                  <thead className="bg-base/40 text-[11px] text-muted border-b border-border/60">
                    <tr>
                      <th className="px-3.5 py-2 text-left font-medium">成交口径</th>
                      <th className="px-2 py-2 text-right font-medium">总收益</th>
                      <th className="px-2 py-2 text-right font-medium">超额Alpha</th>
                      <th className="px-2 py-2 text-right font-medium">年化收益</th>
                      <th className="px-2 py-2 text-right font-medium">夏普比率</th>
                      <th className="px-2 py-2 text-right font-medium">信息比率IR</th>
                      <th className="px-2 py-2 text-right font-medium">最大回撤</th>
                      <th className="px-2 py-2 text-right font-medium">胜率</th>
                      <th className="px-3.5 py-2 text-right font-medium">交易数</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50 font-mono tabular-nums">
                    {[
                      { label: '基准 A · 信号日收盘 (close_t)', st: report.baselines.close_t },
                      { label: '基准 B · 次日开盘 (open_t+1，验收主口径)', st: report.baselines.open_t1 },
                      { label: `压力 C · 次日开盘 + 高滑点 (${report.baselines.high_slip_bps} bps)`, st: report.baselines.open_high_slip },
                    ].map(row => (
                      <tr key={row.label} className="hover:bg-elevated/40">
                        <td className="px-3.5 py-2 font-sans text-foreground">{row.label}</td>
                        <td className={cn('px-2 py-2 text-right font-medium', priceColorClass(row.st?.total_return))}>{row.st?.total_return != null ? fmtPct(row.st.total_return) : '—'}</td>
                        <td className={cn('px-2 py-2 text-right font-semibold', priceColorClass(row.st?.excess_return))}>{row.st?.excess_return != null ? fmtPct(row.st.excess_return) : '—'}</td>
                        <td className={cn('px-2 py-2 text-right', priceColorClass(row.st?.annual_return))}>{row.st?.annual_return != null ? fmtPct(row.st.annual_return) : '—'}</td>
                        <td className="px-2 py-2 text-right text-foreground">{row.st?.sharpe != null ? row.st.sharpe.toFixed(2) : '—'}</td>
                        <td className="px-2 py-2 text-right text-secondary">{row.st?.info_ratio != null ? row.st.info_ratio.toFixed(2) : '—'}</td>
                        <td className="px-2 py-2 text-right text-[hsl(var(--bear))]">{row.st?.max_drawdown != null ? fmtPct(row.st.max_drawdown) : '—'}</td>
                        <td className="px-2 py-2 text-right text-secondary">{row.st?.win_rate != null ? fmtPct(row.st.win_rate) : '—'}</td>
                        <td className="px-3.5 py-2 text-right text-secondary">{row.st?.n_trades ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            {/* 四大随机化分布图 */}
            <section className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-foreground">1. 随机时间窗口分布（{report.random_windows.n_trials} 次）</h3>
                  <div className="flex items-center gap-2 font-mono text-[11px] text-secondary">
                    <span>正窗 <strong className={priceColorClass((report.random_windows.positive_ratio ?? 0) - 0.5)}>{report.random_windows.positive_ratio != null ? fmtPct(report.random_windows.positive_ratio, 0) : '—'}</strong></span>
                    {report.random_windows.beat_benchmark_ratio != null && (
                      <span>跑赢 <strong className={priceColorClass(report.random_windows.beat_benchmark_ratio - 0.5)}>{fmtPct(report.random_windows.beat_benchmark_ratio, 0)}</strong></span>
                    )}
                  </div>
                </div>
                <MiniHistogram
                  bins={report.random_windows.return_histogram}
                  marker={report.random_windows.return_quantiles.p50}
                  markerLabel={`中位 ${report.random_windows.return_quantiles.p50 != null ? fmtPct(report.random_windows.return_quantiles.p50, 1) : '—'}`}
                  formatVal={v => fmtPct(v, 0)}
                />
                <div className="grid grid-cols-4 gap-2 text-center text-[10px] font-mono border-t border-border/50 pt-2">
                  <div><div className="text-muted">P5 最差</div><div className={priceColorClass(report.random_windows.return_quantiles.p5)}>{report.random_windows.return_quantiles.p5 != null ? fmtPct(report.random_windows.return_quantiles.p5, 1) : '—'}</div></div>
                  <div><div className="text-muted">P50 中位</div><div className={priceColorClass(report.random_windows.return_quantiles.p50)}>{report.random_windows.return_quantiles.p50 != null ? fmtPct(report.random_windows.return_quantiles.p50, 1) : '—'}</div></div>
                  <div><div className="text-muted">超额中位</div><div className={priceColorClass(report.random_windows.excess_return_quantiles?.p50)}>{report.random_windows.excess_return_quantiles?.p50 != null ? fmtPct(report.random_windows.excess_return_quantiles.p50, 1) : '—'}</div></div>
                  <div><div className="text-muted">P95 最佳</div><div className={priceColorClass(report.random_windows.return_quantiles.p95)}>{report.random_windows.return_quantiles.p95 != null ? fmtPct(report.random_windows.return_quantiles.p95, 1) : '—'}</div></div>
                </div>
              </div>

              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-foreground">
                    2. 随机股票子池分布（{report.random_universes.n_trials} 次 · 抽 {(report.random_universes.subsample_ratio * 100).toFixed(0)}%）
                  </h3>
                  <div className="flex items-center gap-2 font-mono text-[11px] text-secondary">
                    <span>正池 <strong className={priceColorClass((report.random_universes.positive_ratio ?? 0) - 0.5)}>{report.random_universes.positive_ratio != null ? fmtPct(report.random_universes.positive_ratio, 0) : '—'}</strong></span>
                    {report.random_universes.beat_benchmark_ratio != null && (
                      <span>跑赢 <strong className={priceColorClass(report.random_universes.beat_benchmark_ratio - 0.5)}>{fmtPct(report.random_universes.beat_benchmark_ratio, 0)}</strong></span>
                    )}
                  </div>
                </div>
                <MiniHistogram
                  bins={report.random_universes.return_histogram}
                  marker={report.random_universes.return_quantiles.p50}
                  markerLabel={`中位 ${report.random_universes.return_quantiles.p50 != null ? fmtPct(report.random_universes.return_quantiles.p50, 1) : '—'}`}
                  formatVal={v => fmtPct(v, 0)}
                  barColor="fill-emerald-500/70"
                />
                <div className="grid grid-cols-4 gap-2 text-center text-[10px] font-mono border-t border-border/50 pt-2">
                  <div><div className="text-muted">P5</div><div className={priceColorClass(report.random_universes.return_quantiles.p5)}>{report.random_universes.return_quantiles.p5 != null ? fmtPct(report.random_universes.return_quantiles.p5, 1) : '—'}</div></div>
                  <div><div className="text-muted">P50</div><div className={priceColorClass(report.random_universes.return_quantiles.p50)}>{report.random_universes.return_quantiles.p50 != null ? fmtPct(report.random_universes.return_quantiles.p50, 1) : '—'}</div></div>
                  <div><div className="text-muted">超额中位</div><div className={priceColorClass(report.random_universes.excess_return_quantiles?.p50)}>{report.random_universes.excess_return_quantiles?.p50 != null ? fmtPct(report.random_universes.excess_return_quantiles.p50, 1) : '—'}</div></div>
                  <div><div className="text-muted">变异系数 CV</div><div>{report.random_universes.return_cv != null ? report.random_universes.return_cv.toFixed(2) : '—'}</div></div>
                </div>
              </div>

              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">3. 随机盲选安慰剂夏普对照（{report.random_placebo.n_trials} 次）</h3>
                  <span className="font-mono text-[11px] text-secondary">
                    p = <strong>{report.random_placebo.p_value_sharpe != null ? report.random_placebo.p_value_sharpe.toFixed(3) : '—'}</strong>
                    {' · '}Z = <strong>{report.random_placebo.z_score_sharpe != null ? report.random_placebo.z_score_sharpe.toFixed(2) : '—'}</strong>
                  </span>
                </div>
                <MiniHistogram
                  bins={report.random_placebo.sharpe_histogram}
                  marker={report.random_placebo.real_sharpe}
                  markerLabel={`本策略 ${report.random_placebo.real_sharpe?.toFixed(2) ?? '—'}`}
                  formatVal={v => v.toFixed(2)}
                  barColor="fill-slate-400/70"
                />
                <div className="grid grid-cols-3 gap-2 text-center text-[10px] font-mono border-t border-border/50 pt-2">
                  <div><div className="text-muted">安慰剂均值 SR</div><div>{report.random_placebo.sharpe_quantiles.mean?.toFixed(2) ?? '—'}</div></div>
                  <div><div className="text-muted">安慰剂 P95 SR</div><div>{report.random_placebo.sharpe_quantiles.p95?.toFixed(2) ?? '—'}</div></div>
                  <div><div className="text-muted">真实策略 SR</div><div className="font-semibold text-amber-600 dark:text-amber-400">{report.random_placebo.real_sharpe?.toFixed(2) ?? '—'}</div></div>
                </div>
              </div>

              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">4. 合成零 Alpha 随机行情反证（对偶鞅）</h3>
                  {report.synthetic_random_markets.status === 'ok' ? (
                    <span className={cn(
                      'rounded border px-1.5 py-0.5 text-[10px] font-medium',
                      report.synthetic_random_markets.leak_suspect
                        ? 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-400'
                        : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
                    )}>
                      {report.synthetic_random_markets.leak_suspect ? '疑似泄漏/虚高' : '未检出异常 Alpha'}
                    </span>
                  ) : (
                    <span className="text-[10px] text-muted">已跳过</span>
                  )}
                </div>
                {report.synthetic_random_markets.status === 'ok' ? (
                  <>
                    <MiniHistogram
                      bins={report.synthetic_random_markets.return_histogram ?? []}
                      marker={0}
                      markerLabel="0%"
                      formatVal={v => fmtPct(v, 0)}
                      barColor="fill-violet-500/65"
                    />
                    <div className="grid grid-cols-4 gap-2 text-center text-[10px] font-mono border-t border-border/50 pt-2">
                      <div><div className="text-muted">完成市场</div><div>{report.synthetic_random_markets.n_ok}/{report.synthetic_random_markets.n_trials}</div></div>
                      <div><div className="text-muted">均值收益</div><div className={priceColorClass(report.synthetic_random_markets.mean_return)}>{report.synthetic_random_markets.mean_return != null ? fmtPct(report.synthetic_random_markets.mean_return, 1) : '—'}</div></div>
                      <div><div className="text-muted">均值 SR</div><div>{report.synthetic_random_markets.mean_sharpe?.toFixed(2) ?? '—'}</div></div>
                      <div><div className="text-muted">正收益占比</div><div>{report.synthetic_random_markets.positive_ratio != null ? fmtPct(report.synthetic_random_markets.positive_ratio, 0) : '—'}</div></div>
                    </div>
                  </>
                ) : (
                  <div className="flex h-36 items-center justify-center px-4 text-center text-xs text-muted">
                    {report.synthetic_random_markets.reason ?? '已跳过'}
                  </div>
                )}
              </div>
            </section>

            {/* 收益集中度 + 逐年表现 + 实验账本 */}
            <section className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2.5">
                <h3 className="text-xs font-semibold text-foreground">收益集中度与逐年一致性</h3>
                <div className="grid grid-cols-3 gap-2 text-[11px] font-mono">
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">剔除前3笔交易盈亏</div>
                    <div className={cn('mt-0.5 font-semibold', priceColorClass(report.concentration.pnl_ex_top3_trades))}>{fmtSignedMoney(report.concentration.pnl_ex_top3_trades)}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">剔除前3大标的盈亏</div>
                    <div className={cn('mt-0.5 font-semibold', priceColorClass(report.concentration.pnl_ex_top3_symbols))}>{fmtSignedMoney(report.concentration.pnl_ex_top3_symbols)}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">前3大标的占比</div>
                    <div className="mt-0.5 font-semibold text-foreground">{report.concentration.top3_symbols_share != null ? fmtPct(report.concentration.top3_symbols_share, 1) : '—'}</div>
                  </div>
                </div>
                {report.concentration.yearly_breakdown.length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-[11px] font-mono tabular-nums border-collapse">
                      <thead className="border-b border-border/60 text-muted font-sans">
                        <tr>
                          <th className="py-1 text-left font-medium">年份</th>
                          <th className="py-1 text-right font-medium">收益</th>
                          <th className="py-1 text-right font-medium">夏普</th>
                          <th className="py-1 text-right font-medium">回撤</th>
                          <th className="py-1 text-right font-medium">交易</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {report.concentration.yearly_breakdown.map(y => (
                          <tr key={y.year}>
                            <td className="py-1 text-foreground">{y.year}</td>
                            <td className={cn('py-1 text-right', priceColorClass(y.total_return))}>{y.total_return != null ? fmtPct(y.total_return, 1) : '—'}</td>
                            <td className="py-1 text-right text-secondary">{y.sharpe != null ? y.sharpe.toFixed(2) : '—'}</td>
                            <td className="py-1 text-right text-[hsl(var(--bear))]">{y.max_drawdown != null ? fmtPct(y.max_drawdown, 1) : '—'}</td>
                            <td className="py-1 text-right text-muted">{y.n_trades}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="rounded-card border border-border bg-surface p-3.5 space-y-2.5">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">DSR 多重检验与跨会话实验账本</h3>
                  <button
                    type="button"
                    onClick={() => void handleClearLedger()}
                    className="inline-flex items-center gap-1 rounded border border-border px-2 py-0.5 text-[10px] text-muted hover:border-danger/40 hover:text-danger"
                  >
                    <Trash2 className="h-3 w-3" />
                    重置账本
                  </button>
                </div>
                <div className="grid grid-cols-4 gap-2 text-center text-[11px] font-mono">
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">累计运行</div>
                    <div className="mt-0.5 font-semibold text-foreground">{report.dsr_ledger.total_runs}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">有效试验 N</div>
                    <div className="mt-0.5 font-semibold text-foreground">{report.dsr_ledger.effective_trials}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">期望最大 SR</div>
                    <div className="mt-0.5 font-semibold text-foreground">{report.dsr_ledger.dsr.expected_max_sharpe.toFixed(2)}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="font-sans text-[10px] text-muted">DSR 概率</div>
                    <div className={cn(
                      'mt-0.5 font-semibold',
                      report.dsr_ledger.dsr.risk_level === 'low'
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : report.dsr_ledger.dsr.risk_level === 'medium'
                          ? 'text-amber-600 dark:text-amber-400'
                          : 'text-red-600 dark:text-red-400',
                    )}>
                      {report.dsr_ledger.dsr.dsr_probability != null ? report.dsr_ledger.dsr.dsr_probability.toFixed(3) : '—'}
                    </div>
                  </div>
                </div>
                {report.dsr_ledger.recent_entries.length > 0 && (
                  <div className="max-h-44 overflow-y-auto overflow-x-auto">
                    <table className="w-full text-[10px] font-mono tabular-nums border-collapse">
                      <thead className="sticky top-0 bg-surface border-b border-border/60 text-muted font-sans">
                        <tr>
                          <th className="py-1 text-left font-medium">来源</th>
                          <th className="py-1 text-left font-medium">区间</th>
                          <th className="py-1 text-left font-medium">口径</th>
                          <th className="py-1 text-right font-medium">夏普</th>
                          <th className="py-1 text-right font-medium">收益</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {report.dsr_ledger.recent_entries.map((ent, idx) => (
                          <tr key={`${ent.ts}-${idx}`}>
                            <td className="py-1 text-secondary">{ent.source}</td>
                            <td className="py-1 text-muted">{ent.start && ent.end ? `${ent.start.slice(2)}~${ent.end.slice(2)}` : '—'}</td>
                            <td className="py-1 text-muted">{ent.entry_fill ?? '—'}</td>
                            <td className="py-1 text-right text-foreground">{ent.sharpe != null ? ent.sharpe.toFixed(2) : '—'}</td>
                            <td className={cn('py-1 text-right', priceColorClass(ent.total_return))}>{ent.total_return != null ? fmtPct(ent.total_return, 1) : '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>

            {/* 策略库正交性与残差 Alpha 检测 */}
            {report.orthogonality && (
              <section className="rounded-card border border-border bg-surface p-3.5 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <h3 className="text-xs font-semibold text-foreground">策略库正交性与残差 Alpha 检测</h3>
                    <span
                      className={cn(
                        'rounded-full border px-2 py-0.5 text-[10px] font-medium',
                        report.orthogonality.verdict === 'orthogonal'
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                          : report.orthogonality.verdict === 'moderate_overlap'
                            ? 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                            : report.orthogonality.verdict === 'redundant'
                              ? 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300'
                              : 'border-border bg-elevated text-secondary',
                      )}
                    >
                      {report.orthogonality.verdict === 'orthogonal'
                        ? '低相关 / 正交'
                        : report.orthogonality.verdict === 'moderate_overlap'
                          ? '中等重叠'
                          : report.orthogonality.verdict === 'redundant'
                            ? '高度同质'
                            : '证据不足'}
                    </span>
                  </div>
                  <span className="text-[10px] text-muted">
                    已对比 <b className="font-mono text-foreground">{report.orthogonality.peers_evaluated}</b> 个现役策略
                    {report.orthogonality.most_similar_strategy_name ? ` · 最相似：${report.orthogonality.most_similar_strategy_name}` : ''}
                  </span>
                </div>

                {report.orthogonality.status !== 'ok' ? (
                  <div className="text-[11px] text-muted">{report.orthogonality.reason ?? '未完成正交性检测'}</div>
                ) : (
                  <>
                    <div className="grid grid-cols-2 gap-2 text-center text-[11px] font-mono sm:grid-cols-4">
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">最高相关 ρ</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.orthogonality.max_corr != null ? report.orthogonality.max_corr.toFixed(2) : '—'}
                        </div>
                      </div>
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">策略池解释度 R²</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.orthogonality.pool_r_squared != null ? fmtPct(report.orthogonality.pool_r_squared, 1) : '—'}
                        </div>
                      </div>
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">剥离后残差夏普</div>
                        <div className={cn('mt-0.5 font-semibold', (report.orthogonality.pool_residual_sharpe ?? 0) >= 0.5 ? 'text-emerald-600 dark:text-emerald-400' : 'text-foreground')}>
                          {report.orthogonality.pool_residual_sharpe != null ? report.orthogonality.pool_residual_sharpe.toFixed(2) : '—'}
                        </div>
                      </div>
                      <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                        <div className="font-sans text-[10px] text-muted">残差 Alpha t 值</div>
                        <div className="mt-0.5 font-semibold text-foreground">
                          {report.orthogonality.pool_alpha_tstat != null ? report.orthogonality.pool_alpha_tstat.toFixed(2) : '—'}
                        </div>
                      </div>
                    </div>

                    {report.orthogonality.warnings.length > 0 && (
                      <div className="space-y-0.5 rounded-btn border border-amber-500/35 bg-amber-500/5 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300">
                        {report.orthogonality.warnings.map((w, i) => (
                          <div key={i}>• {w}</div>
                        ))}
                      </div>
                    )}

                    {report.orthogonality.peers.length > 0 && (
                      <div className="max-h-48 overflow-y-auto overflow-x-auto">
                        <table className="w-full text-[10px] font-mono tabular-nums border-collapse">
                          <thead className="sticky top-0 border-b border-border/60 bg-surface font-sans text-muted">
                            <tr>
                              <th className="py-1 text-left font-medium">参照策略</th>
                              <th className="py-1 text-right font-medium">相关 ρ</th>
                              <th className="py-1 text-right font-medium">活跃 ρ</th>
                              <th className="py-1 text-right font-medium">选股重合</th>
                              <th className="py-1 text-right font-medium">残差夏普</th>
                              <th className="py-1 text-right font-medium">年化 α</th>
                              <th className="py-1 text-right font-medium">t 值</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-border/40">
                            {report.orthogonality.peers.map((p) => (
                              <tr key={p.strategy_id}>
                                <td className="py-1 font-sans text-secondary">{p.strategy_name}</td>
                                <td className="py-1 text-right text-foreground">{p.pearson_corr != null ? p.pearson_corr.toFixed(2) : '—'}</td>
                                <td className="py-1 text-right text-muted">{p.active_corr != null ? p.active_corr.toFixed(2) : '—'}</td>
                                <td className="py-1 text-right text-muted">{p.symbol_jaccard != null ? fmtPct(p.symbol_jaccard, 1) : '—'}</td>
                                <td className="py-1 text-right text-foreground">{p.residual_sharpe != null ? p.residual_sharpe.toFixed(2) : '—'}</td>
                                <td className={cn('py-1 text-right', priceColorClass(p.alpha_annual))}>{p.alpha_annual != null ? fmtPct(p.alpha_annual, 1) : '—'}</td>
                                <td className="py-1 text-right text-muted">{p.alpha_tstat != null ? p.alpha_tstat.toFixed(2) : '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </section>
            )}

            {/* 数据底盘治理 */}
            {report.universe_and_basis_audit && (() => {
              const audit = report.universe_and_basis_audit
              const pit = audit.pit_universe
              return (
                <section className="rounded-card border border-border bg-surface p-3.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-foreground">数据底盘治理（点时 ST / 退市股 / 复权口径对照）</span>
                      <span className={cn(
                        'rounded-full border px-2 py-0.5 text-[10px]',
                        pit.st_mask_mode === 'pit_interval'
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                          : 'border-border bg-elevated text-secondary',
                      )}>
                        {pit.st_mask_mode === 'pit_interval' ? `部分历史区间 (${pit.st_interval_symbols ?? pit.st_history_symbols} 只)` : (pit.st_evidence_scope === 'observed_dates_only' ? '仅有日期快照' : '缺少可信历史区间')}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        void api.pitUniverseScanLocal()
                          .then(res => {
                            toast(`扫描完成：识别退市/长期停牌 ${res.delisted_detected ?? 0} 只，新增当前 ST 快照 ${res.st_snapshot_added ?? 0} 条`, 'success')
                          })
                          .catch(err => toast(`扫描失败：${err instanceof Error ? err.message : '请重试'}`, 'error'))
                      }}
                      className="inline-flex h-7 items-center rounded border border-border bg-base px-2.5 text-[11px] text-secondary hover:border-accent/40 hover:text-accent"
                    >
                      扫描本地退市股与 ST
                    </button>
                  </div>
                  <p className="text-[11px] text-muted">{pit.st_evidence_note ?? '已有记录不代表全市场历史完整；避免把今天的股本或股票池当作当时已知数据。'}</p>
                  <div className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
                    <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                      <div className="text-[10px] text-muted">推荐研究复权基准</div>
                      <div className="mt-0.5 font-mono font-semibold text-foreground">{pit.recommended_research_basis}</div>
                    </div>
                    <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                      <div className="text-[10px] text-muted">退市/停牌档案数</div>
                      <div className="mt-0.5 font-mono font-semibold text-foreground">{pit.delisted_count}</div>
                    </div>
                    <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                      <div className="text-[10px] text-muted">qfq vs hfq 夏普差</div>
                      <div className="mt-0.5 font-mono font-semibold text-foreground">
                        {audit.qfq_vs_hfq_sharpe_diff != null ? audit.qfq_vs_hfq_sharpe_diff.toFixed(2) : '—'}
                      </div>
                    </div>
                    <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                      <div className="text-[10px] text-muted">qfq vs hfq 收益差</div>
                      <div className="mt-0.5 font-mono font-semibold text-foreground">
                        {audit.qfq_vs_hfq_return_diff != null ? fmtPct(audit.qfq_vs_hfq_return_diff) : '—'}
                      </div>
                    </div>
                  </div>
                  <div className="text-[10px] text-muted">{pit.basis_reason}</div>
                  {audit.warning && (
                    <div className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] text-amber-700 dark:text-amber-300">
                      {audit.warning}
                    </div>
                  )}
                </section>
              )
            })()}
          </>
        )}
      </section>
    </div>
  )
}
