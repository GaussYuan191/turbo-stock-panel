import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  BookOpen,
  Calendar,
  Check,
  CheckCircle2,
  Copy,
  Download,
  History,
  NotebookPen,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Star,
  Trash2,
  TrendingUp,
  X,
} from 'lucide-react'
import {
  api,
  friendlyStreamError,
  type JournalEntry,
  type JournalKnowledgeLink,
  type JournalPlanConditionType,
  type JournalPlanVerdict,
  type JournalSections,
  type JournalTomorrowPlan,
  type JournalTradeNote,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { DatePicker } from '@/components/DatePicker'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import { ALL_ARTICLES, CATEGORY_BY_ID } from '../knowledge/data'
import { AiDraftPanel } from './AiDraftPanel'
import { AiRecapReferenceCard } from './AiRecapReferenceCard'
import { JournalAnalyticsView, JournalCalendarView } from './CalendarAnalyticsViews'
import { PrevPlanReviewCard } from './PrevPlanReviewCard'
import { SnapshotDeck } from './SnapshotDeck'
import {
  DEFAULT_SECTIONS,
  GOOD_BEHAVIOR_SET,
  buildLocalMarkdown,
  disciplineBadgeCls,
  parseDraftIntoSections,
} from './helpers'

type ViewTab = 'daily' | 'calendar' | 'analytics'

interface DraftFormState {
  title: string
  market_cycle: string
  market_difficulty: string
  mindset: string
  discipline_score: number
  behavior_tags: string[]
  sections: JournalSections
  tomorrow_plans: JournalTomorrowPlan[]
  prev_plan_date: string | null
  prev_plan_verdicts: JournalPlanVerdict[]
  trade_notes: JournalTradeNote[]
  knowledge_links: JournalKnowledgeLink[]
}

const FALLBACK_META = {
  emotion_cycles: ['冰点', '修复', '启动', '发酵', '高潮', '分歧', '退潮', '混沌震荡'],
  mindset_options: ['冷静客观', '略显急躁', '贪婪亢奋', '恐惧犹豫', '疲惫麻木'],
  difficulty_options: ['送钱行情', '结构机会', '均衡震荡', '退潮难做', '地狱模式'],
  mistake_tags: [
    '追高FOMO', '卖飞主升', '扛单未止损', '盘中临时改计划',
    '逆势抄底', '仓位过重', '频繁切换', '空仓期手痒', '忽视大盘环境',
  ],
  good_tags: ['知行合一', '严守止损', '空仓避险', '逻辑兑现止盈', '分批建仓'],
}

function emptyDraft(): DraftFormState {
  return {
    title: '',
    market_cycle: '混沌震荡',
    market_difficulty: '结构机会',
    mindset: '冷静客观',
    discipline_score: 3,
    behavior_tags: [],
    sections: { ...DEFAULT_SECTIONS },
    tomorrow_plans: [],
    prev_plan_date: null,
    prev_plan_verdicts: [],
    trade_notes: [],
    knowledge_links: [],
  }
}

export function JournalPage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const dateParam = searchParams.get('date') || undefined

  const [tab, setTab] = useState<ViewTab>('daily')
  const [windowDays, setWindowDays] = useState(20)
  const [selectedDate, setSelectedDate] = useState<string | undefined>(dateParam)
  const [draft, setDraft] = useState<DraftFormState>(emptyDraft)
  const [dirty, setDirty] = useState(false)
  const [showAiPanel, setShowAiPanel] = useState(false)
  const [selectedRecapId, setSelectedRecapId] = useState<string | null>(null)
  const [knowledgeQuery, setKnowledgeQuery] = useState('')
  const recapRefCardRef = useRef<HTMLDivElement | null>(null)
  const [confirmDeleteDate, setConfirmDeleteDate] = useState<string | null>(null)

  // AI 起草局部状态
  const [rawNotes, setRawNotes] = useState('')
  const [aiDraftText, setAiDraftText] = useState('')
  const [aiStreaming, setAiStreaming] = useState(false)
  const [aiError, setAiError] = useState('')
  const aiAbortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    if (dateParam && dateParam !== selectedDate) {
      setSelectedDate(dateParam)
    }
  }, [dateParam])

  const metaQuery = useQuery({
    queryKey: QK.journalMeta,
    queryFn: api.journalMeta,
    staleTime: Infinity,
  })
  const meta = metaQuery.data ?? FALLBACK_META

  const snapshotQuery = useQuery({
    queryKey: QK.journalSnapshot(selectedDate),
    queryFn: () => api.journalSnapshot(selectedDate),
  })

  const entriesQuery = useQuery({
    queryKey: QK.journalEntries(90),
    queryFn: () => api.journalEntries(90),
  })

  const statsQuery = useQuery({
    queryKey: QK.journalStats(windowDays),
    queryFn: () => api.journalStats(windowDays),
  })

  const bundle = snapshotQuery.data
  const activeDate = bundle?.trade_date || selectedDate || ''
  const savedEntry: JournalEntry | null = bundle?.entry ?? null

  // 当目标日或服务端数据刷新且当前未脏改时同步表单
  useEffect(() => {
    if (!bundle) return
    if (dirty) return
    if (bundle.entry) {
      const e = bundle.entry
      const prevSource = bundle.prev_plan_source
      const baseVerdicts: JournalPlanVerdict[] = e.prev_plan_verdicts.length > 0
        ? e.prev_plan_verdicts
        : (prevSource?.tomorrow_plans ?? []).map(p => ({
            plan_id: p.id,
            target: p.target,
            condition: p.condition,
            action: p.action,
            verdict: 'pending',
            note: '',
          }))
      setDraft({
        title: e.title,
        market_cycle: e.market_cycle,
        market_difficulty: e.market_difficulty,
        mindset: e.mindset,
        discipline_score: e.discipline_score,
        behavior_tags: e.behavior_tags,
        sections: { ...DEFAULT_SECTIONS, ...e.sections },
        tomorrow_plans: e.tomorrow_plans,
        prev_plan_date: e.prev_plan_date ?? prevSource?.trade_date ?? null,
        prev_plan_verdicts: baseVerdicts,
        trade_notes: e.trade_notes,
        knowledge_links: e.knowledge_links,
      })
    } else {
      const prevSource = bundle.prev_plan_source
      setDraft({
        ...emptyDraft(),
        prev_plan_date: prevSource?.trade_date ?? null,
        prev_plan_verdicts: (prevSource?.tomorrow_plans ?? []).map(p => ({
          plan_id: p.id,
          target: p.target,
          condition: p.condition,
          action: p.action,
          verdict: 'pending',
          note: '',
        })),
      })
    }
  }, [bundle, dirty])

  const patchDraft = useCallback((fn: (prev: DraftFormState) => DraftFormState) => {
    setDraft(prev => fn(prev))
    setDirty(true)
  }, [])

  const verifyPlansMut = useMutation({
    mutationFn: () => {
      if (!activeDate) throw new Error('未确定目标交易日')
      return api.journalVerifyPlans(activeDate)
    },
    onSuccess: res => {
      if (res.verified_count === 0) {
        toast('没有可自动初判的待核验结构化预案')
        return
      }
      patchDraft(prev => ({ ...prev, prev_plan_verdicts: res.verdicts }))
      toast(`已按收盘价自动初判 ${res.verified_count} 条预案，可手动调整后保存`, 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const planToMonitorMut = useMutation({
    mutationFn: async (planId: string) => {
      if (!activeDate) throw new Error('未确定目标交易日')
      if (dirty || !savedEntry) {
        await api.journalSave(activeDate, {
          title: draft.title,
          market_cycle: draft.market_cycle,
          market_difficulty: draft.market_difficulty,
          mindset: draft.mindset,
          discipline_score: draft.discipline_score,
          behavior_tags: draft.behavior_tags,
          sections: draft.sections,
          tomorrow_plans: draft.tomorrow_plans,
          prev_plan_date: draft.prev_plan_date,
          prev_plan_verdicts: draft.prev_plan_verdicts,
          trade_notes: draft.trade_notes,
          knowledge_links: draft.knowledge_links,
          market_snapshot: bundle?.snapshot.market ?? null,
        })
        setDirty(false)
      }
      return api.journalPlanToMonitor(activeDate, planId)
    },
    onSuccess: res => {
      qc.invalidateQueries({ queryKey: QK.journalSnapshot(selectedDate) })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      setDraft(prev => ({ ...prev, tomorrow_plans: res.entry.tomorrow_plans }))
      toast(`已生成盘中监控规则：${res.rule.name}`, 'success')
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  const selectDate = useCallback((nextDate: string | undefined) => {
    setDirty(false)
    setSelectedRecapId(null)
    setSelectedDate(nextDate)
    if (nextDate) {
      setSearchParams({ date: nextDate }, { replace: true })
    } else {
      setSearchParams({}, { replace: true })
    }
    setTab('daily')
  }, [setSearchParams])

  const saveMut = useMutation({
    mutationFn: async () => {
      if (!activeDate) throw new Error('尚未解析出目标交易日期')
      const frozenMarket = savedEntry?.market_snapshot ?? bundle?.snapshot?.market ?? null
      return api.journalSave(activeDate, {
        ...draft,
        market_snapshot: frozenMarket,
      })
    },
    onSuccess: () => {
      setDirty(false)
      toast(`已保存 ${activeDate} 复盘总结`, 'success')
      qc.invalidateQueries({ queryKey: QK.journalSnapshot(selectedDate) })
      qc.invalidateQueries({ queryKey: QK.journalEntries(90) })
      qc.invalidateQueries({ queryKey: QK.journalStats(windowDays) })
    },
    onError: (err: Error) => {
      toast(err.message || '保存失败', 'error')
    },
  })

  const deleteMut = useMutation({
    mutationFn: (td: string) => api.journalDelete(td),
    onSuccess: (_res, td) => {
      toast(`已删除 ${td} 的复盘总结`, 'success')
      setConfirmDeleteDate(null)
      if (td === activeDate) {
        setDirty(false)
      }
      qc.invalidateQueries({ queryKey: QK.journalSnapshot(selectedDate) })
      qc.invalidateQueries({ queryKey: QK.journalEntries(90) })
      qc.invalidateQueries({ queryKey: QK.journalStats(windowDays) })
    },
    onError: (err: Error) => toast(err.message || '删除失败', 'error'),
  })

  // Ctrl+S / Cmd+S 保存快捷键
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (tab === 'daily' && activeDate && !saveMut.isPending) {
          saveMut.mutate()
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [tab, activeDate, saveMut])

  // AI 起草
  const startAiDraft = async () => {
    if (aiStreaming) return
    const ctrl = new AbortController()
    aiAbortRef.current = ctrl
    setAiStreaming(true)
    setAiError('')
    setAiDraftText('')
    let buf = ''
    try {
      for await (const evt of api.journalDraftStream({
        trade_date: activeDate || undefined,
        raw_notes: rawNotes,
        mindset: draft.mindset,
        discipline_score: draft.discipline_score,
        behavior_tags: draft.behavior_tags,
        prev_plan_verdicts: draft.prev_plan_verdicts,
      })) {
        if (ctrl.signal.aborted) break
        if (evt.type === 'delta' && evt.content) {
          buf += evt.content
          setAiDraftText(buf)
        } else if (evt.type === 'error') {
          setAiError(evt.message || 'AI 起草失败')
          break
        }
      }
    } catch (err) {
      setAiError(friendlyStreamError(err instanceof Error ? err.message : String(err)))
    } finally {
      setAiStreaming(false)
      aiAbortRef.current = null
    }
  }

  const stopAiDraft = () => {
    aiAbortRef.current?.abort()
    setAiStreaming(false)
  }

  const applyAiDraft = () => {
    const { sections, extractedPlans } = parseDraftIntoSections(aiDraftText)
    patchDraft(prev => ({
      ...prev,
      sections: {
        market_read: sections.market_read || prev.sections.market_read,
        trade_attribution: sections.trade_attribution || prev.sections.trade_attribution,
        lessons: sections.lessons || prev.sections.lessons,
        tomorrow_outlook: sections.tomorrow_outlook || prev.sections.tomorrow_outlook,
      },
      tomorrow_plans:
        extractedPlans.length > 0 && prev.tomorrow_plans.length === 0
          ? extractedPlans
          : prev.tomorrow_plans,
    }))
    toast('已将 AI 初稿填入四段式编辑器，可按需修改后保存', 'success')
  }

  const toggleTag = (tag: string) => {
    patchDraft(prev => {
      const exists = prev.behavior_tags.includes(tag)
      return {
        ...prev,
        behavior_tags: exists
          ? prev.behavior_tags.filter(t => t !== tag)
          : [...prev.behavior_tags, tag],
      }
    })
  }

  const addTomorrowPlan = () => {
    patchDraft(prev => ({
      ...prev,
      tomorrow_plans: [
        ...prev.tomorrow_plans,
        { id: `p_${Date.now()}_${prev.tomorrow_plans.length + 1}`, target: '', condition: '', action: '' },
      ],
    }))
  }

  const addTradeNote = (note: Omit<JournalTradeNote, 'id'>) => {
    patchDraft(prev => ({
      ...prev,
      trade_notes: [
        ...prev.trade_notes,
        { ...note, id: `tn_${Date.now()}_${prev.trade_notes.length + 1}` },
      ],
    }))
    toast('已加入今日操作归因区', 'success')
  }

  const matchedArticles = useMemo(() => {
    const q = knowledgeQuery.trim().toLowerCase()
    if (!q) return ALL_ARTICLES.slice(0, 6)
    return ALL_ARTICLES.filter(
      a =>
        a.title.toLowerCase().includes(q) ||
        a.summary.toLowerCase().includes(q) ||
        a.tags.some(t => t.toLowerCase().includes(q)),
    ).slice(0, 8)
  }, [knowledgeQuery])

  const addKnowledgeLink = (article: (typeof ALL_ARTICLES)[number]) => {
    patchDraft(prev => {
      if (prev.knowledge_links.some(k => k.article_id === article.id)) return prev
      return {
        ...prev,
        knowledge_links: [
          ...prev.knowledge_links,
          { article_id: article.id, category: article.category, title: article.title },
        ],
      }
    })
  }

  const displayMarket = savedEntry?.market_snapshot ?? bundle?.snapshot?.market ?? null

  const copyMarkdown = async () => {
    const md = buildLocalMarkdown(activeDate || 'latest', draft, displayMarket)
    try {
      await navigator.clipboard.writeText(md)
      toast('已复制复盘 Markdown', 'success')
    } catch {
      toast('复制失败', 'error')
    }
  }

  const downloadMarkdown = () => {
    const md = buildLocalMarkdown(activeDate || 'latest', draft, displayMarket)
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `复盘总结_${activeDate || 'latest'}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  const entries = entriesQuery.data?.entries ?? []
  const checklist = [
    { label: '定性今日周期', ok: Boolean(draft.sections.market_read.trim()) },
    { label: '记录操作归因', ok: Boolean(draft.sections.trade_attribution.trim()) || draft.trade_notes.length > 0 },
    { label: '打标得失总结', ok: draft.behavior_tags.length > 0 || Boolean(draft.sections.lessons.trim()) },
    { label: '写明日预案', ok: draft.tomorrow_plans.length > 0 || Boolean(draft.sections.tomorrow_outlook.trim()) },
  ]

  return (
    <>
      <PageHeader
        title="复盘总结"
        titleExtra={<NotebookPen className="h-4 w-4 text-accent" />}
        subtitle={`${activeDate || '最新交易日'} · 第一人称交易日记 · 昨日验真 × 行为体检`}
        right={
          <div className="flex flex-wrap items-center gap-1.5">
            <DatePicker
              value={activeDate}
              onChange={v => selectDate(v || undefined)}
              ariaLabel="选择总结日期"
              placeholder="总结日期"
              buttonClassName="h-7 text-[11px]"
            />
            {selectedDate && (
              <button
                type="button"
                onClick={() => selectDate(undefined)}
                className="rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
              >
                最新
              </button>
            )}
            <button
              type="button"
              onClick={copyMarkdown}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
              title="复制 Markdown"
            >
              <Copy className="h-3 w-3" />复制
            </button>
            <button
              type="button"
              onClick={downloadMarkdown}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
              title="下载 .md 文件"
            >
              <Download className="h-3 w-3" />导出
            </button>
            <button
              type="button"
              onClick={() => setShowAiPanel(v => !v)}
              className={cn(
                'inline-flex items-center gap-1 rounded-btn border px-2.5 py-1 text-[11px] transition-colors',
                showAiPanel
                  ? 'border-accent/50 bg-accent/15 text-accent'
                  : 'border-border bg-elevated text-secondary hover:text-foreground',
              )}
            >
              <Sparkles className="h-3 w-3" />AI起草
            </button>
            <button
              type="button"
              onClick={() => saveMut.mutate()}
              disabled={!activeDate || saveMut.isPending}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn px-3 py-1 text-xs font-medium text-white transition-colors disabled:opacity-50',
                dirty ? 'bg-accent hover:bg-accent/90' : 'bg-emerald-600 hover:bg-emerald-500',
              )}
            >
              {saveMut.isPending ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              {saveMut.isPending ? '保存中…' : dirty ? '保存总结*' : savedEntry ? '已保存' : '保存总结'}
            </button>
          </div>
        }
      />

      <div className="min-h-full dark:bg-[radial-gradient(circle_at_15%_-5%,rgba(59,130,246,0.08),transparent_32%)] px-4 py-4 sm:px-6">
        <div className="mx-auto max-w-[1320px] space-y-3">
          {/* 顶栏三视图切换 */}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 rounded-card border border-border bg-surface/80 p-1">
              {(
                [
                  { id: 'daily', label: '每日总结', icon: NotebookPen },
                  { id: 'calendar', label: '交易日历', icon: Calendar },
                  { id: 'analytics', label: '行为体检 & 周报', icon: TrendingUp },
                ] as const
              ).map(t => {
                const Icon = t.icon
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => setTab(t.id)}
                    className={cn(
                      'inline-flex items-center gap-1.5 rounded-btn px-3 py-1.5 text-xs transition-colors',
                      tab === t.id
                        ? 'bg-accent text-white font-medium shadow-sm'
                        : 'text-secondary hover:bg-elevated hover:text-foreground',
                    )}
                  >
                    <Icon className="h-3.5 w-3.5" />
                    {t.label}
                  </button>
                )
              })}
            </div>
            <div className="text-xs text-secondary">
              累计归档 <strong className="font-mono text-foreground">{entries.length}</strong> 篇
              {statsQuery.data && (
                <> · 近{windowDays}篇均分 <strong className="font-mono text-accent">{statsQuery.data.avg_discipline_score}★</strong></>
              )}
            </div>
          </div>

          {tab === 'calendar' && (
            <JournalCalendarView
              stats={statsQuery.data}
              selectedDate={activeDate}
              onOpenDate={d => selectDate(d)}
            />
          )}

          {tab === 'analytics' && (
            <JournalAnalyticsView
              stats={statsQuery.data}
              windowDays={windowDays}
              onChangeWindowDays={setWindowDays}
            />
          )}

          {tab === 'daily' && (
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1fr_18.5rem]">
              {/* 左侧主编辑工作台 */}
              <div className="space-y-3">
                <SnapshotDeck
                  data={bundle}
                  isFrozen={Boolean(savedEntry?.market_snapshot)}
                  loading={snapshotQuery.isFetching}
                  onRefresh={() => snapshotQuery.refetch()}
                  onAddTradeNote={addTradeNote}
                  onOpenRecap={(id) => {
                    setSelectedRecapId(id)
                    recapRefCardRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
                  }}
                />

                <div ref={recapRefCardRef}>
                  <AiRecapReferenceCard
                    tradeDate={activeDate}
                    recaps={bundle?.snapshot?.recaps ?? []}
                    selectedRecapId={selectedRecapId}
                    onSelectRecapId={setSelectedRecapId}
                    onQuoteToMarketRead={(snippet) => {
                      patchDraft(prev => {
                        const existing = prev.sections.market_read.trim()
                        if (existing.includes(snippet)) return prev
                        return {
                          ...prev,
                          sections: {
                            ...prev.sections,
                            market_read: existing ? `${existing}\n${snippet}` : snippet,
                          },
                        }
                      })
                      toast('已将 AI 复盘摘要引用到第 1 段', 'success')
                    }}
                  />
                </div>

                {draft.prev_plan_verdicts.length > 0 && (
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={verifyPlansMut.isPending}
                      onClick={() => verifyPlansMut.mutate()}
                      className="inline-flex items-center gap-1 rounded-btn border border-accent/35 bg-accent/10 px-2.5 py-1 text-[11px] font-medium text-accent hover:bg-accent/15 disabled:opacity-50 cursor-pointer"
                    >
                      <RefreshCw className={cn('h-3 w-3', verifyPlansMut.isPending && 'animate-spin')} />
                      按收盘价自动初判
                    </button>
                  </div>
                )}

                <PrevPlanReviewCard
                  prevPlanDate={draft.prev_plan_date}
                  prevOutlook={bundle?.prev_plan_source?.tomorrow_outlook}
                  verdicts={draft.prev_plan_verdicts}
                  onChangeVerdicts={next => patchDraft(prev => ({ ...prev, prev_plan_verdicts: next }))}
                />

                {showAiPanel && (
                  <AiDraftPanel
                    rawNotes={rawNotes}
                    onChangeRawNotes={setRawNotes}
                    draftText={aiDraftText}
                    streaming={aiStreaming}
                    error={aiError}
                    onStart={startAiDraft}
                    onStop={stopAiDraft}
                    onApplyToEditor={applyAiDraft}
                  />
                )}

                {/* 元数据与打分卡片 */}
                <div className="rounded-card border border-border bg-surface/90 p-4 space-y-3">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-[1fr_auto]">
                    <div>
                      <label className="mb-1 block text-[11px] text-secondary">今日一句话定调 / 标题</label>
                      <input
                        type="text"
                        value={draft.title}
                        onChange={e => patchDraft(prev => ({ ...prev, title: e.target.value }))}
                        placeholder="例：缩量轮动切回核心，严守止损空仓躲过尾盘跳水"
                        className="w-full rounded-btn border border-border bg-elevated/50 px-3 py-1.5 text-sm text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                      />
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] text-secondary">今日纪律评分</div>
                      <div className="flex items-center gap-1 rounded-btn border border-border bg-elevated/50 px-2.5 py-1">
                        {[1, 2, 3, 4, 5].map(score => (
                          <button
                            key={score}
                            type="button"
                            onClick={() => patchDraft(prev => ({ ...prev, discipline_score: score }))}
                            aria-label={`纪律评分 ${score} 星`}
                            className="p-0.5 transition-transform hover:scale-110"
                          >
                            <Star
                              className={cn(
                                'h-4 w-4',
                                score <= draft.discipline_score
                                  ? 'fill-amber-500 text-amber-500 dark:fill-amber-400 dark:text-amber-400'
                                  : 'text-muted',
                              )}
                            />
                          </button>
                        ))}
                        <span className="ml-1 font-mono text-xs text-foreground">{draft.discipline_score}/5</span>
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
                    <div>
                      <div className="mb-1 text-[11px] text-secondary">市场情绪周期定性</div>
                      <div className="flex flex-wrap gap-1">
                        {meta.emotion_cycles.map(c => (
                          <button
                            key={c}
                            type="button"
                            onClick={() => patchDraft(prev => ({ ...prev, market_cycle: c }))}
                            className={cn(
                              'rounded border px-2 py-0.5 text-[11px] transition-colors',
                              draft.market_cycle === c
                                ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                                : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                            )}
                          >
                            {c}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] text-secondary">盘面体感难度</div>
                      <div className="flex flex-wrap gap-1">
                        {meta.difficulty_options.map(d => (
                          <button
                            key={d}
                            type="button"
                            onClick={() => patchDraft(prev => ({ ...prev, market_difficulty: d }))}
                            className={cn(
                              'rounded border px-2 py-0.5 text-[11px] transition-colors',
                              draft.market_difficulty === d
                                ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                                : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                            )}
                          >
                            {d}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div>
                      <div className="mb-1 text-[11px] text-secondary">盘中交易心态</div>
                      <div className="flex flex-wrap gap-1">
                        {meta.mindset_options.map(m => (
                          <button
                            key={m}
                            type="button"
                            onClick={() => patchDraft(prev => ({ ...prev, mindset: m }))}
                            className={cn(
                              'rounded border px-2 py-0.5 text-[11px] transition-colors',
                              draft.mindset === m
                                ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                                : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                            )}
                          >
                            {m}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>

                {/* 四段式核心编辑器 */}
                <div className="rounded-card border border-border bg-surface/90 p-4 space-y-4">
                  {/* 第1段 */}
                  <div>
                    <label className="mb-1.5 flex items-center justify-between text-xs font-semibold text-foreground">
                      <span>1. 今日盘面与情绪周期定性</span>
                      <span className="text-[11px] font-normal text-muted">指数强弱、量价节奏、主线真伪辨析</span>
                    </label>
                    <textarea
                      rows={3}
                      value={draft.sections.market_read}
                      onChange={e => patchDraft(prev => ({
                        ...prev,
                        sections: { ...prev.sections, market_read: e.target.value },
                      }))}
                      placeholder="例：指数小幅放量修复，成交额重回预期阈值，但涨停高度仍压制在 3 板，主线聚焦国产算力内部低位轮动…"
                      className="w-full rounded-btn border border-border bg-elevated/40 px-3 py-2 text-[14px] leading-relaxed text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                    />
                  </div>

                  {/* 第2段 + 操作笔记卡片 */}
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="text-xs font-semibold text-foreground">2. 今日操作与持仓归因</label>
                      <button
                        type="button"
                        onClick={() => addTradeNote({
                          symbol: '',
                          name: '',
                          side: 'buy',
                          quality: 'neutral',
                          pnl_pct: null,
                          note: '',
                        })}
                        className="inline-flex items-center gap-1 rounded border border-border bg-elevated px-2 py-0.5 text-[11px] text-accent hover:border-accent/40"
                      >
                        <Plus className="h-3 w-3" />添加单笔操作归因
                      </button>
                    </div>
                    <textarea
                      rows={3}
                      value={draft.sections.trade_attribution}
                      onChange={e => patchDraft(prev => ({
                        ...prev,
                        sections: { ...prev.sections, trade_attribution: e.target.value },
                      }))}
                      placeholder="梳理今日买卖与持仓决策：哪些按模式执行（好交易），哪些因盘中情绪临时出手（坏交易）…"
                      className="w-full rounded-btn border border-border bg-elevated/40 px-3 py-2 text-[14px] leading-relaxed text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                    />
                    {draft.trade_notes.length > 0 && (
                      <div className="space-y-1.5">
                        {draft.trade_notes.map((tn, idx) => (
                          <div
                            key={tn.id}
                            className="grid grid-cols-1 gap-1.5 rounded-btn border border-border/80 bg-elevated/30 p-2 sm:grid-cols-[7rem_6rem_6.5rem_1fr_auto]"
                          >
                            <input
                              type="text"
                              value={tn.symbol}
                              onChange={e => patchDraft(prev => ({
                                ...prev,
                                trade_notes: prev.trade_notes.map((x, i) => (i === idx ? { ...x, symbol: e.target.value } : x)),
                              }))}
                              placeholder="代码/简称"
                              className="rounded border border-border bg-surface px-2 py-1 font-mono text-xs text-foreground"
                            />
                            <select
                              value={tn.side}
                              onChange={e => patchDraft(prev => ({
                                ...prev,
                                trade_notes: prev.trade_notes.map((x, i) => (
                                  i === idx ? { ...x, side: e.target.value as JournalTradeNote['side'] } : x
                                )),
                              }))}
                              className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                            >
                              <option value="buy">买入</option>
                              <option value="sell">卖出</option>
                              <option value="hold">持有</option>
                              <option value="observe">观察</option>
                            </select>
                            <select
                              value={tn.quality}
                              onChange={e => patchDraft(prev => ({
                                ...prev,
                                trade_notes: prev.trade_notes.map((x, i) => (
                                  i === idx ? { ...x, quality: e.target.value as JournalTradeNote['quality'] } : x
                                )),
                              }))}
                              className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                            >
                              <option value="good">好交易</option>
                              <option value="bad">坏交易</option>
                              <option value="neutral">中性记录</option>
                            </select>
                            <input
                              type="text"
                              value={tn.note}
                              onChange={e => patchDraft(prev => ({
                                ...prev,
                                trade_notes: prev.trade_notes.map((x, i) => (i === idx ? { ...x, note: e.target.value } : x)),
                              }))}
                              placeholder="买/卖理由、盈亏与执行偏差…"
                              className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                            />
                            <button
                              type="button"
                              onClick={() => patchDraft(prev => ({
                                ...prev,
                                trade_notes: prev.trade_notes.filter((_, i) => i !== idx),
                              }))}
                              className="rounded p-1 text-muted hover:text-rose-700 dark:hover:text-rose-400"
                              aria-label="删除此条归因"
                            >
                              <X className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* 第3段 + 错题/正向标签 + 知识库词条关联 */}
                  <div className="space-y-2.5">
                    <label className="block text-xs font-semibold text-foreground">3. 得失、错题打标与知识复训</label>
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-rose-700 dark:text-rose-400">错题标签：</span>
                        {meta.mistake_tags.map(tag => {
                          const active = draft.behavior_tags.includes(tag)
                          return (
                            <button
                              key={tag}
                              type="button"
                              onClick={() => toggleTag(tag)}
                              className={cn(
                                'rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                                active
                                  ? 'border-rose-500/50 bg-rose-500/15 text-rose-700 dark:text-rose-400 font-medium'
                                  : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                              )}
                            >
                              {tag}
                            </button>
                          )
                        })}
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-emerald-700 dark:text-emerald-400">正向纪律：</span>
                        {meta.good_tags.map(tag => {
                          const active = draft.behavior_tags.includes(tag)
                          return (
                            <button
                              key={tag}
                              type="button"
                              onClick={() => toggleTag(tag)}
                              className={cn(
                                'rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                                active
                                  ? 'border-emerald-500/50 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 font-medium'
                                  : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                              )}
                            >
                              {tag}
                            </button>
                          )
                        })}
                      </div>
                    </div>

                    <textarea
                      rows={3}
                      value={draft.sections.lessons}
                      onChange={e => patchDraft(prev => ({
                        ...prev,
                        sections: { ...prev.sections, lessons: e.target.value },
                      }))}
                      placeholder="提炼今日最痛或最值得固化的一条交易教训…"
                      className="w-full rounded-btn border border-border bg-elevated/40 px-3 py-2 text-[14px] leading-relaxed text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                    />

                    {/* 关联投研知识库词条 */}
                    <div className="rounded-btn border border-border/80 bg-elevated/30 p-2.5 space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-foreground">
                          <BookOpen className="h-3.5 w-3.5 text-accent" />
                          关联投研知识库词条（错题对应心法/技术原理）
                        </span>
                        <input
                          type="text"
                          value={knowledgeQuery}
                          onChange={e => setKnowledgeQuery(e.target.value)}
                          placeholder="搜索缠论、凯利、止损、情绪周期…"
                          className="w-56 rounded border border-border bg-surface px-2 py-0.5 text-[11px] text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                        />
                      </div>
                      {draft.knowledge_links.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {draft.knowledge_links.map(kl => (
                            <span
                              key={kl.article_id}
                              className="inline-flex items-center gap-1 rounded border border-accent/35 bg-accent/10 px-2 py-0.5 text-[11px] text-accent"
                            >
                              <button
                                type="button"
                                onClick={() => navigate(`${CATEGORY_BY_ID[kl.category as keyof typeof CATEGORY_BY_ID]?.route || '/knowledge/methods'}?article=${encodeURIComponent(kl.article_id)}`)}
                                className="hover:underline"
                              >
                                {kl.title}
                              </button>
                              <button
                                type="button"
                                onClick={() => patchDraft(prev => ({
                                  ...prev,
                                  knowledge_links: prev.knowledge_links.filter(x => x.article_id !== kl.article_id),
                                }))}
                                aria-label={`移除关联 ${kl.title}`}
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </span>
                          ))}
                        </div>
                      )}
                      <div className="flex flex-wrap gap-1">
                        {matchedArticles.map(art => {
                          const linked = draft.knowledge_links.some(k => k.article_id === art.id)
                          return (
                            <button
                              key={art.id}
                              type="button"
                              disabled={linked}
                              onClick={() => addKnowledgeLink(art)}
                              className={cn(
                                'rounded border px-2 py-0.5 text-[10px] transition-colors',
                                linked
                                  ? 'border-border bg-elevated/40 text-muted'
                                  : 'border-border bg-surface text-secondary hover:border-accent/40 hover:text-accent',
                              )}
                            >
                              + {art.title}
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  </div>

                  {/* 第4段 + 结构化 If-Then 明日预案 */}
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label className="text-xs font-semibold text-foreground">
                        4. 明日推演与 If-Then 交易预案
                        <span className="ml-2 text-[11px] font-normal text-muted">保存后下一交易日自动带入「昨日验真」</span>
                      </label>
                      <button
                        type="button"
                        onClick={addTomorrowPlan}
                        className="inline-flex items-center gap-1 rounded border border-accent/35 bg-accent/10 px-2.5 py-0.5 text-[11px] text-accent hover:bg-accent/20"
                      >
                        <Plus className="h-3 w-3" />添加 If-Then 预案
                      </button>
                    </div>
                    <textarea
                      rows={2}
                      value={draft.sections.tomorrow_outlook}
                      onChange={e => patchDraft(prev => ({
                        ...prev,
                        sections: { ...prev.sections, tomorrow_outlook: e.target.value },
                      }))}
                      placeholder="整体情景推演（如：明天看核心高标竞价强弱与早盘前30分钟量能是否站上阈值）…"
                      className="w-full rounded-btn border border-border bg-elevated/40 px-3 py-2 text-[14px] leading-relaxed text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                    />
                    {draft.tomorrow_plans.length > 0 && (
                      <div className="space-y-2">
                        {draft.tomorrow_plans.map((p, idx) => (
                          <div
                            key={p.id}
                            className="space-y-1.5 rounded-btn border border-border/80 bg-elevated/30 p-2"
                          >
                            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-[8rem_1fr_1fr_auto]">
                              <input
                                type="text"
                                value={p.target}
                                onChange={e => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, target: e.target.value } : x)),
                                }))}
                                placeholder="方向/标的"
                                className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                              />
                              <input
                                type="text"
                                value={p.condition}
                                onChange={e => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, condition: e.target.value } : x)),
                                }))}
                                placeholder="若…（量能/竞价/情绪信号）"
                                className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                              />
                              <input
                                type="text"
                                value={p.action}
                                onChange={e => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, action: e.target.value } : x)),
                                }))}
                                placeholder="则…（应对动作/仓位约束）"
                                className="rounded border border-border bg-surface px-2 py-1 text-xs text-foreground"
                              />
                              <button
                                type="button"
                                onClick={() => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.filter((_, i) => i !== idx),
                                }))}
                                className="rounded p-1 text-muted hover:text-rose-700 dark:hover:text-rose-400"
                                aria-label="删除此条预案"
                              >
                                <X className="h-3.5 w-3.5" />
                              </button>
                            </div>
                            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                              <input
                                type="text"
                                value={p.symbol ?? ''}
                                onChange={e => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, symbol: e.target.value.toUpperCase() } : x)),
                                }))}
                                placeholder="证券代码 如 600519.SH"
                                className="w-36 rounded border border-border bg-surface px-2 py-1 font-mono text-[11px] text-foreground"
                              />
                              <select
                                value={p.condition_type ?? 'text'}
                                onChange={e => patchDraft(prev => ({
                                  ...prev,
                                  tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, condition_type: e.target.value as JournalPlanConditionType } : x)),
                                }))}
                                className="rounded border border-border bg-surface px-2 py-1 text-[11px] text-foreground"
                              >
                                <option value="text">纯文本</option>
                                <option value="price_above">突破价格</option>
                                <option value="price_below">跌破价格</option>
                                <option value="pct_above">涨幅 ≥ %</option>
                                <option value="pct_below">跌幅 ≤ %</option>
                              </select>
                              {(p.condition_type ?? 'text') !== 'text' && (
                                <input
                                  type="number"
                                  step="any"
                                  value={p.trigger_value ?? ''}
                                  onChange={e => {
                                    const raw = e.target.value
                                    const parsed = raw === '' ? null : Number(raw)
                                    patchDraft(prev => ({
                                      ...prev,
                                      tomorrow_plans: prev.tomorrow_plans.map((x, i) => (i === idx ? { ...x, trigger_value: parsed != null && Number.isFinite(parsed) ? parsed : null } : x)),
                                    }))
                                  }}
                                  placeholder="触发阈值"
                                  className="w-24 rounded border border-border bg-surface px-2 py-1 font-mono text-[11px] text-foreground"
                                />
                              )}
                              <div className="ml-auto flex items-center gap-1.5">
                                {p.linked_rule_id ? (
                                  <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] text-emerald-600 dark:text-emerald-400">
                                    <CheckCircle2 className="h-3 w-3" />已建监控
                                  </span>
                                ) : p.symbol && p.condition_type && p.condition_type !== 'text' && p.trigger_value != null ? (
                                  <button
                                    type="button"
                                    disabled={planToMonitorMut.isPending}
                                    onClick={() => planToMonitorMut.mutate(p.id)}
                                    className="rounded-btn border border-accent/35 bg-accent/10 px-2 py-0.5 text-[10px] font-medium text-accent hover:bg-accent/15 disabled:opacity-50 cursor-pointer"
                                  >
                                    转盘中预警
                                  </button>
                                ) : null}
                              </div>
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* 右侧状态清单与历史日记列表 */}
              <div className="space-y-3">
                <div className="rounded-card border border-border bg-surface/90 p-3.5 space-y-2.5">
                  <div className="text-xs font-semibold text-foreground">今日复盘完成度</div>
                  <div className="space-y-1.5">
                    {checklist.map(item => (
                      <div key={item.label} className="flex items-center justify-between text-xs">
                        <span className={item.ok ? 'text-foreground' : 'text-muted'}>{item.label}</span>
                        {item.ok ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
                        ) : (
                          <span className="h-3 w-3 rounded-full border border-border" />
                        )}
                      </div>
                    ))}
                  </div>
                  <div className="border-t border-border/60 pt-2 text-[11px] text-muted">
                    快捷键 <kbd className="rounded border border-border px-1 font-mono">Ctrl+S</kbd> 随时保存
                  </div>
                </div>

                <div className="rounded-card border border-border bg-surface/90 p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
                      <History className="h-3.5 w-3.5 text-accent" />
                      历史复盘归档
                    </span>
                    <span className="text-[11px] text-muted">{entries.length} 篇</span>
                  </div>

                  {entries.length === 0 ? (
                    <div className="py-6 text-center text-xs text-muted">
                      尚无已归档的个人复盘总结，写完今天这篇点击「保存总结」即自动归档。
                    </div>
                  ) : (
                    <div className="max-h-[30rem] space-y-1.5 overflow-y-auto pr-0.5">
                      {entries.map(item => {
                        const isCur = item.trade_date === activeDate
                        const mistakeCnt = item.behavior_tags.filter(t => !GOOD_BEHAVIOR_SET.has(t)).length
                        return (
                          <div
                            key={item.trade_date}
                            className={cn(
                              'group rounded-btn border p-2.5 transition-colors',
                              isCur
                                ? 'border-accent/50 bg-accent/10'
                                : 'border-border/70 bg-elevated/30 hover:border-border',
                            )}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <button
                                type="button"
                                onClick={() => selectDate(item.trade_date)}
                                className="flex items-center gap-1.5 text-left"
                              >
                                <span className="font-mono text-xs font-semibold text-foreground">
                                  {item.trade_date}
                                </span>
                                <span className={cn('rounded border px-1 py-px text-[10px] font-mono', disciplineBadgeCls(item.discipline_score))}>
                                  {item.discipline_score}★
                                </span>
                              </button>
                              {confirmDeleteDate === item.trade_date ? (
                                <div className="flex items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => deleteMut.mutate(item.trade_date)}
                                    className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] text-rose-700 dark:text-rose-400"
                                    aria-label={`确认删除 ${item.trade_date}`}
                                  >
                                    <Check className="h-3 w-3" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setConfirmDeleteDate(null)}
                                    className="rounded px-1 text-[10px] text-muted"
                                    aria-label="取消删除"
                                  >
                                    <X className="h-3 w-3" />
                                  </button>
                                </div>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => setConfirmDeleteDate(item.trade_date)}
                                  className="opacity-70 hover:text-rose-700 dark:hover:text-rose-400 hover:opacity-100"
                                  aria-label={`删除 ${item.trade_date}`}
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              )}
                            </div>
                            <button
                              type="button"
                              onClick={() => selectDate(item.trade_date)}
                              className="mt-1 block w-full text-left"
                            >
                              <div className="truncate text-xs text-foreground">
                                {item.title || item.sections.market_read || '（无标题）'}
                              </div>
                              <div className="mt-0.5 flex items-center justify-between text-[10px] text-secondary">
                                <span>{item.market_cycle} · {item.mindset}</span>
                                {mistakeCnt > 0 && <span className="text-rose-700 dark:text-rose-400">{mistakeCnt}个错题</span>}
                              </div>
                            </button>
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
