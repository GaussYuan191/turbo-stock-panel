import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { BookOpen, Check, Copy, FolderPlus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from '@/components/Toast'
import { WatchlistAddMenu } from '@/components/WatchlistAddMenu'
import {
  api,
  type ResearchDipCandidate,
  type ResearchFirstYinItem,
  type TrendWorkbenchItem,
} from '@/lib/api'
import { fmtPct, fmtPrice } from '@/lib/format'
import { QK } from '@/lib/queryKeys'

export function QuickWatchlistButton({
  symbol,
  name,
  watched,
  note = '',
  compact = false,
}: {
  symbol: string
  name?: string | null
  watched: boolean
  note?: string
  compact?: boolean
}) {
  const queries = useQueryClient()
  const add = useMutation({
    mutationFn: (groupId: string | null) => api.watchlistAdd(symbol, note, groupId),
    onSuccess: () => {
      void queries.invalidateQueries({ queryKey: QK.watchlist })
      void queries.invalidateQueries({ queryKey: QK.trendWorkbench })
      void queries.invalidateQueries({ queryKey: ['research-observation-trends'] })
      toast(`已将 ${name || symbol} 加入自选观察池`, 'success')
    },
    onError: err => {
      toast(err instanceof Error ? err.message : '加入自选失败', 'error')
    },
  })

  if (watched) {
    return (
      <span className="inline-flex items-center gap-1 rounded-btn border border-accent/30 bg-accent/10 px-2 py-1 text-xs text-accent whitespace-nowrap">
        <Check className="h-3 w-3" aria-hidden="true" />
        已入池
      </span>
    )
  }

  return (
    <WatchlistAddMenu
      onSelect={groupId => add.mutate(groupId)}
      disabled={add.isPending}
      title="加入自选观察池"
      ariaLabel={`将 ${name || symbol} 加入自选观察池`}
      triggerClassName={
        compact
          ? 'inline-flex items-center gap-1 rounded-btn border border-border px-2 py-1 text-xs text-secondary hover:border-accent hover:text-accent disabled:opacity-50 whitespace-nowrap'
          : 'inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs text-foreground hover:border-accent hover:text-accent disabled:opacity-50 whitespace-nowrap'
      }
    >
      <FolderPlus className="h-3.5 w-3.5" aria-hidden="true" />
      <span>{add.isPending ? '加入中…' : '加入观察池'}</span>
    </WatchlistAddMenu>
  )
}

export function CopyPlanButton({
  plan,
  label = '复制计划',
  showJournalLink = false,
  compact = false,
}: {
  plan: string
  label?: string
  showJournalLink?: boolean
  compact?: boolean
}) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard?.writeText(plan)
      setCopied(true)
      toast('已复制交易计划，可粘贴到复盘总结', 'success')
      setTimeout(() => setCopied(false), 1800)
    } catch {
      toast('复制失败，请手动复制文本', 'error')
    }
  }

  return (
    <div className="inline-flex items-center gap-2">
      <button
        type="button"
        onClick={() => void copy()}
        className={
          compact
            ? 'inline-flex items-center gap-1 rounded-btn border border-border px-2 py-1 text-xs text-secondary hover:border-accent hover:text-accent whitespace-nowrap'
            : 'inline-flex h-8 items-center gap-1.5 rounded-btn border border-border bg-surface px-2.5 text-xs text-foreground hover:border-accent hover:text-accent whitespace-nowrap'
        }
      >
        {copied ? <Check className="h-3.5 w-3.5 text-bull" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
        <span>{copied ? '已复制' : label}</span>
      </button>
      {showJournalLink && (
        <Link
          to="/journal"
          className="inline-flex h-8 items-center gap-1 rounded-btn border border-border px-2.5 text-xs text-secondary hover:border-accent hover:text-accent whitespace-nowrap"
        >
          <BookOpen className="h-3.5 w-3.5" aria-hidden="true" />
          <span>去复盘总结</span>
        </Link>
      )}
    </div>
  )
}

export function buildDipBuyPlan(item: ResearchDipCandidate): string {
  const title = `${item.name || item.symbol} (${item.symbol})`
  const anchorLabel = item.support_line === 'ma10' ? 'MA10' : 'MA20'
  const anchorVal = item.support_line === 'ma10' ? item.ma10 : item.ma20
  const stopBuf = item.stop_buffer_ma30 != null ? fmtPct(-Math.abs(item.stop_buffer_ma30)) : '—'
  const rrSpace = item.high_20d && item.close > item.ma30
    ? `${((item.high_20d - item.close) / Math.max(0.01, item.close - item.ma30)).toFixed(2)}:1`
    : '—'
  const volNote = item.vol_ratio_5d != null ? `，5日量比 ${item.vol_ratio_5d.toFixed(2)}` : ''
  return `[低吸雷达计划] ${title} · 质量分 ${item.setup_score ?? '—'}/100 · 近30日${item.recent_boards}板\n`
    + `- If 次日分时回踩 ${anchorLabel} (${fmtPrice(anchorVal)}) 附近且缩量承接（参考现价 ${fmtPrice(item.close)}${volNote}），Then 试错低吸 1 笔；\n`
    + `- 防守止损线：收盘跌破 MA30 (${fmtPrice(item.ma30)}，缓冲 ${stopBuf}) 无条件减仓/离场；\n`
    + `- 目标与盈亏比：前高压力 ${fmtPrice(item.high_20d)}，理论盈亏比约 ${rrSpace}。`
}

export function buildFirstYinPlan(item: ResearchFirstYinItem): string {
  const title = `${item.name || item.symbol} (${item.symbol})`
  const confirm = fmtPrice(item.confirm_line)
  const failure = fmtPrice(item.failure_line)
  const ratio = item.turnover_ratio != null ? `${item.turnover_ratio.toFixed(2)} 倍` : '—'
  return `[首阴回踩计划] ${title} · ${item.peak_boards}板高标 · 分歧日 ${item.divergence_date}（换手比 ${ratio}）\n`
    + `- If 收盘站上确认线 ${confirm}（反包转强），Then 确认弱转强信号，跟踪二波机会；\n`
    + `- Else If 在 ${failure} ~ ${confirm} 区间震荡且缩量，Then 继续观察（最多 3 个交易日修复窗口）；\n`
    + `- Else 收盘跌破失效线 ${failure} 或窗口期满未站上，Then 判定修复失败放弃跟踪。`
}

export function buildTrendRadarPlan(item: TrendWorkbenchItem): string {
  const title = `${item.name || item.symbol} (${item.symbol})`
  const ma20 = fmtPrice(item.metrics?.ma20)
  const ma60 = fmtPrice(item.metrics?.ma60)
  const excess = fmtPct(item.excess_20d)
  return `[趋势跟踪计划] ${title} · 评分 ${item.score ?? '—'}（5日 ${item.delta_5d ?? '—'} / 20日超额 ${excess}）\n`
    + `- 核心均线锚：MA20 = ${ma20}（偏离 ${fmtPct(item.metrics?.dist_ma20)}），MA60 = ${ma60}（偏离 ${fmtPct(item.metrics?.dist_ma60)}）；\n`
    + `- If 回踩 MA20 (${ma20}) 不破且评分维持 70+，Then 顺势持仓或逢回踩关注；\n`
    + `- If 收盘有效跌破 MA60 (${ma60}) 或 5 日评分连续走弱（≤-8），Then 按风控纪律减仓避险。`
}
