import { Loader2, Database, Sparkles, X } from 'lucide-react'
import type { BacktestPrepareProgress, BacktestRequirementAssessment } from '@/lib/api'
import { cn } from '@/lib/cn'

export function DataPrepareConfirmDialog({
  open,
  title = '需要按需补齐数据',
  assessment,
  preparing,
  progress,
  watchlistSymbols,
  onConfirmFull,
  onConfirmWatchlist,
  onClose,
}: {
  open: boolean
  title?: string
  assessment: BacktestRequirementAssessment | null
  preparing: boolean
  progress: BacktestPrepareProgress | null
  watchlistSymbols: string[]
  onConfirmFull: () => void
  onConfirmWatchlist: () => void
  onClose: () => void
}) {
  if (!open || !assessment) return null

  const assetLabel = assessment.asset_type === 'etf' ? 'ETF' : 'A 股'
  const pct = progress?.percent ?? null
  const etaText = assessment.estimated_seconds >= 60
    ? `约 ${Math.max(1, Math.round(assessment.estimated_seconds / 60))} 分钟`
    : `约 ${Math.max(1, assessment.estimated_seconds)} 秒`
  const canTryWatchlist = assessment.scope === 'market' && watchlistSymbols.length > 0

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div className="w-full max-w-md rounded-card border border-border bg-surface p-5 shadow-2xl space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 shrink-0 text-accent" />
            <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn p-1 text-muted hover:bg-elevated hover:text-foreground transition-colors"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="text-xs leading-5 text-secondary">
          {assessment.message}
        </p>

        <div className="rounded-btn border border-border bg-base/40 p-3 space-y-1.5 text-[11px]">
          <div className="flex items-center justify-between">
            <span className="text-muted">资产范围</span>
            <span className="font-mono text-foreground">{assetLabel}（{assessment.scope === 'market' ? '全市场' : `指定 ${assessment.symbol_count} 只`}）</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-muted">所需区间</span>
            <span className="font-mono text-foreground">{assessment.required_start} ~ {assessment.required_end}</span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-muted">缺失标的 / 预估</span>
            <span className="font-mono text-warning">{assessment.missing_symbols} 只 · {etaText}</span>
          </div>
          {assessment.missing_financial_tables.length > 0 && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-muted shrink-0">财务表补充</span>
              <span className="font-mono text-secondary truncate">{assessment.missing_financial_tables.join(', ')}</span>
            </div>
          )}
        </div>

        {preparing && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="flex items-center gap-1.5 text-accent">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                {progress?.stage || '正在按需补齐数据…'}
              </span>
              <span className="font-mono tabular-nums text-accent">
                {pct != null ? `${pct.toFixed(0)}%` : '准备中'}
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-base/60">
              <div
                className={cn(
                  'h-full rounded-full bg-accent transition-all duration-300',
                  pct == null && 'w-2/5 animate-pulse',
                )}
                style={pct != null ? { width: `${pct}%` } : undefined}
              />
            </div>
          </div>
        )}

        <div className="text-[11px] leading-4 text-muted">
          补齐在后台执行，期间自选股实时行情不受影响，可随时切换页面查看。
        </div>

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border px-3 py-1.5 text-xs text-secondary hover:bg-elevated hover:text-foreground transition-colors"
          >
            {preparing ? '后台继续' : '取消'}
          </button>
          {canTryWatchlist && !preparing && (
            <button
              type="button"
              onClick={onConfirmWatchlist}
              className="inline-flex items-center justify-center gap-1.5 rounded-btn border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/20 transition-colors"
            >
              <Sparkles className="h-3.5 w-3.5" />
              仅用自选股快速试跑 ({watchlistSymbols.length})
            </button>
          )}
          <button
            type="button"
            onClick={onConfirmFull}
            disabled={preparing}
            className="inline-flex items-center justify-center gap-1.5 rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50 transition-colors"
          >
            {preparing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Database className="h-3.5 w-3.5" />}
            {preparing ? '补齐中…' : '立即补齐并运行'}
          </button>
        </div>
      </div>
    </div>
  )
}
