import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { BookOpenCheck, ExternalLink, X } from 'lucide-react'
import { toast } from '@/components/Toast'
import { openStockPreview } from '@/extensions/stockPreview'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'
import { cn } from '@/lib/cn'
import {
  INTERVAL_LABELS,
  TRADING_MODE_LABELS,
  useExportTrainingToJournal,
  type StatBucket,
  type TrainingSessionRecord,
} from './api'
import { getSessionStats } from './indicators'
import { SortableTable } from '@/components/SortableTable'

interface Props {
  open: boolean
  session: TrainingSessionRecord | null
  onClose: () => void
  onContinue: (session: TrainingSessionRecord) => void
}

function mergeBuckets(list: Array<Record<string, StatBucket> | undefined>): Array<[string, StatBucket]> {
  const map = new Map<string, StatBucket>()
  for (const dict of list) {
    if (!dict) continue
    for (const [k, v] of Object.entries(dict)) {
      const cur = map.get(k) ?? { count: 0, wins: 0, total_pnl: 0, avg_ret_pct: 0 }
      const count = cur.count + v.count
      const wins = cur.wins + v.wins
      const totalPnl = cur.total_pnl + v.total_pnl
      const avgRet = count > 0 ? (cur.avg_ret_pct * cur.count + v.avg_ret_pct * v.count) / count : 0
      map.set(k, {
        count,
        wins,
        total_pnl: Number(totalPnl.toFixed(2)),
        avg_ret_pct: Number(avgRet.toFixed(2)),
      })
    }
  }
  return [...map.entries()].sort((a, b) => b[1].count - a[1].count)
}

export function SessionSummaryModal({ open, session, onClose, onContinue }: Props) {
  const navigate = useNavigate()
  const exportJournal = useExportTrainingToJournal()
  const [syncedDate, setSyncedDate] = useState<string | null>(null)
  const backdrop = useDialogBackdrop(onClose)

  if (!open || !session) return null

  const handleExportSummary = async () => {
    try {
      const res = await exportJournal.mutateAsync({
        sessionId: session.id,
        round_num: null,
      })
      setSyncedDate(res.trade_date)
      toast(
        res.already_synced
          ? `本策略汇总已同步过 ${res.trade_date} 复盘日志`
          : `已写入 ${res.trade_date} 复盘日志错题本`,
        'success',
      )
    } catch {
      // request() surfaces error toast
    }
  }

  const stats = getSessionStats(session)
  const continueLabel = stats.isCompleted
    ? `加练第 ${session.rounds.length + 1} 轮`
    : `继续第 ${session.rounds.length + 1} / ${session.planned_rounds} 轮`

  const slotSummary = mergeBuckets(session.rounds.map((r) => r.slot_stats))
  const tagSummary = mergeBuckets(session.rounds.map((r) => r.tag_stats))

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
            <div className="mb-1 flex flex-wrap items-center gap-2 text-xs font-semibold text-accent">
              <span>多轮策略验证汇总报告</span>
              <span className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px]">
                {INTERVAL_LABELS[session.bar_interval ?? '1d']} · {TRADING_MODE_LABELS[session.trading_mode ?? 't1']}
              </span>
            </div>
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
            <div className="text-xs text-secondary">平均超额 / 期望</div>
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
            <div className="mt-0.5 text-[11px] text-muted num">
              均盈亏比 {stats.avgPayoff != null ? stats.avgPayoff.toFixed(2) : '--'}
            </div>
          </div>
          <div className="rounded-card border border-border bg-elevated/60 p-3">
            <div className="text-xs text-secondary">跑赢基准 / 摩擦成本</div>
            <div className="mt-0.5 text-lg font-bold text-foreground num">
              {session.rounds.length ? `${stats.beatCount} / ${session.rounds.length} 轮` : '0 轮'}
            </div>
            <div className="mt-0.5 text-[11px] text-muted num">
              累计费率 ¥{Math.round(stats.totalFees).toLocaleString()}
            </div>
          </div>
        </div>

        {(slotSummary.length > 0 || tagSummary.length > 0) && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {slotSummary.length > 0 && (
              <div className="rounded-card border border-border bg-elevated/40 p-3">
                <div className="mb-1.5 text-xs font-semibold text-foreground">跨轮交易时段归因</div>
                <div className="space-y-1 text-xs num">
                  {slotSummary.map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between gap-2">
                      <span className="font-sans text-foreground">{k}</span>
                      <span className="text-secondary">
                        {v.count}笔 · 胜率 {Math.round((v.wins / v.count) * 100)}% ·{' '}
                        <strong className={v.avg_ret_pct >= 0 ? 'text-bull' : 'text-bear'}>
                          {v.avg_ret_pct >= 0 ? '+' : ''}
                          {v.avg_ret_pct.toFixed(2)}%
                        </strong>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
            {tagSummary.length > 0 && (
              <div className="rounded-card border border-border bg-elevated/40 p-3">
                <div className="mb-1.5 text-xs font-semibold text-foreground">跨轮意图标签归因</div>
                <div className="space-y-1 text-xs num">
                  {tagSummary.map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between gap-2">
                      <span className="font-sans text-foreground">{k}</span>
                      <span className="text-secondary">
                        {v.count}笔 · 胜率 {Math.round((v.wins / v.count) * 100)}% ·{' '}
                        <strong className={v.avg_ret_pct >= 0 ? 'text-bull' : 'text-bear'}>
                          {v.avg_ret_pct >= 0 ? '+' : ''}
                          {v.avg_ret_pct.toFixed(2)}%
                        </strong>
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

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
                  <th className="px-3 py-2 font-medium">交易/回撤/费</th>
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
                          {r.trade_count}笔 / -{r.max_dd.toFixed(1)}% / ¥{Math.round(r.total_fees ?? 0)}
                        </td>
                      </tr>
                    )
                  })
                )}
              </tbody>
            </SortableTable>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
          <div>
            {session.rounds.length > 0 && (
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
                  onClick={() => void handleExportSummary()}
                  className="inline-flex items-center gap-1 rounded-btn border border-accent/40 bg-accent/10 px-3 py-2 text-xs font-medium text-accent transition-colors hover:bg-accent/20 disabled:opacity-50"
                >
                  <BookOpenCheck className="h-3.5 w-3.5" />
                  <span>{exportJournal.isPending ? '写入中...' : '汇总写入复盘日志'}</span>
                </button>
              )
            )}
          </div>
          <div className="flex items-center gap-2">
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
    </div>
  )
}
