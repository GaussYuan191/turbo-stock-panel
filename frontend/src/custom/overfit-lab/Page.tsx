import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams, Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FlaskConical,
  Loader2,
  Play,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Square,
  Trash2,
  XCircle,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { DatePicker } from '@/components/DatePicker'
import { EmptyState } from '@/components/EmptyState'
import { toast } from '@/components/Toast'
import { api } from '@/lib/api'
import { HoldoutVaultBar } from '@/pages/backtest/components/HoldoutVaultBar'
import { fmtPct, priceColorClass } from '@/lib/format'
import { regimeShortLabel } from '@/lib/strategyRegime'
import { cn } from '@/lib/cn'
import {
  openOverfitLabStream,
  overfitLabApi,
  type HistBin,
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
  fast: {
    label: '快速',
    n_random_windows: 20,
    n_random_universes: 20,
    n_placebo_trials: 30,
    n_synthetic_markets: 10,
  },
  standard: {
    label: '标准',
    n_random_windows: 40,
    n_random_universes: 40,
    n_placebo_trials: 60,
    n_synthetic_markets: 20,
  },
  deep: {
    label: '深度',
    n_random_windows: 100,
    n_random_universes: 80,
    n_placebo_trials: 150,
    n_synthetic_markets: 40,
  },
}

const SOURCE_BADGE: Record<string, { label: string; cls: string }> = {
  custom: { label: '自定义', cls: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400' },
  ai: { label: 'AI', cls: 'border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-400' },
  composite: { label: '叠加', cls: 'border-teal-500/40 bg-teal-500/10 text-teal-700 dark:text-teal-400' },
  builtin: { label: '内置', cls: 'border-border bg-elevated/60 text-secondary' },
}

const VERDICT_META = {
  passed: {
    label: '通过随机化验证',
    cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
    icon: ShieldCheck,
  },
  watch: {
    label: '需警惕 · 建议观察',
    cls: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400',
    icon: AlertTriangle,
  },
  high_risk: {
    label: '高危过拟合',
    cls: 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-400',
    icon: ShieldAlert,
  },
} as const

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
  const width = 320
  const height = 108
  const padX = 10
  const padTop = 16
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

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-28 select-none">
      {bins.map((b, i) => {
        const h = (b.count / maxCount) * plotH
        const x = padX + i * barW + 1
        const y = padTop + plotH - h
        return (
          <rect
            key={`${b.x0}-${i}`}
            x={x}
            y={y}
            width={Math.max(1, barW - 2)}
            height={h}
            rx={1.5}
            className={barColor}
          >
            <title>{`${formatVal(b.x0)} ~ ${formatVal(b.x1)}: ${b.count} 次`}</title>
          </rect>
        )
      })}
      {zeroX != null && (
        <line
          x1={zeroX}
          y1={padTop}
          x2={zeroX}
          y2={padTop + plotH}
          className="stroke-muted/70"
          strokeWidth={1}
          strokeDasharray="3 2"
        />
      )}
      {markerX != null && (
        <>
          <line
            x1={markerX}
            y1={padTop - 4}
            x2={markerX}
            y2={padTop + plotH}
            className="stroke-amber-500"
            strokeWidth={2}
          />
          <text
            x={Math.min(width - 44, Math.max(24, markerX))}
            y={10}
            textAnchor="middle"
            className="fill-amber-600 dark:fill-amber-400 text-[9px] font-mono font-semibold"
          >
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

export function OverfitLabPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialSid = searchParams.get('strategy') || ''

  const [selectedStrategyId, setSelectedStrategyId] = useState(initialSid)
  const [strategyFilter, setStrategyFilter] = useState('')
  const [showArchived, setShowArchived] = useState(false)
  const [assetType, setAssetType] = useState<'stock' | 'etf'>('stock')
  const [start, setStart] = useState(() => yearsAgoIso(3))
  const [end, setEnd] = useState(() => isoDate(new Date()))
  const [maxPositions, setMaxPositions] = useState('5')
  const [slippageBps, setSlippageBps] = useState('5')
  const [priceBasis, setPriceBasis] = useState<'qfq' | 'hfq'>('qfq')
  const [scalePreset, setScalePreset] = useState<ScalePreset>('standard')
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [nWindows, setNWindows] = useState(String(SCALE_PRESETS.standard.n_random_windows))
  const [nUniverses, setNUniverses] = useState(String(SCALE_PRESETS.standard.n_random_universes))
  const [nPlacebo, setNPlacebo] = useState(String(SCALE_PRESETS.standard.n_placebo_trials))
  const [nSynthetic, setNSynthetic] = useState(String(SCALE_PRESETS.standard.n_synthetic_markets))
  const [subsampleRatio, setSubsampleRatio] = useState('0.5')
  const [seed, setSeed] = useState('42')

  const [isRunning, setIsRunning] = useState(false)
  const [progress, setProgress] = useState<{ phase: string; stage: string; percent: number } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [report, setReport] = useState<OverfitLabReport | null>(null)
  const esRef = useRef<EventSource | null>(null)
  const reqIdRef = useRef<string | null>(null)

  const strategiesQ = useQuery({
    queryKey: ['overfit-lab-strategies'],
    queryFn: () => overfitLabApi.strategies(),
    staleTime: 30_000,
  })
  const strategies = useMemo(() => strategiesQ.data?.items ?? [], [strategiesQ.data])
  const archivedCount = useMemo(() => strategies.filter(s => s.archived).length, [strategies])

  const filteredStrategies = useMemo(() => {
    const q = strategyFilter.trim().toLowerCase()
    return strategies.filter(s => {
      if (!showArchived && s.archived && s.id !== selectedStrategyId) return false
      if (!q) return true
      return `${s.name} ${s.id} ${s.source} ${s.regime_label ?? ''} ${s.tags.join(' ')}`.toLowerCase().includes(q)
    })
  }, [strategies, strategyFilter, showArchived, selectedStrategyId])

  // 默认选中第一个在用策略（优先 URL ?strategy= 与量化盯盘）
  useEffect(() => {
    if (!selectedStrategyId && strategies.length > 0) {
      const target =
        strategies.find(s => s.id === 'quant_watch_resonance')
        ?? strategies.find(s => !s.archived)
        ?? strategies[0]
      setSelectedStrategyId(target.id)
    }
  }, [selectedStrategyId, strategies])

  // 切换策略时自动加载历史最近一次验证报告
  useEffect(() => {
    if (!selectedStrategyId) return
    let cancelled = false
    setError(null)
    overfitLabApi.latestReport(selectedStrategyId)
      .then(data => {
        if (!cancelled) setReport(data)
      })
      .catch(() => {
        if (!cancelled) setReport(null)
      })
    return () => { cancelled = true }
  }, [selectedStrategyId])

  useEffect(() => () => {
    esRef.current?.close()
  }, [])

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

  const handleStart = () => {
    if (!selectedStrategyId || isRunning) return
    esRef.current?.close()
    const requestId = `ofl_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
    reqIdRef.current = requestId
    setIsRunning(true)
    setError(null)
    setProgress({ phase: 'prepare', stage: '正在启动随机化验证引擎…', percent: 2 })

    const params: OverfitRunParams = {
      strategy_id: selectedStrategyId,
      start,
      end,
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
      seed: Math.round(Number(seed) || 42),
    }

    esRef.current = openOverfitLabStream(params, requestId, {
      onProgress: p => setProgress(p),
      onDone: data => {
        setIsRunning(false)
        setProgress(null)
        setReport(data)
        reqIdRef.current = null
        toast('防过拟合随机化验证完成', 'success')
        void strategiesQ.refetch()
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
    if (rid) {
      void overfitLabApi.cancel(rid).catch(() => {})
    }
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

  return (
    <div className="flex min-h-full flex-col bg-base">
      <PageHeader
        title="防过拟合验证实验室"
        subtitle={<span className="hidden md:inline">随机时间窗 · 随机股票子池 · 随机盲选安慰剂 · 合成零 Alpha 随机行情 · DSR 实验账本</span>}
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
                onClick={handleStart}
                disabled={!selectedStrategyId}
                className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-40"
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
        {/* 配置栏 */}
        <section className="rounded-card border border-border bg-surface/80 p-3 space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1 min-w-[260px] flex-1 max-w-md">
              <label className="text-[11px] text-muted">选择待验证策略（自定义 / AI 策略优先排前）</label>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={strategyFilter}
                  onChange={e => setStrategyFilter(e.target.value)}
                  placeholder="搜索策略…"
                  className="h-8 w-28 rounded-btn border border-border bg-base px-2 text-xs text-foreground focus:border-accent focus:outline-none"
                />
                <select
                  value={selectedStrategyId}
                  onChange={e => handleSelectStrategy(e.target.value)}
                  className="h-8 min-w-0 flex-1 rounded-btn border border-border bg-base px-2 text-xs text-foreground focus:border-accent focus:outline-none"
                >
                  {filteredStrategies.map(s => {
                    const src = SOURCE_BADGE[s.source]?.label ?? s.source
                    const reg = s.regime_label ? `[${regimeShortLabel(s.regime_label)}]` : ''
                    const arch = s.archived ? '（已归档）' : ''
                    const prev = s.last_report?.score != null ? ` · 上次${s.last_report.score}分` : ''
                    return (
                      <option key={s.id} value={s.id}>
                        [{src}]{reg} {s.name}{arch}{prev}
                      </option>
                    )
                  })}
                </select>
                {archivedCount > 0 && (
                  <label className="inline-flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-btn border border-border bg-base px-2 text-[11px] text-secondary hover:border-accent/40 hover:text-foreground">
                    <input
                      type="checkbox"
                      checked={showArchived}
                      onChange={e => setShowArchived(e.target.checked)}
                      className="accent-[hsl(var(--accent))]"
                    />
                    含已归档 ({archivedCount})
                  </label>
                )}
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">验证区间</label>
              <div className="flex items-center gap-1.5">
                <DatePicker value={start} onChange={setStart} className="h-8 w-32" />
                <span className="text-muted text-xs">~</span>
                <DatePicker value={end} onChange={setEnd} className="h-8 w-32" />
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
                      'h-8 rounded-btn border px-2 text-[11px]',
                      start === p.s ? 'border-accent/50 bg-accent/15 text-accent font-medium' : 'border-border bg-base text-secondary hover:border-accent/40',
                    )}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-[11px] text-muted">随机验证规模</label>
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
                'ml-auto inline-flex h-8 items-center gap-1.5 rounded-btn border px-2.5 text-xs',
                advancedOpen ? 'border-accent/40 bg-accent/10 text-accent' : 'border-border bg-base text-secondary hover:border-accent/40',
              )}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              高级参数
            </button>
          </div>

          {advancedOpen && (
            <div className="grid grid-cols-2 gap-3 border-t border-border/60 pt-3 sm:grid-cols-4 lg:grid-cols-8">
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
            hint="将一次性运行双口径压力测试、随机时间窗、随机股票子池、随机盲选安慰剂对照、合成零 Alpha 随机行情反证与 DSR 账本核算。"
          />
        )}

        {report && verdictMeta && (
          <>
            {/* 综合评分卡 */}
            <section className="rounded-card border border-border bg-surface p-4 space-y-3">
              <div className="flex flex-wrap items-center gap-4">
                <div className={cn('flex h-16 w-16 shrink-0 flex-col items-center justify-center rounded-xl border font-mono', verdictMeta.cls)}>
                  <span className="text-2xl font-bold leading-none tabular-nums">{report.verdict.score}</span>
                  <span className="text-[9px] mt-0.5">/ 100</span>
                </div>
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-semibold text-foreground">{report.strategy_name}</h2>
                    <span className={cn('inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-medium', verdictMeta.cls)}>
                      <VerdictIcon className="h-3.5 w-3.5" />
                      {verdictMeta.label}
                    </span>
                    <span className={cn('rounded border px-1.5 py-0.5 text-[10px]', SOURCE_BADGE[report.strategy_source]?.cls ?? SOURCE_BADGE.builtin.cls)}>
                      {SOURCE_BADGE[report.strategy_source]?.label ?? report.strategy_source}
                    </span>
                  </div>
                  <p className="text-xs text-secondary">{report.verdict.summary}</p>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] font-mono text-muted">
                    <span>区间 {report.config.start} ~ {report.config.end}</span>
                    <span>矩阵 {report.matrix_shape.bars}日 × {report.matrix_shape.symbols}股</span>
                    <span>耗时 {(report.elapsed_ms / 1000).toFixed(1)}s</span>
                    <span>随机种子 {report.config.seed}</span>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {report.verdict.checks.map(chk => {
                  const Icon = chk.status === 'pass' ? CheckCircle2 : chk.status === 'fail' ? XCircle : AlertTriangle
                  const cls = chk.status === 'pass'
                    ? 'border-emerald-500/30 bg-emerald-500/5'
                    : chk.status === 'fail'
                      ? 'border-red-500/30 bg-red-500/5'
                      : chk.status === 'warn'
                        ? 'border-amber-500/30 bg-amber-500/5'
                        : 'border-border/60 bg-base/40'
                  const iconCls = chk.status === 'pass'
                    ? 'text-emerald-600 dark:text-emerald-400'
                    : chk.status === 'fail'
                      ? 'text-red-600 dark:text-red-400'
                      : chk.status === 'warn'
                        ? 'text-amber-600 dark:text-amber-400'
                        : 'text-muted'
                  return (
                    <div key={chk.id} className={cn('rounded-btn border p-2.5 space-y-1', cls)}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground">
                          <Icon className={cn('h-3.5 w-3.5 shrink-0', iconCls)} />
                          {chk.label}
                        </span>
                        <span className="font-mono text-[11px] font-semibold text-foreground tabular-nums">{chk.metric}</span>
                      </div>
                      <div className="text-[11px] text-secondary">{chk.detail}</div>
                      <div className="text-[10px] text-muted">判定门槛：{chk.threshold}</div>
                    </div>
                  )
                })}
              </div>
            </section>

            {/* 双口径 & 高滑点对比 */}
            <section className="rounded-card border border-border bg-surface overflow-hidden">
              <div className="flex items-center justify-between border-b border-border/60 px-3 py-2">
                <h3 className="text-xs font-semibold text-foreground">执行口径与滑点压力测试</h3>
                <div className="flex items-center gap-3 text-[11px] font-mono text-muted">
                  <span>口径夏普衰减：{report.baselines.fill_sharpe_decay_pct != null ? fmtPct(report.baselines.fill_sharpe_decay_pct) : '—'}</span>
                  <span>高滑点夏普衰减：{report.baselines.slippage_sharpe_decay_pct != null ? fmtPct(report.baselines.slippage_sharpe_decay_pct) : '—'}</span>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[680px] text-xs border-collapse">
                  <thead className="bg-base/40 text-[11px] text-muted border-b border-border/60">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">成交口径</th>
                      <th className="px-2 py-2 text-right font-medium">总收益</th>
                      <th className="px-2 py-2 text-right font-medium">年化收益</th>
                      <th className="px-2 py-2 text-right font-medium">夏普比率</th>
                      <th className="px-2 py-2 text-right font-medium">最大回撤</th>
                      <th className="px-2 py-2 text-right font-medium">胜率</th>
                      <th className="px-3 py-2 text-right font-medium">交易数</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50 font-mono tabular-nums">
                    {[
                      { label: '基准 A · 信号日收盘 (close_t)', st: report.baselines.close_t },
                      { label: '基准 B · 次日开盘 (open_t+1，验收主口径)', st: report.baselines.open_t1 },
                      { label: `压力 C · 次日开盘 + 高滑点 (${report.baselines.high_slip_bps} bps)`, st: report.baselines.open_high_slip },
                    ].map(row => (
                      <tr key={row.label} className="hover:bg-elevated/40">
                        <td className="px-3 py-2 font-sans text-foreground">{row.label}</td>
                        <td className={cn('px-2 py-2 text-right font-medium', priceColorClass(row.st?.total_return))}>
                          {row.st?.total_return != null ? fmtPct(row.st.total_return) : '—'}
                        </td>
                        <td className={cn('px-2 py-2 text-right', priceColorClass(row.st?.annual_return))}>
                          {row.st?.annual_return != null ? fmtPct(row.st.annual_return) : '—'}
                        </td>
                        <td className="px-2 py-2 text-right text-foreground">
                          {row.st?.sharpe != null ? row.st.sharpe.toFixed(2) : '—'}
                        </td>
                        <td className="px-2 py-2 text-right text-[hsl(var(--bear))]">
                          {row.st?.max_drawdown != null ? fmtPct(row.st.max_drawdown) : '—'}
                        </td>
                        <td className="px-2 py-2 text-right text-secondary">
                          {row.st?.win_rate != null ? fmtPct(row.st.win_rate) : '—'}
                        </td>
                        <td className="px-3 py-2 text-right text-secondary">{row.st?.n_trades ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            {/* 四大随机化分布图 */}
            <section className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {/* 1. 随机时间窗口 */}
              <div className="rounded-card border border-border bg-surface p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">1. 随机时间窗口分布（{report.random_windows.n_trials} 次）</h3>
                  <span className="font-mono text-[11px] text-secondary">
                    正收益窗 <strong className={priceColorClass((report.random_windows.positive_ratio ?? 0) - 0.5)}>
                      {report.random_windows.positive_ratio != null ? fmtPct(report.random_windows.positive_ratio, 1) : '—'}
                    </strong>
                  </span>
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
                  <div><div className="text-muted">P95 最佳</div><div className={priceColorClass(report.random_windows.return_quantiles.p95)}>{report.random_windows.return_quantiles.p95 != null ? fmtPct(report.random_windows.return_quantiles.p95, 1) : '—'}</div></div>
                  <div><div className="text-muted">SR&gt;0 占比</div><div>{report.random_windows.sharpe_positive_ratio != null ? fmtPct(report.random_windows.sharpe_positive_ratio, 0) : '—'}</div></div>
                </div>
              </div>

              {/* 2. 随机股票子池 */}
              <div className="rounded-card border border-border bg-surface p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">
                    2. 随机股票子池分布（{report.random_universes.n_trials} 次 · 抽 {(report.random_universes.subsample_ratio * 100).toFixed(0)}%）
                  </h3>
                  <span className="font-mono text-[11px] text-secondary">
                    正收益子池 <strong className={priceColorClass((report.random_universes.positive_ratio ?? 0) - 0.5)}>
                      {report.random_universes.positive_ratio != null ? fmtPct(report.random_universes.positive_ratio, 1) : '—'}
                    </strong>
                  </span>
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
                  <div><div className="text-muted">P95</div><div className={priceColorClass(report.random_universes.return_quantiles.p95)}>{report.random_universes.return_quantiles.p95 != null ? fmtPct(report.random_universes.return_quantiles.p95, 1) : '—'}</div></div>
                  <div><div className="text-muted">变异系数 CV</div><div>{report.random_universes.return_cv != null ? report.random_universes.return_cv.toFixed(2) : '—'}</div></div>
                </div>
              </div>

              {/* 3. 随机盲选安慰剂对照 */}
              <div className="rounded-card border border-border bg-surface p-3 space-y-2">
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
                  <div><div className="text-muted">真实策略 SR</div><div className="text-amber-600 dark:text-amber-400 font-semibold">{report.random_placebo.real_sharpe?.toFixed(2) ?? '—'}</div></div>
                </div>
              </div>

              {/* 4. 合成零 Alpha 随机行情反证 */}
              <div className="rounded-card border border-border bg-surface p-3 space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-foreground">4. 合成零 Alpha 随机行情反证</h3>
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
              <div className="rounded-card border border-border bg-surface p-3 space-y-2.5">
                <h3 className="text-xs font-semibold text-foreground">收益集中度与逐年一致性</h3>
                <div className="grid grid-cols-3 gap-2 text-[11px] font-mono">
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">剔除前3笔交易盈亏</div>
                    <div className={cn('font-semibold mt-0.5', priceColorClass(report.concentration.pnl_ex_top3_trades))}>
                      {fmtSignedMoney(report.concentration.pnl_ex_top3_trades)}
                    </div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">剔除前3大标的盈亏</div>
                    <div className={cn('font-semibold mt-0.5', priceColorClass(report.concentration.pnl_ex_top3_symbols))}>
                      {fmtSignedMoney(report.concentration.pnl_ex_top3_symbols)}
                    </div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">前3大标的占比</div>
                    <div className="font-semibold mt-0.5 text-foreground">
                      {report.concentration.top3_symbols_share != null ? fmtPct(report.concentration.top3_symbols_share, 1) : '—'}
                    </div>
                  </div>
                </div>
                {report.concentration.yearly_breakdown.length > 0 && (
                  <div className="overflow-x-auto">
                    <table className="w-full text-[11px] font-mono tabular-nums border-collapse">
                      <thead className="border-b border-border/60 text-muted">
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

              <div className="rounded-card border border-border bg-surface p-3 space-y-2.5">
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
                    <div className="text-[10px] text-muted font-sans">累计运行</div>
                    <div className="font-semibold text-foreground mt-0.5">{report.dsr_ledger.total_runs}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">有效试验 N</div>
                    <div className="font-semibold text-foreground mt-0.5">{report.dsr_ledger.effective_trials}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">期望最大 SR</div>
                    <div className="font-semibold text-foreground mt-0.5">{report.dsr_ledger.dsr.expected_max_sharpe.toFixed(2)}</div>
                  </div>
                  <div className="rounded-btn border border-border/60 bg-base/50 p-2">
                    <div className="text-[10px] text-muted font-sans">DSR 概率</div>
                    <div className={cn(
                      'font-semibold mt-0.5',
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
                      <thead className="sticky top-0 bg-surface border-b border-border/60 text-muted">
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
            {/* 数据底盘治理：点时 ST / 退市股 / 复权口径对照 */}
            {report.universe_and_basis_audit && (() => {
              const audit = report.universe_and_basis_audit
              const pit = audit.pit_universe
              return (
                <section className="rounded-card border border-border bg-surface p-4 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-medium text-foreground">数据底盘治理（点时 ST / 退市股 / 复权口径对照）</span>
                      <span className={cn(
                        'rounded-full border px-2 py-0.5 text-[10px]',
                        pit.st_mask_mode === 'pit_interval'
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
                          : 'border-border bg-elevated text-secondary',
                      )}>
                        {pit.st_mask_mode === 'pit_interval' ? `点时 ST 掩码 (${pit.st_history_symbols} 只)` : '静态 ST 名称过滤'}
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
