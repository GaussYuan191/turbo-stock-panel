import { ExternalLink, X } from 'lucide-react'
import { openStockPreview } from '@/extensions/stockPreview'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import type { BlindBoxPayload, TrainingSessionRecord } from './api'
import { getSessionStats, type EquityPoint } from './indicators'
import { ReviewEquityCanvas } from './KlineTrainingCharts'

export interface RoundReviewMetrics {
  roundNum: number
  stratRet: number
  benchRet: number
  winRate: number
  sellCount: number
  maxDDPct: number
  startEquity: number
  endEquity: number
}

interface Props {
  open: boolean
  session: TrainingSessionRecord | null
  blindBox: BlindBoxPayload | null
  metrics: RoundReviewMetrics | null
  equityCurve: readonly EquityPoint[]
  onClose: () => void
  onBackToList: () => void
  onOpenSummary: () => void
  onNextRound: () => void
}

export function RoundReviewModal({
  open,
  session,
  blindBox,
  metrics,
  equityCurve,
  onClose,
  onBackToList,
  onOpenSummary,
  onNextRound,
}: Props) {
  const backdrop = useDialogBackdrop(onClose)

  if (!open || !blindBox || !metrics) return null

  const stats = session ? getSessionStats(session) : null
  const remain = session ? Math.max(0, session.planned_rounds - session.rounds.length) : 0
  const nextLabel = session
    ? remain > 0
      ? `进入第 ${session.rounds.length + 1} / ${session.planned_rounds} 轮`
      : `继续加练第 ${session.rounds.length + 1} 轮`
    : '进入下一轮盲盒'

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3 backdrop-blur-[2px] sm:p-6"
      {...backdrop}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[90vh] w-full max-w-3xl flex-col gap-5 overflow-y-auto rounded-dialog border border-border bg-surface p-5 shadow-2xl sm:p-6"
      >
        <div className="flex items-start justify-between gap-3 border-b border-border pb-3">
          <div className="min-w-0">
            <div className="mb-1 text-xs font-semibold text-accent">
              {session ? `${session.title} · ` : ''}第 {metrics.roundNum} 轮盲盒揭晓与复盘
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-lg font-semibold text-foreground">{blindBox.reveal.title}</h3>
              {blindBox.reveal.symbol && (
                <button
                  type="button"
                  onClick={() =>
                    openStockPreview({
                      symbol: blindBox.reveal.symbol!,
                      name: blindBox.reveal.stock_name ?? undefined,
                    })
                  }
                  className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-0.5 text-xs font-medium text-accent transition-colors hover:border-accent/50"
                >
                  <span>个股详情</span>
                  <ExternalLink className="h-3 w-3" />
                </button>
              )}
            </div>
            <p className="mt-0.5 text-xs text-secondary">{blindBox.reveal.desc}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border p-1 text-secondary transition-colors hover:bg-elevated hover:text-foreground"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">本轮策略收益</div>
            <div
              className={cn(
                'mt-0.5 text-lg font-bold num',
                metrics.stratRet >= 0 ? 'text-bull' : 'text-bear',
              )}
            >
              {metrics.stratRet >= 0 ? '+' : ''}
              {metrics.stratRet.toFixed(2)}%
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">同期买入持有</div>
            <div
              className={cn(
                'mt-0.5 text-lg font-bold num',
                metrics.benchRet >= 0 ? 'text-bull' : 'text-bear',
              )}
            >
              {metrics.benchRet >= 0 ? '+' : ''}
              {metrics.benchRet.toFixed(2)}%
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">平仓胜率 / 次数</div>
            <div className="mt-0.5 text-lg font-bold text-foreground num">
              {metrics.sellCount > 0 ? `${metrics.winRate}% (${metrics.sellCount}次)` : '无平仓 (0次)'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">本轮最大回撤</div>
            <div className="mt-0.5 text-lg font-bold text-foreground num">
              -{metrics.maxDDPct.toFixed(2)}%
            </div>
          </div>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="font-semibold text-foreground">本轮净值曲线对比（策略 vs 买入持有基准）</span>
            <div className="flex items-center gap-3 text-secondary">
              <span className="inline-flex items-center gap-1.5">
                <span className="inline-block h-0.5 w-3 bg-accent" />
                模拟策略
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="inline-block h-0.5 w-3 border-t border-dashed border-muted" />
                买入持有
              </span>
            </div>
          </div>
          <div className="relative h-[190px] w-full rounded-card border border-border bg-base p-2">
            <ReviewEquityCanvas points={equityCurve} roundStartCash={metrics.startEquity} />
          </div>
        </div>

        {stats && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-accent/25 bg-accent/10 px-3.5 py-2.5 text-xs">
            <span className="font-medium text-foreground num">
              资金结转：¥{Math.round(metrics.startEquity).toLocaleString()} → ¥
              {Math.round(metrics.endEquity).toLocaleString()}（下轮将以此为期初资金） · 策略累计复利{' '}
              {stats.cumRet >= 0 ? '+' : ''}
              {stats.cumRet.toFixed(2)}%
            </span>
            <button
              type="button"
              onClick={onOpenSummary}
              className="font-semibold text-accent hover:underline"
            >
              查看本策略多轮汇总 →
            </button>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <button
            type="button"
            onClick={onBackToList}
            className="rounded-btn border border-border bg-base px-3.5 py-2 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground sm:text-sm"
          >
            返回训练列表
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-btn border border-border bg-base px-3.5 py-2 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground sm:text-sm"
            >
              留在当前图复盘
            </button>
            <button
              type="button"
              onClick={onNextRound}
              className="rounded-btn bg-accent px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent/90 sm:text-sm"
            >
              {nextLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
