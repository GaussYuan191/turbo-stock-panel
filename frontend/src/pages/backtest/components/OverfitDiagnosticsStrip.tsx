import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, ShieldCheck } from 'lucide-react'
import type { BacktestOverfitDiagnostics } from '@/lib/api'
import { fmtPct } from '@/lib/format'

function fmtMoneyShort(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—'
  const sign = val > 0 ? '+' : ''
  const abs = Math.abs(val)
  if (abs >= 1e8) return `${sign}${(val / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${sign}${(val / 1e4).toFixed(2)}万`
  return `${sign}${val.toFixed(0)}`
}

const DSR_BADGE: Record<string, { label: string; cls: string }> = {
  low: {
    label: '本账本 DSR 较高',
    cls: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
  },
  medium: {
    label: '需样本外复验',
    cls: 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300',
  },
  high: {
    label: '本账本 DSR 较低',
    cls: 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300',
  },
  insufficient: {
    label: '不足以判定选择风险',
    cls: 'border-border bg-elevated text-secondary',
  },
}

export function OverfitDiagnosticsStrip({
  diagnostics,
  strategyId,
}: {
  diagnostics: BacktestOverfitDiagnostics | null | undefined
  strategyId?: string | null
}) {
  if (!diagnostics) return null

  const dsr = diagnostics.dsr
  const conc = diagnostics.concentration
  const badge = DSR_BADGE[(diagnostics.effective_trials ?? 0) < 2 ? 'insufficient' : (dsr?.risk_level ?? 'insufficient')] ?? DSR_BADGE.insufficient

  const highConcentration =
    conc.total_pnl > 0 &&
    ((conc.top3_trades_share != null && conc.top3_trades_share > 0.5) ||
      (conc.top3_symbols_share != null && conc.top3_symbols_share > 0.5) ||
      conc.pnl_ex_top3_trades <= 0)

  return (
    <div className="grid grid-cols-1 gap-2 lg:grid-cols-3">
      {/* 1. 单次 Sharpe vs 累计试验校正 DSR */}
      <div className="rounded-card border border-border bg-base/40 p-3">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
            <ShieldCheck className="h-3.5 w-3.5 text-accent" />
            <span>夏普多重检验校正 (DSR)</span>
          </div>
          <span className={`rounded-full border px-2 py-0.5 text-[10px] ${badge.cls}`}>{badge.label}</span>
        </div>
        <div className="grid grid-cols-3 gap-2 text-[11px]">
          <div>
            <div className="text-[10px] text-muted">单次 Sharpe</div>
            <div className="font-mono font-semibold text-foreground">
              {dsr?.sharpe != null ? dsr.sharpe.toFixed(2) : '—'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-muted">噪音门槛 SR*</div>
            <div className="font-mono font-semibold text-foreground">
              {dsr?.expected_max_sharpe != null ? dsr.expected_max_sharpe.toFixed(2) : '—'}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-muted">DSR 显著性</div>
            <div className="font-mono font-semibold text-foreground">
              {dsr?.dsr_probability != null ? fmtPct(dsr.dsr_probability) : '—'}
            </div>
          </div>
        </div>
        <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] text-muted">
          <span>
            累计试验 <b className="font-mono text-foreground">{diagnostics.effective_trials}</b> 次
            （{diagnostics.distinct_configs} 种配置 / {diagnostics.total_runs} 次运行）
          </span>
          {strategyId && (
            <Link
              to={`/overfit-lab?strategy=${encodeURIComponent(strategyId)}`}
              className="shrink-0 text-accent hover:underline"
            >
              防过拟合深测 →
            </Link>
          )}
        </div>
        <div className="mt-1 text-[10px] text-muted">只统计本地已记录的试验；单个配置、短样本或未记录的外部挑选不能据此排除过拟合。</div>
      </div>

      {/* 2. 收益集中度体检 */}
      <div
        className={`rounded-card border p-3 ${
          highConcentration
            ? 'border-amber-500/40 bg-amber-500/5'
            : 'border-border bg-base/40'
        }`}
      >
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
            {highConcentration ? (
              <AlertTriangle className="h-3.5 w-3.5 text-amber-600 dark:text-amber-400" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
            )}
            <span>收益集中度体检</span>
          </div>
          {conc.best_month && (
            <span className="font-mono text-[10px] text-muted">
              最佳月 {conc.best_month} {conc.best_month_return != null ? fmtPct(conc.best_month_return) : ''}
            </span>
          )}
        </div>
        <div className="grid grid-cols-2 gap-x-3 gap-y-1 text-[11px]">
          <div className="flex justify-between gap-1">
            <span className="text-muted">Top3 交易占比</span>
            <span className="font-mono text-foreground">
              {conc.top3_trades_share != null ? fmtPct(conc.top3_trades_share) : '—'}
            </span>
          </div>
          <div className="flex justify-between gap-1">
            <span className="text-muted">Top3 标的占比</span>
            <span className="font-mono text-foreground">
              {conc.top3_symbols_share != null ? fmtPct(conc.top3_symbols_share) : '—'}
            </span>
          </div>
          <div className="flex justify-between gap-1">
            <span className="text-muted">剔除Top3交易</span>
            <span className="font-mono text-foreground">{fmtMoneyShort(conc.pnl_ex_top3_trades)}</span>
          </div>
          <div className="flex justify-between gap-1">
            <span className="text-muted">剔除Top3标的</span>
            <span className="font-mono text-foreground">{fmtMoneyShort(conc.pnl_ex_top3_symbols)}</span>
          </div>
        </div>
        {highConcentration && (
          <div className="mt-1.5 text-[10px] text-amber-700 dark:text-amber-300">
            警告：盈利高度依赖极少数交易或个股，样本外复现风险较高。
          </div>
        )}
      </div>

      {/* 3. 盲测与数据口径提示 */}
      <div className="rounded-card border border-border bg-base/40 p-3">
        <div className="mb-1.5 text-xs font-medium text-foreground">数据口径与盲测状态</div>
        <div className="space-y-1 text-[11px]">
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted">复权口径</span>
            <span className="font-mono text-foreground">
              {diagnostics.data_basis.price_basis}
              {diagnostics.data_basis.price_basis === 'qfq' && (
                <span className="ml-1 font-sans text-[10px] text-amber-600 dark:text-amber-400">
                  （建议 {diagnostics.data_basis.recommended_research_basis} 复核）
                </span>
              )}
            </span>
          </div>
          <div className="flex items-center justify-between gap-2">
            <span className="text-muted">ST 过滤掩码</span>
            <span
              className={
                diagnostics.data_basis.st_mask_mode === 'pit_interval'
                  ? 'text-emerald-600 dark:text-emerald-400'
                  : 'text-secondary'
              }
            >
              {diagnostics.data_basis.st_mask_mode === 'pit_interval'
                ? '部分历史区间（非完整覆盖）'
                : (diagnostics.data_basis.st_evidence_scope === 'observed_dates_only' ? '仅有日期快照' : '无完整历史区间')}
            </span>
          </div>
          <div className="text-[10px] leading-4 text-muted">
            {diagnostics.holdout_overlap.overlaps ? (
              <span className="text-amber-600 dark:text-amber-400">
                {diagnostics.holdout_overlap.message}
              </span>
            ) : diagnostics.holdout_overlap.vault_enabled ? (
              <span className="text-emerald-600 dark:text-emerald-400">
                未触及锁定盲测期（截止 {diagnostics.holdout_overlap.cutoff_date}）
              </span>
            ) : (
              'Holdout Vault 未启用（可在顶部开启锁定盲测期）'
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
