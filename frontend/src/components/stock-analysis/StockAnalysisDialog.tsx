import { useEffect, useRef, useState, useCallback } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import {
  X, Sparkles, Loader2, AlertTriangle, Copy, Check, RefreshCw,
  Settings2, Send, Wand2, Minimize2, History, LineChart,
  MessageSquare, ShieldCheck, Trash2, GitBranch, Square,
} from 'lucide-react'
import { cn } from '@/lib/cn'
import { copyText } from '@/lib/clipboard'
import { toast } from '@/components/Toast'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import {
  api,
  friendlyStreamError,
  type StockContinuitySummary,
  type StockFollowupSnapshot,
  type StockFollowupTurn,
} from '@/lib/api'
import {
  type ActiveTask, type HistoryReport,
  minimizeDialog, closeDialog, startAnalysis, cancelAnalysis,
} from '@/lib/stockAnalysisStore'
import { useDialogBackdrop } from '@/lib/useDialogBackdrop'

/**
 * AI 个股分析对话框 —— 蓝色主题,与财务分析对话框区分。
 * 集成:
 *  - 跨次分析连续性核验卡片(突破/跌破/回踩状态、MA20 切换、增量/全量模式)
 *  - 报告后自由追问(Free Chat + Prefix Cache + 程序锚定K线事实幻觉隔离)
 */

interface Props {
  task: ActiveTask | HistoryReport | null
  mode: 'active' | 'history' | null
  minimized: boolean
}

type Phase = 'loading' | 'streaming' | 'done' | 'error' | 'cancelled'
type InputMode = 'followup' | 'reanalyze'

const QUICK_QUESTIONS = [
  '关键支撑和压力位如果失守，技术结构会如何演变？',
  '最近 K 线量价配合与 MA20 位置有哪些客观变化？',
  '综合当前价位距离压力与支撑，空间不对称性如何？',
]

function getPhase(task: ActiveTask | HistoryReport | null): Phase {
  if (!task) return 'loading'
  if ('phase' in task) return task.phase
  return 'done'
}
function getContent(task: ActiveTask | HistoryReport | null): string {
  return task?.content ?? ''
}
function getMeta(task: ActiveTask | HistoryReport | null) {
  if (!task) return null
  if ('meta' in task) return task.meta
  return {
    summary: task.summary,
    close: task.close,
    levels: task.levels,
    as_of: task.as_of,
    analysis_mode: task.analysis_mode,
    parent_report_id: task.parent_report_id,
    continuity: task.continuity,
    kline_bars_sent: undefined,
  }
}

export function StockAnalysisDialog({ task, mode, minimized }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const followupAbortRef = useRef<AbortController | null>(null)
  const [focus, setFocus] = useState('')
  const [copied, setCopied] = useState(false)
  const [inputMode, setInputMode] = useState<InputMode>('reanalyze')

  // 追问状态(严格按 reportId 隔离, 切换报告立即重置)
  const [turns, setTurns] = useState<StockFollowupTurn[]>([])
  const [turnsLoading, setTurnsLoading] = useState(false)
  const [prefixHash, setPrefixHash] = useState('')
  const [question, setQuestion] = useState('')
  const [followupStreaming, setFollowupStreaming] = useState(false)
  const [followupQuestionLive, setFollowupQuestionLive] = useState('')
  const [followupDraft, setFollowupDraft] = useState('')
  const [followupSnapshot, setFollowupSnapshot] = useState<StockFollowupSnapshot | null>(null)
  const [followupMeta, setFollowupMeta] = useState<{
    prefix_cache_eligible?: boolean
    approx_tokens?: number
    turn_index?: number
  } | null>(null)
  const [followupError, setFollowupError] = useState('')

  const phase = getPhase(task)
  const content = getContent(task)
  const meta = getMeta(task)
  const isHistory = mode === 'history'
  const isWorking = phase === 'loading' || phase === 'streaming'
  const open = !!task && !minimized

  const reportId = !task
    ? ''
    : isHistory
      ? task.id
      : ('savedReportId' in task && task.savedReportId ? task.savedReportId : '')
  const canFollowup = !!reportId && !isWorking && (isHistory || phase === 'done')

  useEffect(() => {
    if (open && phase === 'streaming' && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [content, phase, open])

  useEffect(() => {
    if (open && followupStreaming && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [followupDraft, followupStreaming, open])

  useEffect(() => {
    setFocus(task && 'focus' in task ? task.focus : '')
  }, [task?.id])

  // 默认输入模式: 有可追问报告时优先「追问本报告」, 否则「重新分析」
  useEffect(() => {
    setInputMode(canFollowup ? 'followup' : 'reanalyze')
  }, [reportId, canFollowup])

  // 切换报告或关闭弹窗时重置追问上下文并中止在途流
  useEffect(() => {
    followupAbortRef.current?.abort()
    followupAbortRef.current = null
    setTurns([])
    setPrefixHash('')
    setQuestion('')
    setFollowupStreaming(false)
    setFollowupQuestionLive('')
    setFollowupDraft('')
    setFollowupSnapshot(null)
    setFollowupMeta(null)
    setFollowupError('')

    if (!open || !reportId) return
    let cancelled = false
    setTurnsLoading(true)
    api.stockFollowupsGet(reportId)
      .then(res => {
        if (cancelled) return
        setTurns(res.turns ?? [])
        setPrefixHash(res.prefix_hash ?? '')
      })
      .catch(() => {
        if (!cancelled) setTurns([])
      })
      .finally(() => {
        if (!cancelled) setTurnsLoading(false)
      })
    return () => {
      cancelled = true
      followupAbortRef.current?.abort()
    }
  }, [open, reportId])

  const handleStartNew = useCallback(async (analysisMode: 'auto' | 'full' | 'incremental' = 'auto') => {
    if (!task) return
    followupAbortRef.current?.abort()
    const name = 'name' in task ? task.name : ''
    await startAnalysis(task.symbol, name, focus.trim(), analysisMode)
  }, [task, focus])

  const handleSendFollowup = useCallback(async (preset?: string) => {
    const q = (preset ?? question).trim()
    if (!q || !reportId || followupStreaming) return
    if (preset === undefined) setQuestion('')
    setFollowupError('')
    setFollowupDraft('')
    setFollowupQuestionLive(q)
    setFollowupSnapshot(null)
    setFollowupMeta(null)
    setFollowupStreaming(true)

    const controller = new AbortController()
    followupAbortRef.current = controller
    try {
      let completedTurn: StockFollowupTurn | null = null
      let acc = ''
      for await (const chunk of api.stockFollowupStream(reportId, q, controller.signal)) {
        if (controller.signal.aborted) return
        switch (chunk.type) {
          case 'meta':
            if (chunk.prefix_hash) setPrefixHash(chunk.prefix_hash)
            setFollowupSnapshot(chunk.snapshot ?? null)
            setFollowupMeta({
              prefix_cache_eligible: chunk.prefix_cache_eligible,
              approx_tokens: chunk.approx_tokens,
              turn_index: chunk.turn_index,
            })
            break
          case 'delta':
            acc += chunk.content ?? ''
            setFollowupDraft(acc)
            break
          case 'error':
            setFollowupError(chunk.message ?? '追问失败')
            return
          case 'done':
            completedTurn = chunk.turn ?? null
            break
        }
      }
      if (controller.signal.aborted) return
      if (completedTurn) {
        setTurns(prev => [...prev, completedTurn!])
        setFollowupDraft('')
        setFollowupQuestionLive('')
      } else if (!acc) {
        setFollowupError('追问流未返回正文，请重试')
      }
    } catch (e: unknown) {
      if (controller.signal.aborted) return
      const msg = e instanceof Error ? e.message : '追问失败'
      setFollowupError(friendlyStreamError(msg))
    } finally {
      if (followupAbortRef.current === controller) {
        followupAbortRef.current = null
      }
      setFollowupStreaming(false)
    }
  }, [question, reportId, followupStreaming])

  const handleStopFollowup = useCallback(() => {
    followupAbortRef.current?.abort()
    followupAbortRef.current = null
    setFollowupStreaming(false)
    setFollowupDraft('')
    setFollowupQuestionLive('')
  }, [])

  const handleClearFollowups = useCallback(async () => {
    if (!reportId || followupStreaming) return
    try {
      await api.stockFollowupsClear(reportId)
      setTurns([])
      setPrefixHash('')
      setFollowupMeta(null)
      setFollowupError('')
      toast('已清空本报告追问记录', 'success')
    } catch { /* request() 已 toast */ }
  }, [reportId, followupStreaming])

  const handleCopy = async () => {
    if (!content) return
    const success = await copyText(content)
    if (!success) {
      toast('复制失败,请手动选择文本', 'error')
      return
    }
    setCopied(true)
    toast('已复制到剪贴板', 'success')
    setTimeout(() => setCopied(false), 2000)
  }

  const backdrop = useDialogBackdrop(closeDialog, () => !isWorking && !followupStreaming)

  if (!open) return null

  const error = task && 'error' in task ? task.error : ''
  const continuity = meta?.continuity ?? null
  const lastTurn = turns.length > 0 ? turns[turns.length - 1] : null
  const displayTokens = followupMeta?.approx_tokens ?? lastTurn?.approx_tokens
  const cacheActive = !!(followupMeta?.prefix_cache_eligible ?? lastTurn?.prefix_cache_eligible)

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
        className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 backdrop-blur-sm p-4"
        {...backdrop}
      >
        <motion.div
          initial={{ opacity: 0, scale: 0.96, y: 12 }} animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.96, y: 12 }}
          transition={{ type: 'spring', damping: 26, stiffness: 320 }}
          className="w-full max-w-3xl max-h-[88vh] bg-surface/95 backdrop-blur-xl border border-border/50 rounded-2xl shadow-2xl flex flex-col overflow-hidden"
        >
          {/* 头部 —— 蓝色主题 */}
          <div className="relative px-5 py-3.5 border-b border-border/50 bg-gradient-to-r from-sky-500/[0.06] via-blue-500/[0.04] to-transparent">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-sky-500/20 to-blue-500/15 border border-sky-400/30 shrink-0">
                {isHistory
                  ? <History className="h-4.5 w-4.5 text-sky-600 dark:text-sky-300" />
                  : <LineChart className="h-4.5 w-4.5 text-sky-600 dark:text-sky-300" />}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-sm font-semibold text-foreground truncate">
                    {isHistory ? '历史分析报告' : 'AI 个股分析'}
                  </span>
                  {task && <span className="text-xs text-secondary truncate">{task.name}</span>}
                  {task && <span className="text-[10px] font-mono text-muted shrink-0">{task.symbol}</span>}
                  {meta?.analysis_mode === 'incremental' && (
                    <span className="shrink-0 rounded border border-sky-500/35 bg-sky-500/10 px-1.5 py-0.5 text-[9px] font-medium text-sky-700 dark:text-sky-300">
                      增量连续
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2 mt-0.5 text-[10px] text-muted">
                  {meta?.summary ? (
                    <span className="flex items-center gap-1 truncate">
                      <Sparkles className="h-2.5 w-2.5 shrink-0" />
                      <span className="truncate">{meta.summary}</span>
                    </span>
                  ) : isWorking ? <span>正在读取行情与价位数据…</span> : null}
                  {phase === 'streaming' && (
                    <span className="flex items-center gap-1 text-sky-600 dark:text-sky-300 shrink-0">
                      <span className="h-1.5 w-1.5 rounded-full bg-sky-400 animate-pulse" />生成中
                    </span>
                  )}
                  {isHistory && task && 'created_at' in task && (
                    <span className="shrink-0">{fmtRelative(task.created_at)}</span>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-1 shrink-0">
                {content && !isWorking && (
                  <button onClick={handleCopy} title="复制全文"
                    className="p-1.5 rounded-lg hover:bg-elevated text-muted hover:text-foreground transition-colors">
                    {copied ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}
                  </button>
                )}
                {!isHistory && isWorking && (
                  <button type="button" onClick={() => task && cancelAnalysis(task.id)}
                    className="rounded-lg px-2 py-1 text-xs text-danger hover:bg-danger/10">中止分析</button>
                )}
                {!isHistory && isWorking && (
                  <button onClick={minimizeDialog} title="最小化为气泡,后台继续生成"
                    className="p-1.5 rounded-lg hover:bg-elevated text-muted hover:text-foreground transition-colors">
                    <Minimize2 className="h-4 w-4" />
                  </button>
                )}
                {(!isWorking && !followupStreaming || isHistory && !followupStreaming) && (
                  <button onClick={closeDialog} title="关闭"
                    className="p-1.5 rounded-lg hover:bg-elevated text-muted hover:text-foreground transition-colors">
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* 内容区 */}
          <div ref={scrollRef} className="flex-1 overflow-y-auto px-5 py-4 min-h-[280px] space-y-4">
            {/* 跨次分析连续性核验卡片 */}
            {continuity?.has_previous && (
              <ContinuityBanner continuity={continuity} barsSent={meta?.kline_bars_sent} />
            )}

            {phase === 'cancelled' && <p className="text-xs text-muted">已停止接收分析，未保存报告。</p>}
            {phase === 'loading' && !content && (
              <div className="flex flex-col items-center justify-center py-16 gap-3">
                <div className="relative">
                  <div className="h-10 w-10 rounded-full bg-gradient-to-br from-sky-500/20 to-blue-500/15 border border-sky-400/30 flex items-center justify-center">
                    <LineChart className="h-4.5 w-4.5 text-sky-600 dark:text-sky-300 animate-pulse" />
                  </div>
                  <Loader2 className="absolute -inset-1 h-12 w-12 text-sky-400/40 animate-spin" style={{ animationDuration: '3s' }} />
                </div>
                <div className="text-xs text-secondary">AI 正在分析行情与关键价位…</div>
                <div className="text-[10px] text-muted">读取日 K / 连续性核验 / 压力支撑 / 财务,生成四维分析</div>
              </div>
            )}

            {phase === 'error' && (
              <div className="flex flex-col items-center justify-center py-14 gap-3">
                <div className="h-11 w-11 rounded-full bg-danger/10 flex items-center justify-center">
                  <AlertTriangle className="h-5 w-5 text-danger" />
                </div>
                <div className="text-sm font-medium text-foreground">分析失败</div>
                <div className="text-xs text-secondary text-center max-w-md px-4">{error}</div>
                {error.includes('AI') && (
                  <button onClick={() => { window.location.href = `${import.meta.env.BASE_URL}settings?tab=ai` }}
                    className="mt-1 inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-elevated border border-border text-xs text-secondary hover:text-foreground transition-colors">
                    <Settings2 className="h-3.5 w-3.5" /> 去配置 AI
                  </button>
                )}
                <button onClick={() => handleStartNew('auto')}
                  className="mt-1 inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-sky-500/15 border border-sky-500/30 text-xs text-sky-700 dark:text-sky-300 hover:bg-sky-500/20 transition-colors">
                  <RefreshCw className="h-3.5 w-3.5" /> 重试
                </button>
              </div>
            )}

            {(content || phase === 'streaming') && (
              <div className="relative">
                <MarkdownRenderer content={content} />
                {phase === 'streaming' && (
                  <span className="inline-block w-1.5 h-3.5 bg-sky-400 ml-0.5 align-middle animate-pulse rounded-sm" />
                )}
              </div>
            )}

            {/* 报告后自由追问（Free Chat + Prefix Cache + 幻觉隔离） */}
            {canFollowup && (
              <section className="pt-4 mt-4 border-t border-border/50 space-y-3" aria-label="报告后自由追问">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
                    <MessageSquare className="h-3.5 w-3.5 text-sky-600 dark:text-sky-300" />
                    <span>报告后追问</span>
                    {turns.length > 0 && (
                      <span className="text-[10px] font-normal text-muted">({turns.length} 轮)</span>
                    )}
                  </div>
                  <span
                    className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-700 dark:text-emerald-300"
                    title="追问回忆仅由程序校验的结构化字段与锚点 K1 几何事实拼装，不回放整段原始散文"
                  >
                    <ShieldCheck className="h-3 w-3" />
                    幻觉隔离
                  </span>
                  {prefixHash && (
                    <span
                      className={cn(
                        'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-mono',
                        cacheActive
                          ? 'border-sky-500/35 bg-sky-500/10 text-sky-700 dark:text-sky-300'
                          : 'border-border/60 bg-elevated/60 text-muted',
                      )}
                      title={`Prefix Cache 哈希: ${prefixHash}`}
                    >
                      {cacheActive ? 'Prefix Cache 命中就绪' : 'Prefix 已锁定'}
                      {displayTokens ? ` · ~${displayTokens} tok` : ''}
                    </span>
                  )}
                  {turns.length > 0 && !followupStreaming && (
                    <button
                      type="button"
                      onClick={handleClearFollowups}
                      className="ml-auto inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] text-muted hover:text-danger hover:bg-danger/10 transition-colors"
                    >
                      <Trash2 className="h-3 w-3" />
                      清空追问
                    </button>
                  )}
                </div>

                {turnsLoading && (
                  <div className="flex items-center gap-2 text-xs text-muted py-2">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    正在加载历史追问…
                  </div>
                )}

                {!turnsLoading && turns.length === 0 && !followupStreaming && (
                  <div className="flex flex-wrap gap-1.5">
                    {QUICK_QUESTIONS.map(q => (
                      <button
                        key={q}
                        type="button"
                        onClick={() => handleSendFollowup(q)}
                        className="rounded-lg border border-border/60 bg-elevated/40 px-2.5 py-1 text-[11px] text-secondary hover:border-sky-500/40 hover:text-foreground transition-colors text-left"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                )}

                {turns.map(t => (
                  <div key={t.id} className="space-y-2 rounded-xl border border-border/50 bg-elevated/25 p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <p className="text-xs font-medium text-foreground">{t.question}</p>
                      {t.snapshot?.as_of && (
                        <span className="shrink-0 rounded bg-base/80 border border-border/50 px-1.5 py-0.5 text-[10px] font-mono text-muted">
                          快照 {t.snapshot.as_of}
                          {t.snapshot.close != null ? ` · ${t.snapshot.close.toFixed(2)}` : ''}
                          {t.snapshot.delta_vs_report_pct != null
                            ? ` (${t.snapshot.delta_vs_report_pct >= 0 ? '+' : ''}${t.snapshot.delta_vs_report_pct.toFixed(2)}%)`
                            : ''}
                          {t.snapshot.bar_pattern ? ` · ${t.snapshot.bar_pattern}` : ''}
                        </span>
                      )}
                    </div>
                    <div className="text-xs">
                      <MarkdownRenderer content={t.answer} />
                    </div>
                  </div>
                ))}

                {followupStreaming && (
                  <div className="space-y-2 rounded-xl border border-sky-500/35 bg-sky-500/[0.04] p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <p className="text-xs font-medium text-foreground">{followupQuestionLive}</p>
                      {followupSnapshot?.as_of && (
                        <span className="shrink-0 rounded bg-base/80 border border-sky-500/30 px-1.5 py-0.5 text-[10px] font-mono text-sky-700 dark:text-sky-300">
                          快照 {followupSnapshot.as_of}
                          {followupSnapshot.close != null ? ` · ${followupSnapshot.close.toFixed(2)}` : ''}
                          {followupSnapshot.bar_pattern ? ` · ${followupSnapshot.bar_pattern}` : ''}
                        </span>
                      )}
                    </div>
                    <div className="text-xs">
                      {followupDraft ? (
                        <MarkdownRenderer content={followupDraft} />
                      ) : (
                        <span className="inline-flex items-center gap-1.5 text-muted">
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          正在结合最新行情快照推理…
                        </span>
                      )}
                      <span className="inline-block w-1.5 h-3.5 bg-sky-400 ml-0.5 align-middle animate-pulse rounded-sm" />
                    </div>
                  </div>
                )}

                {followupError && (
                  <div className="flex items-center gap-2 rounded-lg border border-danger/35 bg-danger/10 px-3 py-2 text-xs text-danger">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>{followupError}</span>
                  </div>
                )}
              </section>
            )}
          </div>

          {/* 底部: 追问本报告 / 重新分析 双模式切换 */}
          <div className="border-t border-border/50 bg-surface/60 px-5 py-3 space-y-2">
            {canFollowup && (
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setInputMode('followup')}
                  disabled={followupStreaming}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors',
                    inputMode === 'followup'
                      ? 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/35'
                      : 'text-muted hover:text-foreground border border-transparent',
                  )}
                >
                  <MessageSquare className="h-3 w-3" />
                  追问本报告
                </button>
                <button
                  type="button"
                  onClick={() => setInputMode('reanalyze')}
                  disabled={followupStreaming}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors',
                    inputMode === 'reanalyze'
                      ? 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border border-sky-500/35'
                      : 'text-muted hover:text-foreground border border-transparent',
                  )}
                >
                  <RefreshCw className="h-3 w-3" />
                  重新分析
                </button>
              </div>
            )}

            {canFollowup && inputMode === 'followup' ? (
              <div className="flex items-center gap-2">
                <input
                  type="text"
                  value={question}
                  onChange={e => setQuestion(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter' && !followupStreaming) void handleSendFollowup() }}
                  disabled={followupStreaming}
                  placeholder="继续追问本报告（会自动附带最新已收盘行情快照）…"
                  className={cn(
                    'flex-1 h-8 px-3 rounded-lg bg-base ring-1 ring-border/30 text-xs text-foreground placeholder:text-muted/50',
                    'focus:outline-none focus:ring-2 focus:ring-sky-400/30 transition-shadow disabled:opacity-50',
                  )}
                />
                {followupStreaming ? (
                  <button
                    type="button"
                    onClick={handleStopFollowup}
                    className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-danger/15 border border-danger/35 text-xs font-medium text-danger hover:bg-danger/20 shrink-0"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    停止
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleSendFollowup()}
                    disabled={!question.trim()}
                    className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg bg-gradient-to-r from-sky-500/20 to-blue-500/15 border border-sky-500/35 text-xs font-medium text-sky-700 dark:text-sky-300 hover:from-sky-500/30 disabled:opacity-40 disabled:cursor-not-allowed transition-all shrink-0"
                  >
                    <Send className="h-3.5 w-3.5" />
                    发送追问
                  </button>
                )}
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1.5 text-[10px] text-muted shrink-0">
                  <Wand2 className="h-3 w-3" />
                  <span className="hidden sm:inline">关注重点</span>
                </div>
                <input
                  type="text"
                  value={focus}
                  onChange={e => setFocus(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter' && !isWorking) void handleStartNew('auto') }}
                  disabled={isWorking}
                  placeholder={isHistory ? '修改关注重点,回车生成新报告' : (phase === 'done' ? '如:重点看能否突破压力位…回车重新分析' : '可留空,留空则全面分析')}
                  className={cn(
                    'flex-1 min-w-[160px] h-8 px-3 rounded-lg bg-base ring-1 ring-border/30 text-xs text-foreground placeholder:text-muted/50',
                    'focus:outline-none focus:ring-2 focus:ring-sky-400/30 transition-shadow disabled:opacity-50',
                  )}
                />
                <button
                  type="button"
                  onClick={() => void handleStartNew('incremental')}
                  disabled={isWorking}
                  className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg bg-gradient-to-r from-sky-500/20 to-blue-500/15 border border-sky-500/35 text-xs font-medium text-sky-700 dark:text-sky-300 hover:from-sky-500/30 disabled:opacity-40 disabled:cursor-not-allowed transition-all shrink-0"
                  title="基于上次报告做增量连续分析"
                >
                  <GitBranch className="h-3.5 w-3.5" />
                  增量分析
                </button>
                <button
                  type="button"
                  onClick={() => void handleStartNew('full')}
                  disabled={isWorking}
                  className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg bg-elevated border border-border text-xs text-secondary hover:text-foreground disabled:opacity-40 disabled:cursor-not-allowed transition-colors shrink-0"
                  title="使用完整 90 日窗口重新分析（仍承接连续性核验）"
                >
                  {isWorking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
                  全量重跑
                </button>
              </div>
            )}
            <p className="text-[10px] text-muted/60 leading-relaxed">
              {canFollowup && inputMode === 'followup'
                ? '追问复用静态报告锚点与程序计算的 K1 事实，每轮自动附加最新已收盘快照。报告与追问仅供参考，不构成投资建议。'
                : '报告由项目已配置的 AI 模型基于本地行情与财务数据生成;消息面维度暂依据价量异动推断。报告仅供参考,不构成投资建议。'}
            </p>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  )
}

function ContinuityBanner({
  continuity,
  barsSent,
}: {
  continuity: StockContinuitySummary
  barsSent?: number
}) {
  const isInc = continuity.effective_mode === 'incremental'
  const statusPill = (status: string) => {
    if (status === 'broken_up') return 'border-bull/40 bg-bull/10 text-bull'
    if (status === 'broken_down') return 'border-bear/40 bg-bear/10 text-bear'
    if (status === 'tested_rejected' || status === 'tested_held') return 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300'
    return 'border-border/60 bg-base/60 text-muted'
  }
  const checks = continuity.level_checks ?? []

  return (
    <div className="rounded-xl border border-sky-500/25 bg-sky-500/[0.05] px-3.5 py-2.5 text-xs space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1 font-medium text-sky-700 dark:text-sky-300">
          <GitBranch className="h-3.5 w-3.5" />
          {isInc ? '增量连续分析' : '全量分析 · 承接上次'}
        </span>
        {continuity.prev_as_of && (
          <span className="text-[11px] text-secondary">
            基准 {continuity.prev_as_of}
            {continuity.prev_state ? ` · ${continuity.prev_state}` : ''}
          </span>
        )}
        {continuity.bars_elapsed != null && (
          <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] font-mono text-secondary">
            +{continuity.bars_elapsed} 交易日
          </span>
        )}
        {continuity.price_change_pct != null && (
          <span className={cn(
            'rounded px-1.5 py-0.5 text-[10px] font-mono font-medium',
            continuity.price_change_pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear',
          )}>
            {continuity.price_change_pct >= 0 ? '+' : ''}{continuity.price_change_pct.toFixed(2)}%
          </span>
        )}
        {barsSent != null && isInc && (
          <span className="ml-auto text-[10px] text-muted">仅传 {barsSent} 根 K 线</span>
        )}
      </div>
      {continuity.ma20_shift && (
        <div className="text-[11px] text-amber-700 dark:text-amber-300">{continuity.ma20_shift}</div>
      )}
      {checks.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {checks.map((c, idx) => (
            <span
              key={`${c.side}-${c.label}-${idx}`}
              className={cn('rounded border px-1.5 py-0.5 text-[10px]', statusPill(c.status))}
            >
              {c.side === 'resistance' ? '压' : '支'} {c.value.toFixed(2)} · {c.verdict}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

function fmtRelative(iso: string): string {
  try {
    const t = new Date(iso).getTime()
    const diff = Date.now() - t
    if (diff < 60_000) return '刚刚'
    if (diff < 3600_000) return `${Math.floor(diff / 60_000)} 分钟前`
    if (diff < 86400_000) return `${Math.floor(diff / 3600_000)} 小时前`
    if (diff < 7 * 86400_000) return `${Math.floor(diff / 86400_000)} 天前`
    return new Date(iso).toLocaleDateString('zh-CN')
  } catch { return '' }
}
