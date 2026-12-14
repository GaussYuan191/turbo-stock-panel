/**
 * 看板组件注册表 — 每个可摆放组件的类型、标签、图标、尺寸约束与渲染。
 *
 * render(ctx, item?) 输出该组件的完整卡片(自带边框/标题, 与抽离前视觉一致);
 * DashboardGrid 负责定位/拖拽/缩放壳, 不感知具体组件内部。
 */
import type { CSSProperties } from 'react'
import type { ReactNode } from 'react'
import { Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { BarChart3, BellRing, Flame, LineChart, Link2, Sparkles, Target, TrendingUp, TrendingDown, Coins, Repeat } from 'lucide-react'
import type { AlertEvent, OverviewMarket } from '@/lib/api'
import { sealQuality, sealRateText, SEAL_LABELS } from '@/lib/sealQuality'
import { fmtBigNum } from '@/lib/format'
import { toNavItems, type NavItem } from '@/lib/listNav'
import type { DimensionMembersTarget } from '@/components/DimensionMembersDialog'
import { SealedBadge } from '@/components/SealedBadge'
import { scoreColor, fmtPrice, fmtStockPct, pctClass, compactCount, SectionTitle, MiniMetric, KpiCell, StockNameButton } from './shared'
import { EmotionScoreConfigDialog } from './EmotionScoreConfigDialog'
import {
  BreadthBar, DistributionBars, EmotionRadar, LadderMini, StockList, HotRankCard, MonitorWidget,
  stockListNav, rankNav,
} from './widgets'
import { MAX_ITEMS, type DashboardItem, type WidgetType } from './layout'
import { ExternalLinkWidget } from './ExternalLinkWidget'
import { getFrontendDashboardWidgets } from '@/extensions/registry'
import type { FrontendDashboardWidget } from '@/extensions/types'
import { ExtensionBoundary } from '@/extensions/ExtensionBoundary'

/** 渲染上下文: 数据切片与交互回调(由 Dashboard 页提供, 组件不自取数据) */
export interface WidgetCtx {
  data: OverviewMarket
  asOf?: string
  score: number
  hasDepth: boolean
  sealedReady: boolean
  isSealedDegrade: boolean
  hasExtensionRoute: (path: string) => boolean
  /** 来源榜当前选中的 symbol (StockPreviewDialog 高亮), source 如 'gain' | 'concept' | 'alert' */
  activeSymbol: (source: DashboardPreviewSource) => string | undefined
  openStock: (source: DashboardPreviewSource, symbol: string, name?: string, navList?: NavItem[]) => void
  openDimension: (t: DimensionMembersTarget) => void
  openAlert: (ev: AlertEvent, navList?: NavItem[]) => void
}

export type DashboardPreviewSource = 'gain' | 'loss' | 'amount' | 'active' | 'concept' | 'industry' | 'alert' | 'highest-streak' | 'ladder' | 'extension'

export interface WidgetDef {
  id: WidgetType
  label: string
  icon: typeof Flame
  minW: number
  minH: number
  /** 默认尺寸(添加新实例时), 布局默认坐标在 DEFAULT_LAYOUT */
  defW: number
  defH: number
  render: (ctx: WidgetCtx, item: DashboardItem) => ReactNode
}

function sectionCard(children: ReactNode, opts: { className?: string; style?: CSSProperties } = {}): ReactNode {
  return (
    <section
      style={opts.style}
      className={`h-full overflow-hidden rounded-card border border-border bg-surface/80 p-1.5 ${opts.className ?? ''}`}
    >
      {children}
    </section>
  )
}

/** 情绪雷达卡片 — 自带评分口径配置入口 (齿轮 → 对话框)。
 *  单独成组件是因为对话框开关是卡片级状态, 不放进全局 WidgetCtx。 */
function EmotionRadarCard({ ctx }: { ctx: WidgetCtx }) {
  const [configOpen, setConfigOpen] = useState(false)
  return (
    <>
      {sectionCard(
        <>
          <SectionTitle
            icon={Sparkles}
            title="情绪雷达"
            hint={`情绪评分 ${ctx.score}`}
            onConfig={() => setConfigOpen(true)}
            configTitle="配置情绪评分的计算方式"
          />
          <EmotionRadar radar={ctx.data.radar} score={ctx.score} />
        </>,
        { style: { borderColor: `${scoreColor(ctx.score)}40` } },
      )}
      {configOpen && <EmotionScoreConfigDialog onClose={() => setConfigOpen(false)} />}
    </>
  )
}

function ladderHref(ctx: WidgetCtx, direction: 'up' | 'down' = 'up'): string | undefined {
  if (!ctx.hasExtensionRoute('/limit-ladder')) return undefined
  const params = new URLSearchParams({ direction })
  if (ctx.data.as_of) params.set('date', ctx.data.as_of)
  return `/limit-ladder?${params}`
}

function LadderMetric({ to, label, className, children }: {
  to?: string
  label: string
  className: string
  children: ReactNode
}) {
  if (!to) return <span className={className}>{children}</span>
  return (
    <Link to={to} aria-label={label}
      className={`${className} rounded-sm underline decoration-current/30 underline-offset-2 hover:decoration-current focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent`}
    >
      {children}
    </Link>
  )
}

function KpiWidget({ ctx }: { ctx: WidgetCtx }) {
  const { data, hasDepth, isSealedDegrade, sealedReady } = ctx
  const quality = sealQuality(data.limit)
  const strongUp = data.breadth.strong_up ?? 0
  const strongDown = data.breadth.strong_down ?? 0
  const upLadder = ladderHref(ctx)
  const downLadder = ladderHref(ctx, 'down')
  const highestTier = data.limit.tiers.find(t => t.boards === data.limit.max_boards)
  const topStocks = (highestTier?.stocks ?? []).filter(stock => stock.symbol).slice(0, 3)
  const highestBoards = `${data.limit.max_boards || 0}板`
  return (
    <div className="grid h-full grid-cols-3 gap-1 xl:grid-cols-6">
      <KpiCell label="个股涨 / 平 / 跌" value={<><span className="text-bull">{data.breadth.up}</span><span className="text-muted">/</span><span className="text-muted">{data.breadth.flat}</span><span className="text-muted">/</span><span className="text-bear">{data.breadth.down}</span></>} sub={`上涨率 ${data.breadth.up_pct.toFixed(1)}%`} />
      <KpiCell label="强势 / 弱势" value={<><span className="text-bull">{strongUp}</span><span className="text-muted">/</span><span className="text-bear">{strongDown}</span></>} sub="涨跌 ≥3%" />
      <KpiCell
        label={<span className="inline-flex items-center gap-1">涨停 / 跌停{quality === 'missing' || quality === 'unknown' ? <span className="text-warning">{SEAL_LABELS[quality]}</span> : <SealedBadge degraded={isSealedDegrade} hasDepth={hasDepth} isHistorical={!!ctx.asOf} sealedReady={sealedReady} sealedCountsUp={{ real: data.limit.limit_up, fake: data.limit.fake_up ?? 0, pending: 0 }} sealedCountsDown={{ real: data.limit.limit_down, fake: data.limit.fake_down ?? 0, pending: 0 }} rawUp={data.limit.limit_up + (data.limit.fake_up ?? 0)} rawDown={data.limit.limit_down + (data.limit.fake_down ?? 0)} invalidateKeys={['overview-market', 'limit-ladder']} />}</span>}
        value={<>
          <LadderMetric to={upLadder} label={`查看涨停梯队，${data.limit.limit_up}只`} className="text-bull">{data.limit.limit_up}</LadderMetric>
          <span className="text-muted">/</span>
          <LadderMetric to={downLadder} label={`查看跌停梯队，${data.limit.limit_down}只`} className="text-bear">{data.limit.limit_down}</LadderMetric>
        </>}
        sub={`封板率 ${sealRateText(data.limit.seal_rate)}`}
      />
      <KpiCell
        label="最高连板"
        value={<LadderMetric to={upLadder} label={`查看连板梯队，最高${highestBoards}`} className="text-accent">{highestBoards}</LadderMetric>}
        sub={topStocks.length ? (
          <span className="flex gap-1.5">
            {topStocks.map(stock => (
              <StockNameButton key={stock.symbol} symbol={stock.symbol} name={stock.name}
                onClick={(symbol, name) => ctx.openStock('highest-streak', symbol, name, toNavItems(topStocks))}
                className={ctx.activeSymbol('highest-streak') === stock.symbol ? 'text-accent' : 'text-secondary'}
              />
            ))}
          </span>
        ) : `梯队 ${data.limit.tiers.length}`}
      />
      <KpiCell label="成交额" value={fmtBigNum(data.amount.total)} sub={`均额 ${fmtBigNum(data.amount.avg)}`} />
      <KpiCell label="换手 / 量比" value={`${fmtPrice(data.activity.avg_turnover, 1)}% / ${fmtPrice(data.activity.vol_ratio, 2)}`} sub={`高换手 ${data.activity.high_turnover} · 放量占比 ${fmtPrice(data.activity.high_vol_ratio, 1)}%`} tone="accent" />
    </div>
  )
}

function TrendWidget({ ctx }: { ctx: WidgetCtx }) {
  const { data } = ctx
  const { new_high: high, new_low: low } = data.trend
  const missing = !Number.isFinite(high) || !Number.isFinite(low)
  const share = missing ? '数据不全' : high + low === 0 ? '— · 无样本' : `${Math.round(high / (high + low) * 100)}%`
  const tone = missing || high + low === 0 ? 'text-muted' : high >= low ? 'text-bull' : 'text-bear'
  return (
    <div className="flex h-full flex-col">
      <div>
        <SectionTitle icon={LineChart} title="趋势强度"
          action={ctx.hasExtensionRoute('/regime') ? { to: '/regime', label: '市场环境' } : undefined} />
        <div className="grid grid-cols-3 gap-1.5">
          <MiniMetric label="站上MA5" value={`${data.trend.above_ma5_pct.toFixed(0)}%`} cls="text-accent" />
          <MiniMetric label="站上MA20" value={`${data.trend.above_ma20_pct.toFixed(0)}%`} cls="text-accent" />
          <MiniMetric label="站上MA60" value={`${data.trend.above_ma60_pct.toFixed(0)}%`} cls="text-accent" />
          <MiniMetric label="60日新高" value={`${compactCount(data.trend.new_high)}`} cls="text-bull" />
          <MiniMetric label="60日新低" value={`${compactCount(data.trend.new_low)}`} cls="text-bear" />
          <MiniMetric label={<span title="60日新高家数 ÷（60日新高家数 + 60日新低家数）">新高占比</span>} value={share} cls={tone} />
        </div>
      </div>
      <div className="mt-1.5 border-t border-border pt-1.5">
        <SectionTitle icon={Target} title="实用监控" hint="盘中观察" />
        <div className="grid grid-cols-3 gap-1.5">
          <MiniMetric label="炸板" value={`${data.limit.broken ?? '—'}`} cls="text-warning" />
          <MiniMetric label="跌停" value={`${data.limit.limit_down ?? '—'}`} cls="text-bear" />
          <MiniMetric label="站上MA60" value={`${data.trend.above_ma60_pct.toFixed(0)}%`} cls="text-accent" />
          <MiniMetric label="新高/新低" value={`${compactCount(data.trend.new_high)}/${compactCount(data.trend.new_low)}`} cls={tone} />
          <MiniMetric label="高换手数" value={`${data.activity.high_turnover}`} cls="text-accent" />
          <MiniMetric label="放量占比" value={`${fmtPrice(data.activity.high_vol_ratio, 1)}%`} cls="text-accent" />
        </div>
      </div>
    </div>
  )
}

function MonitorSection({ ctx }: { ctx: WidgetCtx }) {
  const monitorHref = ctx.hasExtensionRoute('/monitor') ? '/monitor' : undefined
  return (
    <section className="flex h-full min-h-0 flex-col overflow-hidden rounded-card border border-border bg-surface/80 p-1.5">
      <SectionTitle icon={BellRing} title="监控中心" action={monitorHref ? { to: monitorHref, label: '触发记录' } : undefined} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <MonitorWidget
          monitorHref={monitorHref}
          activeSymbol={ctx.activeSymbol('alert')}
          onStockClick={ctx.openAlert}
        />
      </div>
    </section>
  )
}

/** 外链渲染见 ExternalLinkWidget (registry ext-link 项) */

export const WIDGET_DEFS: WidgetDef[] = [
  {
    id: 'kpi', label: '大盘指标', icon: BarChart3, minW: 6, minH: 2, defW: 12, defH: 2,
    render: ctx => <KpiWidget ctx={ctx} />,
  },
  {
    id: 'distribution', label: '涨跌分布 / 广度', icon: BarChart3, minW: 3, minH: 6, defW: 4, defH: 8,
    render: ctx => sectionCard(
      <>
        <SectionTitle icon={BarChart3} title="涨跌分布 / 广度" hint={`${ctx.data.breadth.total}只`} />
        <DistributionBars rows={ctx.data.distribution} />
        <div className="mt-2">
          <BreadthBar data={ctx.data.breadth} />
        </div>
        <div className="mt-2 grid grid-cols-2 gap-1.5">
          <MiniMetric label="平均涨跌" value={fmtStockPct(ctx.data.breadth.avg_pct)} cls={pctClass(ctx.data.breadth.avg_pct)} />
          <MiniMetric label="中位涨跌" value={fmtStockPct(ctx.data.breadth.median_pct)} cls={pctClass(ctx.data.breadth.median_pct)} />
        </div>
      </>,
    ),
  },
  {
    id: 'radar', label: '情绪雷达', icon: Sparkles, minW: 3, minH: 7, defW: 4, defH: 8,
    render: ctx => <EmotionRadarCard ctx={ctx} />,
  },
  {
    id: 'trend', label: '趋势强度 / 实用监控', icon: LineChart, minW: 3, minH: 6, defW: 4, defH: 8,
    render: ctx => sectionCard(<TrendWidget ctx={ctx} />),
  },
  {
    id: 'concept-rank', label: '概念热度', icon: Flame, minW: 3, minH: 6, defW: 6, defH: 8,
    render: ctx => (
      <HotRankCard title="概念热度" rank={ctx.data.concept_rank}
        configUrl={ctx.hasExtensionRoute('/concept-analysis') ? '/concept-analysis' : undefined}
        activeSymbol={ctx.activeSymbol('concept')}
        onStockClick={(symbol, name) => ctx.openStock('concept', symbol, name, rankNav(ctx.data.concept_rank))}
        onDimensionClick={ctx.openDimension} />
    ),
  },
  {
    id: 'industry-rank', label: '行业热度', icon: Flame, minW: 3, minH: 6, defW: 6, defH: 8,
    render: ctx => (
      <HotRankCard title="行业热度" rank={ctx.data.industry_rank}
        configUrl={ctx.hasExtensionRoute('/industry-analysis') ? '/industry-analysis' : undefined}
        activeSymbol={ctx.activeSymbol('industry')}
        onStockClick={(symbol, name) => ctx.openStock('industry', symbol, name, rankNav(ctx.data.industry_rank))}
        onDimensionClick={ctx.openDimension} />
    ),
  },
  {
    id: 'gainers', label: '涨幅榜', icon: TrendingUp, minW: 2, minH: 7, defW: 3, defH: 10,
    render: ctx => (
      <StockList title="涨幅榜" rows={ctx.data.top_gainers} mode="gain"
        activeSymbol={ctx.activeSymbol('gain')}
        onStockClick={(symbol, name) => ctx.openStock('gain', symbol, name, stockListNav(ctx.data.top_gainers))} />
    ),
  },
  {
    id: 'losers', label: '跌幅榜', icon: TrendingDown, minW: 2, minH: 7, defW: 3, defH: 10,
    render: ctx => (
      <StockList title="跌幅榜" rows={ctx.data.top_losers} mode="loss"
        activeSymbol={ctx.activeSymbol('loss')}
        onStockClick={(symbol, name) => ctx.openStock('loss', symbol, name, stockListNav(ctx.data.top_losers))} />
    ),
  },
  {
    id: 'turnover', label: '成交额榜', icon: Coins, minW: 2, minH: 7, defW: 3, defH: 10,
    render: ctx => (
      <StockList title="成交额榜" rows={ctx.data.turnover_leaders} mode="amount"
        activeSymbol={ctx.activeSymbol('amount')}
        onStockClick={(symbol, name) => ctx.openStock('amount', symbol, name, stockListNav(ctx.data.turnover_leaders))} />
    ),
  },
  {
    id: 'activity', label: '活跃换手', icon: Repeat, minW: 2, minH: 7, defW: 3, defH: 10,
    render: ctx => (
      <StockList title="活跃换手" rows={ctx.data.active_leaders} mode="active"
        activeSymbol={ctx.activeSymbol('active')}
        onStockClick={(symbol, name) => ctx.openStock('active', symbol, name, stockListNav(ctx.data.active_leaders))} />
    ),
  },
  {
    id: 'ladder', label: '涨停梯队', icon: Flame, minW: 3, minH: 6, defW: 4, defH: 8,
    render: ctx => {
      const to = ladderHref(ctx)
      return sectionCard(
        <>
          <SectionTitle icon={Flame} title="涨停梯队"
            action={to ? { to, label: '完整梯队' } : undefined}
            hint={<span className="inline-flex items-center gap-1">{`涨停 ${ctx.data.limit.limit_up}`}{ctx.isSealedDegrade && <span className="text-[9px] px-1 rounded bg-yellow-500/10 text-yellow-600 dark:text-yellow-500">{SEAL_LABELS[sealQuality(ctx.data.limit)]}</span>}</span>}
          />
          <LadderMini limit={ctx.data.limit} activeSymbol={ctx.activeSymbol('ladder')}
            onStockClick={(symbol, name, navList) => ctx.openStock('ladder', symbol, name, navList)}
          />
        </>,
        { className: 'flex min-h-0 flex-col' },
      )
    },
  },
  {
    id: 'monitor', label: '监控中心', icon: BellRing, minW: 2, minH: 6, defW: 4, defH: 10,
    render: ctx => <MonitorSection ctx={ctx} />,
  },
  {
    id: 'ext-link', label: '外部链接', icon: Link2, minW: 2, minH: 5, defW: 6, defH: 10,
    render: (_ctx, item) => <ExternalLinkWidget title={item.p?.title ?? '外部链接'} url={item.p?.url ?? 'about:blank'} />,
  },
]

const _DEF_INDEX = new Map(WIDGET_DEFS.map(d => [d.id, d]))

function extensionDef({ component: Component, ...widget }: FrontendDashboardWidget): WidgetDef {
  return {
    ...widget,
    render: ctx => <ExtensionBoundary extensionId={widget.id}>
      <Suspense fallback={<div className="p-3 text-xs text-muted">正在加载{widget.label}…</div>}>
        <Component asOf={ctx.asOf} turnover={ctx.data.turnover_leaders}
          openStock={(symbol, name) => ctx.openStock('extension', symbol, name)} />
      </Suspense>
    </ExtensionBoundary>,
  }
}

export function listWidgetDefs(): WidgetDef[] {
  return [...WIDGET_DEFS, ...getFrontendDashboardWidgets().map(extensionDef)]
}

export function widgetDef(id: WidgetType): WidgetDef | undefined {
  const builtin = _DEF_INDEX.get(id)
  if (builtin) return builtin
  const extension = getFrontendDashboardWidgets().find(widget => widget.id === id)
  return extension && extensionDef(extension)
}

export function isKnownWidgetType(t: string): boolean {
  return !!widgetDef(t as WidgetType)
}

export function minSizeOf(t: WidgetType): { w: number; h: number } {
  const d = widgetDef(t)
  return { w: d?.minW ?? 2, h: d?.minH ?? 4 }
}

/** 核心看板以大盘指标起头，启用市场概况扩展时在其上方留出主要指数与全球市场的位置。 */
export const DEFAULT_LAYOUT: DashboardItem[] = [
  { i: 'kpi', t: 'kpi', x: 0, y: 0, w: 12, h: 2 },
  { i: 'distribution', t: 'distribution', x: 0, y: 2, w: 3, h: 8 },
  { i: 'radar', t: 'radar', x: 3, y: 2, w: 3, h: 8 },
  { i: 'trend', t: 'trend', x: 6, y: 2, w: 3, h: 8 },
  { i: 'ladder', t: 'ladder', x: 9, y: 2, w: 3, h: 8 },
  { i: 'concept-rank', t: 'concept-rank', x: 0, y: 10, w: 4, h: 9 },
  { i: 'industry-rank', t: 'industry-rank', x: 4, y: 10, w: 4, h: 9 },
  { i: 'monitor', t: 'monitor', x: 8, y: 10, w: 4, h: 22 },
  { i: 'gainers', t: 'gainers', x: 0, y: 19, w: 2, h: 13 },
  { i: 'losers', t: 'losers', x: 2, y: 19, w: 2, h: 13 },
  { i: 'turnover', t: 'turnover', x: 4, y: 19, w: 2, h: 13 },
  { i: 'activity', t: 'activity', x: 6, y: 19, w: 2, h: 13 },
]

export function getDefaultDashboardLayout(): DashboardItem[] {
  const widgets = getFrontendDashboardWidgets().filter(widget => widget.default)
  const lead = widgets.find(widget => widget.id === 'ext.market-context.indices')
  const topRows = lead?.defH ?? 0
  const base = DEFAULT_LAYOUT.map(item => ({ ...item, y: item.y + topRows }))
  let y = Math.max(...base.map(item => item.y + item.h))
  const extra = widgets.filter(widget => widget !== lead).map(widget => {
    const item = { i: widget.id, t: widget.id, x: 0, y, w: widget.defW, h: widget.defH }
    y += widget.defH
    return item
  })
  if (lead) base.unshift({ i: lead.id, t: lead.id, x: 0, y: 0, w: lead.defW, h: lead.defH })
  return [...base, ...extra].slice(0, MAX_ITEMS)
}
