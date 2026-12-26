import { Settings2, TrendingDown, RadioTower } from 'lucide-react'
import { motion } from 'framer-motion'
import { storage } from '@/lib/storage'
import { regimeBadgeCls, regimeShortLabel } from '@/lib/strategyRegime'

// ===== 卡片尺寸 =====

export type CardSize = 'mini' | 'normal' | 'large' | 'hidden'

export function loadCardSize(): CardSize {
  const v = storage.screenerCardSize.get('normal')
  if (v === 'mini' || v === 'normal' || v === 'large' || v === 'hidden') return v
  return 'normal'
}

const CARD_STYLES: Record<CardSize, {
  wrap: string
  card: string
  name: string
  count: string
  desc: string
  icon: string
}> = {
  mini: {
    wrap: 'grid-cols-[repeat(auto-fill,minmax(min(100%,196px),1fr))] gap-1.5',
    card: 'flex items-center justify-between gap-1.5 w-full min-w-0 px-2.5 py-1 rounded-lg',
    name: 'text-[10px]',
    count: 'text-[11px]',
    desc: '',
    icon: 'h-3 w-3',
  },
  normal: {
    wrap: 'grid-cols-[repeat(auto-fill,minmax(min(100%,288px),1fr))] gap-2',
    card: 'relative flex flex-col justify-between w-full min-w-0 pl-3 pr-12 py-2 rounded-lg',
    name: 'text-xs',
    count: 'text-xs',
    desc: 'text-[10px] text-muted leading-tight truncate min-w-0 flex-1',
    icon: 'h-3.5 w-3.5',
  },
  large: {
    wrap: 'grid-cols-[repeat(auto-fill,minmax(min(100%,280px),1fr))] gap-2.5',
    card: 'relative flex flex-col justify-between w-full min-w-0 pl-3.5 pr-12 py-2.5 rounded-btn',
    name: 'text-xs',
    count: 'text-lg font-mono font-bold tabular-nums',
    desc: 'text-[10px] text-muted leading-tight mt-0.5 line-clamp-1 min-w-0 w-full',
    icon: 'h-3.5 w-3.5',
  },
  hidden: {
    wrap: '',
    card: '',
    name: '',
    count: '',
    desc: '',
    icon: '',
  },
}

export { CARD_STYLES }

/** 获取卡片容器的响应式等宽网格样式 */
export function cardWrapCls(size: CardSize): string {
  if (size === 'hidden') return ''
  return `grid ${CARD_STYLES[size].wrap}`
}

// ===== 来源标签 =====

const SRC_MAP: Record<string, string> = { builtin: '内置', custom: '自定义', ai: 'AI', composite: '叠加' }
const MINI_SRC_MAP: Record<string, string> = { builtin: '内', custom: '自', ai: 'AI', composite: '叠' }
const BADGE_CLS_MAP: Record<string, string> = {
  builtin: 'bg-sky-500/10 text-sky-400 border-sky-500/30',
  ai: 'bg-purple-500/10 text-purple-400 border-purple-500/30',
  custom: 'bg-amber-400/10 text-amber-400 border-amber-400/30',
  composite: 'bg-teal-500/10 text-teal-400 border-teal-500/30',
}

// ===== 市场风格标签 (共享定义见 @/lib/strategyRegime) =====

function formatReturnPct(val: number): string {
  return `${val >= 0 ? '+' : ''}${val.toFixed(1)}%`
}

// ===== 策略卡片 =====

interface StrategyCardProps {
  name: string
  description?: string
  source?: string
  active: boolean
  count?: number
  /** 今日曾命中总数 */
  everMatched?: number
  /** 今日已失效数 (曾命中 - 当前命中) */
  expiredCount?: number
  loading: boolean
  cardSize: CardSize
  onRun: () => void
  disabled: boolean
  onSettings: () => void
  /** 是否已加入策略监控 */
  monitored?: boolean
  /** 切换策略监控 (点击 RadioTower 图标) */
  onToggleMonitor?: () => void
  /** 周期徽章 (如 '分钟'); 日线策略不传 */
  timeframeBadge?: string
  dataTime?: string
  /** 后台计算中 (渐进式 run_all): 数字未出时显示脉冲占位 */
  computing?: boolean
  /** 等待运行 (自动计算关闭/失败时的分钟策略): 数字未出时显示「待计算」点击引导 */
  awaitRun?: boolean
  /** 市场风格标签 (稳健策略/牛市进攻/熊市防守/震荡套利/弱势待优化/样本不足) */
  regimeLabel?: string | null
  /** 验证区间累计收益率 (%) */
  returnPct?: number | null
  /** 同标签内收益率排名 */
  regimeRank?: number | null
  /** 验证详情悬浮提示 */
  validationTitle?: string
  /** 策略守护健康状态 (watch / retired) */
  guardianStatus?: string | null
  /** 策略守护最近退化比例 (小数) */
  guardianDegradationPct?: number | null
}

export function StrategyCard({
  name, description, source, active, count, expiredCount,
  loading, cardSize,
  onRun, disabled, onSettings, monitored, onToggleMonitor, timeframeBadge, dataTime, computing, awaitRun,
  regimeLabel, returnPct, regimeRank, validationTitle,
  guardianStatus, guardianDegradationPct,
}: StrategyCardProps) {
  const isGuardianWarn = guardianStatus === 'watch' || guardianStatus === 'retired'
  const guardianLabel = guardianStatus === 'retired' ? '退役·停用' : '观察·降权'
  const guardianTitle = isGuardianWarn
    ? `策略守护状态: ${guardianStatus === 'retired' ? '已退役（建议停用）' : '观察期（建议降权）'}${typeof guardianDegradationPct === 'number' ? ` · 退化 ${(guardianDegradationPct * 100).toFixed(1)}%` : ''}`
    : undefined
  const guardianBadgeCls = guardianStatus === 'retired'
    ? 'border-danger/40 bg-danger/10 text-danger'
    : 'border-warning/40 bg-warning/10 text-warning'
  const cs = CARD_STYLES[cardSize]
  const activeCls = active
    ? 'border-accent/50 bg-accent/10 shadow-[0_0_10px_rgba(59,130,246,0.1)]'
    : 'border-border bg-surface hover:border-accent/40 hover:bg-accent/[0.03]'
  const countCls = count === 0
    ? 'text-muted'
    : 'bg-gradient-to-r from-amber-400 to-orange-500 bg-clip-text text-transparent'
  const srcLabel = cardSize === 'mini' ? (MINI_SRC_MAP[source ?? ''] ?? '自') : (SRC_MAP[source ?? ''] ?? '自定义')
  const badgeCls = BADGE_CLS_MAP[source ?? 'custom'] ?? BADGE_CLS_MAP.custom
  const regimeCls = regimeBadgeCls(regimeLabel)
  const regimeText = regimeShortLabel(regimeLabel)
  const hasReturn = returnPct != null && Number.isFinite(returnPct)
  const returnCls = hasReturn ? (returnPct >= 0 ? 'text-bull' : 'text-bear') : ''

  // 失效数 > 0 时显示
  const hasExpired = expiredCount != null && expiredCount > 0

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.95 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: 0.12, ease: [0.16, 1, 0.3, 1] }}
      title={validationTitle}
      className={`${cs.card} border transition-all duration-150 text-left group ${activeCls}`}
    >
      {cardSize === 'large' ? (
        <>
          <button onClick={onRun} disabled={disabled}
            className="flex flex-col items-start cursor-pointer disabled:opacity-50 disabled:cursor-wait w-full min-w-0 text-left">
            <div className="flex items-center gap-1.5 w-full min-w-0">
              <span className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${badgeCls}`}>{srcLabel}</span>
              {timeframeBadge && (
                <span className="text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 border-sky-500/30 bg-sky-500/10 text-sky-400">{timeframeBadge}</span>
              )}
              {isGuardianWarn && (
                <span title={guardianTitle} className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${guardianBadgeCls}`}>{guardianLabel}</span>
              )}
              <span className="text-xs font-medium truncate flex-1 min-w-0 text-foreground">{name}</span>
            </div>
            {(regimeLabel || hasReturn) && (
              <div className="flex items-center gap-1.5 mt-1 w-full min-w-0">
                {regimeLabel && (
                  <span className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${regimeCls}`}>{regimeLabel}</span>
                )}
                {regimeRank != null && (
                  <span className="text-[9px] font-mono text-muted shrink-0">#{regimeRank}</span>
                )}
                {hasReturn && (
                  <span className={`text-[10px] font-mono font-semibold tabular-nums shrink-0 ${returnCls}`}>
                    {formatReturnPct(returnPct)}
                  </span>
                )}
              </div>
            )}
            {description && (
              <span className={cs.desc}>{description}</span>
            )}
            <div className="mt-1.5 flex items-center justify-between gap-2 w-full min-w-0">
              <div className="flex items-center gap-2 min-w-0">
                {count != null && !loading && (
                  <>
                    <div className="flex items-center gap-1">
                      <span className={`text-sm font-mono font-bold tabular-nums ${countCls}`}>{count}</span>
                      <span className="text-[10px] text-muted">只</span>
                    </div>
                    {hasExpired && (
                      <div className="flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-red-500/8 border border-red-500/15">
                        <TrendingDown className="h-2.5 w-2.5 text-red-400" />
                        <span className="text-[10px] font-mono font-medium text-red-400">{expiredCount}</span>
                      </div>
                    )}
                  </>
                )}
                {count == null && !loading && computing && (
                  <span className="text-sm font-mono font-bold text-muted/50 animate-pulse">···</span>
                )}
                {count == null && !loading && !computing && awaitRun && (
                  <span className="text-[10px] text-muted/60 transition-colors group-hover:text-accent/80" title="自动计算未开启或失败 — 点击卡片实时计算">待计算</span>
                )}
                {loading && <div className="h-4 w-10 rounded bg-elevated animate-pulse" />}
              </div>
              {dataTime && <span className="shrink-0 text-[10px] tabular-nums text-muted/80 truncate" title={dataTime}>{dataTime}</span>}
            </div>
          </button>
        </>
      ) : cardSize === 'normal' ? (
        <>
          <button onClick={onRun} disabled={disabled}
            className="flex flex-col items-start cursor-pointer disabled:opacity-50 disabled:cursor-wait w-full min-w-0 text-left">
            <div className="flex items-center gap-1.5 w-full min-w-0">
              <span className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${badgeCls}`}>{srcLabel}</span>
              {timeframeBadge && (
                <span className="text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 border-sky-500/30 bg-sky-500/10 text-sky-400">{timeframeBadge}</span>
              )}
              {isGuardianWarn && (
                <span title={guardianTitle} className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${guardianBadgeCls}`}>{guardianLabel}</span>
              )}
              <span className="text-xs font-medium truncate flex-1 min-w-0 text-foreground">{name}</span>
              {count != null && !loading && (
                <span className={`text-xs font-mono font-bold tabular-nums shrink-0 ${countCls}`}>{count}</span>
              )}
              {count == null && !loading && computing && (
                <span className="text-xs font-mono font-bold text-muted/50 animate-pulse shrink-0">···</span>
              )}
              {count == null && !loading && !computing && awaitRun && (
                <span className="text-[10px] text-muted/60 transition-colors group-hover:text-accent/80 shrink-0" title="自动计算未开启或失败 — 点击卡片实时计算">待计算</span>
              )}
              {loading && <span className="w-5 h-3 rounded bg-elevated animate-pulse shrink-0" />}
            </div>
            <div className="flex items-center gap-1.5 mt-1 w-full min-w-0">
              {regimeLabel && (
                <span className={`text-[9px] px-1 py-px rounded border font-medium leading-tight shrink-0 ${regimeCls}`}>{regimeText}</span>
              )}
              {regimeRank != null && (
                <span className="text-[9px] font-mono text-muted shrink-0">#{regimeRank}</span>
              )}
              {hasReturn && (
                <span className={`text-[10px] font-mono font-semibold tabular-nums shrink-0 ${returnCls}`}>
                  {formatReturnPct(returnPct)}
                </span>
              )}
              {description && (
                <span className={cs.desc}>{description}</span>
              )}
            </div>
            {(dataTime || hasExpired) && (
              <div className="flex items-center justify-between gap-2 mt-1 w-full min-w-0">
                {dataTime ? (
                  <span className="text-[10px] tabular-nums text-muted/80 truncate min-w-0" title={dataTime}>{dataTime}</span>
                ) : <span />}
                {hasExpired && (
                  <span className="text-[9px] font-mono text-red-400/80 shrink-0">{'-' + expiredCount}</span>
                )}
              </div>
            )}
          </button>
        </>
      ) : (
        /* mini */
        <>
          <button onClick={onRun} disabled={disabled}
            className="flex items-center gap-1 cursor-pointer disabled:opacity-50 disabled:cursor-wait flex-1 min-w-0 text-left">
            <span className="text-[8px] px-0.5 rounded bg-secondary/10 text-muted border border-border font-medium leading-tight shrink-0">{srcLabel}</span>
            {isGuardianWarn && (
              <span title={guardianTitle} className={`text-[8px] px-0.5 rounded border font-medium leading-tight shrink-0 ${guardianBadgeCls}`}>{guardianStatus === 'retired' ? '退' : '察'}</span>
            )}
            <span className="text-[10px] font-medium truncate flex-1 min-w-0 text-foreground">{name}</span>
            {hasReturn && (
              <span className={`text-[9px] font-mono font-medium tabular-nums shrink-0 ${returnCls}`}>
                {formatReturnPct(returnPct)}
              </span>
            )}
            {count != null && !loading && (
              <span className={`text-xs font-mono font-bold tabular-nums shrink-0 ${countCls}`}>{count}</span>
            )}
            {count == null && !loading && computing && (
              <span className="text-xs font-mono font-bold text-muted/50 animate-pulse shrink-0">···</span>
            )}
            {count == null && !loading && !computing && awaitRun && (
              <span className="text-[9px] text-muted/60 transition-colors group-hover:text-accent/80 shrink-0" title="自动计算未开启或失败 — 点击卡片实时计算">待算</span>
            )}
            {hasExpired && (
              <span className="text-[9px] font-mono text-red-400/70 shrink-0">{'-' + expiredCount}</span>
            )}
            {loading && <span className="w-4 h-2.5 rounded bg-elevated animate-pulse shrink-0" />}
          </button>
        </>
      )}
      <div className={cardSize === 'mini' ? 'flex shrink-0 items-center gap-0.5' : 'absolute right-1.5 top-1.5 flex items-center gap-0.5'}>
        {onToggleMonitor && <button onClick={event => { event.stopPropagation(); onToggleMonitor() }}
          className="relative rounded p-0.5 transition-colors hover:bg-elevated" title={monitored ? '取消策略监控' : '开启策略监控'}>
          <RadioTower className={`h-3 w-3 transition-colors ${monitored ? 'text-accent' : 'text-muted hover:text-accent'}`} />
          {monitored && <span className="absolute inset-0 rounded bg-accent/20 animate-ping" />}
        </button>}
        <button onClick={event => { event.stopPropagation(); onSettings() }} title="策略设置" className="rounded p-0.5 transition-colors hover:bg-elevated">
          <Settings2 className="h-3 w-3 text-muted hover:text-accent" />
        </button>
      </div>
    </motion.div>
  )
}
