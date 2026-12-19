/**
 * AI 大盘复盘页 —— 以流式 LLM 复盘报告为主体的盘后复盘工作台。
 *
 * 设计定位:极简专注型。不复刻 Dashboard 的看板(KPI/雷达/板块排名),
 * 仅保留一行「市场摘要条」作为报告上下文参照;AI 报告 + 历史归档是页面主体。
 *  - 摘要数据:GET /api/overview/market
 *  - 报告流式:POST /api/market-recap/analyze
 *
 * 归属: 扩展域消费页 (官方), 经 custom/review/extension.tsx 注册路由与导航;
 * 对核心能力均为只读 import (api/QK/组件/状态库), 不承载核心域语义。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { motion, AnimatePresence } from 'framer-motion'
import {
  BookOpenCheck, RefreshCw, Sparkles, Trash2, History, ChevronRight, AlertTriangle,
  Database, Wand2, Copy, Download, Clock, X, Check, Trophy, ChevronDown, ChevronUp, NotebookPen, Search,
} from 'lucide-react'

import {
  api,
  type OverviewMarket,
  type AiReviewReport,
  type DragonTigerStockItem,
  type ReviewSlot,
  type ReviewSlotScheduleItem,
  type ReviewContextPayload,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { sealQuality, sealRateText, SEAL_LABELS } from '@/lib/sealQuality'
import { cn } from '@/lib/cn'
import { fmtPct, fmtVolume, priceColorClass } from '@/lib/format'
import { StockPreviewDialog } from '@/components/StockPreviewDialog'
import { DatePicker } from '@/components/DatePicker'
import { boardTag } from '@/components/stock-table/primitives'
import { fmtBigNum } from '@/lib/format'
import { PageHeader } from '@/components/PageHeader'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import { toast } from '@/components/Toast'
import { usePreferences } from '@/lib/useSharedQueries'
import { useReviewState } from '@/lib/useReviewStore'
import {
  startReviewGeneration, resetReview, isReviewGenerating, cancelReviewGeneration,
  type ReviewPhase, type ReviewMeta,
} from '@/lib/reviewStore'
import {
  SlotTimelineBar, ReviewContextBar, SLOT_DEFS, getSlotDef,
} from './ReviewContextBar'

// ================================================================
// 涨跌幅格式化(注意单位差异)
// overview 的 indices.change_pct / breadth.up_pct / seal_rate / *_pct / emotion.score
//   都是【已是百分比值】(如 1.2 表示 1.2%),直接 toFixed 即可,不要 *100。
// ================================================================
function fmtPctAlready(v: number | null | undefined, digits = 2, withSign = false): string {
  if (v == null || Number.isNaN(v)) return '—'
  const sign = withSign && v > 0 ? '+' : ''
  return `${sign}${v.toFixed(digits)}%`
}
// A 股惯例: 强势=红, 弱式=绿(对齐 Dashboard scoreColor)
function scoreColor(v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return '#71717A'
  if (v >= 70) return '#F04438'
  if (v >= 55) return '#FB923C'
  if (v >= 45) return '#F59E0B'
  if (v >= 30) return '#84CC16'
  return '#12B76A'
}

// 归档时刻格式化:ISO → "MM-DD HH:mm"(用于历史列表显示复盘时间)
function fmtArchivedAt(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}-${dd} ${hh}:${mi}`
}

// Phase 类型复用 store 的定义(单一来源)

// 时段徽章配色(区分盘中4段与盘后总复盘)
const SLOT_BADGE_CLS: Record<ReviewSlot, string> = {
  pre_open: 'border-sky-500/35 bg-sky-500/10 text-sky-700 dark:text-sky-400',
  morning: 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-400',
  midday: 'border-violet-500/35 bg-violet-500/10 text-violet-700 dark:text-violet-400',
  late_session: 'border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-400',
  post_close: 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
}

function defaultSlotSchedules(): ReviewSlotScheduleItem[] {
  return SLOT_DEFS.map(s => ({
    slot: s.id,
    label: s.label,
    enabled: false,
    hour: s.defaultHour,
    minute: s.defaultMinute,
  }))
}

export function ReviewPage() {
  const qc = useQueryClient()
  const prefs = usePreferences()

  // 复盘日期(缺省 undefined 表示自动取最新交易日; 选定后支持回看历史各时段)
  const [asOf, setAsOf] = useState<string | undefined>(undefined)
  const [selectedSlot, setSelectedSlot] = useState<ReviewSlot>('post_close')
  const [slotUserSelected, setSlotUserSelected] = useState(false)
  const [watchlistGroupId, setWatchlistGroupId] = useState<string | null>(null)
  const [groupInitialized, setGroupInitialized] = useState(false)
  const [includeWatchlist, setIncludeWatchlist] = useState(true)
  const [forceCtxRefresh, setForceCtxRefresh] = useState(false)

  useEffect(() => {
    if (!groupInitialized && prefs.data) {
      setWatchlistGroupId(prefs.data.review_watchlist_group_id ?? null)
      setGroupInitialized(true)
    }
  }, [prefs.data, groupInitialized])

  const [focus, setFocus] = useState('')
  // 生成状态走全局 store:切走页面流不中断,回来可恢复
  const { phase, content, error, meta } = useReviewState()
  const [viewing, setViewing] = useState<AiReviewReport | null>(null)  // 查看历史报告
  const reportEndRef = useRef<HTMLDivElement>(null)

  // 看板数据(与总览页同源)
  const marketQuery = useQuery<OverviewMarket>({
    queryKey: QK.overviewMarket(asOf),
    queryFn: () => api.overviewMarket(asOf),
    staleTime: 5_000,
  })

  // 多时段复盘上下文(外围市场 / 实时快讯 / 自选联动 / 推荐时段)
  const contextQuery = useQuery<ReviewContextPayload>({
    queryKey: QK.reviewContext(asOf, selectedSlot, watchlistGroupId),
    queryFn: async () => {
      const data = await api.reviewContext({
        as_of: asOf,
        slot: slotUserSelected ? selectedSlot : undefined,
        watchlist_group_id: watchlistGroupId,
        refresh: forceCtxRefresh,
      })
      if (forceCtxRefresh) setForceCtxRefresh(false)
      return data
    },
    staleTime: 30_000,
    // 自动推荐时段切换只复用同日、同分组且已经是该时段的素材。
    placeholderData: (prev, query) => query?.queryKey[1] === (asOf ?? 'latest')
      && query?.queryKey[3] === (watchlistGroupId ?? '') && prev?.slot === selectedSlot ? prev : undefined,
  })

  useEffect(() => {
    if (!slotUserSelected && contextQuery.data?.recommended_slot) {
      setSelectedSlot(contextQuery.data.recommended_slot)
    }
  }, [slotUserSelected, contextQuery.data?.recommended_slot])

  // 历史报告
  const historyQuery = useQuery<{ reports: AiReviewReport[] }>({
    queryKey: QK.reviewReports,
    queryFn: () => api.reviewReportsList(),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.reviewReportDelete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.reviewReports })
      toast('已删除', 'success')
    },
    onError: () => { /* request() 已 toast */ },
  })

  // ===== 定时复盘 (5时段调度) =====
  const [showSchedule, setShowSchedule] = useState(false)
  const reviewSlotsSched = useMemo(
    () => (prefs.data?.review_slots_schedule?.length ? prefs.data.review_slots_schedule : defaultSlotSchedules()),
    [prefs.data?.review_slots_schedule],
  )
  const enabledSlotsCount = reviewSlotsSched.filter(s => s.enabled).length

  const feishuConfigured = !!(prefs.data?.feishu_webhook_url)
  const wecomConfigured = !!(prefs.data?.wecom_webhook_url)
  const customConfigured = !!(prefs.data?.custom_webhook_url)
  const emailConfigured = !!(
    prefs.data?.email_smtp_config?.host
    && prefs.data.email_smtp_config.from_address
    && prefs.data.email_smtp_config.to_addresses.length
    && (!prefs.data.email_smtp_config.username || prefs.data.email_smtp_password_set)
  )
  const reviewPushChannels = prefs.data?.review_push_channels ?? []
  const reviewPushMode = prefs.data?.review_push_mode ?? 'manual'

  const [slotDrafts, setSlotDrafts] = useState<ReviewSlotScheduleItem[]>(reviewSlotsSched)
  const [schedWatchlistGroupId, setSchedWatchlistGroupId] = useState<string | null>(null)
  const openSchedule = useCallback(() => {
    setSlotDrafts(reviewSlotsSched.map(s => ({ ...s })))
    setSchedWatchlistGroupId(prefs.data?.review_watchlist_group_id ?? null)
    setShowSchedule(true)
  }, [reviewSlotsSched, prefs.data?.review_watchlist_group_id])

  const reviewMut = useMutation({
    mutationFn: ({ slots, wlGroupId }: { slots: ReviewSlotScheduleItem[]; wlGroupId: string | null }) =>
      api.updateReviewSlotsSchedule(
        slots.map(({ slot, enabled, hour, minute }) => ({ slot, enabled, hour, minute })),
        wlGroupId,
        true,
      ),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: QK.preferences })
      setShowSchedule(false)
      const activeCnt = data.review_slots_schedule.filter(s => s.enabled).length
      toast(activeCnt > 0 ? `已开启 ${activeCnt} 个时段定时复盘` : '已关闭定时复盘', 'success')
    },
    onError: () => { /* request() 已 toast */ },
  })
  // 推送渠道(多选): 独立常驻, 即时生效(勾选渠道即开关, 改了立刻提交)
  const pushMut = useMutation({
    mutationFn: (channels: string[]) => api.updateReviewPush(channels),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: QK.preferences })
      toast(vars.length === 0 ? '已关闭复盘推送' : '已更新复盘推送渠道', 'success')
    },
    onError: () => { /* request() 已 toast */ },
  })
  const togglePushChannel = useCallback((ch: string) => {
    const next = reviewPushChannels.includes(ch)
      ? reviewPushChannels.filter(c => c !== ch)
      : [...reviewPushChannels, ch]
    pushMut.mutate(next)
  }, [reviewPushChannels, pushMut])
  // 推送触发方式(独立常驻): auto/manual 即时生效, 与渠道切换一致
  const pushModeMut = useMutation({
    mutationFn: (mode: 'auto' | 'manual') => api.updateReviewPush(reviewPushChannels, mode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.preferences })
      toast('已更新推送触发方式', 'success')
    },
    onError: () => { /* request() 已 toast */ },
  })

  // ===== 自定义复盘提示词 =====
  // 折叠区展开时才拉取(自定义值 + 默认全文); 草稿 null=未编辑, 跟随服务端值
  const [showPromptEditor, setShowPromptEditor] = useState(false)
  const promptQuery = useQuery({
    queryKey: ['market-recap-prompt'],
    queryFn: api.getMarketRecapPrompt,
    enabled: showPromptEditor,
    staleTime: 30_000,
  })
  const [promptDraft, setPromptDraft] = useState<string | null>(null)
  useEffect(() => { setPromptDraft(null) }, [promptQuery.data])
  const promptCustomized = !!promptQuery.data?.customized
  const promptText = promptDraft ?? promptQuery.data?.custom ?? ''
  const promptMut = useMutation({
    mutationFn: (prompt: string) => api.updateMarketRecapPrompt(prompt),
    onSuccess: (_data, vars) => {
      qc.invalidateQueries({ queryKey: QK.preferences })
      qc.invalidateQueries({ queryKey: ['market-recap-prompt'] })
      setPromptDraft(null)
      toast(vars.trim() ? '已保存复盘提示词' : '已恢复默认提示词', 'success')
    },
    onError: () => { /* request() 已 toast */ },
  })

  // 自动滚动到报告底部(streaming 时)
  useEffect(() => {
    if (phase === 'streaming') {
      reportEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    }
  }, [content, phase])

  // 当进入生成中(streaming)时, 清掉「查看历史」状态, 让主区域显示流内容。
  useEffect(() => {
    if (phase === 'streaming' && viewing) {
      setViewing(null)
    }
  }, [phase, viewing])

  // 自动归档(生成完成后台静默保存)
  const onGenerationDone = useCallback(async (fullContent: string, doneMeta: ReviewMeta | null) => {
    const reportAsOf = doneMeta?.as_of ?? marketQuery.data?.as_of ?? asOf ?? new Date().toISOString().slice(0, 10)
    const reportSlot = doneMeta?.slot ?? selectedSlot
    try {
      await api.reviewReportSave({
        as_of: reportAsOf,
        slot: reportSlot,
        focus,
        content: fullContent,
        summary: doneMeta?.summary,
        seal_quality: doneMeta?.seal_quality,
        benchmark_at: doneMeta?.benchmark_at,
        emotion_score: doneMeta?.emotion_score ?? null,
        emotion_label: doneMeta?.emotion_label ?? '',
      })
      qc.invalidateQueries({ queryKey: QK.reviewReports })
    } catch { /* 静默 */ }
  }, [focus, asOf, selectedSlot, marketQuery.data, qc])

  // 主流程:生成对应时段复盘(委托给全局 store,流在后台独立运行)
  const generate = useCallback(() => {
    if (isReviewGenerating()) return
    setViewing(null)
    resetReview()
    startReviewGeneration(
      asOf,
      focus,
      (full, doneMeta) => {
        onGenerationDone(full, doneMeta).catch(() => { /* 静默 */ })
      },
      {
        slot: selectedSlot,
        watchlistGroupId,
        includeWatchlist,
      },
    )
  }, [asOf, focus, selectedSlot, watchlistGroupId, includeWatchlist, onGenerationDone])

  // 复制全文到剪贴板(viewing 优先,与主区域显示一致)
  const copyContent = useCallback(async () => {
    const text = viewing?.content ?? content
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
      toast('已复制到剪贴板', 'success')
    } catch {
      toast('复制失败,请手动选择文本', 'error')
    }
  }, [content, viewing])

  // 下载为 .md 文件(viewing 优先)
  const downloadContent = useCallback(() => {
    const text = viewing?.content ?? content
    if (!text) return
    const reportDate = viewing?.as_of ?? meta?.as_of ?? asOf ?? new Date().toISOString().slice(0, 10)
    const slotDef = getSlotDef(viewing?.slot ?? meta?.slot ?? selectedSlot)
    const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `复盘_${reportDate}_${slotDef.short}.md`
    a.click()
    URL.revokeObjectURL(url)
  }, [content, viewing, meta, asOf, selectedSlot])

  // 查看历史报告
  const viewReport = useCallback((r: AiReviewReport) => {
    setViewing(r)
    if (r.slot) {
      setSlotUserSelected(true)
      setSelectedSlot(r.slot)
    }
  }, [])

  const isGenerating = phase === 'loading' || phase === 'streaming'
  const activeDate = asOf ?? marketQuery.data?.as_of ?? contextQuery.data?.as_of
  const reports = historyQuery.data?.reports ?? []

  // 当前日期已完成归档的时段集合 (用于时间轴打勾)
  const completedSlots = useMemo(() => {
    const set = new Set<ReviewSlot>()
    if (!activeDate) return set
    for (const r of reports) {
      if (r.as_of === activeDate) {
        set.add((r.slot ?? 'post_close') as ReviewSlot)
      }
    }
    return set
  }, [reports, activeDate])

  // 切换时段: 若当前非生成中且当前日期该时段已有报告, 自动打开预览; 否则清空视图等待一键生成
  const handleSelectSlot = useCallback((slot: ReviewSlot) => {
    setSlotUserSelected(true)
    setSelectedSlot(slot)
    if (!isGenerating && activeDate) {
      const hit = reports.find(r => r.as_of === activeDate && (r.slot ?? 'post_close') === slot)
      setViewing(hit ?? null)
    }
  }, [isGenerating, activeDate, reports])

  const displayDate = viewing?.as_of ?? marketQuery.data?.as_of ?? asOf ?? '时间未知'
  // 龙虎榜跟随复盘目标日 (历史复盘联动当期榜单); 非 ISO 日期(如"最新")取最近一期
  const dtDate = /^\d{4}-\d{2}-\d{2}$/.test(displayDate ?? '') ? displayDate : undefined
  const [previewSymbol, setPreviewSymbol] = useState<string | null>(null)
  const data = marketQuery.data
  const displayContent = viewing?.content ?? content
  const activeSlotDef = getSlotDef(viewing?.slot ?? (isGenerating ? meta?.slot : undefined) ?? selectedSlot)

  return (
    <>
      <PageHeader
        title="AI 复盘"
        className="max-md:pl-16 max-lg:flex-wrap max-lg:gap-2"
        titleExtra={<Sparkles className="h-4 w-4 text-accent" />}
        subtitle={`${asOf || viewing ? '历史回看 · ' : ''}${displayDate} · ${activeSlotDef.label}${viewing ? '' : data?.emotion ? ` · 情绪 ${data.emotion.label}` : ''}`}
        right={
          <div className="flex flex-wrap items-center gap-1.5">
            <DatePicker
              value={asOf ?? marketQuery.data?.as_of ?? ''}
              onChange={(v) => {
                if (!isReviewGenerating()) resetReview()
                setAsOf(v || undefined)
                setViewing(null)
              }}
              ariaLabel="选择复盘日期"
              placeholder="复盘日期"
              buttonClassName="h-7 text-[11px]"
            />
            {asOf && (
              <button
                type="button"
                onClick={() => { if (!isReviewGenerating()) resetReview(); setAsOf(undefined); setViewing(null) }}
                className="rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground"
                title="回到最新交易日"
              >
                最新
              </button>
            )}
            <button
              onClick={() => { marketQuery.refetch(); contextQuery.refetch() }}
              disabled={marketQuery.isFetching}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground disabled:opacity-50"
              title="刷新市场与上下文数据"
            >
              <RefreshCw className={cn('h-3 w-3', marketQuery.isFetching && 'animate-spin')} />刷新
            </button>
            <button
              onClick={openSchedule}
              className={cn(
                'inline-flex items-center gap-1 rounded-btn border px-2 py-1 text-[11px] transition-colors',
                enabledSlotsCount > 0
                  ? 'border-accent/40 bg-accent/10 text-accent hover:bg-accent/20'
                  : 'border-border bg-elevated text-secondary hover:text-foreground',
              )}
              title={enabledSlotsCount > 0 ? `已开启 ${enabledSlotsCount} 段自动复盘` : '配置多时段自动复盘'}
            >
              <Clock className="h-3 w-3" />
              {enabledSlotsCount > 0 ? `定时 · ${enabledSlotsCount}段` : '定时'}
            </button>
            <Link
              to={activeDate ? `/journal?date=${encodeURIComponent(activeDate)}` : '/journal'}
              className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:border-accent/40 hover:text-accent"
              title="基于当日走势写个人复盘总结"
            >
              <NotebookPen className="h-3 w-3" />写总结
            </Link>
            <button
              onClick={generate}
              disabled={isGenerating}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn px-3.5 py-1.5 text-xs font-medium transition-all',
                isGenerating
                  ? 'border border-accent/40 bg-accent/10 text-accent cursor-not-allowed'
                  : 'bg-accent text-white shadow-sm shadow-accent/25 hover:bg-accent/90 hover:shadow hover:shadow-accent/30',
              )}
            >
              {isGenerating ? (
                <><RefreshCw className="h-3.5 w-3.5 animate-spin" />生成中…</>
              ) : (
                <><Sparkles className="h-3.5 w-3.5" />{getSlotDef(selectedSlot).actionLabel}</>
              )}
            </button>
          </div>
        }
      />

      <div className="min-h-full dark:bg-[radial-gradient(circle_at_15%_-5%,rgba(59,130,246,0.10),transparent_30%),radial-gradient(circle_at_85%_5%,rgba(139,92,246,0.08),transparent_30%)] px-4 py-4 sm:px-6">
        <div className="mx-auto max-w-[1280px] space-y-3">
          {/* ===== 日内五时段导航条 ===== */}
          <SlotTimelineBar
            selectedSlot={selectedSlot}
            recommendedSlot={contextQuery.data?.recommended_slot}
            completedSlots={completedSlots}
            onSelectSlot={handleSelectSlot}
          />

          {marketQuery.isLoading && !data ? (
            <div className="flex h-40 items-center justify-center">
              <div className="flex items-center gap-2 text-sm text-muted">
                <RefreshCw className="h-4 w-4 animate-spin" /> 加载市场数据…
              </div>
            </div>
          ) : !data || !data.as_of ? (
            <div className="flex flex-col items-center justify-center gap-4 rounded-card border border-border bg-surface/80 px-6 py-16">
              <div className="relative">
                <div className="grid h-14 w-14 place-items-center rounded-2xl bg-gradient-to-br from-accent/20 to-purple-500/15 border border-accent/30">
                  <Database className="h-6 w-6 text-accent" strokeWidth={1.8} />
                </div>
              </div>
              <div className="text-center">
                <div className="text-sm font-medium text-foreground">暂无市场数据</div>
                <p className="mt-1 text-xs text-muted">复盘需要日 K 与指数,请先前往「数据」页同步</p>
              </div>
              <Link
                to="/data"
                className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-4 py-2 text-xs font-medium text-white shadow-sm transition-all hover:bg-accent/90 hover:shadow"
              >
                <Database className="h-3.5 w-3.5" />前往数据页同步
                <ChevronRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          ) : (
            <>
              {/* ===== 市场摘要条(轻量上下文,非重复看板)===== */}
              <MarketSummaryBar data={data} />

              {/* ===== 外围走势 · 实时快讯 · 自选联动 上下文栏 ===== */}
              <ReviewContextBar
                context={contextQuery.data}
                loading={contextQuery.isLoading}
                fetching={contextQuery.isFetching}
                includeWatchlist={includeWatchlist}
                watchlistGroupId={watchlistGroupId}
                onToggleWatchlist={setIncludeWatchlist}
                onChangeWatchlistGroup={setWatchlistGroupId}
                onRefresh={() => {
                  setForceCtxRefresh(true)
                  setTimeout(() => { void contextQuery.refetch() }, 0)
                }}
                onOpenStock={setPreviewSymbol}
              />

              {/* ===== 龙虎榜 (fuyao 专有, 资金动向上下文; 复盘日联动) ===== */}
              <DragonTigerCard date={dtDate} onOpenStock={setPreviewSymbol} />

              {/* ===== 关注点输入 ===== */}
              <div className="flex items-center gap-2 rounded-card border border-border bg-surface/80 px-3.5 py-2.5 transition-colors focus-within:border-accent/40">
                <Wand2 className="h-3.5 w-3.5 shrink-0 text-accent" />
                <input
                  value={focus}
                  onChange={(e) => setFocus(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter' && !isGenerating) generate() }}
                  placeholder={`可选:补充${getSlotDef(selectedSlot).short}复盘关注点,如「外围波动传导」「自选标的承接」`}
                  className="flex-1 bg-transparent text-sm text-foreground outline-none placeholder:text-muted/60"
                />
                {focus && (
                  <button onClick={() => setFocus('')} className="text-xs text-muted transition-colors hover:text-foreground">清除</button>
                )}
              </div>

              <ForecastReview reports={reports} refresh={() => void historyQuery.refetch()} />
              {/* ===== 报告 + 历史 双栏(报告为主体)===== */}
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-[1fr_18rem]">
                <ReportPanel
                  phase={phase}
                  content={displayContent}
                  error={error}
                  isGenerating={isGenerating}
                  viewing={viewing}
                  selectedSlot={selectedSlot}
                  activeDate={activeDate}
                  meta={meta}
                  onCopy={copyContent}
                  onDownload={downloadContent}
                  onRegenerate={generate}
                  reportEndRef={reportEndRef}
                />
                <HistoryPanel
                  reports={reports}
                  activeDate={activeDate}
                  loading={historyQuery.isLoading}
                  viewingId={viewing?.id ?? null}
                  generating={isGenerating}
                  onView={viewReport}
                  onBackToGenerating={() => setViewing(null)}
                  onDelete={(id) => deleteMut.mutate(id)}
                />
              </div>
            </>
          )}
        </div>
      </div>

      {/* ===== 定时复盘设置弹窗 (5时段调度) ===== */}
      <AnimatePresence>
        {showSchedule && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
            onClick={() => setShowSchedule(false)}
          >
            <motion.div
              initial={{ scale: 0.96, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              exit={{ scale: 0.96, opacity: 0 }}
              className="flex max-h-[85vh] w-full max-w-lg flex-col rounded-card border border-border bg-surface shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex shrink-0 items-center justify-between border-b border-border/60 px-5 pb-3 pt-4">
                <div className="flex items-center gap-2">
                  <Clock className="h-4 w-4 text-accent" />
                  <h3 className="text-sm font-medium text-foreground">多时段自动复盘</h3>
                </div>
                <button
                  onClick={() => setShowSchedule(false)}
                  className="rounded p-1 text-muted transition-colors hover:bg-elevated hover:text-foreground"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto px-5 py-3">
              <p className="mb-3 text-[11px] leading-relaxed text-muted">
                交易日历生效（自动跳过周末与法定节假日），到点自动结合外围走势、实时快讯与自选股生成各时段复盘并归档。
              </p>

              {/* 五时段开关与时间列表 */}
              <div className="rounded-btn border border-border/60 bg-elevated/35 p-3">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-medium text-foreground">日内与盘后复盘时段</span>
                  <div className="flex items-center gap-2 text-[10px]">
                    <button
                      type="button"
                      onClick={() => setSlotDrafts(prev => prev.map(s => ({ ...s, enabled: true })))}
                      className="text-accent hover:underline"
                    >
                      全开
                    </button>
                    <button
                      type="button"
                      onClick={() => setSlotDrafts(prev => prev.map(s => ({ ...s, enabled: false })))}
                      className="text-muted hover:text-foreground"
                    >
                      全关
                    </button>
                  </div>
                </div>

                <div className="space-y-1.5">
                  {slotDrafts.map((item) => (
                    <div
                      key={item.slot}
                      className="flex items-center justify-between gap-2 rounded-btn border border-border/40 bg-base/50 px-2.5 py-1.5"
                    >
                      <button
                        type="button"
                        role="switch"
                        aria-checked={item.enabled}
                        aria-label={`启用${item.label}`}
                        onClick={() => setSlotDrafts(prev => prev.map(s => (
                          s.slot === item.slot ? { ...s, enabled: !s.enabled } : s
                        )))}
                        className={cn(
                          'relative inline-flex h-4 w-8 shrink-0 items-center rounded-full transition-colors',
                          item.enabled ? 'bg-accent' : 'bg-border',
                        )}
                      >
                        <span className={cn(
                          'inline-block h-3 w-3 transform rounded-full bg-white transition-transform',
                          item.enabled ? 'translate-x-[17px]' : 'translate-x-0.5',
                        )} />
                      </button>

                      <span className="min-w-[5rem] text-xs font-medium text-foreground">{item.label}</span>

                      <div className="ml-auto flex items-center gap-1">
                        <input
                          type="number"
                          min={0}
                          max={23}
                          aria-label={`${item.label}小时`}
                          value={item.hour}
                          onChange={e => {
                            const v = Math.max(0, Math.min(23, Number(e.target.value) || 0))
                            setSlotDrafts(prev => prev.map(s => (s.slot === item.slot ? { ...s, hour: v } : s)))
                          }}
                          className="w-11 rounded-btn border border-border bg-base px-1 py-0.5 text-center font-mono text-xs text-foreground focus:border-accent/50 focus:outline-none"
                        />
                        <span className="text-xs text-muted">:</span>
                        <input
                          type="number"
                          min={0}
                          max={59}
                          aria-label={`${item.label}分钟`}
                          value={item.minute}
                          onChange={e => {
                            const v = Math.max(0, Math.min(59, Number(e.target.value) || 0))
                            setSlotDrafts(prev => prev.map(s => (s.slot === item.slot ? { ...s, minute: v } : s)))
                          }}
                          className="w-11 rounded-btn border border-border bg-base px-1 py-0.5 text-center font-mono text-xs text-foreground focus:border-accent/50 focus:outline-none"
                        />
                      </div>
                    </div>
                  ))}
                </div>

                {/* 定时联动自选分组 */}
                <div className="mt-2.5 flex items-center justify-between gap-2 border-t border-border/50 pt-2">
                  <span className="text-[11px] text-secondary">定时任务默认联动自选分组</span>
                  <select
                    aria-label="定时复盘联动自选分组"
                    value={schedWatchlistGroupId ?? ''}
                    onChange={e => setSchedWatchlistGroupId(e.target.value || null)}
                    className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-foreground outline-none focus:border-accent/50"
                  >
                    <option value="">全部自选</option>
                    <option value="ungrouped">未分组</option>
                    {(contextQuery.data?.watchlist.groups ?? []).map(g => (
                      <option key={g.id} value={g.id}>{g.name}</option>
                    ))}
                  </select>
                </div>
              </div>

              {/* 推送渠道(多选, 独立常驻, 与定时无关, 即时生效) */}
              <div className="mt-3 rounded-btn bg-elevated/40 px-3 py-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs text-foreground">生成后推送完整报告</span>
                  <span className="text-[10px] text-muted/70">{reviewPushChannels.length === 0 ? '未开启' : `${reviewPushChannels.length} 个渠道`}</span>
                </div>
                <div className="mt-2 space-y-1.5">
                  {/* 飞书(可用, 多选) */}
                  <button
                    type="button"
                    disabled={pushMut.isPending}
                    onClick={() => togglePushChannel('feishu')}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-btn border px-2.5 py-1.5 text-left transition-colors disabled:opacity-50',
                      reviewPushChannels.includes('feishu')
                        ? 'border-accent/40 bg-accent/10'
                        : 'border-border/60 bg-base/40 hover:bg-base/60',
                    )}
                  >
                    <span className={cn('flex h-3 w-3 shrink-0 items-center justify-center rounded border', reviewPushChannels.includes('feishu') ? 'border-accent bg-accent text-white' : 'border-border')}>
                      {reviewPushChannels.includes('feishu') && <Check className="h-2.5 w-2.5" />}
                    </span>
                    <span className="text-[11px] text-foreground">飞书</span>
                    <span className="text-[9px] text-muted">群推送 Webhook</span>
                    <span className={cn('ml-auto text-[9px]', feishuConfigured ? 'text-emerald-700 dark:text-emerald-400' : 'text-warning')}>
                      {feishuConfigured ? '已配置' : '未配置'}
                    </span>
                  </button>
                  {/* 企业微信(可用, 多选) */}
                  <button
                    type="button"
                    disabled={pushMut.isPending}
                    onClick={() => togglePushChannel('wecom')}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-btn border px-2.5 py-1.5 text-left transition-colors disabled:opacity-50',
                      reviewPushChannels.includes('wecom')
                        ? 'border-accent/40 bg-accent/10'
                        : 'border-border/60 bg-base/40 hover:bg-base/60',
                    )}
                  >
                    <span className={cn('flex h-3 w-3 shrink-0 items-center justify-center rounded border', reviewPushChannels.includes('wecom') ? 'border-accent bg-accent text-white' : 'border-border')}>
                      {reviewPushChannels.includes('wecom') && <Check className="h-2.5 w-2.5" />}
                    </span>
                    <span className="text-[11px] text-foreground">企业微信</span>
                    <span className="text-[9px] text-muted">群推送 Webhook</span>
                    <span className={cn('ml-auto text-[9px]', wecomConfigured ? 'text-emerald-700 dark:text-emerald-400' : 'text-warning')}>
                      {wecomConfigured ? '已配置' : '未配置'}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={pushMut.isPending}
                    onClick={() => togglePushChannel('custom')}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-btn border px-2.5 py-1.5 text-left transition-colors disabled:opacity-50',
                      reviewPushChannels.includes('custom')
                        ? 'border-accent/40 bg-accent/10'
                        : 'border-border/60 bg-base/40 hover:bg-base/60',
                    )}
                  >
                    <span className={cn('flex h-3 w-3 shrink-0 items-center justify-center rounded border', reviewPushChannels.includes('custom') ? 'border-accent bg-accent text-white' : 'border-border')}>
                      {reviewPushChannels.includes('custom') && <Check className="h-2.5 w-2.5" />}
                    </span>
                    <span className="text-[11px] text-foreground">第三方系统</span>
                    <span className="text-[9px] text-muted">JSON Webhook</span>
                    <span className={cn('ml-auto text-[9px]', customConfigured ? 'text-emerald-700 dark:text-emerald-400' : 'text-warning')}>
                      {customConfigured ? '已配置' : '未配置'}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={pushMut.isPending}
                    onClick={() => togglePushChannel('email')}
                    className={cn(
                      'flex w-full items-center gap-2 rounded-btn border px-2.5 py-1.5 text-left transition-colors disabled:opacity-50',
                      reviewPushChannels.includes('email')
                        ? 'border-accent/40 bg-accent/10'
                        : 'border-border/60 bg-base/40 hover:bg-base/60',
                    )}
                  >
                    <span className={cn('flex h-3 w-3 shrink-0 items-center justify-center rounded border', reviewPushChannels.includes('email') ? 'border-accent bg-accent text-white' : 'border-border')}>
                      {reviewPushChannels.includes('email') && <Check className="h-2.5 w-2.5" />}
                    </span>
                    <span className="text-[11px] text-foreground">邮件</span>
                    <span className="text-[9px] text-muted">SMTP</span>
                    <span className={cn('ml-auto text-[9px]', emailConfigured ? 'text-emerald-700 dark:text-emerald-400' : 'text-warning')}>
                      {emailConfigured ? '已配置' : '未配置'}
                    </span>
                  </button>
                </div>

                {/* 推送触发方式: auto=归档即推 / manual=仅归档不自动外发 */}
                <div className="mt-2 flex items-center justify-between">
                  <span className="text-[11px] text-foreground">推送触发方式</span>
                  <div className="flex items-center gap-0.5 rounded-btn bg-base p-0.5">
                    <button
                      type="button"
                      disabled={pushModeMut.isPending}
                      onClick={() => pushModeMut.mutate('auto')}
                      className={cn(
                        'rounded-btn px-2 py-0.5 text-[10px] transition-colors disabled:opacity-50',
                        reviewPushMode === 'auto' ? 'bg-accent text-white' : 'text-muted hover:text-secondary',
                      )}
                    >
                      自动
                    </button>
                    <button
                      type="button"
                      disabled={pushModeMut.isPending}
                      onClick={() => pushModeMut.mutate('manual')}
                      className={cn(
                        'rounded-btn px-2 py-0.5 text-[10px] transition-colors disabled:opacity-50',
                        reviewPushMode === 'manual' ? 'bg-accent text-white' : 'text-muted hover:text-secondary',
                      )}
                    >
                      手动确认
                    </button>
                  </div>
                </div>

                <p className="mt-1.5 text-[10px] leading-relaxed text-muted/70">
                  {reviewPushMode === 'auto'
                    ? '定时与手动生成的复盘归档后都会自动推送完整报告。'
                    : '复盘仅归档保存，不自动外发。'}
                  复用「设置 → 实时监控」的渠道配置。
                  {(
                    (reviewPushChannels.includes('feishu') && !feishuConfigured)
                    || (reviewPushChannels.includes('wecom') && !wecomConfigured)
                    || (reviewPushChannels.includes('custom') && !customConfigured)
                    || (reviewPushChannels.includes('email') && !emailConfigured)
                  ) && (
                    <Link to="/settings?tab=monitoring&highlight=webhooks" className="ml-1 text-accent hover:underline" onClick={() => setShowSchedule(false)}>
                      前往配置 →
                    </Link>
                  )}
                </p>
              </div>

              {/* 自定义复盘提示词(折叠区, 展开/保存/恢复默认/填入默认模板) */}
              <div className="mt-3 rounded-btn bg-elevated/40 px-3 py-2.5">
                <button
                  type="button"
                  onClick={() => setShowPromptEditor(v => !v)}
                  className="flex w-full items-center justify-between"
                >
                  <span className="flex items-center gap-1.5 text-xs text-foreground">
                    <Wand2 className="h-3.5 w-3.5 text-accent" />
                    自定义复盘提示词
                  </span>
                  <span className="flex items-center gap-1.5">
                    <span className={cn('text-[9px]', promptCustomized ? 'text-accent' : 'text-muted/70')}>
                      {promptCustomized ? '已自定义' : '默认模板'}
                    </span>
                    {showPromptEditor
                      ? <ChevronUp className="h-3.5 w-3.5 text-muted" />
                      : <ChevronDown className="h-3.5 w-3.5 text-muted" />}
                  </span>
                </button>

                {showPromptEditor && (
                  <div className="mt-2.5">
                    <textarea
                      value={promptText}
                      onChange={e => setPromptDraft(e.target.value)}
                      spellCheck={false}
                      placeholder="留空使用内置默认提示词;也可点下方「填入默认模板」后在其基础上修改"
                      className="h-44 w-full resize-y rounded-btn bg-base border border-border p-2.5 font-mono text-[11px] leading-relaxed text-foreground outline-none placeholder:text-muted/60 focus:border-accent/50"
                    />
                    <div className="mt-1.5 flex items-center justify-between">
                      <span className="text-[9px] text-muted/70">
                        {promptText.length.toLocaleString()} / 32,000 字符
                        {promptCustomized && ' · 自定义后不再跟随版本默认模板更新'}
                      </span>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={promptQuery.isLoading || !promptQuery.data}
                          onClick={() => setPromptDraft(promptQuery.data?.default ?? '')}
                          className="rounded-btn bg-base px-2 py-1 text-[10px] text-secondary border border-border/60 transition-colors hover:text-foreground disabled:opacity-50"
                        >
                          填入默认模板
                        </button>
                        <button
                          type="button"
                          disabled={promptMut.isPending || !promptCustomized}
                          onClick={() => promptMut.mutate('')}
                          className="rounded-btn bg-base px-2 py-1 text-[10px] text-secondary border border-border/60 transition-colors hover:text-foreground disabled:opacity-50"
                        >
                          恢复默认
                        </button>
                        <button
                          type="button"
                          disabled={promptMut.isPending || promptQuery.isLoading}
                          onClick={() => promptMut.mutate(promptText)}
                          className="rounded-btn bg-accent px-2.5 py-1 text-[10px] font-medium text-white transition-colors hover:bg-accent/90 disabled:opacity-50"
                        >
                          {promptMut.isPending ? '保存中…' : '保存'}
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              </div>

              {/* 操作区: 取消 + 保存(固定底部, 随时可见) */}
              <div className="flex shrink-0 justify-end gap-2 border-t border-border/60 px-5 py-3">
                <button
                  onClick={() => setShowSchedule(false)}
                  className="rounded-btn bg-elevated px-4 py-1.5 text-xs text-secondary transition-colors hover:text-foreground"
                >
                  取消
                </button>
                <button
                  onClick={() => reviewMut.mutate({ slots: slotDrafts, wlGroupId: schedWatchlistGroupId })}
                  disabled={reviewMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-accent/90 disabled:opacity-50"
                >
                  {reviewMut.isPending ? '保存中…' : '保存'}
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* 个股日 K 详情 (龙虎榜单点击打开) */}
      <StockPreviewDialog
        symbol={previewSymbol}
        triggerInfo={null}
        onClose={() => setPreviewSymbol(null)}
      />
    </>
  )
}

// ================================================================
// 市场摘要条 —— 复盘页的轻量上下文(非重复看板)
// 仅一行:三大指数涨跌 · 情绪分 · 涨停结构 · 成交额
// 详细数据请去 Dashboard 看,这里只给 AI 报告提供背景参照
// ================================================================
// 指数简称映射:全称太长(上证指数/深证成指/创业板指/科创综指)摘要条放不下,统一缩成单字
const INDEX_SHORT: Record<string, string> = {
  '上证指数': '上', '深证成指': '深', '创业板指': '创', '科创综指': '科', '科创50': '科',
}
function indexShort(name?: string | null, symbol?: string): string {
  if (!name) return symbol ?? '—'
  return INDEX_SHORT[name] ?? (name.replace(/指数|成指|A股|综指|50/g, '').slice(0, 2) || name.slice(0, 1))
}

// 批量替换文本中的指数全称为简称(用于历史列表 summary 显示,
// 兼容存量旧报告 —— 它们存盘时 summary 还是全称)。
const _INDEX_FULL_RE = /上证指数|深证成指|创业板指|科创综指|科创50/g
function shortenIndexNames(text: string): string {
  return text.replace(_INDEX_FULL_RE, (m) => INDEX_SHORT[m] ?? m)
}

// 从 summary 的指数段(如「上-2.26%、深-3.44%、创-4.07%、科-2.02%」)
// 解析出 [{name, pctStr, pctNum}],供列表项按涨跌染色渲染。
const _INDEX_PCT_RE = /([上深创科])([+-]?\d+\.\d+%)/g
function parseIndexPcts(indexSegment: string): { name: string; pctStr: string; pctNum: number }[] {
  const out: { name: string; pctStr: string; pctNum: number }[] = []
  for (const m of indexSegment.matchAll(_INDEX_PCT_RE)) {
    out.push({ name: m[1], pctStr: m[2], pctNum: parseFloat(m[2]) })
  }
  return out
}

function MarketSummaryBar({ data }: { data: OverviewMarket }) {
  const score = data.emotion?.score ?? null
  const emoColor = scoreColor(score)
  const indices = (data.indices ?? []).slice(0, 4)

  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-card border border-border bg-surface/80 px-4 py-2.5 [&>*]:shrink-0">
      <span className="text-[11px] text-secondary">行情 {data.as_of ?? '时间未知'}</span>
      {/* 情绪分(带色徽章)—— 复盘的核心定调 */}
      <div className="flex items-center gap-2">
        <span
          className="grid h-8 w-8 shrink-0 place-items-center rounded font-mono text-xs font-bold tabular-nums"
          style={{ color: emoColor, backgroundColor: `${emoColor}1a` }}
        >
          {score ?? '—'}
        </span>
        <div className="leading-tight">
          <div className="text-[11px] font-medium text-foreground">{data.emotion?.label ?? '情绪'}</div>
          <div className="text-[9px] text-secondary">情绪温度</div>
        </div>
      </div>

      <div className="hidden h-7 w-px bg-border sm:block" />

      {/* 四大指数(简称:上深创科)*/}
      <div className="flex max-w-full flex-wrap items-center gap-x-2.5 gap-y-1 [&>*]:shrink-0">
        {indices.map(idx => (
          <div key={idx.symbol} className="flex items-center gap-1">
            <span className="text-[11px] text-secondary">{indexShort(idx.name, idx.symbol)}</span>
            <span className={cn('font-mono text-[11px] font-semibold tabular-nums', priceColorClass(idx.change_pct))}>
              {fmtPctAlready(idx.change_pct, 2, true)}
            </span>
          </div>
        ))}
      </div>

      <div className="hidden h-7 w-px bg-border sm:block" />

      {/* 涨跌结构 */}
      <div className="flex items-center gap-1.5 text-[11px]">
        <span className="text-secondary">涨跌</span>
        <span className="font-mono font-semibold text-bull">{data.breadth?.up ?? 0}</span>
        <span className="text-muted">/</span>
        <span className="font-mono font-semibold text-bear">{data.breadth?.down ?? 0}</span>
      </div>

      {/* 涨停结构 */}
      <div className="flex items-center gap-1.5 text-[11px]">
        <span className="text-secondary">涨停</span>
        <span className="font-mono font-semibold text-bull">{data.limit?.limit_up ?? '—'}</span>
        <span className="text-secondary">封板 {sealRateText(data.limit?.seal_rate)} · {SEAL_LABELS[sealQuality(data.limit)]}</span>
      </div>

      {/* 成交额 */}
      <div className="flex items-center gap-1.5 text-[11px]">
        <span className="text-secondary">成交</span>
        <span className="font-mono font-semibold text-foreground">{fmtBigNum(data.amount?.total)}</span>
      </div>
    </div>
  )
}

// ================================================================
// 报告面板(流式 + 错误 + 历史/完成态)
// ================================================================
function ReportPanel({
  phase, content, error, isGenerating, viewing, selectedSlot, activeDate, meta, onCopy, onDownload, onRegenerate, reportEndRef,
}: {
  phase: ReviewPhase
  content: string
  error: string
  isGenerating: boolean
  viewing: AiReviewReport | null
  selectedSlot: ReviewSlot
  activeDate?: string
  meta: ReviewMeta | null
  onCopy: () => void
  onDownload: () => void
  onRegenerate: () => void
  reportEndRef: React.RefObject<HTMLDivElement>
}) {
  const activeSlotDef = getSlotDef(viewing?.slot ?? meta?.slot ?? selectedSlot)
  if (phase === 'error') {
    return (
      <div className="flex flex-col items-center justify-center gap-3 rounded-card border border-border bg-surface/80 px-6 py-14">
        <div className="grid h-12 w-12 place-items-center rounded-full bg-danger/10">
          <AlertTriangle className="h-5 w-5 text-danger" />
        </div>
        <div className="text-sm font-medium text-foreground">复盘失败</div>
        <div className="max-w-md text-center text-xs text-secondary">{error || '请检查 AI 配置后重试'}</div>
        <button
          onClick={onRegenerate}
          className="mt-1 inline-flex items-center gap-1.5 rounded-btn bg-accent/15 px-3 py-1.5 text-xs text-accent transition-colors hover:bg-accent/20"
        >
          <RefreshCw className="h-3.5 w-3.5" />重新生成
        </button>
      </div>
    )
  }

  if (phase === 'idle' && !content) {
    return (
      <div className="flex min-h-[28rem] flex-col items-center justify-center gap-5 rounded-card border border-border bg-surface/80 px-6 py-16">
        <div className="relative">
          <div className="grid h-20 w-20 place-items-center rounded-2xl bg-gradient-to-br from-accent/20 to-purple-500/15 border border-accent/30">
            <BookOpenCheck className="h-9 w-9 text-accent" strokeWidth={1.8} />
          </div>
          <Sparkles className="absolute -right-1 -top-1 h-5 w-5 text-accent" />
        </div>
        <div className="text-center">
          <div className="text-[16px] leading-6 font-semibold text-foreground">
            AI 复盘 · {activeSlotDef.defaultTime} {activeSlotDef.label}
          </div>
          <p className="mx-auto mt-2 max-w-sm text-xs leading-relaxed text-secondary">
            结合大盘结构、外围走势、实时财经快讯与自选股联动，一键输出当前时段的结构化复盘报告。
          </p>
        </div>
        {/* 当前时段报告核心模块预览 */}
        <div className="mt-2 grid w-full max-w-md grid-cols-2 gap-2 sm:grid-cols-4">
          {activeSlotDef.previewSections.map((s) => (
            <div key={s.label} className="flex flex-col items-center gap-1 rounded-btn bg-elevated/40 px-2 py-2">
              <span className="text-[16px] leading-6">{s.icon}</span>
              <span className="text-[10px] text-secondary">{s.label}</span>
            </div>
          ))}
        </div>
        <div className="mt-2 flex items-center gap-1.5 text-[11px] text-muted">
          <Sparkles className="h-3 w-3 text-accent" />
          点击右上角「{activeSlotDef.actionLabel}」开始
        </div>
      </div>
    )
  }

  // 仅当显示生成内容(非查看历史)且正在生成时,才显示流式光标
  const showCursor = isGenerating && !viewing
  // 查看历史时(即使后台在生成)也能复制/下载该历史报告
  const showActions = !!content && (!isGenerating || !!viewing)
  const showViewingTag = !!viewing
  const isLoading = phase === 'loading' && !content
  const showMetaPills = !viewing && meta && (meta.global_count != null || meta.news_count != null || meta.watchlist_count != null)

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      className="overflow-hidden rounded-card border border-border bg-surface/80"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-gradient-to-r from-accent/5 to-transparent px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          {isGenerating ? <RefreshCw className="h-3.5 w-3.5 animate-spin text-accent" /> : <BookOpenCheck className="h-3.5 w-3.5 text-accent" />}
          <span className="text-xs font-medium text-foreground">
            {showViewingTag ? `历史复盘 · ${viewing!.as_of}` : isGenerating ? `AI 正在${activeSlotDef.short}复盘…` : '复盘报告'}
          </span>
          <span className={cn('rounded border px-1.5 py-px text-[10px] leading-tight', SLOT_BADGE_CLS[activeSlotDef.id])}>
            {activeSlotDef.defaultTime} {activeSlotDef.short}
          </span>
          {(viewing || meta) && (
            <span className="text-[10px] text-secondary">
              {viewing ? '' : `${meta?.as_of ?? '时间未知'} · `}生成时封板{SEAL_LABELS[(viewing ? viewing.seal_quality : meta?.seal_quality) ?? 'unknown']}
            </span>
          )}
          {showMetaPills && (
            <span className="hidden text-[10px] text-muted sm:inline">
              外围 {meta.global_count ?? 0} · 快讯 {meta.news_count ?? 0} · 自选 {meta.watchlist_count ?? 0}
            </span>
          )}
        </div>
        {showActions && (
          <div className="flex items-center gap-1">
            <Link
              to={(viewing?.as_of ?? activeDate) ? `/journal?date=${encodeURIComponent(viewing?.as_of ?? activeDate ?? '')}` : '/journal'}
              className="inline-flex items-center gap-1 rounded-btn border border-accent/30 bg-accent/10 px-2 py-1 text-[11px] text-accent transition-colors hover:bg-accent/20"
              title="基于本报告写今日个人总结"
            >
              <NotebookPen className="h-3 w-3" />基于此写总结
            </Link>
            <button onClick={onCopy} className="inline-flex items-center gap-1 rounded-btn bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground hover:bg-elevated/70" title="复制全文">
              <Copy className="h-3 w-3" />复制
            </button>
            <button onClick={onDownload} className="inline-flex items-center gap-1 rounded-btn bg-elevated px-2 py-1 text-[11px] text-secondary transition-colors hover:text-foreground hover:bg-elevated/70" title="下载为 Markdown">
              <Download className="h-3 w-3" />下载
            </button>
          </div>
        )}
      </div>
      <div className="max-h-[calc(100vh-22rem)] overflow-y-auto px-5 py-4">
        {isLoading ? (
          <div className="flex flex-col items-center justify-center gap-3 py-16">
            <div className="relative">
              <div className="grid h-11 w-11 place-items-center rounded-full bg-gradient-to-br from-accent/20 to-purple-500/15 border border-accent/30">
                <Sparkles className="h-5 w-5 animate-pulse text-accent" />
              </div>
              <RefreshCw className="absolute -inset-1 h-13 w-13 animate-spin text-accent/30" style={{ animationDuration: '3s' }} />
            </div>
            <div className="text-sm text-foreground">AI 正在撰写{activeSlotDef.label}报告…</div>
            <div className="text-xs text-secondary">融合外围走势 · 实时快讯 · 盘面结构 · 自选股联动</div>
            <button
              type="button"
              onClick={cancelReviewGeneration}
              className="mt-1 inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs text-secondary transition-colors hover:bg-elevated hover:text-foreground"
            >
              <X className="h-3 w-3" />
              取消生成
            </button>
          </div>
        ) : (
          <div className="prose prose-invert max-w-none">
            <MarkdownRenderer content={content} />
            {showCursor && (
              <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-accent align-middle" />
            )}
          </div>
        )}
        <div ref={reportEndRef} />
      </div>
    </motion.div>
  )
}

// ================================================================
// 历史面板
// ================================================================
function HistoryPanel({
  reports, activeDate, loading, viewingId, generating, onView, onBackToGenerating, onDelete,
}: {
  reports: AiReviewReport[]
  activeDate?: string
  loading: boolean
  viewingId: string | null
  generating: boolean
  onView: (r: AiReviewReport) => void
  onBackToGenerating: () => void
  onDelete: (id: string) => void
}) {
  const [onlyActiveDate, setOnlyActiveDate] = useState(false)
  const visibleReports = useMemo(
    () => (onlyActiveDate && activeDate ? reports.filter(r => r.as_of === activeDate) : reports),
    [onlyActiveDate, activeDate, reports],
  )
  const empty = !generating && visibleReports.length === 0
  return (
    <div className="overflow-hidden rounded-card border border-border bg-surface/80">
      <div className="flex items-center justify-between border-b border-border bg-gradient-to-r from-accent/5 to-transparent px-3 py-2.5">
        <div className="flex items-center gap-1.5">
          <History className="h-3.5 w-3.5 text-accent" />
          <span className="text-xs font-medium text-foreground">历史复盘</span>
          <span className="font-mono text-[10px] text-muted">({visibleReports.length})</span>
        </div>
        {activeDate && (
          <div className="flex items-center gap-0.5 rounded-btn bg-base/70 p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => setOnlyActiveDate(false)}
              className={cn('rounded px-1.5 py-0.5 transition-colors', !onlyActiveDate ? 'bg-accent text-white' : 'text-muted hover:text-foreground')}
            >
              全部
            </button>
            <button
              type="button"
              onClick={() => setOnlyActiveDate(true)}
              className={cn('rounded px-1.5 py-0.5 transition-colors', onlyActiveDate ? 'bg-accent text-white' : 'text-muted hover:text-foreground')}
            >
              当日
            </button>
          </div>
        )}
      </div>
      <div className="max-h-[calc(100vh-26rem)] overflow-y-auto p-2">
        {loading ? (
          <div className="grid h-20 place-items-center"><RefreshCw className="h-4 w-4 animate-spin text-muted" /></div>
        ) : empty ? (
          <div className="flex flex-col items-center justify-center gap-2 px-3 py-10 text-center">
            <History className="h-7 w-7 text-muted/40" strokeWidth={1.5} />
            <div className="text-[11px] text-muted">{onlyActiveDate ? '当日暂无归档' : '暂无历史复盘'}</div>
            <div className="text-[10px] text-muted/60">生成完成后自动归档</div>
          </div>
        ) : (
          <div className="space-y-1">
            {/* 生成中占位项:列表顶部,点击回到正在生成的流式内容 */}
            {generating && (
              <div
                className={cn(
                  'flex items-center gap-2 rounded px-2 py-2 cursor-pointer transition-colors',
                  viewingId === null ? 'bg-accent/10 ring-1 ring-accent/20' : 'hover:bg-elevated/60',
                )}
                onClick={onBackToGenerating}
              >
                <div className="grid h-8 w-8 shrink-0 place-items-center rounded bg-accent/15">
                  <RefreshCw className="h-3.5 w-3.5 animate-spin text-accent" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[11px] font-medium text-accent">生成中…</div>
                  <div className="mt-0.5 truncate text-[10px] text-secondary">AI 正在复盘当前时段</div>
                </div>
              </div>
            )}
            {visibleReports.map((r) => {
              const color = scoreColor(r.emotion_score)
              const slotDef = getSlotDef(r.slot)
              return (
                <div
                  key={r.id}
                  className={cn(
                    'group flex items-center gap-2 rounded px-2 py-2 cursor-pointer transition-colors',
                    viewingId === r.id ? 'bg-accent/10 ring-1 ring-accent/20' : 'hover:bg-elevated/60',
                  )}
                  onClick={() => onView(r)}
                >
                  <div
                    className="grid h-8 w-8 shrink-0 place-items-center rounded font-mono text-[10px] font-bold tabular-nums"
                    style={{ color, backgroundColor: `${color}1a` }}
                  >
                    {r.emotion_score ?? '—'}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className={cn('shrink-0 rounded border px-1 py-px text-[9px] leading-tight', SLOT_BADGE_CLS[slotDef.id])}>
                        {slotDef.short}
                      </span>
                      <span className="truncate text-[11px] font-medium text-foreground">{r.emotion_label ?? '—'}</span>
                      <span className="ml-auto font-mono text-[10px] text-secondary">{r.as_of}</span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                      {r.summary
                        ? (() => {
                            const pcts = parseIndexPcts(shortenIndexNames(r.summary).split('|')[0])
                            if (pcts.length === 0) {
                              return <span className="truncate text-[10px] text-secondary">{r.content.slice(0, 40)}</span>
                            }
                            return pcts.map((p) => (
                              <span key={p.name} className="inline-flex items-center gap-0.5 text-[10px]">
                                <span className="text-secondary">{p.name}</span>
                                <span className={cn('font-mono font-medium tabular-nums', priceColorClass(p.pctNum))}>{p.pctStr}</span>
                              </span>
                            ))
                          })()
                        : <span className="truncate text-[10px] text-secondary">{r.content.slice(0, 40)}</span>}
                    </div>
                    {r.created_at && (
                      <div className="mt-0.5 font-mono text-[9px] text-muted">{fmtArchivedAt(r.created_at)}</div>
                    )}
                  </div>
                  <button
                    onClick={(e) => { e.stopPropagation(); onDelete(r.id) }}
                    className="shrink-0 p-1 text-muted opacity-0 transition-all hover:text-bear group-hover:opacity-100"
                    title="删除"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}

// ================================================================
// 龙虎榜卡片 (fuyao 专有) —— 资金动向上下文, 市场摘要条之下
// 视觉对齐 MarketSummaryBar: 8x8 徽章 + rounded-card + surface 底。
// 收起态: 奖杯徽章头部 + 净买/机构 Top3 排名药丸;
// 展开态: 分段式三榜 tab, 股票表净买额带比例条, 游资席位带奖牌。
// 状态: 当日未发布自动显示上一期 (fallback_prev); fuyao 未配置降级提示。
// ================================================================
type _DtTabKey = 'all' | 'org' | 'hot_money'
const _DT_TABS: { key: _DtTabKey; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'org', label: '机构' },
  { key: 'hot_money', label: '游资' },
]

function _dtSorted(items: DragonTigerStockItem[], key: 'net_value' | 'org_net_value', asc = false): DragonTigerStockItem[] {
  const s = [...items].sort((a, b) => (b[key] ?? -Infinity) - (a[key] ?? -Infinity))
  return asc ? s.reverse() : s
}

/** 榜单标的代码: 后端已归一非空, 此处兜底旧缓存/异常数据源的 null thscode。 */
function _dtCode(i: DragonTigerStockItem): string {
  const code = i.thscode
  if (typeof code === 'string' && code.trim()) return code
  return i.ticker ?? ''
}

/** 榜单标的展示名: 名称优先, 无名称时退代码/ticker。 */
function _dtLabel(i: DragonTigerStockItem): string {
  return i.name ?? (_dtCode(i) || '—')
}

/** 排名序号色: 前三用暖色系奖牌感, 其余弱化 */
function _rankCls(idx: number): string {
  if (idx === 0) return 'bg-amber-500/20 text-amber-700 dark:text-amber-400'
  if (idx === 1) return 'bg-zinc-400/20 text-zinc-700 dark:text-zinc-300'
  if (idx === 2) return 'bg-orange-700/15 text-orange-700 dark:text-orange-400/90'
  return 'bg-elevated text-muted/70'
}

function _DtPill({ item, idx, value, onOpenStock }: {
  item: DragonTigerStockItem
  idx: number
  value: number | null | undefined
  onOpenStock: (s: string) => void
}) {
  const code = _dtCode(item)
  const label = _dtLabel(item)
  return (
    <button
      type="button"
      onClick={() => code && onOpenStock(code)}
      className="group inline-flex items-center gap-1.5 rounded-full border border-border/60 bg-elevated/40 py-0.5 pl-0.5 pr-2.5 transition-all hover:border-accent/40 hover:bg-elevated/70"
      title={`查看 ${label} · 净买 ${fmtVolume(value ?? null)}`}
    >
      <span className={cn('grid h-[18px] w-[18px] min-w-[18px] place-items-center rounded-full font-mono text-[9px] font-bold leading-none', _rankCls(idx))}>
        {idx + 1}
      </span>
      <span className="text-[11px] text-foreground/90 transition-colors group-hover:text-accent">
        {label}
      </span>
      {(() => { const b = boardTag(code); return b && (
        <span className={`inline-flex items-center rounded border px-1 text-[8px] font-bold leading-tight ${b.color}`}>
          {b.label}
        </span>
      ) })()}
      <span className={cn('font-mono text-[10px] tabular-nums', priceColorClass(value ?? null))}>
        {fmtVolume(value ?? null)}
      </span>
    </button>
  )
}

function _DtSummaryRow({ label, items, pick, onOpenStock }: {
  label?: string
  items: DragonTigerStockItem[]
  pick: (i: DragonTigerStockItem) => number | null | undefined
  onOpenStock: (s: string) => void
}) {
  if (!items.length) return null
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
      {/* 固定宽度标签槽: 无标签行(净卖)也占位, 保证四行药丸左缘对齐 */}
      <span className="flex w-16 shrink-0">
        {label && (
          <span className="rounded-full bg-base/70 px-2 py-0.5 text-[9px] font-medium tracking-wide text-muted">
            {label}
          </span>
        )}
      </span>
      {items.map((i, idx) => (
        <_DtPill key={`${_dtCode(i)}-${idx}`} item={i} idx={idx} value={pick(i)} onOpenStock={onOpenStock} />
      ))}
    </div>
  )
}

/** 可排序列 key — 与 DragonTigerStockItem 数值字段对应 */
type _DtSortKey = 'change' | 'net_value' | 'net_rate' | 'org_net_value' | 'buy_value' | 'sell_value'

/** 排序表头: 点击切换列/方向, 箭头指示当前排序 (hover 才显隐未激活箭头) */
function _DtTh({ label, sortKey, sort, onSort, className }: {
  label: string
  sortKey: _DtSortKey
  sort: { key: _DtSortKey; desc: boolean }
  onSort: (k: _DtSortKey) => void
  className?: string
}) {
  const active = sort.key === sortKey
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className={cn('inline-flex items-center gap-0.5 transition-colors hover:text-foreground', active && 'text-foreground', className)}
    >
      {label}
      {active ? (
        sort.desc
          ? <ChevronDown className="h-2.5 w-2.5 opacity-80" />
          : <ChevronUp className="h-2.5 w-2.5 opacity-80" />
      ) : (
        <ChevronDown className="h-2.5 w-2.5 opacity-0 transition-opacity group-hover:opacity-40" />
      )}
    </button>
  )
}

function _DtStockTable({ items, tab, onOpenStock }: {
  items: DragonTigerStockItem[]
  tab: _DtTabKey
  onOpenStock: (s: string) => void
}) {
  const isOrg = tab === 'org'
  const [sort, setSort] = useState<{ key: _DtSortKey; desc: boolean }>({ key: isOrg ? 'org_net_value' : 'net_value', desc: true })
  const onSort = (k: _DtSortKey) =>
    setSort(s => (s.key === k ? { key: k, desc: !s.desc } : { key: k, desc: true }))
  const sorted = [...items].sort((a, b) => {
    const av = a[sort.key] ?? null
    const bv = b[sort.key] ?? null
    if (av == null && bv == null) return 0
    if (av == null) return 1 // 空值恒垫底, 不随方向翻转
    if (bv == null) return -1
    return (av - bv) * (sort.desc ? -1 : 1)
  })
  const maxAbs = Math.max(1e-12, ...items.map(i => Math.abs(i.net_value ?? 0)))
  const minWidth = isOrg ? 'min-w-[710px]' : 'min-w-[620px]'
  return (
    <div className="table-scroll rounded-btn border border-border/60">
      {/* 表头 */}
      <div className={cn(
        'table-sticky-header group flex items-center gap-2 px-2.5 py-1.5 text-[9px] font-medium uppercase tracking-wider text-muted/70',
        minWidth,
      )}>
        <span className="w-5 shrink-0 text-center">#</span>
        <span className="w-14 shrink-0"><_DtTh label="涨跌幅" sortKey="change" sort={sort} onSort={onSort} /></span>
        <span className="min-w-0 flex-1">股票</span>
        <span className="w-24 shrink-0"><_DtTh label="净买额" sortKey="net_value" sort={sort} onSort={onSort} className="w-full justify-end" /></span>
        <span className="w-14 shrink-0"><_DtTh label="占比" sortKey="net_rate" sort={sort} onSort={onSort} className="w-full justify-end" /></span>
        {isOrg && <span className="w-20 shrink-0"><_DtTh label="机构净买" sortKey="org_net_value" sort={sort} onSort={onSort} className="w-full justify-end" /></span>}
        <span className="w-20 shrink-0"><_DtTh label="买入额" sortKey="buy_value" sort={sort} onSort={onSort} className="w-full justify-end" /></span>
        <span className="w-20 shrink-0"><_DtTh label="卖出额" sortKey="sell_value" sort={sort} onSort={onSort} className="w-full justify-end" /></span>
        <span className="w-11 shrink-0 text-right">榜期</span>
      </div>
      {sorted.map((i, idx) => {
        const barPct = Math.max(2, Math.min(100, (Math.abs(i.net_value ?? 0) / maxAbs) * 100))
        const positive = (i.net_value ?? 0) >= 0
        const code = _dtCode(i)
        const label = _dtLabel(i)
        return (
          <button
            key={`${code}-${i.range_days ?? 1}`}
            type="button"
            onClick={() => code && onOpenStock(code)}
            className={cn('flex w-full items-center gap-2 border-t border-border/30 px-2.5 py-2 text-left text-[11px] transition-colors hover:bg-accent/[0.05]', minWidth)}
            title={`查看 ${label} 详情`}
          >
            <span className={cn('w-5 shrink-0 text-center font-mono text-[9px] tabular-nums', idx < 3 ? 'text-amber-700 dark:text-amber-400/90' : 'text-muted/50')}>
              {idx + 1}
            </span>
            <span className={cn('w-14 shrink-0 font-mono tabular-nums', priceColorClass(i.change ?? null))}>
              {fmtPct(i.change ?? null, 1)}
            </span>
            <span className="min-w-0 flex-1">
              <span className="text-foreground">{label}</span>
              <span className="ml-1.5 font-mono text-[9px] text-muted">{i.ticker ?? code}</span>
              {(() => { const b = boardTag(code); return b && (
                <span className={`ml-1 inline-flex items-center rounded border px-1 text-[8px] font-bold leading-tight ${b.color}`}>
                  {b.label}
                </span>
              ) })()}
              {i.hot_rank != null && i.hot_rank > 0 && i.hot_rank <= 99 && (
                <span
                  className={cn(
                    'ml-1.5 inline-flex items-center rounded px-1 text-[8px] font-medium leading-tight',
                    i.hot_rank <= 10
                      ? 'border border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400'
                      : 'border border-border bg-elevated/50 text-muted/80',
                  )}
                  title={`同花顺人气第 ${i.hot_rank} 名`}
                >
                  人气{i.hot_rank}
                </span>
              )}
            </span>
            {/* 净买额: 比例条 + 数值 (红买绿卖, 长度=绝对值占榜首比例) */}
            <span className="relative w-24 shrink-0">
              <span
                aria-hidden
                className={cn(
                  'absolute inset-y-[3px] right-0 rounded-[3px]',
                  positive ? 'bg-bull/10' : 'bg-bear/10',
                )}
                style={{ width: `${barPct}%` }}
              />
              <span className={cn('relative block text-right font-mono tabular-nums', priceColorClass(i.net_value ?? null))}>
                {fmtVolume(i.net_value ?? null)}
              </span>
            </span>
            <span className="w-14 shrink-0 text-right font-mono tabular-nums text-secondary">
              {i.net_rate == null ? '—' : `${(i.net_rate * 100).toFixed(1)}%`}
            </span>
            {isOrg && (
              <span className={cn('w-20 shrink-0 text-right font-mono tabular-nums', priceColorClass(i.org_net_value ?? null))}>
                {fmtVolume(i.org_net_value ?? null)}
              </span>
            )}
            <span className="w-20 shrink-0 text-right font-mono tabular-nums text-muted">{fmtVolume(i.buy_value ?? null)}</span>
            <span className="w-20 shrink-0 text-right font-mono tabular-nums text-muted">{fmtVolume(i.sell_value ?? null)}</span>
            <span className="w-11 shrink-0 text-right">
              <span className={cn(
                'inline-flex rounded px-1 text-[8px] leading-tight',
                i.range_days === 3
                  ? 'border border-sky-500/25 bg-sky-500/10 text-sky-700 dark:text-sky-400/90'
                  : 'border border-border/60 bg-elevated/50 text-muted/80',
              )}>
                {i.range_days === 3 ? '3日' : '当日'}
              </span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

type _SeatDirFilter = 'all' | 'net_buy' | 'net_sell' | 'big'
type _SeatTypeFilter = 'all' | 'hot_money' | 'northbound'
type _SeatSortBy = 'buying' | 'abs_buying' | 'stock_count'

function _DtSeatList({ seats, onOpenStock }: {
  seats: { name?: string | null; buying?: number | null; rows?: DragonTigerStockItem[] | null }[]
  onOpenStock: (s: string) => void
}) {
  const [query, setQuery] = useState('')
  const [dirFilter, setDirFilter] = useState<_SeatDirFilter>('all')
  const [seatType, setSeatType] = useState<_SeatTypeFilter>('all')
  const [sortBy, setSortBy] = useState<_SeatSortBy>('buying')

  const q = query.trim().toLowerCase()
  const isFiltered = Boolean(q || dirFilter !== 'all' || seatType !== 'all' || sortBy !== 'buying')

  const filtered = useMemo(() => {
    const out = seats.filter((s) => {
      const name = String(s.name ?? '')
      const buying = s.buying ?? 0
      if (dirFilter === 'net_buy' && buying <= 0) return false
      if (dirFilter === 'net_sell' && buying >= 0) return false
      if (dirFilter === 'big' && Math.abs(buying) < 1e8) return false

      const isNorthbound = /股通/.test(name)
      const isOrg = /机构专用/.test(name)
      if (seatType === 'northbound' && !isNorthbound) return false
      if (seatType === 'hot_money' && (isNorthbound || isOrg)) return false

      if (q) {
        const seatMatch = name.toLowerCase().includes(q)
        const stockMatch = (s.rows ?? []).some((r) => {
          const lbl = _dtLabel(r).toLowerCase()
          const ticker = String(r.ticker ?? '').toLowerCase()
          const code = String(r.thscode ?? '').toLowerCase()
          return lbl.includes(q) || ticker.includes(q) || code.includes(q)
        })
        if (!seatMatch && !stockMatch) return false
      }
      return true
    })

    if (sortBy === 'abs_buying') {
      out.sort((a, b) => Math.abs(b.buying ?? 0) - Math.abs(a.buying ?? 0))
    } else if (sortBy === 'stock_count') {
      out.sort((a, b) => (b.rows?.length ?? 0) - (a.rows?.length ?? 0) || (b.buying ?? 0) - (a.buying ?? 0))
    }
    return out
  }, [seats, q, dirFilter, seatType, sortBy])

  const resetFilters = () => {
    setQuery('')
    setDirFilter('all')
    setSeatType('all')
    setSortBy('buying')
  }

  if (!seats.length) {
    return <p className="py-4 text-center text-[11px] text-muted">本期无游资上榜数据</p>
  }

  return (
    <div className="space-y-2.5">
      {/* 筛选与排序工具条 */}
      <div className="flex flex-wrap items-center gap-2 rounded-btn border border-border/60 bg-elevated/35 px-2.5 py-2">
        <div className="relative min-w-[190px] flex-1 sm:max-w-[260px]">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-muted" />
          <input
            type="text"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="筛选营业部 / 股票 / 代码…"
            aria-label="筛选游资营业部或上榜股票"
            className="w-full rounded border border-border/70 bg-surface py-1 pl-7 pr-6 text-[11px] text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted hover:text-foreground"
              aria-label="清空游资搜索"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1">
          {([
            { key: 'all', label: '全部方向' },
            { key: 'net_buy', label: '净买入' },
            { key: 'net_sell', label: '净卖出' },
            { key: 'big', label: '≥1亿' },
          ] as const).map(opt => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setDirFilter(opt.key)}
              className={cn(
                'rounded border px-2 py-0.5 text-[10px] transition-colors',
                dirFilter === opt.key
                  ? 'border-accent/50 bg-accent/15 font-medium text-accent'
                  : 'border-border/70 bg-surface/60 text-secondary hover:text-foreground',
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1">
          {([
            { key: 'all', label: '全部席位' },
            { key: 'hot_money', label: '营业部游资' },
            { key: 'northbound', label: '沪深股通' },
          ] as const).map(opt => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setSeatType(opt.key)}
              className={cn(
                'rounded border px-2 py-0.5 text-[10px] transition-colors',
                seatType === opt.key
                  ? 'border-accent/50 bg-accent/15 font-medium text-accent'
                  : 'border-border/70 bg-surface/60 text-secondary hover:text-foreground',
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="ml-auto flex items-center gap-2 text-[10px] text-secondary">
          <select
            value={sortBy}
            onChange={e => setSortBy(e.target.value as _SeatSortBy)}
            aria-label="游资席位排序"
            className="rounded border border-border/70 bg-surface px-1.5 py-0.5 text-[10px] text-foreground focus:border-accent focus:outline-none"
          >
            <option value="buying">按净买降序</option>
            <option value="abs_buying">按体量降序</option>
            <option value="stock_count">按上榜股数</option>
          </select>
          <span className="font-mono text-muted">
            {filtered.length}/{seats.length} 家
          </span>
          {isFiltered && (
            <button
              type="button"
              onClick={resetFilters}
              className="text-accent hover:underline"
            >
              重置
            </button>
          )}
        </div>
      </div>

      {/* 固定高度可滚动列表 */}
      {filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-btn border border-dashed border-border/70 py-8 text-xs text-muted">
          <span>未找到符合当前筛选条件的游资席位</span>
          <button
            type="button"
            onClick={resetFilters}
            className="rounded border border-border bg-elevated px-2.5 py-1 text-[11px] text-accent hover:border-accent/40"
          >
            清空筛选
          </button>
        </div>
      ) : (
        <div
          data-testid="hot-money-scroll"
          className="max-h-[30rem] space-y-1.5 overflow-y-auto pr-1"
        >
          {filtered.map((s, idx) => (
            <div
              key={`${s.name}-${idx}`}
              className="flex items-start gap-2.5 rounded-btn border border-border/50 bg-elevated/30 px-2.5 py-2 transition-colors hover:border-accent/25"
            >
              <span className={cn('grid h-5 w-5 shrink-0 place-items-center rounded-full font-mono text-[9px] font-bold leading-none', _rankCls(idx))}>
                {idx + 1}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
                  <span className="text-[11px] font-medium text-foreground" title={s.name ?? ''}>{s.name ?? '—'}</span>
                  <span className={cn('font-mono text-[10px] tabular-nums', priceColorClass(s.buying ?? null))}>
                    {fmtVolume(s.buying ?? null)}
                  </span>
                  <span className="text-[10px] text-muted">{s.rows?.length ?? 0} 只</span>
                </div>
                <div className="mt-1 flex min-w-0 flex-wrap items-center gap-1.5">
                  {(s.rows ?? []).map((r, ri) => {
                    const code = _dtCode(r)
                    const label = _dtLabel(r)
                    const hit = Boolean(q && (
                      label.toLowerCase().includes(q)
                      || String(r.ticker ?? '').toLowerCase().includes(q)
                      || code.toLowerCase().includes(q)
                    ))
                    return (
                    <button
                      key={`${s.name}-${code}-${ri}`}
                      type="button"
                      onClick={() => code && onOpenStock(code)}
                      className={cn(
                        'inline-flex items-baseline gap-1.5 rounded-full border px-2 py-0.5 text-[10px] transition-all',
                        hit
                          ? 'border-accent/60 bg-accent/15 text-accent'
                          : 'border-border/60 bg-surface/60 hover:border-accent/40 hover:text-accent',
                      )}
                      title={`查看 ${label} 详情`}
                    >
                      <span>{label}</span>
                      {(() => { const b = boardTag(code); return b && (
                        <span className={`inline-flex items-center self-center rounded border px-1 text-[8px] font-bold leading-tight ${b.color}`}>
                          {b.label}
                        </span>
                      ) })()}
                      {r.range_days === 3 && (
                        <span className="rounded bg-sky-500/15 px-1 text-[8px] text-sky-700 dark:text-sky-400">3日</span>
                      )}
                      <span className={cn('font-mono text-[9px] tabular-nums', priceColorClass(r.hot_money_item_net_value ?? r.net_value ?? null))}>
                        {fmtVolume(r.hot_money_item_net_value ?? r.net_value ?? null)}
                      </span>
                    </button>
                    )
                  })}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** 追高风险阈值: 60日回测高开≥5%子集当日开盘买 -1.97% (温和高开才是名单 alpha 来源) */

export function DragonTigerCard({ date, onOpenStock }: {
  date?: string
  onOpenStock: (symbol: string) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const [tab, setTab] = useState<_DtTabKey>('all')
  const q = useQuery({
    queryKey: ['dragon-tiger', date ?? 'latest'],
    queryFn: () => api.dragonTiger(date),
    staleTime: 5 * 60_000,
    retry: 1,
  })
  const d = q.data

  if (q.isLoading) {
    return (
      <div className="flex items-center gap-3 rounded-card border border-border bg-surface/80 px-4 py-3">
        <span className="grid h-8 w-8 shrink-0 animate-pulse place-items-center rounded bg-elevated">
          <Trophy className="h-4 w-4 text-muted/50" />
        </span>
        <div className="flex items-center gap-2">
          <span className="h-3 w-14 animate-pulse rounded-full bg-elevated/80" />
          <span className="h-3 w-24 animate-pulse rounded-full bg-elevated/60" />
          <span className="h-3 w-20 animate-pulse rounded-full bg-elevated/40" />
        </div>
      </div>
    )
  }

  // fuyao 未配置: 显式降级提示 (不用死区块, 给配置入口)
  if (d?.state === 'source_unavailable') {
    return (
      <div className="flex items-center gap-3 rounded-card border border-dashed border-border bg-surface/50 px-4 py-3">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded bg-elevated/60">
          <Trophy className="h-4 w-4 text-muted/50" />
        </span>
        <span className="text-[11px] text-muted">龙虎榜需要 fuyao 数据源 (同花顺特色数据)</span>
        <Link to="/settings?tab=data-sources" className="ml-auto inline-flex items-center gap-0.5 text-[10px] text-accent hover:underline">
          前往配置 <ChevronRight className="h-3 w-3" />
        </Link>
      </div>
    )
  }

  // 拉取失败: 轻提示 + 重试 (不占复盘页视觉重量)
  if (!d || d.state === 'no_data') {
    return (
      <div className="flex items-center gap-3 rounded-card border border-border bg-surface/50 px-4 py-3">
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded bg-elevated/60">
          <Trophy className="h-4 w-4 text-muted/50" />
        </span>
        <span className="text-[11px] text-muted">龙虎榜暂不可用{d?.message ? ` (${d.message.slice(0, 40)})` : ''}</span>
        <button onClick={() => q.refetch()} className="ml-auto text-[10px] text-accent hover:underline">重试</button>
      </div>
    )
  }

  const allItems = d.all?.stock_items ?? []
  const orgItems = d.org?.stock_items ?? []
  const seats = d.hot_money?.hot_money_items ?? []
  const topBuy = _dtSorted(allItems.filter(i => (i.net_value ?? 0) > 0), 'net_value').slice(0, 5)
  const topOrg = _dtSorted(orgItems, 'org_net_value').slice(0, 5)
  const topSell = _dtSorted(allItems.filter(i => (i.net_value ?? 0) < 0), 'net_value', true).slice(0, 5)
  const botOrg = _dtSorted(orgItems.filter(i => (i.org_net_value ?? 0) < 0), 'org_net_value', true).slice(0, 5)
  const isFallback = d.state === 'fallback_prev'

  return (
    <div className="rounded-card border border-border bg-surface/80">
      {/* 头部: 奖杯徽章 + 概要, 常驻可点击展开 */}
      <button
        type="button"
        onClick={() => setExpanded(v => !v)}
        className="group flex w-full items-center gap-3 px-4 py-3 text-left"
      >
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded bg-amber-500/15 text-amber-600 dark:text-amber-400 ring-1 ring-amber-500/20">
          <Trophy className={cn('h-4 w-4 transition-transform group-hover:scale-110', expanded && 'scale-110')} />
        </span>
        <span className="leading-tight">
          <span className="flex items-center gap-2">
            <span className="text-[13px] font-semibold text-foreground">龙虎榜</span>
            {isFallback && (
              <span
                className="rounded border border-warning/30 bg-warning/10 px-1.5 py-px text-[9px] leading-tight text-warning"
                title="当日榜单未发布(约17:00后), 已自动显示上一期"
              >
                当日未发布 · 显示上一期
              </span>
            )}
          </span>
          <span className="mt-0.5 block text-[10px] text-muted">
            {d.trade_date} · {d.all?.stock_count ?? allItems.length} 只上榜 · 点击{expanded ? '收起' : '查看三榜明细'}
          </span>
        </span>
        <span className="ml-auto flex items-center gap-1.5">
          <ChevronDown className={cn('h-4 w-4 text-muted transition-transform duration-200 group-hover:text-secondary', expanded && 'rotate-180')} />
        </span>
      </button>

      {/* 收起态: 排名药丸摘要 */}
      {!expanded && (
        <div className="flex flex-col gap-1.5 px-4 pb-3">
          <_DtSummaryRow label="净买 Top5" items={topBuy} pick={i => i.net_value} onOpenStock={onOpenStock} />
          <_DtSummaryRow items={topSell} pick={i => i.net_value} onOpenStock={onOpenStock} />
          <_DtSummaryRow label="机构 Top5" items={topOrg} pick={i => i.org_net_value} onOpenStock={onOpenStock} />
          <_DtSummaryRow items={botOrg} pick={i => i.org_net_value} onOpenStock={onOpenStock} />
        </div>
      )}

      {/* 展开态: 分段式 tab + 三榜内容 */}
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.18, ease: 'easeOut' }}
            className="overflow-hidden"
          >
            <div className="border-t border-border/60 px-4 py-3">
              {/* 分段式 tab */}
              <div className="mb-2.5 inline-flex items-center gap-0.5 rounded-full border border-border/50 bg-base/70 p-0.5">
                {_DT_TABS.map(t => (
                  <button
                    key={t.key}
                    type="button"
                    onClick={() => setTab(t.key)}
                    className={cn(
                      'rounded-full px-3 py-1 text-[11px] transition-all',
                      tab === t.key
                        ? 'bg-accent/15 font-medium text-accent shadow-sm'
                        : 'text-secondary hover:text-foreground',
                    )}
                  >
                    {t.label}
                  </button>
                ))}
              </div>

              {tab === 'hot_money' ? (
                <_DtSeatList seats={seats} onOpenStock={onOpenStock} />
              ) : (
                <_DtStockTable
                  key={tab}
                  items={_dtSorted(tab === 'org' ? orgItems : allItems, tab === 'org' ? 'org_net_value' : 'net_value')}
                  tab={tab}
                  onOpenStock={onOpenStock}
                />
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

function ForecastReview({ reports, refresh }: { reports: AiReviewReport[]; refresh: () => void }) {
  const verify = useMutation({ mutationFn: api.verifyReviews, onSuccess: refresh })
  const rows = reports.flatMap(r => (r.forecasts ?? []).map(c => ({ r, c,
    state: c.versions.at(-1)?.result.state ?? (c.direction ? '待检查' : '不可验证') })))
  function stats(list: typeof rows) {
    const count = (s: string) => list.filter(v => v.state === s).length
    const hit = count('命中')
    const done = hit + count('未命中')
    return '命中 ' + (done ? hit + '/' + done : '—') + ' · 已判定 ' + done + '/' + list.length +
      ['未到期','缺数据','不可验证','待检查'].map(s => ' · ' + s + ' ' + count(s)).join('')
  }
  const groups = [...new Set(rows.map(({r,c}) => [r.slot, c.phase ?? '未知', 'T+' + c.horizon, c.direction ?? '无方向'].join(' / ')))]
  return <details className="rounded-card border border-border p-3 text-xs text-secondary">
    <summary className="cursor-pointer">上证指数方向验证 · {stats(rows)}</summary>
    <p className="my-2">按复盘日收盘至第 1、5 个交易日收盘判定，平盘不命中。旧报告不补录。阶段取基准日前最近记录。</p>
    <button className="text-accent" disabled={verify.isPending} onClick={() => verify.mutate()}>{verify.isPending ? '核对中…' : '检查到期结果与行情修订'}</button>
    {verify.isError && <span role="alert">验证失败，请检查指数日线</span>}
    <div className="max-h-64 overflow-auto">
      {groups.map(g => <p key={g}>{g} · {stats(rows.filter(({r,c}) => [r.slot, c.phase ?? '未知', 'T+' + c.horizon, c.direction ?? '无方向'].join(' / ') === g))}</p>)}
      {rows.map(({r,c,state}) => <details className="border-t border-border py-1" key={r.id + c.horizon}>
        <summary>{c.created} · {c.text || 'T+' + c.horizon + ' 无唯一判断'} · {state} {c.versions.at(-1)?.result.reason}</summary>
        <p>{r.id} · {c.rule} · 基准日 {c.base} · {c.condition} · 封板质量 {c.quality ?? '未知'}</p>
        <p>指数快照 {c.benchmark_at ? new Date(c.benchmark_at).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai'}) : '仅知数据日 ' + c.cutoff}</p>
        {c.versions.map(({at,result:v},i) => <p key={i}>{at} · {v.state} · {v.end ?? '—'} · {v.start_price ?? '—'} → {v.end_price ?? '—'} {v.reason}</p>)}
      </details>)}
    </div>
  </details>
}
