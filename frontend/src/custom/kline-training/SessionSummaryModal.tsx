import { ExternalLink, X } from 'lucide-react'
import { openStockPreview } from '@/extensions/stockPreview'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import type { TrainingSessionRecord } from './api'
import { getSessionStats } from './indicators'
import { SortableTable } from '@/components/SortableTable'

interface Props {
  open: boolean
  session: TrainingSessionRecord | null
  onClose: () => void
  onContinue: (session: TrainingSessionRecord) => void
}

export function SessionSummaryModal({ open, session, onClose, onContinue }: Props) {
  const backdrop = useDialogBackdrop(onClose)

  if (!open || !session) return null

  const stats = getSessionStats(session)
  const continueLabel = stats.isCompleted
    ? `加练第 ${session.rounds.length + 1} 轮`
    : `继续第 ${session.rounds.length + 1} / ${session.planned_rounds} 轮`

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
            <div className="mb-1 text-xs font-semibold text-accent">多轮策略验证汇总报告</div>
            <h3 className="text-lg font-semibold text-foreground">{session.title}</h3>
            <p className="mt-1 text-xs leading-relaxed text-secondary">
              {session.description || '未填写策略简介'}
            </p>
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
            <div className="text-xs text-secondary">已完成轮次</div>
            <div className="mt-0.5 text-lg font-bold text-foreground num">
              {session.rounds.length} / {session.planned_rounds} 轮
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">累计复利收益 / 最新资金</div>
            <div
              className={cn(
                'mt-0.5 text-lg font-bold num',
                session.rounds.length === 0
                  ? 'text-muted'
                  : stats.cumRet >= 0
                    ? 'text-bull'
                    : 'text-bear',
              )}
            >
              {session.rounds.length
                ? `${stats.cumRet >= 0 ? '+' : ''}${stats.cumRet.toFixed(2)}%`
                : '--'}
            </div>
            <div className="mt-0.5 text-[11px] text-muted num">
              ¥{Math.round(session.initial_cash).toLocaleString()} → ¥
              {Math.round(stats.currentEquity).toLocaleString()}
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">平均超额 (Alpha)</div>
            <div
              className={cn(
                'mt-0.5 text-lg font-bold num',
                session.rounds.length === 0
                  ? 'text-muted'
                  : stats.avgAlpha >= 0
                    ? 'text-bull'
                    : 'text-bear',
              )}
            >
              {session.rounds.length
                ? `${stats.avgAlpha >= 0 ? '+' : ''}${stats.avgAlpha.toFixed(2)}%`
                : '--'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">跑赢基准轮次</div>
            <div className="mt-0.5 text-lg font-bold text-foreground num">
              {session.rounds.length ? `${stats.beatCount} / ${session.rounds.length} 轮` : '0 轮'}
            </div>
          </div>
        </div>

        <div>
          <div className="mb-2 text-xs font-semibold text-foreground">各轮次验证明细</div>
          <div className="rounded-card border border-border table-scroll">
            <SortableTable className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-border bg-elevated/70 text-secondary">
                <tr>
                  <th className="px-3 py-2 font-medium">轮次</th>
                  <th className="px-3 py-2 font-medium">盲盒揭晓样本</th>
                  <th className="px-3 py-2 font-medium">资金结转（期初→期末）</th>
                  <th className="px-3 py-2 font-medium">本轮收益</th>
                  <th className="px-3 py-2 font-medium">买入持有</th>
                  <th className="px-3 py-2 font-medium">超额收益</th>
                  <th className="px-3 py-2 font-medium">交易/最大回撤</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70 num">
                {session.rounds.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-5 text-center font-sans text-muted">
                      尚无已完成轮次
                    </td>
                  </tr>
                ) : (
                  session.rounds.map((r) => {
                    const alpha = r.strat_ret - r.bench_ret
                    const displayName = r.reveal_title.includes('·')
                      ? r.reveal_title.split('·')[1].trim()
                      : r.reveal_title
                    return (
                      <tr key={`${r.round_num}-${r.completed_at}`} className="hover:bg-elevated/40">
                        <td className="px-3 py-2 font-semibold text-foreground">第 {r.round_num} 轮</td>
                        <td className="px-3 py-2 font-sans text-foreground">
                          <div className="flex items-center gap-1.5">
                            {r.symbol ? (
                              <button
                                type="button"
                                onClick={() =>
                                  openStockPreview({
                                    symbol: r.symbol!,
                                    name: r.stock_name ?? undefined,
                                  })
                                }
                                className="inline-flex items-center gap-1 text-left text-accent hover:underline"
                              >
                                <span>{displayName}</span>
                                <ExternalLink className="h-3 w-3 shrink-0" />
                              </button>
                            ) : (
                              <span>{displayName}</span>
                            )}
                          </div>
                          {r.start_date && r.end_date && (
                            <div className="text-[11px] text-muted num">
                              {r.start_date} ~ {r.end_date}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2 text-secondary">
                          ¥{Math.round(r.start_equity).toLocaleString()} → ¥
                          {Math.round(r.end_equity).toLocaleString()}
                        </td>
                        <td
                          className={cn(
                            'px-3 py-2 font-semibold',
                            r.strat_ret >= 0 ? 'text-bull' : 'text-bear',
                          )}
                        >
                          {r.strat_ret >= 0 ? '+' : ''}
                          {r.strat_ret.toFixed(2)}%
                        </td>
                        <td className={cn('px-3 py-2', r.bench_ret >= 0 ? 'text-bull' : 'text-bear')}>
                          {r.bench_ret >= 0 ? '+' : ''}
                          {r.bench_ret.toFixed(2)}%
                        </td>
                        <td
                          className={cn(
                            'px-3 py-2 font-semibold',
                            alpha >= 0 ? 'text-bull' : 'text-bear',
                          )}
                        >
                          {alpha >= 0 ? '+' : ''}
                          {alpha.toFixed(2)}%
                        </td>
                        <td className="px-3 py-2 text-secondary">
                          {r.trade_count}笔 / -{r.max_dd.toFixed(1)}%
                        </td>
                      </tr>
                    )
                  })
                )}
              </tbody>
            </SortableTable>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border bg-base px-4 py-2 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground sm:text-sm"
          >
            关闭
          </button>
          <button
            type="button"
            onClick={() => onContinue(session)}
            className="rounded-btn bg-accent px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent/90 sm:text-sm"
          >
            {continueLabel}
          </button>
        </div>
      </div>
    </div>
  )
}
