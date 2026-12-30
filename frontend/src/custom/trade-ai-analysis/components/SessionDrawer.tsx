import { Link } from 'react-router-dom'
import { Clock, Trash2, X, ExternalLink } from 'lucide-react'
import type { TradeAISessionSummary } from '@/lib/api'
import { cn } from '@/lib/cn'

interface Props {
  open: boolean
  onClose: () => void
  sessions: TradeAISessionSummary[]
  activeSessionId: string | null
  loading: boolean
  onSelect: (id: string) => void
  onDelete: (id: string) => void
}

function fmtTime(iso: string) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

export function SessionDrawer({ open, onClose, sessions, activeSessionId, loading, onSelect, onDelete }: Props) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]" onClick={onClose}>
      <aside
        className="flex h-full w-full max-w-md flex-col border-l border-border bg-surface shadow-2xl"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <Clock className="h-4 w-4 text-accent" />
            历史分析记录
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn p-1 text-muted hover:bg-elevated hover:text-foreground"
            aria-label="关闭历史记录"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-3 space-y-2">
          {loading && <div className="py-8 text-center text-xs text-muted">正在加载历史记录…</div>}
          {!loading && sessions.length === 0 && (
            <div className="rounded-card border border-dashed border-border p-6 text-center text-xs text-muted">
              暂无历史分析记录。完成一次诊断或生成策略后会自动归档到此处。
            </div>
          )}
          {sessions.map(s => (
            <div
              key={s.id}
              className={cn(
                'group rounded-card border p-3 transition-colors',
                activeSessionId === s.id ? 'border-accent/60 bg-accent/5' : 'border-border bg-base/40 hover:border-accent/40',
              )}
            >
              <div className="flex items-start justify-between gap-2">
                <button
                  type="button"
                  onClick={() => { onSelect(s.id); onClose() }}
                  className="min-w-0 flex-1 text-left"
                >
                  <div className="truncate text-sm font-medium text-foreground">{s.title}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted">
                    <span>{fmtTime(s.updated_at || s.created_at)}</span>
                    <span>{s.paired_count} 笔回合</span>
                    <span>胜率 {s.win_rate_pct != null ? `${s.win_rate_pct.toFixed(1)}%` : '—'}</span>
                    <span>盈亏比 {s.payoff_ratio != null ? s.payoff_ratio.toFixed(2) : '—'}</span>
                  </div>
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(s.id)}
                  className="rounded-btn p-1 text-muted opacity-70 hover:bg-red-500/10 hover:text-bull"
                  title="删除记录"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
              {s.saved_strategies.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5 border-t border-border/60 pt-2">
                  {s.saved_strategies.map(st => (
                    <Link
                      key={st.strategy_id}
                      to={st.links?.backtest || `/backtest?strategy=${encodeURIComponent(st.strategy_id)}`}
                      onClick={onClose}
                      className="inline-flex items-center gap-1 rounded border border-accent/30 bg-accent/10 px-2 py-0.5 text-[11px] text-accent hover:bg-accent/20"
                    >
                      <span>{st.name || st.strategy_id}</span>
                      <ExternalLink className="h-2.5 w-2.5" />
                    </Link>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </aside>
    </div>
  )
}
