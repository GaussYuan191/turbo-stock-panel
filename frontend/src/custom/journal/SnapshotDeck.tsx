import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  Briefcase,
  ChevronDown,
  ChevronUp,
  Eye,
  Plus,
  RefreshCw,
  Sparkles,
  TrendingUp,
} from 'lucide-react'
import type { JournalSnapshotPayload, JournalTradeNote } from '@/lib/api'
import { cn } from '@/lib/cn'
import { fmtAmountYi, fmtPctSigned, pctColorCls } from './helpers'

type DetailTab = 'recaps' | 'holdings' | 'fills' | 'watchlist'

const SLOT_SHORT: Record<string, string> = {
  pre_open: '09:26 盘前',
  morning: '10:00 早盘',
  midday: '12:55 午盘',
  late_session: '14:30 尾盘',
  post_close: '16:00 盘后',
}

export function SnapshotDeck({
  data,
  isFrozen,
  loading,
  onRefresh,
  onAddTradeNote,
  onOpenRecap,
}: {
  data?: JournalSnapshotPayload | null
  isFrozen: boolean
  loading: boolean
  onRefresh: () => void
  onAddTradeNote: (note: Omit<JournalTradeNote, 'id'>) => void
  onOpenRecap?: (recapId: string) => void
}) {
  const [expanded, setExpanded] = useState(true)
  const [activeTab, setActiveTab] = useState<DetailTab>('recaps')

  const snap = data?.snapshot
  const m = snap?.market

  if (loading && !snap) {
    return (
      <div className="flex items-center gap-2 rounded-card border border-border bg-surface/80 px-4 py-3 text-xs text-secondary">
        <RefreshCw className="h-3.5 w-3.5 animate-spin text-accent" />
        正在装配当日盘面快照、AI 复盘摘要与持仓底稿…
      </div>
    )
  }

  if (!m) {
    return (
      <div className="flex items-center justify-between rounded-card border border-border bg-surface/80 px-4 py-2.5 text-xs text-secondary">
        <span>当前日期暂无盘面快照，仍可纯手工撰写复盘总结。</span>
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
        >
          <RefreshCw className="h-3 w-3" />重试拉取
        </button>
      </div>
    )
  }

  const emoScore = m.emotion?.score
  const recapsCount = snap?.recaps.length ?? 0
  const holdingsCount = snap?.holdings.length ?? 0
  const fillsCount = snap?.paper_fills.length ?? 0
  const watchCount = snap?.watchlist.total ?? 0

  return (
    <div className="rounded-card border border-border bg-surface/90 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1 font-medium text-foreground">
            <Activity className="h-3.5 w-3.5 text-accent" />
            客观行情底稿
          </span>
          <span
            className={cn(
              'rounded border px-1.5 py-px text-[10px]',
              isFrozen
                ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-400'
                : 'border-sky-500/35 bg-sky-500/10 text-sky-400',
            )}
          >
            {isFrozen ? '已随日记冻结' : '实时装配'}
          </span>

          {/* 四大核心指数 */}
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
            {(m.indices ?? []).map(idx => (
              <span key={idx.symbol} className="inline-flex items-center gap-1 rounded bg-elevated/80 px-1.5 py-0.5">
                <span className="text-secondary">{idx.name?.replace(/指数|成指/g, '') || idx.symbol}</span>
                <span className={pctColorCls(idx.change_pct)}>{fmtPctSigned(idx.change_pct)}</span>
              </span>
            ))}
          </div>

          <span className="text-[11px] text-secondary">
            成交 <strong className="font-mono text-foreground">{fmtAmountYi(m.amount_total)}</strong>
          </span>
          <span className="text-[11px] text-secondary">
            涨跌 <span className="font-mono text-[#F04438]">{m.breadth.up}</span> /{' '}
            <span className="font-mono text-[#12B76A]">{m.breadth.down}</span>
          </span>
          <span className="text-[11px] text-secondary">
            涨停 <strong className="font-mono text-[#F04438]">{m.limit.limit_up}</strong> · 炸板{' '}
            <strong className="font-mono text-foreground">{m.limit.broken}</strong> · 连板{' '}
            <strong className="font-mono text-foreground">{m.limit.max_boards}</strong>
          </span>
          <span className="rounded border border-accent/30 bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent">
            情绪 {emoScore != null ? Math.round(emoScore) : '—'} ({m.emotion.label})
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground disabled:opacity-50"
            title="重新同步最新行情/持仓/复盘上下文"
          >
            <RefreshCw className={cn('h-3 w-3', loading && 'animate-spin')} />
            同步
          </button>
          <button
            type="button"
            onClick={() => setExpanded(v => !v)}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground"
          >
            {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            {expanded ? '收起明细' : '展开明细'}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-border/70 px-3.5 py-2.5 space-y-2.5">
          {/* 主线行业与题材胶囊 */}
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-muted">领涨行业:</span>
            {(m.top_industries ?? []).length > 0 ? (
              m.top_industries.map(ind => (
                <span
                  key={ind.name}
                  className="rounded border border-rose-500/25 bg-rose-500/10 px-1.5 py-0.5 text-rose-400"
                >
                  {ind.name} {ind.change_pct != null ? fmtPctSigned(ind.change_pct) : ''}
                </span>
              ))
            ) : (
              <span className="text-muted">暂无板块统计</span>
            )}
            {(m.top_concepts ?? []).length > 0 && (
              <>
                <span className="ml-2 text-muted">热点题材:</span>
                {m.top_concepts.slice(0, 4).map(c => (
                  <span
                    key={c.name}
                    className="rounded border border-border bg-elevated px-1.5 py-0.5 text-secondary"
                  >
                    {c.name}
                  </span>
                ))}
              </>
            )}
          </div>

          {/* 4个上下文明细切换 Tab */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  { id: 'recaps', label: `AI复盘脉络 (${recapsCount})`, icon: Sparkles },
                  { id: 'holdings', label: `登记持仓 (${holdingsCount})`, icon: Briefcase },
                  { id: 'fills', label: `模拟盘成交 (${fillsCount})`, icon: TrendingUp },
                  { id: 'watchlist', label: `自选异动 (${watchCount})`, icon: Eye },
                ] as const
              ).map(t => {
                const Icon = t.icon
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setActiveTab(t.id)}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-btn px-2 py-1 text-[11px] transition-colors',
                      activeTab === t.id
                        ? 'bg-accent/15 text-accent font-medium'
                        : 'text-secondary hover:bg-elevated hover:text-foreground',
                    )}
                  >
                    <Icon className="h-3 w-3" />
                    {t.label}
                  </button>
                )
              })}
            </div>
            <Link
              to="/review"
              className="text-[11px] text-accent hover:underline"
            >
              前往 AI 大盘复盘 →
            </Link>
          </div>

          {/* 明细区 */}
          {activeTab === 'recaps' && (
            <div className="space-y-1.5">
              {recapsCount === 0 ? (
                <div className="text-xs text-muted">
                  当日尚未归档 AI 大盘复盘报告，可先去 <Link to="/review" className="text-accent underline">/review</Link> 生成，或直接下方写总结。
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                  {snap!.recaps.map(r => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => onOpenRecap?.(r.id)}
                      className="w-full rounded border border-border/70 bg-elevated/40 p-2 text-left text-xs transition-colors hover:border-accent/40 hover:bg-elevated/70"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium text-foreground">{SLOT_SHORT[r.slot] || r.slot}</span>
                        {r.emotion_label && (
                          <span className="text-[10px] text-accent">
                            情绪 {r.emotion_score ?? '—'} · {r.emotion_label}
                          </span>
                        )}
                      </div>
                      <p className="mt-1 line-clamp-2 text-[11px] text-secondary">
                        {r.summary || r.excerpt || '（无摘要）'}
                      </p>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'holdings' && (
            <div>
              {holdingsCount === 0 ? (
                <div className="text-xs text-muted">
                  暂无批次登记持仓（可在 <Link to="/lots" className="text-accent underline">/lots</Link> 登记持仓批次，或直接在下方添加交易归因）。
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {snap!.holdings.map(h => (
                    <div
                      key={h.symbol}
                      className="flex items-center justify-between gap-2 rounded border border-border/70 bg-elevated/40 px-2.5 py-1.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-foreground">
                          {h.name} <span className="font-mono text-[11px] text-muted">{h.symbol}</span>
                        </div>
                        <div className="font-mono text-[11px] text-secondary">
                          现价 {h.price ?? '—'} · 当日{' '}
                          <span className={pctColorCls(h.day_change_pct)}>
                            {fmtPctSigned(h.day_change_pct)}
                          </span>{' '}
                          · 浮盈{' '}
                          <span className={pctColorCls(h.pnl_pct)}>
                            {fmtPctSigned(h.pnl_pct)}
                          </span>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          onAddTradeNote({
                            symbol: h.symbol,
                            name: h.name,
                            side: 'hold',
                            quality: (h.pnl_pct ?? 0) >= 0 ? 'good' : 'neutral',
                            pnl_pct: h.pnl_pct ?? h.day_change_pct,
                            note: `持仓复盘：现价 ${h.price ?? '—'}，成本 ${h.avg_cost ?? '—'}，今日 ${fmtPctSigned(h.day_change_pct)}`,
                          })
                        }
                        className="inline-flex shrink-0 items-center gap-0.5 rounded border border-border bg-surface px-2 py-1 text-[10px] text-accent hover:border-accent/40"
                        title="记入下方操作与持仓归因列表"
                      >
                        <Plus className="h-3 w-3" />记入归因
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'fills' && (
            <div>
              {fillsCount === 0 ? (
                <div className="text-xs text-muted">
                  {data?.trade_date} 模拟盘暂无成交记录（可在 <Link to="/paper" className="text-accent underline">/paper</Link> 查看模拟交易）。
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {snap!.paper_fills.map((f, idx) => (
                    <div
                      key={`${f.symbol}_${idx}`}
                      className="flex items-center justify-between gap-2 rounded border border-border/70 bg-elevated/40 px-2.5 py-1.5 text-xs"
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium text-foreground">
                          <span className={f.side === 'buy' ? 'text-[#F04438]' : 'text-[#12B76A]'}>
                            {f.side === 'buy' ? '买' : '卖'}
                          </span>{' '}
                          {f.name} <span className="font-mono text-[11px] text-muted">{f.symbol}</span>
                        </div>
                        <div className="font-mono text-[11px] text-secondary">
                          {f.qty} 股 @ {f.price ?? '—'} · 账户 {f.account_id}
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          onAddTradeNote({
                            symbol: String(f.symbol || ''),
                            name: String(f.name || f.symbol || ''),
                            side: f.side === 'buy' ? 'buy' : f.side === 'sell' ? 'sell' : 'observe',
                            quality: 'neutral',
                            pnl_pct: null,
                            note: `模拟盘(${f.account_id}) ${f.side === 'buy' ? '买入' : '卖出'} ${f.qty}股 @ ${f.price ?? '—'}`,
                          })
                        }
                        className="inline-flex shrink-0 items-center gap-0.5 rounded border border-border bg-surface px-2 py-1 text-[10px] text-accent hover:border-accent/40"
                      >
                        <Plus className="h-3 w-3" />记入归因
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'watchlist' && (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 text-xs">
              <div>
                <div className="mb-1 text-[11px] text-muted">自选领涨</div>
                {snap!.watchlist.top_up.length === 0 ? (
                  <div className="text-[11px] text-muted">暂无自选行情</div>
                ) : (
                  <div className="space-y-1">
                    {snap!.watchlist.top_up.map(w => (
                      <div key={w.symbol} className="flex items-center justify-between rounded bg-elevated/40 px-2 py-1">
                        <span>{w.name} <span className="text-[10px] text-muted">{w.symbol}</span></span>
                        <span className={cn('font-mono', pctColorCls(w.change_pct))}>{fmtPctSigned(w.change_pct)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
              <div>
                <div className="mb-1 text-[11px] text-muted">自选领跌</div>
                {snap!.watchlist.top_down.length === 0 ? (
                  <div className="text-[11px] text-muted">暂无偏弱自选</div>
                ) : (
                  <div className="space-y-1">
                    {snap!.watchlist.top_down.map(w => (
                      <div key={w.symbol} className="flex items-center justify-between rounded bg-elevated/40 px-2 py-1">
                        <span>{w.name} <span className="text-[10px] text-muted">{w.symbol}</span></span>
                        <span className={cn('font-mono', pctColorCls(w.change_pct))}>{fmtPctSigned(w.change_pct)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
