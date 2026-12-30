import { AlertTriangle, ArrowRight, BarChart3, Sparkles, TrendingDown, TrendingUp } from 'lucide-react'
import { openStockPreview } from '@/extensions/stockPreview'
import type { TradeAIDiagnosisReport, TradeAIPairedTrade } from '@/lib/api'
import { cn } from '@/lib/cn'

interface Props {
  diagnosis: TradeAIDiagnosisReport | null
  loading: boolean
  aiConfigured: boolean
  onRunAI: () => void
  onBack: () => void
}

function fmtNum(val: number | null | undefined, suffix = '', digits = 2): string {
  if (val == null || !Number.isFinite(val)) return '—'
  return `${val.toFixed(digits)}${suffix}`
}

function fmtSignedPct(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return '—'
  return `${val > 0 ? '+' : ''}${val.toFixed(2)}%`
}

function pctColor(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val) || val === 0) return 'text-foreground'
  return val > 0 ? 'text-bull' : 'text-bear'
}

function KpiCard({ label, value, sub, valueClass }: { label: string; value: string; sub?: string; valueClass?: string }) {
  return (
    <div className="rounded-card border border-border bg-surface p-3.5">
      <div className="text-[11px] text-muted">{label}</div>
      <div className={cn('mt-1 font-mono text-lg font-semibold tabular-nums text-foreground', valueClass)}>{value}</div>
      {sub && <div className="mt-0.5 text-[11px] text-muted">{sub}</div>}
    </div>
  )
}

function CaseTable({ title, rows, tone }: { title: string; rows: TradeAIPairedTrade[]; tone: 'win' | 'loss' }) {
  return (
    <div className="rounded-card border border-border bg-surface overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-4 py-2.5">
        {tone === 'win'
          ? <TrendingUp className="h-4 w-4 text-bull" />
          : <TrendingDown className="h-4 w-4 text-bear" />}
        <span className="text-sm font-medium text-foreground">{title}</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="bg-base/60 text-muted">
            <tr>
              <th className="px-3 py-2 text-left font-medium">标的</th>
              <th className="px-3 py-2 text-left font-medium">买入→卖出</th>
              <th className="px-3 py-2 text-right font-medium">收益率</th>
              <th className="px-3 py-2 text-right font-medium">交易日</th>
              <th className="px-3 py-2 text-right font-medium">MFE/MAE</th>
              <th className="px-3 py-2 text-right font-medium">买日涨跌</th>
              <th className="px-3 py-2 text-right font-medium">卖后5日</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60">
            {rows.length === 0 && (
              <tr><td colSpan={7} className="px-3 py-6 text-center text-muted">暂无案例</td></tr>
            )}
            {rows.map(r => (
              <tr key={r.id} className="hover:bg-elevated/50">
                <td className="px-3 py-2">
                  <button
                    type="button"
                    onClick={() => openStockPreview({ symbol: r.symbol, name: r.name })}
                    className="text-left font-medium text-accent hover:underline"
                  >
                    {r.name && r.name !== r.symbol ? `${r.name} ` : ''}
                    <span className="font-mono text-[11px] text-muted">{r.symbol}</span>
                  </button>
                </td>
                <td className="px-3 py-2 font-mono text-[11px] text-secondary whitespace-nowrap">
                  {r.buy_date || '—'} → {r.sell_date || '—'}
                </td>
                <td className={cn('px-3 py-2 text-right font-mono tabular-nums font-medium', pctColor(r.realized_pnl_pct))}>
                  {fmtSignedPct(r.realized_pnl_pct)}
                </td>
                <td className="px-3 py-2 text-right font-mono tabular-nums text-secondary">
                  {r.hold_trading_days != null ? `${r.hold_trading_days}日` : '—'}
                </td>
                <td className="px-3 py-2 text-right font-mono tabular-nums text-[11px] whitespace-nowrap">
                  <span className="text-bull">{fmtSignedPct(r.mfe_pct)}</span>
                  <span className="mx-1 text-muted">/</span>
                  <span className="text-bear">{fmtSignedPct(r.mae_pct)}</span>
                </td>
                <td className={cn('px-3 py-2 text-right font-mono tabular-nums', pctColor(r.buy_change_pct))}>
                  {fmtSignedPct(r.buy_change_pct)}
                </td>
                <td className={cn('px-3 py-2 text-right font-mono tabular-nums', pctColor(r.post_5d_return_pct))}>
                  {fmtSignedPct(r.post_5d_return_pct)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function DiagnosisStep({ diagnosis, loading, aiConfigured, onRunAI, onBack }: Props) {
  if (loading) {
    return (
      <div className="rounded-card border border-border bg-surface p-12 text-center text-sm text-muted">
        正在对齐本地日线行情与市场阶段，计算 MFE/MAE 与盈亏特征对比…
      </div>
    )
  }

  if (!diagnosis) {
    return (
      <div className="rounded-card border border-dashed border-border bg-surface p-10 text-center">
        <BarChart3 className="mx-auto h-8 w-8 text-muted" />
        <p className="mt-2 text-sm text-secondary">尚未运行交割单诊断</p>
        <button
          type="button"
          onClick={onBack}
          className="mt-4 rounded-btn border border-border px-4 py-1.5 text-xs text-foreground hover:bg-elevated"
        >
          返回导入交割单
        </button>
      </div>
    )
  }

  const { summary, coverage, mfe_mae_stats, post_exit_stats } = diagnosis

  return (
    <div className="space-y-4">
      {/* Sample level & warnings */}
      {(diagnosis.warnings.length > 0 || coverage.aligned_count < coverage.total_count) && (
        <div className="rounded-card border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-300 space-y-1">
          <div className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            诊断口径与数据覆盖提醒（行情对齐 {coverage.aligned_count} / {coverage.total_count} 笔
            {coverage.missing_date_range ? ` · 缺失区间 ${coverage.missing_date_range}` : ''}）
          </div>
          {diagnosis.warnings.map((w, i) => (
            <div key={i} className="pl-5 opacity-90">• {w}</div>
          ))}
        </div>
      )}

      {/* KPI cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <KpiCard
          label="已配对回合"
          value={`${summary.total_paired}`}
          sub={`胜 ${summary.win_count} / 负 ${summary.loss_count} · 在持 ${summary.open_lots_count}`}
        />
        <KpiCard
          label="胜率"
          value={fmtNum(summary.win_rate_pct, '%', 1)}
          valueClass={summary.win_rate_pct != null && summary.win_rate_pct >= 50 ? 'text-bull' : 'text-foreground'}
        />
        <KpiCard
          label="盈亏比"
          value={fmtNum(summary.payoff_ratio, '', 2)}
          sub={`均盈 ${fmtSignedPct(summary.avg_win_pct)} / 均亏 ${fmtSignedPct(summary.avg_loss_pct)}`}
        />
        <KpiCard
          label="盈利因子"
          value={fmtNum(summary.profit_factor, '', 2)}
          sub={`期望 ${fmtSignedPct(summary.expectancy_pct)}`}
        />
        <KpiCard
          label="平均持仓交易日"
          value={fmtNum(summary.avg_hold_trading_days, ' 日', 1)}
          sub={`盈 ${fmtNum(summary.avg_win_hold_days, '', 1)} / 亏 ${fmtNum(summary.avg_loss_hold_days, '', 1)} 日`}
        />
        <KpiCard
          label="累计盈亏（参考）"
          value={summary.total_realized_pnl != null ? `¥${summary.total_realized_pnl.toLocaleString()}` : '—'}
          sub={`手续费占比 ${fmtNum(summary.fee_ratio_pct, '%', 1)}`}
          valueClass={pctColor(summary.total_realized_pnl)}
        />
      </div>

      {/* MFE/MAE + Post-exit */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-card border border-border bg-surface p-4">
          <div className="text-sm font-semibold text-foreground">持仓过程质量（MFE / MAE）</div>
          <p className="mt-0.5 text-[11px] text-muted">
            MAE 衡量最大浮亏（辅助定止损位），MFE 衡量最大浮盈（诊断是否拿不住或坐过山车）。
          </p>
          <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
            <div className="rounded border border-border/70 bg-base/40 p-2.5">
              <div className="text-muted">盈利单 80% 分位 MAE</div>
              <div className="mt-1 font-mono text-[16px] leading-6 font-semibold text-bear">
                {fmtSignedPct(mfe_mae_stats.win_mae_p20_pct)}
              </div>
              <div className="text-[10px] text-muted">80% 盈利单过程回撤不深于此值</div>
            </div>
            <div className="rounded border border-border/70 bg-base/40 p-2.5">
              <div className="text-muted">亏损单平均 MAE</div>
              <div className="mt-1 font-mono text-[16px] leading-6 font-semibold text-bear">
                {fmtSignedPct(mfe_mae_stats.loss_mae_avg_pct)}
              </div>
              <div className="text-[10px] text-muted">盈利单平均 MAE {fmtSignedPct(mfe_mae_stats.win_mae_avg_pct)}</div>
            </div>
            <div className="rounded border border-border/70 bg-base/40 p-2.5">
              <div className="text-muted">盈利单平均 MFE</div>
              <div className="mt-1 font-mono text-[16px] leading-6 font-semibold text-bull">
                {fmtSignedPct(mfe_mae_stats.win_mfe_avg_pct)}
              </div>
              <div className="text-[10px] text-muted">亏损单曾冲高均值 {fmtSignedPct(mfe_mae_stats.loss_mfe_avg_pct)}</div>
            </div>
            <div className="rounded border border-border/70 bg-base/40 p-2.5">
              <div className="text-muted">平均浮盈落袋率</div>
              <div className="mt-1 font-mono text-[16px] leading-6 font-semibold text-foreground">
                {fmtNum(mfe_mae_stats.avg_profit_capture_pct, '%', 1)}
              </div>
              <div className="text-[10px] text-muted">基于 {mfe_mae_stats.sample_count ?? 0} 笔已对齐交易</div>
            </div>
          </div>
        </div>

        <div className="rounded-card border border-border bg-surface p-4">
          <div className="text-sm font-semibold text-foreground">卖点质量追踪（卖出后走势）</div>
          <p className="mt-0.5 text-[11px] text-muted">
            统计卖出后 3 / 5 / 10 个交易日的延续涨跌（≥+5% 记为卖飞，≤-5% 记为成功躲跌）。
          </p>
          <div className="mt-3 grid grid-cols-3 gap-2.5 text-xs">
            <div className="rounded border border-border/70 bg-base/40 p-2.5 text-center">
              <div className="text-muted">卖后 3 日均值</div>
              <div className={cn('mt-1 font-mono text-[16px] leading-6 font-semibold', pctColor(post_exit_stats.post_3d_avg_pct))}>
                {fmtSignedPct(post_exit_stats.post_3d_avg_pct)}
              </div>
            </div>
            <div className="rounded border border-border/70 bg-base/40 p-2.5 text-center">
              <div className="text-muted">卖后 5 日均值</div>
              <div className={cn('mt-1 font-mono text-[16px] leading-6 font-semibold', pctColor(post_exit_stats.post_5d_avg_pct))}>
                {fmtSignedPct(post_exit_stats.post_5d_avg_pct)}
              </div>
            </div>
            <div className="rounded border border-border/70 bg-base/40 p-2.5 text-center">
              <div className="text-muted">卖后 10 日均值</div>
              <div className={cn('mt-1 font-mono text-[16px] leading-6 font-semibold', pctColor(post_exit_stats.post_10d_avg_pct))}>
                {fmtSignedPct(post_exit_stats.post_10d_avg_pct)}
              </div>
            </div>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
            <div className="flex items-center justify-between rounded border border-red-500/20 bg-red-500/5 px-3 py-2">
              <span className="text-secondary">5日卖飞率（≥+5%）</span>
              <span className="font-mono font-semibold text-bull">{fmtNum(post_exit_stats.sold_too_early_rate_pct, '%', 1)}</span>
            </div>
            <div className="flex items-center justify-between rounded border border-emerald-500/20 bg-emerald-500/5 px-3 py-2">
              <span className="text-secondary">5日躲跌率（≤-5%）</span>
              <span className="font-mono font-semibold text-bear">{fmtNum(post_exit_stats.dodged_drop_rate_pct, '%', 1)}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Win vs Loss features */}
      <div className="rounded-card border border-border bg-surface overflow-hidden">
        <div className="border-b border-border px-4 py-2.5 text-sm font-semibold text-foreground">
          盈利单 vs 亏损单：买入特征对比
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-base/60 text-muted">
              <tr>
                <th className="px-4 py-2 text-left font-medium">指标特征</th>
                <th className="px-4 py-2 text-right font-medium">盈利单均值</th>
                <th className="px-4 py-2 text-right font-medium">盈利单中位数</th>
                <th className="px-4 py-2 text-right font-medium">亏损单均值</th>
                <th className="px-4 py-2 text-right font-medium">亏损单中位数</th>
                <th className="px-4 py-2 text-right font-medium">样本（盈/亏）</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {diagnosis.win_vs_loss_features.map(f => (
                <tr key={f.key} className="hover:bg-elevated/50">
                  <td className="px-4 py-2 font-medium text-foreground">{f.label}</td>
                  <td className="px-4 py-2 text-right font-mono tabular-nums text-bull">{fmtNum(f.win_mean, f.unit)}</td>
                  <td className="px-4 py-2 text-right font-mono tabular-nums text-secondary">{fmtNum(f.win_median, f.unit)}</td>
                  <td className="px-4 py-2 text-right font-mono tabular-nums text-bear">{fmtNum(f.loss_mean, f.unit)}</td>
                  <td className="px-4 py-2 text-right font-mono tabular-nums text-secondary">{fmtNum(f.loss_median, f.unit)}</td>
                  <td className="px-4 py-2 text-right font-mono text-muted">{f.win_count} / {f.loss_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Regime & Monthly */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-card border border-border bg-surface overflow-hidden">
          <div className="border-b border-border px-4 py-2.5 text-sm font-semibold text-foreground">按月度拆解</div>
          <div className="overflow-x-auto max-h-60">
            <table className="w-full text-xs">
              <thead className="bg-base/60 text-muted">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">月份</th>
                  <th className="px-3 py-2 text-right font-medium">笔数</th>
                  <th className="px-3 py-2 text-right font-medium">胜率</th>
                  <th className="px-3 py-2 text-right font-medium">平均收益</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {diagnosis.monthly_breakdown.map(m => (
                  <tr key={m.month}>
                    <td className="px-3 py-1.5 font-mono text-foreground">{m.month}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-secondary">{m.count}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-secondary">{fmtNum(m.win_rate_pct, '%', 1)}</td>
                    <td className={cn('px-3 py-1.5 text-right font-mono', pctColor(m.avg_return_pct))}>{fmtSignedPct(m.avg_return_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="rounded-card border border-border bg-surface overflow-hidden">
          <div className="border-b border-border px-4 py-2.5 text-sm font-semibold text-foreground">按市场阶段（Regime）拆解</div>
          <div className="overflow-x-auto max-h-60">
            <table className="w-full text-xs">
              <thead className="bg-base/60 text-muted">
                <tr>
                  <th className="px-3 py-2 text-left font-medium">市场阶段</th>
                  <th className="px-3 py-2 text-right font-medium">笔数</th>
                  <th className="px-3 py-2 text-right font-medium">胜率</th>
                  <th className="px-3 py-2 text-right font-medium">平均收益</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {diagnosis.regime_breakdown.map(r => (
                  <tr key={r.regime}>
                    <td className="px-3 py-1.5 text-foreground">{r.regime}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-secondary">{r.count}</td>
                    <td className="px-3 py-1.5 text-right font-mono text-secondary">{fmtNum(r.win_rate_pct, '%', 1)}</td>
                    <td className={cn('px-3 py-1.5 text-right font-mono', pctColor(r.avg_return_pct))}>{fmtSignedPct(r.avg_return_pct)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Top Cases */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <CaseTable title="Top 5 盈利案例（点击标的看 K 线）" rows={diagnosis.top_wins} tone="win" />
        <CaseTable title="Top 5 亏损案例（点击标的看 K 线）" rows={diagnosis.top_losses} tone="loss" />
      </div>

      {/* Action footer */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-border bg-surface px-4 py-3">
        <button
          type="button"
          onClick={onBack}
          className="rounded-btn border border-border px-3 py-1.5 text-xs text-secondary hover:bg-elevated hover:text-foreground"
        >
          ← 返回调整交割单或习惯
        </button>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRunAI}
            disabled={!aiConfigured}
            className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-4 py-2 text-xs font-medium text-white shadow-sm hover:opacity-90 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            开始 AI 深度诊断与建议
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  )
}
