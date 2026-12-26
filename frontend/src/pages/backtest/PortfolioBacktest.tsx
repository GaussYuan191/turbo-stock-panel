import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { AlertTriangle, ExternalLink, Layers, Play, RefreshCw, Search, Trash2 } from 'lucide-react'
import {
  api,
  type PortfolioAllocationMode,
  type PortfolioBacktestResult,
  type StrategyDetail,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { useChartTheme } from '@/lib/theme'
import { DatePicker } from '@/components/DatePicker'
import { EmptyState } from '@/components/EmptyState'
import { toast } from '@/components/Toast'
import { useECharts } from './charts/useECharts'

const TODAY = new Date().toISOString().slice(0, 10)
const SIX_MONTHS_AGO = new Date(Date.now() - 180 * 864e5).toISOString().slice(0, 10)
const MEMBER_COLORS = ['#60a5fa', '#f59e0b', '#34d399', '#a78bfa', '#fb7185', '#38bdf8', '#fbbf24', '#4ade80']

const INPUT_CLS =
  'h-8 w-full rounded-input border border-border bg-elevated px-2.5 text-xs text-foreground outline-none focus:border-accent'

function fmtPctDec(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const pct = v * 100
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(digits)}%`
}

function fmtMoneySigned(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const abs = Math.abs(v)
  const formatted = abs >= 10_000
    ? `${(abs / 10_000).toFixed(2)}万`
    : Math.round(abs).toLocaleString('zh-CN')
  return `${v > 0 ? '+' : v < 0 ? '-' : ''}¥${formatted}`
}

function fmtNum(v: number | null | undefined, digits = 2): string {
  return v != null && Number.isFinite(v) ? v.toFixed(digits) : '—'
}

function corrCellStyle(rho: number | null, isDiag: boolean): { bg: string; text: string } {
  if (isDiag) return { bg: 'rgba(239, 68, 68, 0.28)', text: 'text-foreground font-semibold' }
  if (rho == null) return { bg: 'rgba(148, 163, 184, 0.08)', text: 'text-muted' }
  if (rho >= 0.7) return { bg: `rgba(239, 68, 68, ${Math.min(0.62, 0.24 + (rho - 0.7) * 1.1)})`, text: 'text-white font-semibold' }
  if (rho >= 0.4) return { bg: `rgba(245, 158, 11, ${Math.min(0.45, 0.16 + (rho - 0.4) * 0.8)})`, text: 'text-amber-700 dark:text-amber-200 font-medium' }
  if (rho > -0.2) return { bg: 'rgba(148, 163, 184, 0.14)', text: 'text-foreground' }
  return { bg: `rgba(37, 99, 235, ${Math.min(0.55, 0.16 + Math.abs(rho) * 0.45)})`, text: 'text-blue-700 dark:text-blue-200 font-medium' }
}

function StrategyCorrelationMatrix({
  correlation,
  diversification,
}: {
  correlation: PortfolioBacktestResult['correlation']
  diversification?: PortfolioBacktestResult['diversification']
}) {
  const { labels, matrix, pair_counts: pairCounts, high_corr_pairs: highCorrPairs } = correlation
  const adviceCls = diversification?.level === 'high_overlap'
    ? 'border-warning/35 bg-warning/10 text-warning'
    : diversification?.level === 'good'
      ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
      : 'border-border bg-elevated/50 text-secondary'

  return (
    <div className="space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full border-separate border-spacing-1 text-xs">
          <thead>
            <tr>
              <th className="w-[140px] min-w-[120px] px-2 py-1 text-left text-[11px] font-normal text-muted">
                策略
              </th>
              {labels.map((label, colIdx) => (
                <th
                  key={`col-${colIdx}`}
                  title={label}
                  className="min-w-[68px] px-1 py-1 text-center text-[11px] font-medium text-secondary"
                >
                  <div className="font-mono text-[10px] text-muted">#{colIdx + 1}</div>
                  <div className="mx-auto max-w-[84px] truncate">{label}</div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {labels.map((rowLabel, rIdx) => (
              <tr key={`row-${rIdx}`}>
                <th
                  title={rowLabel}
                  className="max-w-[160px] truncate px-2 py-1.5 text-left text-[11px] font-medium text-foreground"
                >
                  <span className="mr-1.5 font-mono text-[10px] text-muted">#{rIdx + 1}</span>
                  {rowLabel}
                </th>
                {labels.map((colLabel, cIdx) => {
                  const rho = matrix[rIdx]?.[cIdx] ?? null
                  const overlap = pairCounts[rIdx]?.[cIdx] ?? 0
                  const isDiag = rIdx === cIdx
                  const style = corrCellStyle(rho, isDiag)
                  return (
                    <td
                      key={`cell-${rIdx}-${cIdx}`}
                      title={`${rowLabel} × ${colLabel}\n相关系数: ${rho != null ? rho.toFixed(4) : '样本不足'}\n重叠交易日: ${overlap} 天`}
                      style={{ backgroundColor: style.bg }}
                      className={`h-11 rounded px-2 text-center font-mono text-xs tabular-nums transition-opacity hover:opacity-90 ${style.text}`}
                    >
                      {rho != null ? rho.toFixed(2) : '—'}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-[10px] text-muted">
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-blue-500/50" /> 负相关 (&lt; -0.2)</span>
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-slate-400/30" /> 低相关 (-0.2~0.4)</span>
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-amber-500/45" /> 中相关 (0.4~0.7)</span>
        <span className="inline-flex items-center gap-1"><i className="inline-block h-2.5 w-2.5 rounded-sm bg-red-500/60" /> 高相关 (≥ 0.7)</span>
      </div>

      {diversification?.advice && (
        <div className={`rounded-btn border px-2.5 py-2 text-[11px] leading-relaxed ${adviceCls}`}>
          {diversification.advice}
        </div>
      )}

      {highCorrPairs.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {highCorrPairs.map(p => (
            <span
              key={`${p.a_id}-${p.b_id}`}
              className="inline-flex items-center gap-1 rounded border border-warning/35 bg-warning/10 px-2 py-0.5 text-[10px] text-warning"
            >
              <AlertTriangle className="h-3 w-3 shrink-0" />
              {p.a_name} × {p.b_name} r={p.correlation.toFixed(2)} ({p.overlap_days}天)
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

function PortfolioOverlayChart({ result }: { result: PortfolioBacktestResult }) {
  const ct = useChartTheme()
  const option = useMemo<EChartsOption | null>(() => {
    if (!result.portfolio_curve.length) return null
    const dates = result.portfolio_curve.map(p => p.date)
    const series: EChartsOption['series'] = [
      {
        name: '组合净值',
        type: 'line',
        data: result.portfolio_curve.map(p => p.value),
        showSymbol: false,
        lineStyle: { width: 2.5, color: '#3b82f6' },
        itemStyle: { color: '#3b82f6' },
        z: 10,
      },
      ...result.members.map((m, idx) => {
        const pts = result.member_curves[m.strategy_id] ?? []
        const byDate = new Map(pts.map(p => [p.date, p.nav]))
        const color = MEMBER_COLORS[idx % MEMBER_COLORS.length]
        return {
          name: `${m.strategy_name} (${(m.weight * 100).toFixed(0)}%)`,
          type: 'line' as const,
          data: dates.map(d => byDate.get(d) ?? null),
          showSymbol: false,
          lineStyle: { width: 1.3, type: 'dashed' as const, color, opacity: 0.78 },
          itemStyle: { color },
        }
      }),
    ]
    return {
      animation: false,
      tooltip: {
        trigger: 'axis',
        confine: true,
        backgroundColor: ct.tooltipBg,
        borderColor: ct.tooltipBorder,
        textStyle: { color: ct.tooltipText, fontSize: 11 },
      },
      legend: {
        top: 0,
        textStyle: { color: ct.text, fontSize: 10 },
        type: 'scroll',
      },
      grid: { left: 66, right: 18, top: 34, bottom: 28 },
      xAxis: {
        type: 'category',
        data: dates,
        axisLabel: { color: ct.text, fontSize: 10 },
        axisLine: { lineStyle: { color: ct.border } },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: {
          color: ct.text,
          fontSize: 10,
          formatter: (val: number) =>
            Math.abs(val) >= 10_000 ? `${(val / 10_000).toFixed(0)}万` : String(Math.round(val)),
        },
        splitLine: { lineStyle: { color: ct.grid } },
      },
      series,
    }
  }, [result, ct])

  const hostRef = useECharts(option, [ct])
  return <div ref={hostRef} className="h-[300px] w-full" />
}

function exitReasonLabel(reason: string): string {
  const map: Record<string, string> = {
    end: '期末持仓',
    end_of_data: '期末持仓',
    end_of_period: '期末持仓',
    holding: '持仓中',
    signal: '策略卖出',
    stop_loss: '止损',
    take_profit: '止盈',
    max_hold: '到期卖出',
    max_hold_days: '到期卖出',
  }
  return map[reason] ?? (reason || '—')
}

export function PortfolioBacktest() {
  const { data: stratData, isLoading: stratLoading } = useQuery({
    queryKey: QK.strategyList(),
    queryFn: () => api.strategyList(),
  })
  const dailyStrategies = useMemo<StrategyDetail[]>(() => {
    const list = stratData?.strategies ?? []
    return list.filter(s => !(s.timeframes ?? []).includes('minute') && s.execution_backend !== 'minute_filter')
  }, [stratData])

  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [search, setSearch] = useState('')
  const [allocationMode, setAllocationMode] = useState<PortfolioAllocationMode>('equal')
  const [fixedWeights, setFixedWeights] = useState<Record<string, string>>({})
  const [start, setStart] = useState(SIX_MONTHS_AGO)
  const [end, setEnd] = useState(TODAY)
  const [initialCapital, setInitialCapital] = useState('1000000')
  const [maxPositions, setMaxPositions] = useState('5')
  const [matching, setMatching] = useState<'close_t' | 'open_t+1'>('open_t+1')
  const [result, setResult] = useState<PortfolioBacktestResult | null>(null)

  // Detail section filters
  const [detailTab, setDetailTab] = useState<'stocks' | 'trades'>('stocks')
  const [detailStrategyFilter, setDetailStrategyFilter] = useState<string>('ALL')
  const [detailSearch, setDetailSearch] = useState('')
  const [onlyOverlap, setOnlyOverlap] = useState(false)

  const filtered = useMemo(() => {
    const kw = search.trim().toLowerCase()
    if (!kw) return dailyStrategies
    return dailyStrategies.filter(
      s => s.name.toLowerCase().includes(kw) || s.id.toLowerCase().includes(kw),
    )
  }, [dailyStrategies, search])

  const toggleStrategy = (sid: string) => {
    setSelectedIds(prev => {
      if (prev.includes(sid)) return prev.filter(id => id !== sid)
      if (prev.length >= 12) {
        toast('单次组合回测最多支持 12 个策略', 'error')
        return prev
      }
      setFixedWeights(w => (w[sid] ? w : { ...w, [sid]: '1' }))
      return [...prev, sid]
    })
  }

  const pickTopThree = () => {
    const top = dailyStrategies
      .filter(s => (s.regime_label ?? '').includes('稳健'))
      .slice(0, 3)
    const fallback = top.length >= 2 ? top : dailyStrategies.slice(0, 3)
    const ids = fallback.map(s => s.id)
    setSelectedIds(ids)
    const w: Record<string, string> = {}
    for (const id of ids) w[id] = '1'
    setFixedWeights(w)
  }

  const runMut = useMutation({
    mutationFn: () => {
      let weightsPayload: Record<string, number> | undefined
      if (allocationMode === 'fixed') {
        weightsPayload = {}
        for (const sid of selectedIds) {
          const val = Number(fixedWeights[sid] ?? '1')
          weightsPayload[sid] = Number.isFinite(val) && val > 0 ? val : 1
        }
      }
      return api.portfolioBacktestRun({
        strategy_ids: selectedIds,
        start,
        end,
        allocation_mode: allocationMode,
        weights: weightsPayload,
        initial_capital: Math.max(10_000, Number(initialCapital) || 1_000_000),
        max_positions: Math.max(1, Number(maxPositions) || 5),
        matching,
      })
    },
    onSuccess: data => {
      setResult(data)
      setDetailStrategyFilter('ALL')
      setDetailSearch('')
      setOnlyOverlap(false)
      toast(`组合回测完成（${data.members.length} 个策略，耗时 ${(data.elapsed_ms / 1000).toFixed(1)}s）`, 'success')
    },
    onError: err => {
      toast(err instanceof Error ? err.message : String(err), 'error')
    },
  })

  const filteredStocks = useMemo(() => {
    const list = result?.stocks ?? []
    const kw = detailSearch.trim().toLowerCase()
    return list.filter(row => {
      if (onlyOverlap && row.strategy_count < 2) return false
      if (detailStrategyFilter !== 'ALL' && !row.strategies.some(s => s.strategy_id === detailStrategyFilter)) return false
      if (kw && !row.symbol.toLowerCase().includes(kw) && !row.name.toLowerCase().includes(kw)) return false
      return true
    })
  }, [result?.stocks, detailSearch, detailStrategyFilter, onlyOverlap])

  const filteredTrades = useMemo(() => {
    const list = result?.trades ?? []
    const kw = detailSearch.trim().toLowerCase()
    return list.filter(row => {
      if (detailStrategyFilter !== 'ALL' && row.strategy_id !== detailStrategyFilter) return false
      if (kw && !row.symbol.toLowerCase().includes(kw) && !row.name.toLowerCase().includes(kw)) return false
      return true
    })
  }, [result?.trades, detailSearch, detailStrategyFilter])

  const bestStock = useMemo(() => {
    const list = (result?.stocks ?? []).filter(s => s.weighted_pnl_amount != null)
    if (!list.length) return null
    return list.reduce((a, b) => ((b.weighted_pnl_amount ?? 0) > (a.weighted_pnl_amount ?? 0) ? b : a))
  }, [result?.stocks])

  const worstStock = useMemo(() => {
    const list = (result?.stocks ?? []).filter(s => s.weighted_pnl_amount != null)
    if (!list.length) return null
    return list.reduce((a, b) => ((b.weighted_pnl_amount ?? 0) < (a.weighted_pnl_amount ?? 0) ? b : a))
  }, [result?.stocks])

  const canRun = selectedIds.length >= 2 && start < end && !runMut.isPending
  const imp = result?.improvement

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-[300px_minmax(0,1fr)]">
      {/* 左侧配置面板 */}
      <div className="space-y-3 rounded-card border border-border bg-surface p-4">
        <div className="flex items-center justify-between">
          <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <Layers className="h-4 w-4 text-accent" />
            选择组合策略
          </div>
          <span className="rounded bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-secondary">
            {selectedIds.length}/12
          </span>
        </div>

        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={pickTopThree}
            disabled={stratLoading || dailyStrategies.length === 0}
            className="flex-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:border-accent/40 hover:text-accent disabled:opacity-40"
          >
            选前 3 个稳健
          </button>
          <button
            type="button"
            onClick={() => setSelectedIds([])}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-muted hover:text-danger"
          >
            <Trash2 className="h-3 w-3" /> 清空
          </button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2 top-2 h-3.5 w-3.5 text-muted" />
          <input
            type="text"
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="搜索日线策略名称或 ID"
            className={`${INPUT_CLS} pl-7`}
          />
        </div>

        <div className="max-h-56 space-y-1 overflow-y-auto rounded-input border border-border/70 bg-base/40 p-1.5">
          {filtered.map(s => {
            const checked = selectedIds.includes(s.id)
            return (
              <div
                key={s.id}
                className={`flex items-center gap-2 rounded px-2 py-1 text-xs ${checked ? 'bg-accent/10 text-foreground' : 'text-secondary hover:bg-elevated'}`}
              >
                <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleStrategy(s.id)}
                    className="h-3.5 w-3.5 rounded border-border accent-accent"
                  />
                  <span className="truncate">{s.name}</span>
                </label>
                {checked && allocationMode === 'fixed' && (
                  <input
                    type="number"
                    min={0.1}
                    step={0.1}
                    value={fixedWeights[s.id] ?? '1'}
                    onChange={e => setFixedWeights(prev => ({ ...prev, [s.id]: e.target.value }))}
                    aria-label={`${s.name}权重`}
                    className="h-6 w-14 rounded border border-border bg-surface px-1 text-right font-mono text-[11px] text-foreground"
                  />
                )}
              </div>
            )
          })}
          {stratLoading && (
            <div className="py-4 text-center text-[11px] text-muted">正在加载日线策略…</div>
          )}
          {!stratLoading && filtered.length === 0 && (
            <div className="py-4 text-center text-[11px] text-muted">无匹配日线策略</div>
          )}
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-medium text-secondary">资金分配模式</label>
          <div className="grid grid-cols-3 gap-1 rounded-btn border border-border bg-base p-0.5">
            {([
              ['equal', '等权'],
              ['fixed', '固定权重'],
              ['risk_parity', '逆波动率'],
            ] as const).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                onClick={() => setAllocationMode(mode)}
                className={`rounded-[5px] py-1 text-[11px] font-medium transition-colors ${allocationMode === mode ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="mb-1 block text-xs text-secondary">起始</label>
            <DatePicker value={start} onChange={setStart} />
          </div>
          <div>
            <label className="mb-1 block text-xs text-secondary">结束</label>
            <DatePicker value={end} onChange={setEnd} />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="mb-1 block text-xs text-secondary">总初始资金</label>
            <input type="number" min={10000} step={10000} value={initialCapital} onChange={e => setInitialCapital(e.target.value)} className={INPUT_CLS} />
          </div>
          <div>
            <label className="mb-1 block text-xs text-secondary">单策略持仓上限</label>
            <input type="number" min={1} max={50} value={maxPositions} onChange={e => setMaxPositions(e.target.value)} className={INPUT_CLS} />
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs text-secondary">成交方式</label>
          <select value={matching} onChange={e => setMatching(e.target.value as 'close_t' | 'open_t+1')} className={INPUT_CLS}>
            <option value="open_t+1">次日开盘 (open_t+1)</option>
            <option value="close_t">当日收盘 (close_t)</option>
          </select>
        </div>

        <button
          type="button"
          onClick={() => runMut.mutate()}
          disabled={!canRun}
          className="inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
        >
          {runMut.isPending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
          {runMut.isPending ? '组合合并回测中…' : '运行组合回测'}
        </button>
      </div>

      {/* 右侧结果区 */}
      <div className="min-w-0 space-y-3">
        {runMut.error && (
          <div className="flex items-start gap-2 rounded-card border border-danger/35 bg-danger/10 px-3 py-2 text-xs text-danger">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{runMut.error instanceof Error ? runMut.error.message : String(runMut.error)}</span>
          </div>
        )}

        {!result && !runMut.isPending && (
          <div className="rounded-card border border-border bg-surface p-6">
            <EmptyState
              title="多策略资金池组合回测"
              hint="在左侧勾选 2~12 个日线策略，支持等权、固定权重与逆波动率 (Risk Parity) 三种资金分配模式，自动计算日收益相关性矩阵、回撤改善幅度以及具体买入的个股与成交盈亏明细。"
            />
          </div>
        )}

        {runMut.isPending && !result && (
          <div className="flex min-h-[260px] items-center justify-center rounded-card border border-border bg-surface text-xs text-secondary">
            <RefreshCw className="mr-2 h-4 w-4 animate-spin text-accent" />
            正在运行多策略并对齐净值与成交明细…
          </div>
        )}

        {result && (
          <>
            {result.failed_strategies.length > 0 && (
              <div className="rounded-card border border-warning/35 bg-warning/10 px-3 py-2 text-xs text-warning">
                <span className="font-medium">已跳过 {result.failed_strategies.length} 个策略：</span>
                {result.failed_strategies.map(f => `${f.strategy_name}(${f.error})`).join('；')}
              </div>
            )}

            {/* 5 个 KPI 卡 */}
            <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
              <div className="rounded-card border border-border bg-surface p-3">
                <div className="text-[11px] text-secondary">组合总收益</div>
                <div className={`mt-1 font-mono text-lg font-bold ${(result.stats.total_return ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                  {fmtPctDec(result.stats.total_return)}
                </div>
                <div className="text-[10px] text-muted">年化 {fmtPctDec(result.stats.annual_return)}</div>
              </div>
              <div className="rounded-card border border-border bg-surface p-3">
                <div className="text-[11px] text-secondary">组合夏普 Sharpe</div>
                <div className="mt-1 font-mono text-lg font-bold text-foreground">{fmtNum(result.stats.sharpe)}</div>
                <div className={`text-[10px] font-mono ${(imp?.sharpe_improvement ?? 0) >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted'}`}>
                  较均值 {imp?.sharpe_improvement != null ? `${imp.sharpe_improvement >= 0 ? '+' : ''}${imp.sharpe_improvement.toFixed(2)}` : '—'}
                </div>
              </div>
              <div className="rounded-card border border-border bg-surface p-3">
                <div className="text-[11px] text-secondary">组合卡玛 Calmar</div>
                <div className="mt-1 font-mono text-lg font-bold text-foreground">{fmtNum(result.stats.calmar)}</div>
                <div className={`text-[10px] font-mono ${(imp?.calmar_improvement ?? 0) >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-muted'}`}>
                  较均值 {imp?.calmar_improvement != null ? `${imp.calmar_improvement >= 0 ? '+' : ''}${imp.calmar_improvement.toFixed(2)}` : '—'}
                </div>
              </div>
              <div className="rounded-card border border-border bg-surface p-3">
                <div className="text-[11px] text-secondary">组合最大回撤</div>
                <div className="mt-1 font-mono text-lg font-bold text-bear">{fmtPctDec(result.stats.max_drawdown)}</div>
                <div className={`text-[10px] font-mono ${(imp?.drawdown_improvement ?? 0) >= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-amber-600 dark:text-amber-400'}`}>
                  较均值改善 {imp?.drawdown_improvement != null ? fmtPctDec(imp.drawdown_improvement) : '—'}
                </div>
              </div>
              <div className="rounded-card border border-border bg-surface p-3">
                <div className="text-[11px] text-secondary">峰值单日敞口</div>
                <div className="mt-1 font-mono text-lg font-bold text-accent">
                  {result.stats.peak_exposure != null ? `${(result.stats.peak_exposure * 100).toFixed(1)}%` : '—'}
                </div>
                <div className="text-[10px] text-muted">
                  均仓 {result.stats.avg_exposure != null ? `${(result.stats.avg_exposure * 100).toFixed(1)}%` : '—'}
                  {result.stats.peak_exposure_date ? ` · ${result.stats.peak_exposure_date}` : ''}
                </div>
              </div>
            </div>

            {/* 净值叠加图 */}
            <div className="rounded-card border border-border bg-surface p-4">
              <div className="mb-2 flex items-center justify-between">
                <div className="text-xs font-semibold text-foreground">
                  组合 vs 单策略归一化净值叠加（{result.start} ~ {result.end} · {result.trading_days} 交易日）
                </div>
                <span className="font-mono text-[10px] text-muted">
                  {result.allocation_mode === 'equal' ? '等权' : result.allocation_mode === 'fixed' ? '固定权重' : '逆波动率'}
                  {' · '}耗时 {(result.elapsed_ms / 1000).toFixed(1)}s
                </span>
              </div>
              <PortfolioOverlayChart result={result} />
            </div>

            {/* 成员权重明细 + 相关性矩阵（独立全宽卡片，避免窄屏挤占裁切） */}
            <div className="space-y-3">
              <div className="rounded-card border border-border bg-surface p-4">
                <div className="mb-2 flex items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-foreground">策略日收益相关性矩阵</div>
                  {result.diversification?.avg_pairwise_corr != null && (
                    <span className="font-mono text-[10px] text-muted">
                      均值 r={result.diversification.avg_pairwise_corr.toFixed(2)}
                    </span>
                  )}
                </div>
                <StrategyCorrelationMatrix
                  correlation={result.correlation}
                  diversification={result.diversification}
                />
              </div>

              <div className="rounded-card border border-border bg-surface p-4">
                <div className="mb-2 text-xs font-semibold text-foreground">成员权重与绩效明细</div>
                <div className="table-scroll">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-border text-secondary whitespace-nowrap">
                        <th className="min-w-[120px] py-1.5 pr-2 text-left">策略</th>
                        <th className="py-1.5 px-2 text-right">权重</th>
                        <th className="py-1.5 px-2 text-right">总收益</th>
                        <th className="py-1.5 px-2 text-right">组合贡献</th>
                        <th className="py-1.5 px-2 text-right">最大回撤</th>
                        <th className="py-1.5 px-2 text-right">夏普</th>
                        <th className="py-1.5 px-2 text-right">胜率</th>
                        <th className="py-1.5 px-2 text-right">交易数</th>
                        <th className="py-1.5 pl-2 text-right">均仓位</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.members.map(m => (
                        <tr key={m.strategy_id} className="border-b border-border/40 hover:bg-elevated/40 whitespace-nowrap">
                          <td className="py-1.5 pr-2 font-medium text-foreground">{m.strategy_name}</td>
                          <td className="py-1.5 px-2 text-right font-mono">{(m.weight * 100).toFixed(1)}%</td>
                          <td className={`py-1.5 px-2 text-right font-mono ${(m.stats.total_return ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtPctDec(m.stats.total_return)}
                          </td>
                          <td className={`py-1.5 px-2 text-right font-mono ${(m.weighted_contribution ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtPctDec(m.weighted_contribution)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-bear">{fmtPctDec(m.stats.max_drawdown)}</td>
                          <td className="py-1.5 px-2 text-right font-mono">{fmtNum(m.stats.sharpe)}</td>
                          <td className="py-1.5 px-2 text-right font-mono text-secondary">
                            {m.win_rate != null ? `${(m.win_rate * 100).toFixed(0)}%` : '—'}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-secondary">{m.n_trades ?? '—'}</td>
                          <td className="py-1.5 pl-2 text-right font-mono text-secondary">{(m.avg_exposure * 100).toFixed(1)}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            {/* 组合持仓标的与成交明细 */}
            <div className="rounded-card border border-border bg-surface p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="text-xs font-semibold text-foreground">组合持仓标的与成交明细</div>
                  <span className="text-[11px] text-muted">
                    共涉及 <strong className="font-mono text-foreground">{result.total_stocks_count ?? 0}</strong> 只标的 ·{' '}
                    <strong className="font-mono text-foreground">{result.total_trades_count ?? 0}</strong> 笔交易 ·{' '}
                    多策略重合 <strong className="font-mono text-warning">{result.overlap_stocks_count ?? 0}</strong> 只
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  {bestStock && (
                    <span className="rounded border border-border bg-elevated/50 px-2 py-0.5 text-secondary">
                      头号盈利：<strong className="text-foreground">{bestStock.name}</strong>{' '}
                      <span className="font-mono text-bull">{fmtMoneySigned(bestStock.weighted_pnl_amount)}</span>
                    </span>
                  )}
                  {worstStock && (worstStock.weighted_pnl_amount ?? 0) < 0 && (
                    <span className="rounded border border-border bg-elevated/50 px-2 py-0.5 text-secondary">
                      最大亏损：<strong className="text-foreground">{worstStock.name}</strong>{' '}
                      <span className="font-mono text-bear">{fmtMoneySigned(worstStock.weighted_pnl_amount)}</span>
                    </span>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded-btn border border-border bg-base p-0.5">
                  <button
                    type="button"
                    onClick={() => setDetailTab('stocks')}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${detailTab === 'stocks' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
                  >
                    个股统计 ({filteredStocks.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setDetailTab('trades')}
                    className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${detailTab === 'trades' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
                  >
                    交易明细 ({filteredTrades.length})
                  </button>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {detailTab === 'stocks' && (
                    <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-secondary">
                      <input
                        type="checkbox"
                        checked={onlyOverlap}
                        onChange={e => setOnlyOverlap(e.target.checked)}
                        className="h-3.5 w-3.5 rounded border-border accent-accent"
                      />
                      仅看多策略重合
                    </label>
                  )}
                  <select
                    value={detailStrategyFilter}
                    onChange={e => setDetailStrategyFilter(e.target.value)}
                    className="h-7 rounded-input border border-border bg-elevated px-2 text-[11px] text-foreground outline-none focus:border-accent"
                  >
                    <option value="ALL">全部策略</option>
                    {result.members.map(m => (
                      <option key={m.strategy_id} value={m.strategy_id}>{m.strategy_name}</option>
                    ))}
                  </select>
                  <input
                    type="text"
                    value={detailSearch}
                    onChange={e => setDetailSearch(e.target.value)}
                    placeholder="搜索代码 / 名称"
                    className="h-7 w-36 rounded-input border border-border bg-elevated px-2 text-[11px] text-foreground outline-none focus:border-accent"
                  />
                </div>
              </div>

              {detailTab === 'stocks' ? (
                <div className="table-scroll max-h-[380px]">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-surface">
                      <tr className="border-b border-border text-secondary whitespace-nowrap">
                        <th className="py-1.5 pr-2 text-left">标的</th>
                        <th className="py-1.5 px-2 text-left">买入策略</th>
                        <th className="py-1.5 px-2 text-center">状态</th>
                        <th className="py-1.5 px-2 text-right">交易次数</th>
                        <th className="py-1.5 px-2 text-right">胜率</th>
                        <th className="py-1.5 px-2 text-right">均笔收益</th>
                        <th className="py-1.5 px-2 text-right">加权盈亏(¥)</th>
                        <th className="py-1.5 px-2 text-right">均持仓</th>
                        <th className="py-1.5 pl-2 text-right">首买 ~ 末卖</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredStocks.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="py-8 text-center text-muted">
                            {result.total_stocks_count === 0 ? '本次回测暂无成交标的明细。' : '当前筛选条件下无匹配标的。'}
                          </td>
                        </tr>
                      ) : filteredStocks.map(row => (
                        <tr key={row.symbol} className="border-b border-border/40 hover:bg-elevated/40 whitespace-nowrap">
                          <td className="py-1.5 pr-2">
                            <Link
                              to={`/stock-analysis?symbol=${encodeURIComponent(row.symbol)}`}
                              className="inline-flex items-center gap-1 hover:text-accent"
                            >
                              <span className="font-medium text-foreground">{row.name}</span>
                              <span className="font-mono text-[10px] text-muted">{row.symbol}</span>
                              <ExternalLink className="h-2.5 w-2.5 text-muted" />
                            </Link>
                          </td>
                          <td className="py-1.5 px-2">
                            <div className="flex items-center gap-1">
                              {row.strategy_count >= 2 && (
                                <span className="rounded border border-warning/35 bg-warning/10 px-1 py-px text-[9px] font-medium text-warning">
                                  {row.strategy_count}策略重合
                                </span>
                              )}
                              <span className="max-w-[200px] truncate text-[11px] text-secondary" title={row.strategies.map(s => s.strategy_name).join('、')}>
                                {row.strategies.map(s => s.strategy_name).join(' / ')}
                              </span>
                            </div>
                          </td>
                          <td className="py-1.5 px-2 text-center">
                            <span className={`rounded px-1.5 py-0.5 text-[10px] ${row.holding ? 'bg-accent/15 text-accent' : 'bg-elevated text-secondary'}`}>
                              {row.holding ? '持仓中' : '已平仓'}
                            </span>
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono">{row.trade_count}</td>
                          <td className="py-1.5 px-2 text-right font-mono text-secondary">
                            {row.win_rate != null ? `${(row.win_rate * 100).toFixed(0)}%` : '—'}
                          </td>
                          <td className={`py-1.5 px-2 text-right font-mono ${(row.avg_pnl_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtPctDec(row.avg_pnl_pct)}
                          </td>
                          <td className={`py-1.5 px-2 text-right font-mono font-semibold ${(row.weighted_pnl_amount ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtMoneySigned(row.weighted_pnl_amount)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-secondary">
                            {row.avg_duration != null ? `${row.avg_duration.toFixed(1)}天` : '—'}
                          </td>
                          <td className="py-1.5 pl-2 text-right font-mono text-[10px] text-muted">
                            {row.first_entry_date} ~ {row.last_exit_date}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="table-scroll max-h-[380px]">
                  <table className="w-full text-xs">
                    <thead className="sticky top-0 bg-surface">
                      <tr className="border-b border-border text-secondary whitespace-nowrap">
                        <th className="py-1.5 pr-2 text-left">策略</th>
                        <th className="py-1.5 px-2 text-left">标的</th>
                        <th className="py-1.5 px-2 text-right">买入日 / 价</th>
                        <th className="py-1.5 px-2 text-right">卖出日 / 价</th>
                        <th className="py-1.5 px-2 text-right">单笔收益</th>
                        <th className="py-1.5 px-2 text-right">加权盈亏(¥)</th>
                        <th className="py-1.5 px-2 text-right">天数</th>
                        <th className="py-1.5 pl-2 text-right">离场原因</th>
                      </tr>
                    </thead>
                    <tbody>
                      {filteredTrades.length === 0 ? (
                        <tr>
                          <td colSpan={8} className="py-8 text-center text-muted">当前筛选条件下无交易明细。</td>
                        </tr>
                      ) : filteredTrades.map((t, idx) => (
                        <tr key={`${t.strategy_id}-${t.symbol}-${t.entry_date}-${idx}`} className="border-b border-border/40 hover:bg-elevated/40 whitespace-nowrap">
                          <td className="py-1.5 pr-2 text-[11px] text-secondary">{t.strategy_name}</td>
                          <td className="py-1.5 px-2">
                            <Link
                              to={`/stock-analysis?symbol=${encodeURIComponent(t.symbol)}`}
                              className="inline-flex items-center gap-1 hover:text-accent"
                            >
                              <span className="font-medium text-foreground">{t.name}</span>
                              <span className="font-mono text-[10px] text-muted">{t.symbol}</span>
                            </Link>
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-[11px] text-secondary">
                            {t.entry_date} {t.entry_price != null ? `@${t.entry_price.toFixed(2)}` : ''}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-[11px] text-secondary">
                            {t.exit_date} {t.exit_price != null ? `@${t.exit_price.toFixed(2)}` : ''}
                          </td>
                          <td className={`py-1.5 px-2 text-right font-mono ${(t.pnl_pct ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtPctDec(t.pnl_pct)}
                          </td>
                          <td className={`py-1.5 px-2 text-right font-mono font-semibold ${(t.weighted_pnl_amount ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>
                            {fmtMoneySigned(t.weighted_pnl_amount)}
                          </td>
                          <td className="py-1.5 px-2 text-right font-mono text-secondary">{t.duration ?? '—'}天</td>
                          <td className="py-1.5 pl-2 text-right text-[11px] text-muted">{exitReasonLabel(t.exit_reason)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  )
}
