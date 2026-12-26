import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Bookmark,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Clock,
  ExternalLink,
  Layers,
  Quote,
  Search,
  Sparkles,
  X,
} from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { cn } from '@/lib/cn'
import { storage } from '@/lib/storage'
import {
  ALL_ARTICLES,
  ARTICLES_BY_CATEGORY,
  CATEGORY_BY_ID,
  CATEGORY_METAS,
  searchKnowledgeArticles,
} from './data'
import { DiagramRenderer } from './diagrams/DiagramRenderer'
import { RichInline } from './RichInline'
import type { KnowledgeArticle, KnowledgeCategory, KnowledgeDifficulty } from './types'

type DifficultyFilter = 'all' | KnowledgeDifficulty

interface TopicOption {
  key: string
  label: string
  match: (article: KnowledgeArticle) => boolean
}

const KLINE_SINGLE_IDS = new Set([
  'single-candle-psychology',
  'reversal-formations',
  'volume-price-rules',
  'gaps-and-support',
  'continuation-patterns',
])
const STRATEGY_TREND_IDS = new Set([
  'trend-momentum',
  'mean-reversion-dip',
  'turtle-trading-system',
  'sector-etf-rotation',
])

const TOPIC_FILTERS_BY_CATEGORY: Partial<Record<KnowledgeCategory, { ariaLabel: string; options: TopicOption[] }>> = {
  kline: {
    ariaLabel: 'K线与量价专题筛选',
    options: [
      { key: 'all', label: '全部', match: () => true },
      { key: 'combos', label: '多K组合', match: a => a.tags.includes('多K组合') },
      { key: 'single', label: '单K与量价', match: a => !a.tags.includes('多K组合') && KLINE_SINGLE_IDS.has(a.id) },
      { key: 'tape', label: '盘口与周期', match: a => !a.tags.includes('多K组合') && !KLINE_SINGLE_IDS.has(a.id) },
    ],
  },
  strategies: {
    ariaLabel: '投资策略专题筛选',
    options: [
      { key: 'all', label: '全部', match: () => true },
      {
        key: 'dividend',
        label: '低风险与红利',
        match: a => a.tags.includes('低风险') || a.tags.includes('红利') || a.id === 'dividend-low-vol' || a.id === 'portfolio-rebalance-drawdown',
      },
      { key: 'trend', label: '趋势与波段', match: a => STRATEGY_TREND_IDS.has(a.id) },
      {
        key: 'quant',
        label: '量化与风控',
        match: a => !a.tags.includes('低风险') && !a.tags.includes('红利') && a.id !== 'dividend-low-vol' && a.id !== 'portfolio-rebalance-drawdown' && !STRATEGY_TREND_IDS.has(a.id),
      },
    ],
  },
  masters: {
    ariaLabel: '大师与心法专题筛选',
    options: [
      { key: 'all', label: '全部', match: () => true },
      { key: 'youzi', label: 'A股游资', match: a => a.tags.includes('A股游资') },
      {
        key: 'global',
        label: '国际大师',
        match: a => !a.tags.includes('A股游资') && !a.tags.includes('交易心法') && a.id !== 'behavioral-finance-traps',
      },
      { key: 'mindset', label: '交易心法', match: a => a.tags.includes('交易心法') || a.id === 'behavioral-finance-traps' },
    ],
  },
}

const DIFFICULTY_STYLES: Record<KnowledgeDifficulty, string> = {
  入门: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
  进阶: 'border-accent/30 bg-accent/10 text-accent',
  深度: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-400',
}

export function KnowledgePage({ category }: { category: KnowledgeCategory }) {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const meta = CATEGORY_BY_ID[category]
  const articles = ARTICLES_BY_CATEGORY[category]

  const [readIds, setReadIds] = useState<string[]>(() => storage.knowledgeReadIds.get([]))
  const [bookmarks, setBookmarks] = useState<string[]>(() => storage.knowledgeBookmarks.get([]))
  const [difficultyFilter, setDifficultyFilter] = useState<DifficultyFilter>('all')
  const [topicFilter, setTopicFilter] = useState<string>('all')
  const [onlyBookmarked, setOnlyBookmarked] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')

  const readSet = useMemo(() => new Set(readIds), [readIds])
  const bookmarkSet = useMemo(() => new Set(bookmarks), [bookmarks])

  const requestedId = searchParams.get('article')
  const selectedArticle: KnowledgeArticle = useMemo(() => {
    if (requestedId) {
      const found = articles.find(a => a.id === requestedId)
      if (found) return found
    }
    return articles[0]
  }, [articles, requestedId])

  useEffect(() => {
    setDifficultyFilter('all')
    setTopicFilter('all')
    setOnlyBookmarked(false)
  }, [category])

  const topicConfig = TOPIC_FILTERS_BY_CATEGORY[category] ?? null

  const topicCounts = useMemo(() => {
    if (!topicConfig) return null
    const counts: Record<string, number> = {}
    for (const opt of topicConfig.options) {
      counts[opt.key] = articles.filter(opt.match).length
    }
    return counts
  }, [articles, topicConfig])

  const filteredArticles = useMemo(() => {
    const activeOpt = topicConfig?.options.find(o => o.key === topicFilter)
    return articles.filter((a) => {
      if (difficultyFilter !== 'all' && a.difficulty !== difficultyFilter) return false
      if (activeOpt && !activeOpt.match(a)) return false
      if (onlyBookmarked && !bookmarkSet.has(a.id)) return false
      return true
    })
  }, [articles, topicConfig, topicFilter, difficultyFilter, onlyBookmarked, bookmarkSet])

  const searchResults = useMemo(() => searchKnowledgeArticles(searchQuery), [searchQuery])

  const selectArticle = (articleId: string) => {
    setSearchParams({ article: articleId }, { replace: true })
  }

  const jumpToArticle = (item: KnowledgeArticle) => {
    setSearchQuery('')
    if (item.category === category) {
      selectArticle(item.id)
      return
    }
    navigate(`${CATEGORY_BY_ID[item.category].route}?article=${encodeURIComponent(item.id)}`)
  }

  const toggleRead = (articleId: string) => {
    const next = readSet.has(articleId)
      ? readIds.filter(id => id !== articleId)
      : [...readIds, articleId]
    setReadIds(next)
    storage.knowledgeReadIds.set(next)
  }

  const toggleBookmark = (articleId: string) => {
    const next = bookmarkSet.has(articleId)
      ? bookmarks.filter(id => id !== articleId)
      : [...bookmarks, articleId]
    setBookmarks(next)
    storage.knowledgeBookmarks.set(next)
  }

  const categoryReadCount = articles.filter(a => readSet.has(a.id)).length
  const totalReadCount = ALL_ARTICLES.filter(a => readSet.has(a.id)).length
  const currentIdx = articles.findIndex(a => a.id === selectedArticle.id)
  const prevArticle = currentIdx > 0 ? articles[currentIdx - 1] : null
  const nextArticle = currentIdx >= 0 && currentIdx < articles.length - 1 ? articles[currentIdx + 1] : null

  return (
    <div className="flex h-full min-h-0 flex-col bg-base text-foreground">
      <PageHeader
        title={`投研知识库 · ${meta.label}`}
        subtitle={meta.description}
        titleExtra={(
          <span className="rounded-btn border border-border bg-elevated/80 px-2 py-0.5 text-[11px] font-mono text-secondary">
            本板块已读 {categoryReadCount}/{articles.length} · 全库 {totalReadCount}/{ALL_ARTICLES.length}
          </span>
        )}
        right={(
          <div className="relative w-full max-w-xs shrink-0">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
            <input
              type="search"
              value={searchQuery}
              onChange={e => setSearchQuery(e.target.value)}
              placeholder="搜索全库知识点、指标、流派、大师..."
              aria-label="搜索知识库"
              className="w-full rounded-input border border-border bg-surface py-1.5 pl-8 pr-7 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                aria-label="清空搜索"
                className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-foreground"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        )}
      />

      <div className="flex items-center gap-1.5 overflow-x-auto border-b border-border bg-surface/60 px-5 py-2" role="navigation" aria-label="知识库板块快速切换">
        {CATEGORY_METAS.map((cat) => {
          const isCurrent = cat.id === category
          const count = ARTICLES_BY_CATEGORY[cat.id].length
          return (
            <button
              key={cat.id}
              type="button"
              onClick={() => navigate(cat.route)}
              aria-current={isCurrent ? 'page' : undefined}
              className={cn(
                'inline-flex shrink-0 items-center gap-1.5 rounded-btn border px-2.5 py-1 text-xs transition-colors',
                isCurrent
                  ? 'border-accent bg-accent/15 font-medium text-accent'
                  : 'border-border/80 bg-elevated/50 text-secondary hover:border-border hover:text-foreground',
              )}
            >
              <span>{cat.label}</span>
              <span className="font-mono text-[10px] opacity-75">{count}</span>
            </button>
          )
        })}
      </div>

      {searchQuery.trim() && (
        <div className="border-b border-border bg-surface/90 px-5 py-3">
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="font-medium text-foreground">
              全库匹配结果（{searchResults.length} 条）
            </span>
            <span className="text-muted">点击词条可直接跳转对应板块阅读</span>
          </div>
          {searchResults.length === 0 ? (
            <p className="text-xs text-muted">未找到包含“{searchQuery.trim()}”的知识词条，请换个关键词试试。</p>
          ) : (
            <div className="grid max-h-56 gap-2 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
              {searchResults.map(item => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => jumpToArticle(item)}
                  className="flex flex-col items-start gap-1 rounded-card border border-border bg-elevated/60 p-2.5 text-left transition-colors hover:border-accent hover:bg-elevated"
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <span className="rounded-btn bg-accent/10 px-1.5 py-0.5 text-[10px] font-medium text-accent">
                      {CATEGORY_BY_ID[item.category].label}
                    </span>
                    <span className={cn('rounded-btn border px-1.5 py-0.5 text-[10px]', DIFFICULTY_STYLES[item.difficulty])}>
                      {item.difficulty}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-foreground line-clamp-1">{item.title}</div>
                  <div className="text-[11px] text-muted line-clamp-1">{item.subtitle}</div>
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        {/* Left Article Directory Rail */}
        <aside className="flex w-full shrink-0 flex-col border-b border-border bg-surface/50 lg:w-72 xl:w-80 lg:border-b-0 lg:border-r">
          <div className="flex flex-wrap items-center gap-1.5 border-b border-border px-3 py-2.5">
            {(['all', '入门', '进阶', '深度'] as const).map(lvl => (
              <button
                key={lvl}
                type="button"
                onClick={() => setDifficultyFilter(lvl)}
                className={cn(
                  'rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                  difficultyFilter === lvl
                    ? 'border-accent bg-accent/15 text-accent font-medium'
                    : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
                )}
              >
                {lvl === 'all' ? '全部' : lvl}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setOnlyBookmarked(v => !v)}
              aria-label="筛选已收藏词条"
              className={cn(
                'ml-auto inline-flex items-center gap-1 rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                onlyBookmarked
                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-400 font-medium'
                  : 'border-border bg-elevated/50 text-secondary hover:text-foreground',
              )}
            >
              <Bookmark className="h-3 w-3" />
              收藏
            </button>
          </div>
          {topicConfig && topicCounts && (
            <div className="flex flex-wrap items-center gap-1.5 border-b border-border px-3 py-2" aria-label={topicConfig.ariaLabel}>
              {topicConfig.options.map(opt => (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setTopicFilter(opt.key)}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                    topicFilter === opt.key
                      ? 'border-accent bg-accent/15 text-accent font-medium'
                      : 'border-border bg-elevated/40 text-secondary hover:text-foreground',
                  )}
                >
                  <span>{opt.label}</span>
                  <span className="font-mono text-[10px] opacity-75">{topicCounts[opt.key]}</span>
                </button>
              ))}
            </div>
          )}

          <nav className="flex-1 overflow-y-auto p-2 space-y-1.5 max-h-60 lg:max-h-none" aria-label={`${meta.label}目录`}>
            {filteredArticles.length === 0 ? (
              <div className="rounded-card border border-dashed border-border p-4 text-center text-xs text-muted">
                当前筛选条件下暂无词条
              </div>
            ) : (
              filteredArticles.map((item) => {
                const idx = articles.findIndex(a => a.id === item.id) + 1
                const active = item.id === selectedArticle.id
                const isRead = readSet.has(item.id)
                const isBookmarked = bookmarkSet.has(item.id)
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => selectArticle(item.id)}
                    aria-current={active ? 'page' : undefined}
                    className={cn(
                      'w-full rounded-card border p-2.5 text-left transition-all',
                      active
                        ? 'border-accent bg-accent/10 shadow-sm'
                        : 'border-transparent bg-transparent hover:border-border hover:bg-elevated/60',
                    )}
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px]">
                      <span className="font-mono text-muted">{String(idx).padStart(2, '0')}</span>
                      <div className="flex items-center gap-1.5">
                        {item.diagram && (
                          <span className="rounded-btn bg-accent/10 px-1.5 py-0.5 text-[10px] text-accent">
                            图解
                          </span>
                        )}
                        <span className={cn('rounded-btn border px-1.5 py-0.5 text-[10px]', DIFFICULTY_STYLES[item.difficulty])}>
                          {item.difficulty}
                        </span>
                        {isBookmarked && <Bookmark className="h-3 w-3 fill-amber-500 text-amber-600 dark:fill-amber-400 dark:text-amber-400" />}
                        {isRead && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />}
                      </div>
                    </div>
                    <div className={cn('mt-1 text-xs font-semibold leading-snug', active ? 'text-foreground' : 'text-secondary')}>
                      {item.title}
                    </div>
                    <div className="mt-0.5 text-[11px] text-muted line-clamp-1">
                      {item.subtitle}
                    </div>
                  </button>
                )
              })
            )}
          </nav>
        </aside>

        {/* Right Reader Workspace */}
        <section className="min-w-0 flex-1 overflow-y-auto px-5 py-5 lg:px-8 lg:py-6">
          <div className="mx-auto max-w-4xl space-y-5">
            {/* Article Header */}
            <header className="space-y-3 border-b border-border pb-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className={cn('rounded-btn border px-2 py-0.5 font-medium', DIFFICULTY_STYLES[selectedArticle.difficulty])}>
                    {selectedArticle.difficulty}
                  </span>
                  <span className="inline-flex items-center gap-1 text-muted">
                    <Clock className="h-3.5 w-3.5" />
                    约 {selectedArticle.readMinutes} 分钟阅读
                  </span>
                  {selectedArticle.tags.map(tag => (
                    <span key={tag} className="rounded-btn border border-border bg-elevated/70 px-2 py-0.5 text-[11px] text-secondary">
                      #{tag}
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => toggleBookmark(selectedArticle.id)}
                    aria-label="收藏本文"
                    className={cn(
                      'inline-flex items-center gap-1 rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
                      bookmarkSet.has(selectedArticle.id)
                        ? 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-400'
                        : 'border-border bg-surface text-secondary hover:text-foreground',
                    )}
                  >
                    <Bookmark className={cn('h-3.5 w-3.5', bookmarkSet.has(selectedArticle.id) && 'fill-amber-500 dark:fill-amber-400')} />
                    {bookmarkSet.has(selectedArticle.id) ? '已收藏' : '收藏'}
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleRead(selectedArticle.id)}
                    aria-label="标记本文已读"
                    className={cn(
                      'inline-flex items-center gap-1 rounded-btn border px-2.5 py-1 text-xs font-medium transition-colors',
                      readSet.has(selectedArticle.id)
                        ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
                        : 'border-border bg-surface text-secondary hover:text-foreground',
                    )}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    {readSet.has(selectedArticle.id) ? '已读' : '标记已读'}
                  </button>
                </div>
              </div>

              <h2 className="text-xl font-bold tracking-tight text-foreground lg:text-2xl">
                {selectedArticle.title}
              </h2>
              <p className="text-sm text-secondary">{selectedArticle.subtitle}</p>
            </header>

            {/* TL;DR Summary */}
            <section className="rounded-card border border-accent/30 bg-accent/5 p-4">
              <div className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-accent">
                <Sparkles className="h-3.5 w-3.5" />
                核心学术要义
              </div>
              <p className="text-sm leading-relaxed text-foreground"><RichInline text={selectedArticle.summary} /></p>
            </section>

            {/* Master Profile Card */}
            {selectedArticle.masterProfile && (
              <section className="rounded-card border border-border bg-surface p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 pb-2.5">
                  <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
                    <BookOpen className="h-4 w-4 text-accent" />
                    <span>人物档案 · {selectedArticle.masterProfile.school}</span>
                  </div>
                  <span className="font-mono text-[11px] text-muted">{selectedArticle.masterProfile.era}</span>
                </div>
                <blockquote className="flex gap-2 rounded-btn bg-elevated/60 p-3 text-xs italic leading-relaxed text-secondary">
                  <Quote className="h-4 w-4 shrink-0 text-accent" />
                  <span>{selectedArticle.masterProfile.signatureQuote}</span>
                </blockquote>
                <div className="grid gap-3 text-xs sm:grid-cols-2">
                  <div className="rounded-btn border border-border/70 bg-base/60 p-3">
                    <div className="mb-1 font-semibold text-bull">代表经典战例</div>
                    <p className="leading-relaxed text-secondary">{selectedArticle.masterProfile.iconicTrade}</p>
                  </div>
                  <div className="rounded-btn border border-border/70 bg-base/60 p-3">
                    <div className="mb-1 font-semibold text-warning">翻车教训与边界</div>
                    <p className="leading-relaxed text-secondary">{selectedArticle.masterProfile.hardLesson}</p>
                  </div>
                </div>
              </section>
            )}

            {/* Interactive Diagram */}
            {selectedArticle.diagram && (
              <DiagramRenderer
                id={selectedArticle.diagram.id}
                title={selectedArticle.diagram.title}
                caption={selectedArticle.diagram.caption}
              />
            )}

            {/* Mathematical Formulas */}
            {selectedArticle.formulas && selectedArticle.formulas.length > 0 && (
              <section className="rounded-card border border-border bg-surface p-4 space-y-2.5">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                  <Layers className="h-3.5 w-3.5 text-accent" />
                  <span>核心公式与量化定义</span>
                </div>
                <div className="space-y-2">
                  {selectedArticle.formulas.map(f => (
                    <div key={f.name} className="rounded-btn border border-border/80 bg-base/70 p-3">
                      <div className="text-xs font-semibold text-foreground">{f.name}</div>
                      <code className="mt-1 block overflow-x-auto font-mono text-xs text-accent">{f.expr}</code>
                      <div className="mt-1 text-[11px] text-muted">{f.note}</div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Main Sections */}
            <div className="space-y-4">
              {selectedArticle.sections.map((sec) => (
                <section key={sec.heading} className="rounded-card border border-border bg-surface/70 p-4 space-y-2.5">
                  <h3 className="text-[15px] font-semibold text-foreground">{sec.heading}</h3>
                  {sec.paragraphs?.map((p, idx) => (
                    <p key={idx} className="text-sm leading-relaxed text-secondary"><RichInline text={p} /></p>
                  ))}
                  {sec.bullets && (
                    <ul className="space-y-1.5 text-sm leading-relaxed text-secondary">
                      {sec.bullets.map((b, idx) => (
                        <li key={idx} className="flex gap-2">
                          <ChevronRight className="mt-1 h-3.5 w-3.5 shrink-0 text-accent" />
                          <span><RichInline text={b} /></span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              ))}
            </div>

            {/* Actionable Checklist & A-Share Pitfalls */}
            <div className="grid gap-4 md:grid-cols-2">
              <section className="rounded-card border border-emerald-500/30 bg-emerald-500/5 p-4 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-4 w-4" />
                  <span>实战检查清单</span>
                </div>
                <ul className="space-y-1.5 text-xs leading-relaxed text-secondary">
                  {selectedArticle.checklist.map((item, idx) => (
                    <li key={idx} className="flex gap-2">
                      <span className="font-mono text-emerald-700 dark:text-emerald-400">{idx + 1}.</span>
                      <span><RichInline text={item} /></span>
                    </li>
                  ))}
                </ul>
              </section>

              <section className="rounded-card border border-warning/30 bg-warning/5 p-4 space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-warning">
                  <AlertTriangle className="h-4 w-4" />
                  <span>A 股本土化与失效红线</span>
                </div>
                <ul className="space-y-1.5 text-xs leading-relaxed text-secondary">
                  {selectedArticle.asharePitfalls.map((item, idx) => (
                    <li key={idx} className="flex gap-2">
                      <span className="font-mono text-warning">!</span>
                      <span><RichInline text={item} /></span>
                    </li>
                  ))}
                </ul>
              </section>
            </div>

            {/* Case Study */}
            {selectedArticle.caseStudy && (
              <section className="rounded-card border border-border bg-elevated/50 p-4 space-y-1.5">
                <h3 className="text-xs font-semibold text-foreground">{selectedArticle.caseStudy.title}</h3>
                <p className="text-xs leading-relaxed text-secondary">{selectedArticle.caseStudy.content}</p>
              </section>
            )}

            {/* Terminal Integration Links */}
            {selectedArticle.terminalLinks && selectedArticle.terminalLinks.length > 0 && (
              <section className="rounded-card border border-border bg-surface p-4 space-y-2.5">
                <div className="text-xs font-semibold text-foreground">终端实战联动</div>
                <div className="grid gap-2 sm:grid-cols-2">
                  {selectedArticle.terminalLinks.map(link => (
                    <button
                      key={link.to}
                      type="button"
                      onClick={() => navigate(link.to)}
                      className="flex items-start justify-between gap-2 rounded-btn border border-border bg-elevated/60 p-2.5 text-left transition-colors hover:border-accent hover:bg-elevated"
                    >
                      <div>
                        <div className="text-xs font-semibold text-accent">{link.label}</div>
                        <div className="mt-0.5 text-[11px] text-muted">{link.description}</div>
                      </div>
                      <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent" />
                    </button>
                  ))}
                </div>
              </section>
            )}

            {/* Previous / Next Footer */}
            <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
              {prevArticle ? (
                <button
                  type="button"
                  onClick={() => selectArticle(prevArticle.id)}
                  className="inline-flex items-center gap-2 rounded-btn border border-border bg-surface px-3 py-1.5 text-xs text-secondary hover:border-accent hover:text-foreground"
                >
                  <ArrowLeft className="h-3.5 w-3.5" />
                  <span>上一篇：{prevArticle.title}</span>
                </button>
              ) : <div />}

              {nextArticle ? (
                <button
                  type="button"
                  onClick={() => selectArticle(nextArticle.id)}
                  className="inline-flex items-center gap-2 rounded-btn border border-border bg-surface px-3 py-1.5 text-xs text-secondary hover:border-accent hover:text-foreground"
                >
                  <span>下一篇：{nextArticle.title}</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              ) : <div />}
            </footer>
          </div>
        </section>
      </div>
    </div>
  )
}
