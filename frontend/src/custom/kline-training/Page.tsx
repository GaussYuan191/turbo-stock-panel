import { useMemo, useState } from 'react'
import { CandlestickChart, Plus, Search, Trash2 } from 'lucide-react'
import { EmptyState } from '@/components/EmptyState'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'
import {
  INTERVAL_LABELS,
  SCENARIO_FILTER_LABELS,
  SYMBOL_POOL_LABELS,
  TRADING_MODE_LABELS,
  useCreateTrainingSession,
  useDeleteTrainingSession,
  useKlineTrainingSessions,
  useKlineTrainingStatus,
  type CreateSessionInput,
} from './api'
import { CreateTrainingModal } from './CreateTrainingModal'
import { getSessionStats } from './indicators'
import { SessionSummaryModal } from './SessionSummaryModal'
import { TrainingWorkspace } from './TrainingWorkspace'

type FilterTab = 'all' | 'active' | 'completed'

export function KlineTrainingPage() {
  const statusQuery = useKlineTrainingStatus()
  const sessionsQuery = useKlineTrainingSessions()
  const createSession = useCreateTrainingSession()
  const deleteSession = useDeleteTrainingSession()

  const [activeSessionId, setActiveSessionId] = useState<string | null>(null)
  const [summarySessionId, setSummarySessionId] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [filter, setFilter] = useState<FilterTab>('all')
  const [searchQuery, setSearchQuery] = useState('')
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)

  const sessions = sessionsQuery.data ?? []

  const activeSession = useMemo(
    () => sessions.find((s) => s.id === activeSessionId) ?? null,
    [sessions, activeSessionId],
  )
  const summarySession = useMemo(
    () => sessions.find((s) => s.id === summarySessionId) ?? null,
    [sessions, summarySessionId],
  )

  const overview = useMemo(() => {
    const allRounds = sessions.flatMap((s) => s.rounds)
    const activeCount = sessions.filter((s) => s.rounds.length < s.planned_rounds).length
    if (allRounds.length === 0) {
      return {
        totalSessions: sessions.length,
        activeCount,
        completedSessions: sessions.length - activeCount,
        totalRounds: 0,
        avgRet: null as number | null,
        avgAlpha: null as number | null,
        beatRate: 0,
      }
    }
    const avgRet = allRounds.reduce((a, r) => a + r.strat_ret, 0) / allRounds.length
    const avgBench = allRounds.reduce((a, r) => a + r.bench_ret, 0) / allRounds.length
    const avgAlpha = avgRet - avgBench
    const beatRate = Math.round(
      (allRounds.filter((r) => r.strat_ret >= r.bench_ret).length / allRounds.length) * 100,
    )
    return {
      totalSessions: sessions.length,
      activeCount,
      completedSessions: sessions.length - activeCount,
      totalRounds: allRounds.length,
      avgRet,
      avgAlpha,
      beatRate,
    }
  }, [sessions])

  const filteredSessions = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return sessions.filter((s) => {
      const done = s.rounds.length >= s.planned_rounds
      if (filter === 'active' && done) return false
      if (filter === 'completed' && !done) return false
      if (q && !s.title.toLowerCase().includes(q) && !s.description.toLowerCase().includes(q)) {
        return false
      }
      return true
    })
  }, [sessions, filter, searchQuery])

  const handleCreateSubmit = async (input: CreateSessionInput) => {
    try {
      const created = await createSession.mutateAsync(input)
      setCreateOpen(false)
      setActiveSessionId(created.id)
    } catch {
      // Error toast is already surfaced by request()
    }
  }

  const handleDelete = async (sessionId: string) => {
    try {
      await deleteSession.mutateAsync(sessionId)
      setConfirmDeleteId(null)
      toast('已删除策略训练档案', 'success')
    } catch {
      // Error toast is surfaced by request()
    }
  }

  if (activeSession) {
    return (
      <>
        <TrainingWorkspace
          key={activeSession.id}
          session={activeSession}
          onBackToList={() => setActiveSessionId(null)}
          onOpenSummary={(sess) => setSummarySessionId(sess.id)}
        />
        <SessionSummaryModal
          open={summarySession !== null}
          session={summarySession}
          onClose={() => setSummarySessionId(null)}
          onContinue={(sess) => {
            setSummarySessionId(null)
            setActiveSessionId(sess.id)
          }}
        />
      </>
    )
  }

  const realCount = statusQuery.data?.real_stock_count ?? 0

  return (
    <div className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader
        title="K线训练"
        subtitle="支持分钟级（1m/5m/15m/30m/60m）与日K盲盒推演，实盘 T+1、VWAP、1R 止损定仓与行为诊断复盘"
        titleExtra={
          statusQuery.data ? (
            <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary num">
              A股 {realCount.toLocaleString()} 只 · 自选 {statusQuery.data.watchlist_count ?? 0} · 持仓交割单 {statusQuery.data.holdings_count ?? 0} · 分钟剧本 {statusQuery.data.minute_simulated_count ?? 6} 套
            </span>
          ) : null
        }
        right={
          <button
            type="button"
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-accent/90 sm:text-sm"
          >
            <Plus className="h-4 w-4" />
            <span>新增策略训练</span>
          </button>
        }
      />

      <section className="mx-auto flex w-full max-w-[1360px] flex-1 flex-col gap-5 overflow-y-auto px-4 py-5 sm:px-6">
        {/* Overview KPI Strip */}
        <section className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          <div className="rounded-card border border-border bg-surface p-4">
            <div className="text-xs text-secondary">策略训练总数</div>
            <div className="mt-1 text-2xl font-bold text-foreground num">
              {overview.totalSessions}
            </div>
            <div className="mt-1 text-xs text-muted num">
              进行中 {overview.activeCount} 项 · 已达标 {overview.completedSessions} 项
            </div>
          </div>

          <div className="rounded-card border border-border bg-surface p-4">
            <div className="text-xs text-secondary">累计完成轮次</div>
            <div className="mt-1 text-2xl font-bold text-foreground num">
              {overview.totalRounds}
            </div>
            <div className="mt-1 text-xs text-muted">跨多轮行情验证样本</div>
          </div>

          <div className="rounded-card border border-border bg-surface p-4">
            <div className="text-xs text-secondary">平均单轮收益率</div>
            <div
              className={cn(
                'mt-1 text-2xl font-bold num',
                overview.avgRet == null
                  ? 'text-foreground'
                  : overview.avgRet >= 0
                    ? 'text-bull'
                    : 'text-bear',
              )}
            >
              {overview.avgRet == null
                ? '0.00%'
                : `${overview.avgRet >= 0 ? '+' : ''}${overview.avgRet.toFixed(2)}%`}
            </div>
            <div className="mt-1 text-xs text-muted num">
              {overview.avgAlpha == null
                ? '对比买入持有 0.00%'
                : `相对持有超额 ${overview.avgAlpha >= 0 ? '+' : ''}${overview.avgAlpha.toFixed(2)}%`}
            </div>
          </div>

          <div className="rounded-card border border-border bg-surface p-4">
            <div className="text-xs text-secondary">跑赢基准轮次占比</div>
            <div className="mt-1 text-2xl font-bold text-foreground num">
              {overview.beatRate}%
            </div>
            <div className="mt-1 text-xs text-muted">策略收益高于同期持有</div>
          </div>
        </section>

        {/* Filter & Search Bar */}
        <section className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center rounded-card border border-border bg-surface p-1 text-xs font-medium">
            {(
              [
                ['all', '全部训练'],
                ['active', '进行中'],
                ['completed', '已完成'],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setFilter(key)}
                className={cn(
                  'rounded-btn px-3 py-1.5 transition-colors',
                  filter === key
                    ? 'bg-accent font-semibold text-white'
                    : 'text-secondary hover:text-foreground',
                )}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索策略标题或规则简介..."
              className="w-full rounded-card border border-border bg-surface py-1.5 pl-8 pr-3 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none sm:text-sm"
            />
          </div>
        </section>

        {/* Training Sessions List */}
        <section className="flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-foreground">历史策略训练记录</h2>
            <span className="text-xs text-muted">支持多轮资金滚存与汇总复盘</span>
          </div>

          {sessionsQuery.isPending ? (
            <div className="space-y-3">
              {[0, 1].map((idx) => (
                <div
                  key={idx}
                  className="h-28 animate-pulse rounded-card border border-border bg-surface"
                />
              ))}
            </div>
          ) : sessionsQuery.isError ? (
            <div className="flex items-center justify-between gap-3 rounded-card border border-danger/30 bg-danger/10 p-5 text-sm text-danger">
              <span>加载策略训练档案失败，请刷新重试。</span>
              <button
                type="button"
                onClick={() => void sessionsQuery.refetch()}
                className="shrink-0 rounded-btn border border-danger/40 bg-surface px-3 py-1 text-xs font-medium text-danger hover:bg-danger/10"
              >
                重试
              </button>
            </div>
          ) : filteredSessions.length === 0 ? (
            <div className="rounded-card border border-dashed border-border bg-surface py-8">
              <EmptyState
                icon={CandlestickChart}
                title={sessions.length === 0 ? '还没有策略训练记录' : '没有匹配的策略训练记录'}
                hint="点击右上角「新增策略训练」，默认开启 5 分钟 A股 T+1 盲盒训练，也可以切换为 1m/15m/30m/60m 或日K。"
              />
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {filteredSessions.map((sess) => {
                const st = getSessionStats(sess)
                const indTags = Object.entries(sess.default_indicators)
                  .filter(([, on]) => on)
                  .map(([k]) => k.toUpperCase())
                const nextRoundLabel = st.isCompleted
                  ? `加练第 ${sess.rounds.length + 1} 轮`
                  : `继续第 ${sess.rounds.length + 1} / ${sess.planned_rounds} 轮`
                const isConfirming = confirmDeleteId === sess.id
                const intervalTag = INTERVAL_LABELS[sess.bar_interval ?? '1d']
                const modeTag = TRADING_MODE_LABELS[sess.trading_mode ?? 't1']

                return (
                  <article
                    key={sess.id}
                    className="flex flex-col justify-between gap-4 rounded-card border border-border bg-surface p-4 transition-colors hover:border-accent/40 sm:p-5 lg:flex-row lg:items-center"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="mb-1.5 flex flex-wrap items-center gap-2">
                        {st.isCompleted ? (
                          <span className="rounded-full border border-bear/30 bg-bear/10 px-2 py-0.5 text-[11px] font-semibold text-bear">
                            已完成计划
                          </span>
                        ) : (
                          <span className="rounded-full border border-warning/30 bg-warning/10 px-2 py-0.5 text-[11px] font-semibold text-warning">
                            验证进行中
                          </span>
                        )}
                        <span className="rounded-full border border-accent/30 bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">
                          {intervalTag}
                        </span>
                        <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary">
                          {modeTag}
                        </span>
                        <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary">
                          {sess.data_source === 'real' ? '真实盲盒' : '模拟剧本'}
                        </span>
                        {sess.symbol_pool && sess.symbol_pool !== 'market' && (
                          <span className="rounded-full border border-warning/30 bg-warning/10 px-2 py-0.5 text-[11px] font-medium text-warning">
                            {SYMBOL_POOL_LABELS[sess.symbol_pool]}
                          </span>
                        )}
                        {sess.scenario_filter && sess.scenario_filter !== 'any' && (
                          <span className="rounded-full border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary">
                            专项·{SCENARIO_FILTER_LABELS[sess.scenario_filter]}
                          </span>
                        )}
                        <h3 className="text-[15px] font-semibold text-foreground">{sess.title}</h3>
                        <span className="text-xs text-muted num">{sess.created_at}</span>
                      </div>

                      <p className="mb-2.5 text-xs leading-relaxed text-secondary sm:text-sm">
                        {sess.description || '未填写策略规则简介'}
                      </p>

                      <div className="flex flex-wrap items-center gap-2 text-[11px]">
                        <span className="text-muted">指标：</span>
                        {indTags.length > 0 ? (
                          indTags.map((tag) => (
                            <span
                              key={tag}
                              className="rounded bg-elevated px-1.5 py-0.5 text-secondary num"
                            >
                              {tag}
                            </span>
                          ))
                        ) : (
                          <span className="text-muted">纯裸K</span>
                        )}
                        <span className="text-border">|</span>
                        <span className="text-secondary num">
                          资金滚存：¥{Math.round(sess.initial_cash).toLocaleString()} →{' '}
                          <strong className="text-foreground">
                            ¥{Math.round(st.currentEquity).toLocaleString()}
                          </strong>
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-4 border-t border-border pt-3 sm:flex-nowrap lg:gap-6 lg:border-t-0 lg:pt-0">
                      <div className="grid min-w-[230px] grid-cols-3 gap-4">
                        <div>
                          <div className="text-[11px] text-secondary">轮次进度</div>
                          <div className="mt-0.5 text-sm font-bold text-foreground num">
                            {sess.rounds.length} / {sess.planned_rounds} 轮
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-secondary">累计复利</div>
                          <div
                            className={cn(
                              'mt-0.5 text-sm font-bold num',
                              sess.rounds.length === 0
                                ? 'text-muted'
                                : st.cumRet >= 0
                                  ? 'text-bull'
                                  : 'text-bear',
                            )}
                          >
                            {sess.rounds.length
                              ? `${st.cumRet >= 0 ? '+' : ''}${st.cumRet.toFixed(1)}%`
                              : '--'}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-secondary">平均超额</div>
                          <div
                            className={cn(
                              'mt-0.5 text-sm font-bold num',
                              sess.rounds.length === 0
                                ? 'text-muted'
                                : st.avgAlpha >= 0
                                  ? 'text-bull'
                                  : 'text-bear',
                            )}
                          >
                            {sess.rounds.length
                              ? `${st.avgAlpha >= 0 ? '+' : ''}${st.avgAlpha.toFixed(1)}%`
                              : '--'}
                          </div>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <button
                          type="button"
                          onClick={() => setSummarySessionId(sess.id)}
                          className="rounded-btn border border-border bg-base px-3 py-1.5 text-xs font-medium text-secondary transition-colors hover:bg-elevated hover:text-foreground"
                        >
                          多轮复盘
                        </button>
                        <button
                          type="button"
                          onClick={() => setActiveSessionId(sess.id)}
                          className="rounded-btn bg-accent px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-accent/90"
                        >
                          {nextRoundLabel}
                        </button>
                        {isConfirming ? (
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              disabled={deleteSession.isPending}
                              onClick={() => void handleDelete(sess.id)}
                              className="rounded-btn border border-danger/40 bg-danger/10 px-2 py-1 text-xs font-medium text-danger hover:bg-danger/20"
                            >
                              确认删
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              className="rounded-btn border border-border px-2 py-1 text-xs text-secondary hover:bg-elevated"
                            >
                              取消
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(sess.id)}
                            className="rounded-btn border border-border p-1.5 text-muted transition-colors hover:border-danger/40 hover:text-danger"
                            title="删除训练档案"
                            aria-label="删除训练档案"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </section>
      </section>

      <CreateTrainingModal
        open={createOpen}
        status={statusQuery.data}
        isSubmitting={createSession.isPending}
        onClose={() => setCreateOpen(false)}
        onSubmit={(input) => void handleCreateSubmit(input)}
      />

      <SessionSummaryModal
        open={summarySession !== null}
        session={summarySession}
        onClose={() => setSummarySessionId(null)}
        onContinue={(sess) => {
          setSummarySessionId(null)
          setActiveSessionId(sess.id)
        }}
      />
    </div>
  )
}
