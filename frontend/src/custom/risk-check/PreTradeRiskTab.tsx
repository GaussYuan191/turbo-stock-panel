import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, HelpCircle, PlusCircle, ShieldAlert, ShieldCheck } from 'lucide-react'
import { api, type PreTradeRiskCheckItem } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPrice } from '@/lib/format'
import { toast } from '@/components/Toast'

const PREFS_KEY = 'tsp.preTradeRisk.prefs.v1'

interface RiskPrefs {
  totalCapital: number
  riskPct: number
  stopPct: number
  maxSinglePct: number
  maxIndustryPct: number
}

const DEFAULT_PREFS: RiskPrefs = {
  totalCapital: 100_000,
  riskPct: 1.0,
  stopPct: 5.0,
  maxSinglePct: 25,
  maxIndustryPct: 40,
}

function loadPrefs(): RiskPrefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY)
    if (!raw) return DEFAULT_PREFS
    const parsed = JSON.parse(raw) as Partial<RiskPrefs>
    return {
      totalCapital: Number(parsed.totalCapital) > 0 ? Number(parsed.totalCapital) : DEFAULT_PREFS.totalCapital,
      riskPct: Number(parsed.riskPct) > 0 ? Number(parsed.riskPct) : DEFAULT_PREFS.riskPct,
      stopPct: Number(parsed.stopPct) > 0 ? Number(parsed.stopPct) : DEFAULT_PREFS.stopPct,
      maxSinglePct: Number(parsed.maxSinglePct) > 0 ? Number(parsed.maxSinglePct) : DEFAULT_PREFS.maxSinglePct,
      maxIndustryPct: Number(parsed.maxIndustryPct) > 0 ? Number(parsed.maxIndustryPct) : DEFAULT_PREFS.maxIndustryPct,
    }
  } catch {
    return DEFAULT_PREFS
  }
}

function savePrefs(p: RiskPrefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p))
  } catch {
    // ignore storage quota errors
  }
}

const STATUS_UI: Record<PreTradeRiskCheckItem['status'], { icon: typeof CheckCircle2; cls: string; badge: string }> = {
  pass: { icon: CheckCircle2, cls: 'text-emerald-600 dark:text-emerald-400 border-emerald-500/25 bg-emerald-500/5', badge: '通过' },
  warn: { icon: AlertTriangle, cls: 'text-amber-600 dark:text-amber-400 border-amber-500/30 bg-amber-500/5', badge: '警告' },
  block: { icon: ShieldAlert, cls: 'text-danger border-danger/35 bg-danger/5', badge: '高危' },
  unknown: { icon: HelpCircle, cls: 'text-muted border-border bg-elevated/40', badge: '未知' },
}

export function PreTradeRiskTab({ symbol }: { symbol: string }) {
  const qc = useQueryClient()
  const [prefs, setPrefs] = useState<RiskPrefs>(loadPrefs)
  const [entryPriceStr, setEntryPriceStr] = useState('')
  const [stopPriceStr, setStopPriceStr] = useState('')
  const [targetPriceStr, setTargetPriceStr] = useState('')

  useEffect(() => {
    setEntryPriceStr('')
    setStopPriceStr('')
    setTargetPriceStr('')
  }, [symbol])

  const updatePref = <K extends keyof RiskPrefs>(key: K, value: RiskPrefs[K]) => {
    setPrefs(prev => {
      const next = { ...prev, [key]: value }
      savePrefs(next)
      return next
    })
  }

  const parsedEntry = parseFloat(entryPriceStr)
  const parsedStop = parseFloat(stopPriceStr)
  const parsedTarget = parseFloat(targetPriceStr)

  const reqPayload = useMemo(() => ({
    symbol,
    total_capital: prefs.totalCapital,
    risk_pct: prefs.riskPct,
    stop_pct: prefs.stopPct,
    max_single_pct: prefs.maxSinglePct,
    max_industry_pct: prefs.maxIndustryPct,
    ...(Number.isFinite(parsedEntry) && parsedEntry > 0 ? { entry_price: parsedEntry } : {}),
    ...(Number.isFinite(parsedStop) && parsedStop > 0 ? { stop_price: parsedStop } : {}),
    ...(Number.isFinite(parsedTarget) && parsedTarget > 0 ? { target_price: parsedTarget } : {}),
  }), [symbol, prefs, parsedEntry, parsedStop, parsedTarget])

  const paramsKey = JSON.stringify(reqPayload)
  const query = useQuery({
    queryKey: QK.preTradeRisk(symbol, paramsKey),
    queryFn: () => api.preTradeRiskCheck(reqPayload),
    staleTime: 15_000,
    retry: false,
  })

  const data = query.data
  const sizing = data?.sizing
  const refs = data?.references

  const addLot = useMutation({
    mutationFn: () => {
      if (!data?.calculable || !sizing || !data.inputs) {
        throw new Error('请先确认测算结果有效')
      }
      return api.lotSave({
        id: '',
        symbol,
        account: '默认账户',
        qty: sizing.suggested_shares,
        cost_price: data.inputs.entry_price,
        buy_date: new Date().toISOString().slice(0, 10),
        target_pct: sizing.target_pct ?? 0,
        stop_pct: data.inputs.stop_pct,
        remind_date: '',
        lead_days: 1,
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.lots })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      qc.invalidateQueries({ queryKey: QK.personalWatch })
      toast(`已将 ${symbol} 记入持仓批次并同步止损预警`, 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const applyStopPreset = (price: number | null | undefined, label: string) => {
    if (price == null || !(price > 0)) {
      toast(`暂无「${label}」参考价`)
      return
    }
    setStopPriceStr(String(Number(price.toFixed(2))))
  }

  return (
    <section className="max-h-full overflow-auto rounded-card border border-border bg-surface p-4 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-border/60">
        <div className="flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-accent" />
          <h3 className="text-sm font-semibold text-foreground">事前 1R 仓位计算 & 风控体检</h3>
          <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-muted">原始价口径</span>
          {refs?.as_of && <span className="text-[11px] text-muted">基准日 {refs.as_of}</span>}
        </div>
        {data?.calculable && sizing && (
          <button
            type="button"
            disabled={addLot.isPending || sizing.suggested_shares <= 0}
            onClick={() => addLot.mutate()}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn border border-accent/40 bg-accent/10 px-3 text-xs font-medium text-accent hover:bg-accent/15 disabled:opacity-50 cursor-pointer"
          >
            <PlusCircle className="h-3.5 w-3.5" />
            按此方案记入持仓批次
          </button>
        )}
      </div>

      {/* 参数输入区 */}
      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <label className="space-y-1">
          <span className="text-[11px] text-muted">账户总资金 (元)</span>
          <input
            type="number"
            min={1000}
            step={10000}
            value={prefs.totalCapital}
            onChange={e => updatePref('totalCapital', Math.max(1000, Number(e.target.value) || 0))}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[11px] text-muted">单笔风险 1R (%)</span>
          <input
            type="number"
            min={0.1}
            max={100}
            step={0.5}
            value={prefs.riskPct}
            onChange={e => updatePref('riskPct', Math.min(100, Math.max(0.1, Number(e.target.value) || 1)))}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[11px] text-muted">默认止损 (%)</span>
          <input
            type="number"
            min={0.5}
            max={50}
            step={0.5}
            value={prefs.stopPct}
            onChange={e => {
              setStopPriceStr('')
              updatePref('stopPct', Math.min(50, Math.max(0.5, Number(e.target.value) || 5)))
            }}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[11px] text-muted">计划买入价</span>
          <input
            type="number"
            step={0.01}
            placeholder={refs?.latest_close ? String(refs.latest_close) : '最新收盘'}
            value={entryPriceStr}
            onChange={e => setEntryPriceStr(e.target.value)}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[11px] text-muted">止损价 (留空按%)</span>
          <input
            type="number"
            step={0.01}
            placeholder={data?.inputs?.stop_price ? String(data.inputs.stop_price) : '自动计算'}
            value={stopPriceStr}
            onChange={e => setStopPriceStr(e.target.value)}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
        <label className="space-y-1">
          <span className="text-[11px] text-muted">目标止盈价 (可选)</span>
          <input
            type="number"
            step={0.01}
            placeholder="算净盈亏比"
            value={targetPriceStr}
            onChange={e => setTargetPriceStr(e.target.value)}
            className="h-8 w-full rounded-input border border-border bg-base px-2 font-mono text-foreground"
          />
        </label>
      </div>

      {/* 快捷预设 */}
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px]">
        <span className="text-muted">止损快捷:</span>
        {[3, 5, 8].map(pct => (
          <button
            key={pct}
            type="button"
            onClick={() => { setStopPriceStr(''); updatePref('stopPct', pct) }}
            className={cn(
              'rounded border px-2 py-0.5 cursor-pointer',
              !stopPriceStr && prefs.stopPct === pct ? 'border-accent bg-accent/15 text-accent' : 'border-border text-secondary hover:text-foreground',
            )}
          >
            {pct}%{pct === 5 ? ' (默认)' : ''}
          </button>
        ))}
        {refs?.low_5d != null && (
          <button type="button" onClick={() => applyStopPreset(refs.low_5d, '近5日低点')} className="rounded border border-border px-2 py-0.5 text-secondary hover:text-foreground cursor-pointer">
            5日低 {refs.low_5d.toFixed(2)}
          </button>
        )}
        {refs?.ma20 != null && (
          <button type="button" onClick={() => applyStopPreset(refs.ma20, 'MA20')} className="rounded border border-border px-2 py-0.5 text-secondary hover:text-foreground cursor-pointer">
            MA20 {refs.ma20.toFixed(2)}
          </button>
        )}
        {refs?.atr14 != null && data?.inputs?.entry_price != null && (
          <button
            type="button"
            onClick={() => applyStopPreset(Math.max(0.01, data.inputs!.entry_price - 2 * refs.atr14!), '2×ATR14')}
            className="rounded border border-border px-2 py-0.5 text-secondary hover:text-foreground cursor-pointer"
          >
            2×ATR ({(data.inputs.entry_price - 2 * refs.atr14).toFixed(2)})
          </button>
        )}
        <span className="ml-2 text-muted">1R:</span>
        {[0.5, 1, 2, 5].map(r => (
          <button
            key={r}
            type="button"
            onClick={() => updatePref('riskPct', r)}
            className={cn(
              'rounded border px-1.5 py-0.5 cursor-pointer',
              prefs.riskPct === r ? 'border-accent bg-accent/15 text-accent' : 'border-border text-secondary hover:text-foreground',
            )}
          >
            {r}%
          </button>
        ))}
      </div>

      {/* 结果区 */}
      {query.isLoading ? (
        <div className="mt-4 py-8 text-center text-muted">正在测算仓位与风险体检…</div>
      ) : query.isError ? (
        <div className="mt-4 rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-danger">
          {(query.error as Error)?.message || '测算失败，请检查止损价是否低于买入价。'}
        </div>
      ) : !data?.calculable || !sizing || !data.inputs ? (
        <div className="mt-4 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-warning">
          {data?.reason || '暂无足够行情数据测算仓位。'}
        </div>
      ) : (
        <>
          <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-lg border border-border bg-base/50 p-3">
              <div className="text-[11px] text-muted">建议买入股数 ({sizing.lot_step}股整手)</div>
              <div className="mt-1 font-mono text-lg font-semibold text-foreground">{sizing.suggested_shares.toLocaleString()} 股</div>
              <div className="mt-0.5 text-[10px] text-muted">
                估算金额 ¥{sizing.estimated_amount.toLocaleString()} ({sizing.position_pct.toFixed(1)}%)
                {sizing.capped_by_capital && ' · 已按总资金封顶'}
              </div>
            </div>
            <div className="rounded-lg border border-border bg-base/50 p-3">
              <div className="text-[11px] text-muted">实际最大风险 (1R)</div>
              <div className="mt-1 font-mono text-lg font-semibold text-bear">¥{sizing.actual_risk_amount.toLocaleString()}</div>
              <div className="mt-0.5 text-[10px] text-muted">占总资金 {sizing.actual_risk_pct.toFixed(2)}% · 止损 {data.inputs.stop_pct}%</div>
            </div>
            <div className="rounded-lg border border-border bg-base/50 p-3">
              <div className="text-[11px] text-muted">保本价 (含估算费税)</div>
              <div className="mt-1 font-mono text-lg font-semibold text-foreground">{fmtPrice(sizing.breakeven_price)}</div>
              <div className="mt-0.5 text-[10px] text-muted">双边费税约 ¥{sizing.round_trip_fees.toFixed(2)}</div>
            </div>
            <div className="rounded-lg border border-border bg-base/50 p-3">
              <div className="text-[11px] text-muted">净盈亏比 (R:R)</div>
              <div className="mt-1 font-mono text-lg font-semibold text-accent">
                {sizing.reward_risk_ratio != null ? `${sizing.reward_risk_ratio.toFixed(2)} : 1` : '—'}
              </div>
              <div className="mt-0.5 text-[10px] text-muted">
                {sizing.target_pct != null ? `目标涨幅 +${sizing.target_pct.toFixed(1)}%` : '输入目标止盈价可测算'}
              </div>
            </div>
          </div>

          <div className="mt-4">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-medium text-foreground">5 项交易前风控红绿灯体检</span>
              <span className="text-[10px] text-muted">单股预警线 {prefs.maxSinglePct}% · 仅读取本地数据/缓存</span>
            </div>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {data.checks.map(item => {
                const ui = STATUS_UI[item.status]
                const Icon = ui.icon
                return (
                  <div key={item.key} className={cn('rounded-lg border p-2.5', ui.cls)}>
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 font-medium text-foreground">
                        <Icon className="h-3.5 w-3.5 shrink-0" />
                        <span>{item.label}</span>
                      </div>
                      <span className="rounded px-1.5 py-0.5 text-[10px] font-medium border border-current/25">
                        {ui.badge}
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] font-medium text-foreground/90">{item.summary}</div>
                    <div className="mt-0.5 text-[10px] text-muted leading-relaxed">{item.detail}</div>
                  </div>
                )
              })}
            </div>
          </div>
        </>
      )}
    </section>
  )
}
