import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { BookOpenCheck, ChevronDown, ChevronUp, Copy, ExternalLink, Quote, Sparkles } from 'lucide-react'
import type { JournalSnapshotPayload } from '@/lib/api'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

type RecapItem = JournalSnapshotPayload['snapshot']['recaps'][number]

const SLOT_LABELS: Record<string, string> = {
  pre_open: '09:26 盘前',
  morning: '10:00 早盘',
  midday: '12:55 午盘',
  late_session: '14:30 尾盘',
  post_close: '16:00 盘后',
}

export function AiRecapReferenceCard({
  tradeDate,
  recaps,
  selectedRecapId,
  onSelectRecapId,
  onQuoteToMarketRead,
}: {
  tradeDate: string
  recaps: RecapItem[]
  selectedRecapId: string | null
  onSelectRecapId: (id: string) => void
  onQuoteToMarketRead: (text: string) => void
}) {
  const [expanded, setExpanded] = useState(true)

  const activeRecap = useMemo(() => {
    if (recaps.length === 0) return null
    if (selectedRecapId) {
      const hit = recaps.find(r => r.id === selectedRecapId)
      if (hit) return hit
    }
    return recaps[recaps.length - 1]
  }, [recaps, selectedRecapId])

  useEffect(() => {
    if (activeRecap && selectedRecapId !== activeRecap.id) {
      onSelectRecapId(activeRecap.id)
    }
  }, [activeRecap, selectedRecapId, onSelectRecapId])

  if (recaps.length === 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-dashed border-border bg-surface/60 px-4 py-3 text-xs">
        <div className="flex items-center gap-2 text-secondary">
          <BookOpenCheck className="h-4 w-4 text-muted" />
          <span>{tradeDate || '当日'} 尚未归档 AI 大盘复盘报告，可先生成盘后/盘中复盘作为写作参考。</span>
        </div>
        <Link
          to={tradeDate ? `/review` : '/review'}
          className="inline-flex items-center gap-1 rounded-btn border border-accent/35 bg-accent/10 px-2.5 py-1 text-[11px] font-medium text-accent hover:bg-accent/20"
        >
          <Sparkles className="h-3 w-3" />前往 AI 复盘生成
        </Link>
      </div>
    )
  }

  const slotLabel = activeRecap ? (SLOT_LABELS[activeRecap.slot] || activeRecap.slot) : ''
  const fullText = (activeRecap?.content || activeRecap?.excerpt || activeRecap?.summary || '').trim()

  const handleCopy = async () => {
    if (!fullText) return
    try {
      await navigator.clipboard.writeText(fullText)
      toast(`已复制 ${slotLabel} AI 复盘全文`, 'success')
    } catch {
      toast('复制失败', 'error')
    }
  }

  const handleQuote = () => {
    if (!activeRecap) return
    const snippet = activeRecap.summary || activeRecap.excerpt || fullText.slice(0, 280)
    if (!snippet) return
    onQuoteToMarketRead(`【参考 ${slotLabel} AI复盘】${snippet}`)
  }

  return (
    <div className="rounded-card border border-border bg-surface/90 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-foreground">
            <BookOpenCheck className="h-4 w-4 text-accent" />
            今日 AI 复盘参考
          </span>
          <div className="flex flex-wrap items-center gap-1">
            {recaps.map(r => {
              const isActive = activeRecap?.id === r.id
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => {
                    onSelectRecapId(r.id)
                    setExpanded(true)
                  }}
                  className={cn(
                    'rounded-btn border px-2 py-0.5 text-[11px] transition-colors',
                    isActive
                      ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                      : 'border-border bg-elevated/60 text-secondary hover:text-foreground',
                  )}
                >
                  {SLOT_LABELS[r.slot] || r.slot}
                </button>
              )
            })}
          </div>
          {activeRecap?.emotion_label && (
            <span className="rounded border border-accent/25 bg-accent/10 px-1.5 py-0.5 text-[10px] text-accent">
              情绪 {activeRecap.emotion_score ?? '—'} · {activeRecap.emotion_label}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={handleQuote}
            disabled={!fullText}
            className="inline-flex items-center gap-1 rounded-btn border border-accent/35 bg-accent/10 px-2 py-1 text-[11px] text-accent hover:bg-accent/20 disabled:opacity-40"
            title="将本篇 AI 复盘摘要引用到第 1 段编辑器"
          >
            <Quote className="h-3 w-3" />引用摘要到第1段
          </button>
          <button
            type="button"
            onClick={handleCopy}
            disabled={!fullText}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground disabled:opacity-40"
          >
            <Copy className="h-3 w-3" />复制
          </button>
          <Link
            to="/review"
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
            title="跳转到 AI 大盘复盘页面"
          >
            <ExternalLink className="h-3 w-3" />复盘页
          </Link>
          <button
            type="button"
            onClick={() => setExpanded(v => !v)}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2 py-1 text-[11px] text-secondary hover:text-foreground"
          >
            {expanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
            {expanded ? '收起正文' : '展开全文'}
          </button>
        </div>
      </div>

      {activeRecap?.summary && (
        <div className="border-b border-border/50 bg-elevated/30 px-4 py-2 text-[11px] text-secondary">
          <span className="font-medium text-foreground">一句话概要：</span>
          {activeRecap.summary}
        </div>
      )}

      {expanded && (
        <div className="max-h-[24rem] overflow-y-auto px-4 py-3 text-xs leading-relaxed">
          {fullText ? (
            <MarkdownRenderer content={fullText} />
          ) : (
            <p className="text-muted">该条复盘记录暂无正文内容。</p>
          )}
        </div>
      )}
    </div>
  )
}
