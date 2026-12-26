import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { BookOpenCheck, ExternalLink, Sparkles, X } from 'lucide-react'
import { toast } from '@/components/Toast'
import { openStockPreview } from '@/extensions/stockPreview'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import {
  useExportTrainingToJournal,
  type BlindBoxPayload,
  type StatBucket,
  type TrainingSessionRecord,
} from './api'
import { getSessionStats, type EquityPoint } from './indicators'
import { ReviewEquityCanvas } from './KlineTrainingCharts'
import type { TrainingQuantSummary } from './quantWatch'

export interface RoundReviewMetrics {
  roundNum: number
  stratRet: number
  benchRet: number
  winRate: number
  sellCount: number
  maxDDPct: number
  startEquity: number
  endEquity: number
  payoffRatio?: number | null
  expectancyPct?: number | null
  profitFactor?: number | null
  totalFees?: number
  feeDragPct?: number
  avgMaePct?: number | null
  avgMfePct?: number | null
  stopLossHits?: number
  takeProfitHits?: number
  tagStats?: Record<string, StatBucket>
  slotStats?: Record<string, StatBucket>
  insights?: string[]
  quantSummary?: TrainingQuantSummary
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

function BucketMiniTable({
  title,
  data,
}: {
  title: string
  data: Record<string, StatBucket>
}) {
  const entries = Object.entries(data)
  if (entries.length === 0) return null
  return (
    <div className="rounded-card border border-border bg-elevated/40 p-3">
      <div className="mb-1.5 text-xs font-semibold text-foreground">{title}</div>
      <div className="space-y-1 text-[11px] num">
        {entries.map(([k, v]) => {
          const wr = v.count > 0 ? Math.round((v.wins / v.count) * 100) : 0
          return (
            <div key={k} className="flex items-center justify-between gap-2 border-b border-border/50 pb-1 last:border-b-0 last:pb-0">
              <span className="font-sans text-foreground">{k}</span>
              <span className="text-secondary">
                {v.count}笔 · 胜率 {wr}% ·{' '}
                <strong className={v.avg_ret_pct >= 0 ? 'text-bull' : 'text-bear'}>
                  {v.avg_ret_pct >= 0 ? '+' : ''}
                  {v.avg_ret_pct.toFixed(2)}%
                </strong>
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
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
  const navigate = useNavigate()
  const exportJournal = useExportTrainingToJournal()
  const [syncedDate, setSyncedDate] = useState<string | null>(null)
  const backdrop = useDialogBackdrop(onClose)

  if (!open || !blindBox || !metrics) return null

  const handleExportJournal = async () => {
    if (!session) return
    try {
      const res = await exportJournal.mutateAsync({
        sessionId: session.id,
        round_num: metrics.roundNum,
        insights: metrics.insights ?? [],
      })
      setSyncedDate(res.trade_date)
      toast(
        res.already_synced
          ? `本轮记录已同步过 ${res.trade_date} 复盘日志`
          : `已写入 ${res.trade_date} 复盘日志错题本`,
        'success',
      )
    } catch {
      // request() surfaces error toast
    }
  }

  const stats = session ? getSessionStats(session) : null
  const remain = session ? Math.max(0, session.planned_rounds - session.rounds.length) : 0
  const nextLabel = session
    ? remain > 0
      ? `进入第 ${session.rounds.length + 1} / ${session.planned_rounds} 轮`
      : `继续加练第 ${session.rounds.length + 1} 轮`
    : '进入下一轮盲盒'

  const hasAttrib =
    (metrics.tagStats && Object.keys(metrics.tagStats).length > 0) ||
    (metrics.slotStats && Object.keys(metrics.slotStats).length > 0)

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3 backdrop-blur-[2px] sm:p-6"
      {...backdrop}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-h-[92vh] w-full max-w-3xl flex-col gap-4 overflow-y-auto rounded-dialog border border-border bg-surface p-5 shadow-2xl sm:p-6"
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

        {/* Core result KPIs */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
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

        {/* Trader diagnostics KPIs */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-card border border-border bg-base p-2.5">
            <div className="text-[11px] text-secondary">盈亏比 / 盈利因子</div>
            <div className="mt-0.5 text-sm font-bold text-foreground num">
              {metrics.payoffRatio != null ? metrics.payoffRatio.toFixed(2) : '--'}
              <span className="ml-1.5 text-[11px] font-normal text-muted">
                PF {metrics.profitFactor != null ? metrics.profitFactor.toFixed(2) : '--'}
              </span>
            </div>
          </div>
          <div className="rounded-card border border-border bg-base p-2.5">
            <div className="text-[11px] text-secondary">单笔期望收益</div>
            <div
              className={cn(
                'mt-0.5 text-sm font-bold num',
                metrics.expectancyPct == null
                  ? 'text-muted'
                  : metrics.expectancyPct >= 0
                    ? 'text-bull'
                    : 'text-bear',
              )}
            >
              {metrics.expectancyPct != null
                ? `${metrics.expectancyPct >= 0 ? '+' : ''}${metrics.expectancyPct.toFixed(2)}%`
                : '--'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-base p-2.5">
            <div className="text-[11px] text-secondary">平均 MAE / MFE</div>
            <div className="mt-0.5 text-xs font-semibold num">
              <span className="text-bear">
                {metrics.avgMaePct != null ? `${metrics.avgMaePct.toFixed(1)}%` : '--'}
              </span>
              <span className="mx-1 text-muted">/</span>
              <span className="text-bull">
                {metrics.avgMfePct != null ? `+${metrics.avgMfePct.toFixed(1)}%` : '--'}
              </span>
            </div>
          </div>
          <div className="rounded-card border border-border bg-base p-2.5">
            <div className="text-[11px] text-secondary">摩擦成本 / 触发</div>
            <div className="mt-0.5 text-xs font-semibold text-foreground num">
              ¥{Math.round(metrics.totalFees ?? 0).toLocaleString()}
              <span className="ml-1 text-[10px] font-normal text-muted">
                ({(metrics.feeDragPct ?? 0).toFixed(2)}%)
              </span>
            </div>
            {(metrics.stopLossHits ?? 0) + (metrics.takeProfitHits ?? 0) > 0 && (
              <div className="text-[10px] text-muted num">
                止损 {metrics.stopLossHits ?? 0} · 止盈 {metrics.takeProfitHits ?? 0}
              </div>
            )}
          </div>
        </div>

        {/* Behavioral insights */}
        {metrics.quantSummary && (
          <div className="rounded-card border border-violet-500/30 bg-violet-500/5 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-semibold text-foreground">量化盯盘对照复盘（同 T+1 / 手续费约束）</span>
              <span className="text-[11px] text-secondary num">
                触发买点 {metrics.quantSummary.buySignals} 次 · 卖点/风控 {metrics.quantSummary.sellSignals} 次
              </span>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-xs num">
              <div className="rounded border border-border/60 bg-surface px-2.5 py-2">
                <div className="text-[10px] text-muted">你的本轮收益</div>
                <div className={cn('mt-0.5 font-bold', metrics.stratRet >= 0 ? 'text-bull' : 'text-bear')}>
                  {metrics.stratRet >= 0 ? '+' : ''}{metrics.stratRet.toFixed(2)}%
                </div>
              </div>
              <div className="rounded border border-border/60 bg-surface px-2.5 py-2">
                <div className="text-[10px] text-muted">量化信号参考</div>
                <div className={cn('mt-0.5 font-bold', metrics.quantSummary.quantRefRetPct >= 0 ? 'text-bull' : 'text-bear')}>
                  {metrics.quantSummary.quantRefRetPct >= 0 ? '+' : ''}{metrics.quantSummary.quantRefRetPct.toFixed(2)}%
                </div>
                <div className="text-[9px] text-muted">{metrics.quantSummary.quantRefTrades} 笔</div>
              </div>
              <div className="rounded border border-border/60 bg-surface px-2.5 py-2">
                <div className="text-[10px] text-muted">买入信号对齐</div>
                <div className="mt-0.5 font-bold text-foreground">
                  {metrics.quantSummary.buyAlignPct != null ? `${metrics.quantSummary.buyAlignPct}%` : '--'}
                </div>
                <div className="text-[9px] text-muted">
                  {metrics.quantSummary.buyAlignedCount}/{metrics.quantSummary.totalBuys} 笔呼应
                </div>
              </div>
              <div className="rounded border border-border/60 bg-surface px-2.5 py-2">
                <div className="text-[10px] text-muted">卖出/风控对齐</div>
                <div className="mt-0.5 font-bold text-foreground">
                  {metrics.quantSummary.sellAlignPct != null ? `${metrics.quantSummary.sellAlignPct}%` : '--'}
                </div>
                <div className="text-[9px] text-muted">
                  {metrics.quantSummary.sellAlignedCount}/{metrics.quantSummary.totalSells} 笔呼应
                </div>
              </div>
            </div>
          </div>
        )}

        {metrics.insights && metrics.insights.length > 0 && (
          <div className="rounded-card border border-accent/25 bg-accent/5 p-3">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-accent">
              <Sparkles className="h-3.5 w-3.5" />
              <span>交易行为体检洞察</span>
            </div>
            <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-foreground">
              {metrics.insights.map((ins, idx) => (
                <li key={idx}>{ins}</li>
              ))}
            </ul>
          </div>
        )}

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
          <div className="relative h-[180px] w-full rounded-card border border-border bg-base p-2">
            <ReviewEquityCanvas points={equityCurve} roundStartCash={metrics.startEquity} />
          </div>
        </div>

        {hasAttrib && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <BucketMiniTable title="交易时段归因" data={metrics.slotStats ?? {}} />
            <BucketMiniTable title="买卖意图标签归因" data={metrics.tagStats ?? {}} />
          </div>
        )}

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
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onBackToList}
              className="rounded-btn border border-border bg-base px-3 py-2 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground"
            >
              返回列表
            </button>
            {session && (
              syncedDate ? (
                <button
                  type="button"
                  onClick={() => {
                    onClose()
                    navigate(`/journal?date=${syncedDate}`)
                  }}
                  className="inline-flex items-center gap-1 rounded-btn border border-bull/40 bg-bull/10 px-3 py-2 text-xs font-medium text-bull transition-colors hover:bg-bull/20"
                >
                  <BookOpenCheck className="h-3.5 w-3.5" />
                  <span>去复盘日志查看 →</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled={exportJournal.isPending}
                  onClick={() => void handleExportJournal()}
                  className="inline-flex items-center gap-1 rounded-btn border border-accent/40 bg-accent/10 px-3 py-2 text-xs font-medium text-accent transition-colors hover:bg-accent/20 disabled:opacity-50"
                >
                  <BookOpenCheck className="h-3.5 w-3.5" />
                  <span>{exportJournal.isPending ? '写入中...' : '写入复盘日志错题本'}</span>
                </button>
              )
            )}
          </div>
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
