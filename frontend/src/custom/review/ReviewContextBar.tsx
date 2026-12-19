/**
 * AI 大盘复盘 —— 日内五时段导航条 + 多维上下文卡片 (外围市场 / 实时快讯 / 自选联动)。
 *
 * 口径约定:
 *  - global.items[].change 与 watchlist.items[].change_pct 均已由后端转为百分比点(如 1.25 表示 +1.25%),
 *    本组件直接 .toFixed(2)% 展示, 不复用乘 100 的 fmtPct()。
 */
import { useState } from 'react'
import {
  ChevronDown, Globe, Newspaper, RefreshCw, Star, CheckCircle2, Sparkles, Clock,
} from 'lucide-react'

import type { ReviewContextPayload, ReviewSlot } from '@/lib/api'
import { cn } from '@/lib/cn'
import { priceColorClass } from '@/lib/format'

export interface SlotDef {
  id: ReviewSlot
  short: string
  label: string
  defaultTime: string
  defaultHour: number
  defaultMinute: number
  actionLabel: string
  previewSections: { icon: string; label: string }[]
}

export const SLOT_DEFS: readonly SlotDef[] = [
  {
    id: 'pre_open',
    short: '盘前',
    label: '盘前竞价',
    defaultTime: '09:26',
    defaultHour: 9,
    defaultMinute: 26,
    actionLabel: '生成盘前复盘',
    previewSections: [
      { icon: '🎯', label: '盘前定调' },
      { icon: '🌍', label: '外围映射' },
      { icon: '📰', label: '盘前快讯' },
      { icon: '⭐', label: '自选盯防' },
    ],
  },
  {
    id: 'morning',
    short: '早盘',
    label: '早盘定调',
    defaultTime: '10:00',
    defaultHour: 10,
    defaultMinute: 0,
    actionLabel: '生成早盘复盘',
    previewSections: [
      { icon: '🎯', label: '早盘定调' },
      { icon: '📊', label: '量能推算' },
      { icon: '🔥', label: '主线验证' },
      { icon: '⭐', label: '自选承接' },
    ],
  },
  {
    id: 'midday',
    short: '午盘',
    label: '午盘前瞻',
    defaultTime: '12:55',
    defaultHour: 12,
    defaultMinute: 55,
    actionLabel: '生成午盘复盘',
    previewSections: [
      { icon: '🎯', label: '午盘定调' },
      { icon: '📊', label: '半日量能' },
      { icon: '📰', label: '午间快讯' },
      { icon: '⭐', label: '午后盯盘' },
    ],
  },
  {
    id: 'late_session',
    short: '尾盘',
    label: '尾盘决策',
    defaultTime: '14:30',
    defaultHour: 14,
    defaultMinute: 30,
    actionLabel: '生成尾盘复盘',
    previewSections: [
      { icon: '🎯', label: '全天定型' },
      { icon: '📊', label: '回流炸板' },
      { icon: '📰', label: '午后催化' },
      { icon: '⭐', label: '自选核查' },
    ],
  },
  {
    id: 'post_close',
    short: '盘后',
    label: '盘后总复盘',
    defaultTime: '16:00',
    defaultHour: 16,
    defaultMinute: 0,
    actionLabel: '生成盘后总复盘',
    previewSections: [
      { icon: '🎯', label: '一句话定调' },
      { icon: '🌍', label: '外围总览' },
      { icon: '🔥', label: '板块生态' },
      { icon: '📰', label: '快讯演进' },
      { icon: '⭐', label: '自选联动' },
      { icon: '📌', label: '明日观察' },
    ],
  },
] as const

export const SLOT_BY_ID: Record<ReviewSlot, SlotDef> = SLOT_DEFS.reduce(
  (acc, s) => { acc[s.id] = s; return acc },
  {} as Record<ReviewSlot, SlotDef>,
)

export function getSlotDef(slot?: string | null): SlotDef {
  if (slot && slot in SLOT_BY_ID) return SLOT_BY_ID[slot as ReviewSlot]
  return SLOT_BY_ID.post_close
}

function fmtPctPoints(v: number | null | undefined, digits = 2): string {
  if (v == null || Number.isNaN(v)) return '—'
  return `${v > 0 ? '+' : ''}${v.toFixed(digits)}%`
}

// ================================================================
// 1. 日内五时段切换条
// ================================================================

export function SlotTimelineBar({
  selectedSlot,
  recommendedSlot,
  completedSlots,
  onSelectSlot,
}: {
  selectedSlot: ReviewSlot
  recommendedSlot?: ReviewSlot
  completedSlots: Set<ReviewSlot>
  onSelectSlot: (slot: ReviewSlot) => void
}) {
  return (
    <div
      className="flex flex-nowrap items-center gap-1.5 overflow-x-auto rounded-card border border-border bg-surface/80 p-1.5"
      role="tablist"
      aria-label="复盘时段"
    >
      <div className="hidden shrink-0 items-center gap-1 px-2 text-[11px] font-medium text-secondary sm:flex">
        <Clock className="h-3.5 w-3.5 text-accent" />
        <span>复盘时段</span>
      </div>
      {SLOT_DEFS.map((s) => {
        const active = selectedSlot === s.id
        const completed = completedSlots.has(s.id)
        const isRec = recommendedSlot === s.id
        return (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onSelectSlot(s.id)}
            className={cn(
              'relative flex shrink-0 items-center gap-1.5 rounded-btn border px-2.5 py-1.5 text-left transition-all',
              active
                ? 'border-accent/50 bg-accent/15 text-foreground shadow-sm'
                : 'border-transparent bg-elevated/40 text-secondary hover:border-border/80 hover:bg-elevated/80 hover:text-foreground',
            )}
          >
            <span className={cn(
              'font-mono text-[10px] tabular-nums',
              active ? 'text-accent font-semibold' : 'text-muted',
            )}>
              {s.defaultTime}
            </span>
            <span className={cn('text-xs whitespace-nowrap', active ? 'font-semibold text-foreground' : 'font-medium')}>
              {s.label}
            </span>
            {isRec && (
              <span className="inline-flex items-center gap-0.5 rounded bg-accent/15 px-1 py-px text-[9px] text-accent">
                <Sparkles className="h-2.5 w-2.5" />当前
              </span>
            )}
            {completed && (
              <span title="当前日期该时段已归档">
                <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-500" />
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}

// ================================================================
// 2. 外围走势 · 实时快讯 · 自选联动 上下文卡片
// ================================================================

type ContextTab = 'global' | 'news' | 'watchlist'

export function ReviewContextBar({
  context,
  loading,
  fetching,
  includeWatchlist,
  watchlistGroupId,
  onToggleWatchlist,
  onChangeWatchlistGroup,
  onRefresh,
  onOpenStock,
}: {
  context?: ReviewContextPayload
  loading: boolean
  fetching: boolean
  includeWatchlist: boolean
  watchlistGroupId: string | null
  onToggleWatchlist: (v: boolean) => void
  onChangeWatchlistGroup: (gid: string | null) => void
  onRefresh: () => void
  onOpenStock: (symbol: string) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const [tab, setTab] = useState<ContextTab>('global')

  const globalItems = context?.global?.items ?? []
  const newsItems = context?.news?.items ?? []
  const wl = context?.watchlist
  const wlItems = wl?.items ?? []
  const groups = wl?.groups ?? []

  // 紧凑条默认挑重点外围展示 4 个 (美/港/金油)
  const previewGlobals = [
    globalItems.find(g => g.code === 'usIXIC'),
    globalItems.find(g => g.code === 'hkHSI'),
    globalItems.find(g => g.code === 'hkHSTECH'),
    globalItems.find(g => g.code === 'hf_GC'),
  ].filter((x): x is NonNullable<typeof x> => !!x)
  const topGlobals = previewGlobals.length > 0 ? previewGlobals : globalItems.slice(0, 4)

  const latestNews = newsItems[0]

  return (
    <div className="rounded-card border border-border bg-surface/80">
      {/* 头部紧凑摘要条 */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2">
        {/* 外围走势摘要 */}
        <button
          type="button"
          onClick={() => { setTab('global'); setExpanded(v => tab === 'global' ? !v : true) }}
          className="flex items-center gap-2 text-left transition-colors hover:text-accent"
          title="展开查看全部外围市场行情"
        >
          <span className="inline-flex items-center gap-1 text-[11px] font-medium text-secondary">
            <Globe className="h-3.5 w-3.5 text-sky-600 dark:text-sky-400" />
            <span>外围</span>
          </span>
          {loading && !context ? (
            <span className="text-[10px] text-muted">加载中…</span>
          ) : context?.global?.historical ? (
            <span className="text-[10px] text-muted">历史日期不混入当日外围</span>
          ) : topGlobals.length === 0 ? (
            <span className="text-[10px] text-muted">暂无外围</span>
          ) : (
            <span className="flex flex-wrap items-center gap-2">
              {topGlobals.map(g => (
                <span key={g.code} className="inline-flex items-center gap-1 text-[11px]">
                  <span className="text-muted">{g.name.replace('综合', '').replace('指数', '')}</span>
                  <span className={cn('font-mono font-medium tabular-nums', priceColorClass(g.change))}>
                    {fmtPctPoints(g.change)}
                  </span>
                </span>
              ))}
            </span>
          )}
        </button>

        <div className="hidden h-4 w-px bg-border sm:block" />

        {/* 实时快讯摘要 */}
        <button
          type="button"
          onClick={() => { setTab('news'); setExpanded(v => tab === 'news' ? !v : true) }}
          className="flex min-w-0 max-w-[14rem] items-center gap-1.5 text-left transition-colors hover:text-accent"
          title="展开查看实时财经快讯"
        >
          <Newspaper className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
          <span className="shrink-0 text-[11px] font-medium text-secondary">
            快讯 <span className="font-mono text-foreground">{newsItems.length}</span>
          </span>
          {latestNews ? (
            <span className="truncate text-[11px] text-muted">
              {latestNews.title}
            </span>
          ) : (
            <span className="text-[10px] text-muted">暂无快讯</span>
          )}
        </button>

        <div className="hidden h-4 w-px bg-border sm:block" />

        {/* 自选股联动控制 + 摘要 */}
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-secondary select-none">
            <input
              type="checkbox"
              checked={includeWatchlist}
              onChange={(e) => onToggleWatchlist(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-border accent-accent"
            />
            <Star className={cn('h-3 w-3', includeWatchlist ? 'text-amber-600 dark:text-amber-400' : 'text-muted')} />
            <span>联动自选</span>
          </label>

          {includeWatchlist && (
            <>
              <select
                aria-label="复盘联动自选分组"
                value={watchlistGroupId ?? ''}
                onChange={(e) => onChangeWatchlistGroup(e.target.value || null)}
                className="rounded-btn border border-border bg-elevated px-2 py-0.5 text-[11px] text-foreground outline-none focus:border-accent/50"
              >
                <option value="">全部自选</option>
                <option value="ungrouped">未分组</option>
                {groups.map(g => (
                  <option key={g.id} value={g.id}>{g.name}</option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => { setTab('watchlist'); setExpanded(v => tab === 'watchlist' ? !v : true) }}
                className="inline-flex items-center gap-1.5 text-[11px] text-secondary transition-colors hover:text-accent"
                title="展开查看自选股联动明细"
              >
                <span className="font-mono text-bull">{wl?.up ?? 0}涨</span>
                <span className="text-muted">/</span>
                <span className="font-mono text-bear">{wl?.down ?? 0}跌</span>
                {wl?.avg_change_pct != null && (
                  <span className={cn('font-mono font-medium tabular-nums', priceColorClass(wl.avg_change_pct))}>
                    均{fmtPctPoints(wl.avg_change_pct)}
                  </span>
                )}
              </button>
            </>
          )}
        </div>

        {/* 右侧: 刷新 + 展开/收起 */}
        <div className="ml-auto flex items-center gap-1">
          <button
            type="button"
            onClick={onRefresh}
            disabled={fetching}
            className="inline-flex items-center gap-1 rounded-btn border border-border/70 bg-elevated/60 px-2 py-0.5 text-[10px] text-secondary transition-colors hover:text-foreground disabled:opacity-50"
            title="强制刷新外围行情与实时快讯"
          >
            <RefreshCw className={cn('h-3 w-3', fetching && 'animate-spin')} />
            <span>更新素材</span>
          </button>
          <button
            type="button"
            onClick={() => setExpanded(v => !v)}
            className="inline-flex items-center gap-0.5 rounded-btn border border-border/70 bg-elevated/60 px-2 py-0.5 text-[10px] text-secondary transition-colors hover:text-foreground"
          >
            <span>{expanded ? '收起' : '明细'}</span>
            <ChevronDown className={cn('h-3 w-3 transition-transform', expanded && 'rotate-180')} />
          </button>
        </div>
      </div>

      {/* 展开详情区 */}
      {expanded && (
        <div className="border-t border-border/60 px-3.5 py-2.5">
          {/* Tab 切换 */}
          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex items-center gap-0.5 rounded-full border border-border/60 bg-base/70 p-0.5">
              {([
                { key: 'global', label: `外围市场 (${globalItems.length})` },
                { key: 'news', label: `实时快讯 (${newsItems.length})` },
                { key: 'watchlist', label: `自选联动 (${wlItems.length})` },
              ] as const).map(t => (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setTab(t.key)}
                  className={cn(
                    'rounded-full px-2.5 py-0.5 text-[11px] transition-colors',
                    tab === t.key ? 'bg-accent/15 font-medium text-accent' : 'text-secondary hover:text-foreground',
                  )}
                >
                  {t.label}
                </button>
              ))}
            </div>
            {context?.intraday_volume?.session_note && (
              <span className="text-[10px] text-muted">{context.intraday_volume.session_note}</span>
            )}
          </div>

          {/* Tab 1: 外围市场 */}
          {tab === 'global' && (
            globalItems.length === 0 ? (
              <p className="py-4 text-center text-xs text-muted">
                {context?.global?.error || '暂无外围市场数据'}
              </p>
            ) : (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {globalItems.map(g => (
                  <div
                    key={g.code}
                    className="rounded-btn border border-border/60 bg-elevated/30 px-2.5 py-2"
                  >
                    <div className="flex items-center justify-between text-[10px] text-muted">
                      <span>{g.market}</span>
                      <span>{g.source}</span>
                    </div>
                    <div className="mt-0.5 flex items-baseline justify-between gap-1">
                      <span className="truncate text-xs font-medium text-foreground">{g.name}</span>
                      <span className={cn('font-mono text-xs font-semibold tabular-nums', priceColorClass(g.change))}>
                        {fmtPctPoints(g.change)}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between font-mono text-[10px] text-secondary tabular-nums">
                      <span>{g.value != null ? g.value.toFixed(2) : '—'}</span>
                      <span className="text-[9px] text-muted">{g.time?.slice(5, 16) || ''}</span>
                    </div>
                  </div>
                ))}
              </div>
            )
          )}

          {/* Tab 2: 实时快讯 */}
          {tab === 'news' && (
            newsItems.length === 0 ? (
              <p className="py-4 text-center text-xs text-muted">
                {context?.news?.error || '当前窗口暂无可用实时财经快讯'}
              </p>
            ) : (
              <div className="max-h-60 space-y-1.5 overflow-y-auto pr-1">
                {newsItems.map(n => (
                  <div
                    key={n.id}
                    className={cn(
                      'rounded-btn border px-2.5 py-1.5 text-xs',
                      n.important ? 'border-amber-500/30 bg-amber-500/5' : 'border-border/50 bg-elevated/30',
                    )}
                  >
                    <div className="flex flex-wrap items-center gap-1.5 text-[10px] text-muted">
                      <span className="font-mono tabular-nums">{n.published_at || n.published_date}</span>
                      <span>· {n.source}</span>
                      {n.important && (
                        <span className="rounded border border-rose-500/30 bg-rose-500/10 px-1 text-[9px] text-rose-700 dark:text-rose-400">
                          重要
                        </span>
                      )}
                      {n.watchlist_hit && (
                        <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1 text-[9px] text-amber-700 dark:text-amber-400">
                          关联自选
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 font-medium text-foreground">{n.title}</div>
                    {n.summary && n.summary !== n.title && (
                      <div className="mt-0.5 text-[11px] leading-relaxed text-secondary">{n.summary}</div>
                    )}
                  </div>
                ))}
              </div>
            )
          )}

          {/* Tab 3: 自选联动 */}
          {tab === 'watchlist' && (
            !includeWatchlist ? (
              <p className="py-4 text-center text-xs text-muted">当前已关闭自选股联动</p>
            ) : wlItems.length === 0 ? (
              <p className="py-4 text-center text-xs text-muted">
                分组「{wl?.group_name ?? '全部自选'}」暂无可用行情标的
              </p>
            ) : (
              <div className="flex max-h-56 flex-wrap gap-1.5 overflow-y-auto pr-1">
                {wlItems.map(item => (
                  <button
                    key={item.symbol}
                    type="button"
                    onClick={() => onOpenStock(item.symbol)}
                    className="inline-flex items-center gap-2 rounded-btn border border-border/60 bg-elevated/40 px-2.5 py-1.5 text-left text-[11px] transition-colors hover:border-accent/40 hover:bg-accent/5"
                    title={item.news_title ? `快讯提及: ${item.news_title}` : `查看 ${item.name} 详情`}
                  >
                    <span className="font-medium text-foreground">{item.name}</span>
                    <span className="font-mono text-[10px] text-muted">{item.symbol.slice(0, 6)}</span>
                    <span className="font-mono text-[10px] text-secondary tabular-nums">
                      {item.price != null ? item.price.toFixed(2) : '—'}
                    </span>
                    <span className={cn('font-mono font-semibold tabular-nums', priceColorClass(item.change_pct))}>
                      {fmtPctPoints(item.change_pct)}
                    </span>
                    {item.news_title && (
                      <span className="rounded bg-amber-500/15 px-1 text-[9px] text-amber-700 dark:text-amber-400">快讯</span>
                    )}
                  </button>
                ))}
              </div>
            )
          )}
        </div>
      )}
    </div>
  )
}
