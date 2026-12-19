import { Check, Copy, RefreshCw, Sparkles, Square, Wand2 } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'

export function AiDraftPanel({
  rawNotes,
  onChangeRawNotes,
  draftText,
  streaming,
  error,
  onStart,
  onStop,
  onApplyToEditor,
}: {
  rawNotes: string
  onChangeRawNotes: (val: string) => void
  draftText: string
  streaming: boolean
  error: string
  onStart: () => void
  onStop: () => void
  onApplyToEditor: () => void
}) {
  const handleCopy = async () => {
    if (!draftText) return
    try {
      await navigator.clipboard.writeText(draftText)
      toast('已复制 AI 初稿', 'success')
    } catch {
      toast('复制失败', 'error')
    }
  }

  return (
    <div className="rounded-card border border-accent/30 bg-gradient-to-br from-accent/5 via-surface to-surface p-3.5 space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
          <Sparkles className="h-4 w-4 text-accent" />
          AI 复盘起草助手（融合当日走势底稿 + 昨日预案验真 + 盘中碎碎念）
        </div>
        <div className="flex items-center gap-1.5">
          {streaming ? (
            <button
              type="button"
              onClick={onStop}
              className="inline-flex items-center gap-1 rounded-btn border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-[11px] text-rose-700 dark:text-rose-400 hover:bg-rose-500/20"
            >
              <Square className="h-3 w-3" />停止生成
            </button>
          ) : (
            <button
              type="button"
              onClick={onStart}
              className="inline-flex items-center gap-1 rounded-btn bg-accent px-3 py-1 text-[11px] font-medium text-white shadow-sm hover:bg-accent/90"
            >
              <Wand2 className="h-3 w-3" />
              {draftText ? '重新起草' : '生成四段初稿'}
            </button>
          )}
        </div>
      </div>

      <div>
        <textarea
          rows={2}
          value={rawNotes}
          onChange={e => onChangeRawNotes(e.target.value)}
          placeholder="输入盘中零碎思考、真实成交价格或纠结之处（例如：早盘看到算力回流追高某票被套2%，下午忍痛砍在分时低点；没配置 AI 时也可跳过本面板纯手工填写）…"
          className="w-full rounded-btn border border-border bg-surface px-3 py-1.5 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
        />
      </div>

      {error && (
        <div className="rounded border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
          <DataRecoveryHint
            compact
            message={`${error}（提示：未配置 AI Key 时仍可正常使用全部手动总结、日历与行为统计功能）`}
            actions={[{ label: '前往 AI 配置', to: '/settings?tab=ai' }]}
          />
        </div>
      )}

      {(streaming || draftText) && (
        <div className="rounded-btn border border-border bg-surface/90">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 px-3 py-1.5">
            <span className="inline-flex items-center gap-1.5 text-[11px] text-secondary">
              {streaming && <RefreshCw className="h-3 w-3 animate-spin text-accent" />}
              {streaming ? '正在结合客观底稿生成第一人称复盘初稿…' : 'AI 初稿已就绪'}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleCopy}
                disabled={!draftText}
                className="inline-flex items-center gap-1 rounded border border-border bg-elevated px-2 py-0.5 text-[11px] text-secondary hover:text-foreground disabled:opacity-40"
              >
                <Copy className="h-3 w-3" />复制
              </button>
              <button
                type="button"
                onClick={onApplyToEditor}
                disabled={!draftText || streaming}
                className={cn(
                  'inline-flex items-center gap-1 rounded px-2.5 py-0.5 text-[11px] font-medium transition-colors disabled:opacity-40',
                  'border border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/25',
                )}
              >
                <Check className="h-3 w-3" />一键填入四段编辑器
              </button>
            </div>
          </div>
          <div className="max-h-72 overflow-y-auto px-4 py-3 text-xs">
            <MarkdownRenderer content={draftText || '…'} />
          </div>
        </div>
      )}
    </div>
  )
}
