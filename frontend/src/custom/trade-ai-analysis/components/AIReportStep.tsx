import { useState } from 'react'
import { AlertCircle, CheckSquare, Code2, Download, Eye, Loader2, Scale, Sparkles, Square } from 'lucide-react'
import { Link } from 'react-router-dom'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import type { TradeAIConsistencyRow, TradeAISuggestion } from '@/lib/api'
import { cn } from '@/lib/cn'
import { AIProgressBanner, type AIProgressStatus } from './AIProgressBanner'

interface Props {
  markdown: string
  consistencyRows: TradeAIConsistencyRow[]
  suggestions: TradeAISuggestion[]
  acceptedIds: string[]
  streaming: boolean
  error: string | null
  aiConfigured: boolean
  aiStatus: AIProgressStatus
  aiProgress: number
  aiStageLabel: string
  aiElapsedSec: number
  aiModel?: string
  onToggleSuggestion: (id: string) => void
  onSelectAllSuggestions: (selected: boolean) => void
  onRunAnalyze: () => void
  onStop: () => void
  onGenerateStrategy: (mode: 'optimized' | 'faithful') => void
  generating: boolean
}

const PRIORITY_STYLE: Record<string, string> = {
  P0: 'border-danger/40 bg-danger/10 text-danger',
  P1: 'border-warning/40 bg-warning/10 text-warning',
  P2: 'border-accent/40 bg-accent/10 text-accent',
}

const RATING_STYLE: Record<string, string> = {
  一致: 'border-success/30 bg-success/10 text-success',
  轻微偏差: 'border-warning/30 bg-warning/10 text-warning',
  显著偏差: 'border-danger/30 bg-danger/10 text-danger',
  样本不足: 'border-border bg-elevated text-secondary',
}

export function AIReportStep({
  markdown,
  consistencyRows,
  suggestions,
  acceptedIds,
  streaming,
  error,
  aiConfigured,
  aiStatus,
  aiProgress,
  aiStageLabel,
  aiElapsedSec,
  aiModel,
  onToggleSuggestion,
  onSelectAllSuggestions,
  onRunAnalyze,
  onStop,
  onGenerateStrategy,
  generating,
}: Props) {
  const [viewMode, setViewMode] = useState<'rendered' | 'raw'>('rendered')

  const downloadMd = () => {
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `AI交易诊断报告_${new Date().toISOString().slice(0, 10)}.md`
    a.click()
    URL.revokeObjectURL(url)
  }

  const progressDetail = aiStatus === 'running'
    ? `已接收 ${markdown.length.toLocaleString()} 字${aiModel ? ` · 模型 ${aiModel}` : ''}`
    : aiStatus === 'error' && error
      ? error
      : aiStatus === 'success'
        ? `报告共 ${markdown.length.toLocaleString()} 字 · 已提炼 ${consistencyRows.length} 项知行对照与 ${suggestions.length} 条优化建议`
        : undefined

  return (
    <div className="space-y-4">
      {!aiConfigured && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-warning/40 bg-warning/10 px-4 py-3 text-xs text-warning">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>尚未配置 AI 服务（API Key 或 Codex CLI）。您可以先查看上一步确定性诊断看板，配置后再运行 AI 诊断。</span>
          </div>
          <Link
            to="/settings"
            className="shrink-0 whitespace-nowrap rounded-btn border border-warning/50 px-2.5 py-1 font-medium transition-colors hover:bg-warning/20"
          >
            前往设置 → AI 配置
          </Link>
        </div>
      )}

      {/* Action toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface px-4 py-3">
        <div className="text-sm font-semibold text-foreground">AI 交易习惯诊断与优化建议</div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {markdown && (
            <button
              type="button"
              onClick={downloadMd}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-2.5 py-1.5 text-xs text-secondary transition-colors hover:bg-elevated hover:text-foreground"
            >
              <Download className="h-3.5 w-3.5" /> 导出 Markdown
            </button>
          )}
          {streaming ? (
            <button
              type="button"
              onClick={onStop}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-danger/40 bg-danger/10 px-3 py-1.5 text-xs font-medium text-danger transition-colors hover:bg-danger/20"
            >
              <Square className="h-3.5 w-3.5" /> 停止生成
            </button>
          ) : (
            <button
              type="button"
              onClick={onRunAnalyze}
              disabled={!aiConfigured}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" /> {markdown ? '重新运行 AI 诊断' : '运行 AI 诊断'}
            </button>
          )}
        </div>
      </div>

      {/* Live Progress Banner */}
      <AIProgressBanner
        status={aiStatus}
        progress={aiProgress}
        stageLabel={aiStageLabel}
        detail={progressDetail}
        elapsedSec={aiElapsedSec}
        onStop={onStop}
        onRetry={aiConfigured ? onRunAnalyze : undefined}
      />

      {/* Consistency Matrix */}
      {consistencyRows.length > 0 && (
        <div className="overflow-hidden rounded-card border border-border bg-surface">
          <div className="border-b border-border bg-elevated/40 px-4 py-2.5 text-sm font-semibold text-foreground">
            知行一致性对照表
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-elevated/60 text-secondary">
                <tr>
                  <th className="whitespace-nowrap px-4 py-2.5 text-left font-medium">维度</th>
                  <th className="px-4 py-2.5 text-left font-medium">自述习惯</th>
                  <th className="px-4 py-2.5 text-left font-medium">交割单客观事实</th>
                  <th className="whitespace-nowrap px-4 py-2.5 text-center font-medium">偏差评级</th>
                  <th className="px-4 py-2.5 text-left font-medium">影响说明</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {consistencyRows.map((row, idx) => (
                  <tr key={idx} className="transition-colors hover:bg-elevated/40">
                    <td className="whitespace-nowrap px-4 py-2.5 font-medium text-foreground">{row.dimension}</td>
                    <td className="px-4 py-2.5 text-secondary">{row.stated}</td>
                    <td className="px-4 py-2.5 text-foreground">{row.actual}</td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-center">
                      <span
                        className={cn(
                          'inline-block rounded border px-2 py-0.5 text-[11px] font-medium',
                          RATING_STYLE[row.rating] ?? 'border-border bg-elevated text-secondary',
                        )}
                      >
                        {row.rating}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-secondary">{row.impact}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Checkable suggestions */}
      {suggestions.length > 0 && (
        <div className="space-y-3 rounded-card border border-border bg-surface p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="text-sm font-semibold text-foreground">分级优化建议（勾选后合入最终策略）</div>
              <div className="text-[11px] text-muted">已选择 {acceptedIds.length} / {suggestions.length} 条建议</div>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <button type="button" onClick={() => onSelectAllSuggestions(true)} className="text-accent hover:underline">
                全选
              </button>
              <span className="text-muted">|</span>
              <button type="button" onClick={() => onSelectAllSuggestions(false)} className="text-muted hover:text-foreground">
                清空
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {suggestions.map(s => {
              const checked = acceptedIds.includes(s.id)
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() => onToggleSuggestion(s.id)}
                  className={cn(
                    'flex items-start gap-2.5 rounded-card border p-3 text-left transition-colors',
                    checked
                      ? 'border-accent/60 bg-accent/5'
                      : 'border-border bg-elevated/30 hover:border-accent/40 hover:bg-elevated/60',
                  )}
                >
                  <CheckSquare className={cn('mt-0.5 h-4 w-4 shrink-0', checked ? 'text-accent' : 'text-muted opacity-50')} />
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={cn('rounded border px-1.5 py-0 text-[10px] font-semibold', PRIORITY_STYLE[s.priority] ?? PRIORITY_STYLE.P1)}>
                        {s.priority}
                      </span>
                      {s.category && <span className="text-[10px] text-muted">{s.category}</span>}
                      {!s.quantifiable && (
                        <span className="rounded border border-warning/30 bg-warning/10 px-1.5 py-0 text-[10px] text-warning">
                          需盘中/人工配合
                        </span>
                      )}
                    </div>
                    <div className="text-xs font-medium text-foreground">{s.title}</div>
                    {s.evidence && <div className="text-[11px] text-muted leading-relaxed">依据：{s.evidence}</div>}
                    {s.action && <div className="text-[11px] text-secondary leading-relaxed">建议：{s.action}</div>}
                  </div>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* Rendered Markdown Report */}
      <div className="overflow-hidden rounded-card border border-border bg-surface">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-elevated/40 px-4 py-2.5">
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold text-foreground">完整 AI 分析报告</span>
            {streaming && (
              <span className="inline-flex items-center gap-1 text-[11px] text-accent">
                <Loader2 className="h-3 w-3 animate-spin" /> 流式排版中…
              </span>
            )}
          </div>
          {markdown && (
            <div className="flex items-center gap-1 rounded-btn border border-border bg-base p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setViewMode('rendered')}
                className={cn(
                  'inline-flex items-center gap-1 rounded px-2 py-0.5 transition-colors whitespace-nowrap',
                  viewMode === 'rendered' ? 'bg-surface font-medium text-foreground shadow-sm' : 'text-muted hover:text-foreground',
                )}
              >
                <Eye className="h-3 w-3" /> 排版视图
              </button>
              <button
                type="button"
                onClick={() => setViewMode('raw')}
                className={cn(
                  'inline-flex items-center gap-1 rounded px-2 py-0.5 transition-colors whitespace-nowrap',
                  viewMode === 'raw' ? 'bg-surface font-medium text-foreground shadow-sm' : 'text-muted hover:text-foreground',
                )}
              >
                <Code2 className="h-3 w-3" /> 原文
              </button>
            </div>
          )}
        </div>

        <div className="p-4 sm:p-5">
          {markdown ? (
            viewMode === 'rendered' ? (
              <MarkdownRenderer content={markdown} />
            ) : (
              <pre className="whitespace-pre-wrap break-words rounded-btn border border-border bg-elevated/40 p-3 font-mono text-[11px] leading-relaxed text-secondary">
                {markdown}
              </pre>
            )
          ) : (
            <div className="py-10 text-center text-xs text-muted">
              {streaming ? '正在连接 AI 模型，等待首包返回…' : '点击上方「运行 AI 诊断」生成你的专属风格画像、知行对照表与优化建议。'}
            </div>
          )}
        </div>
      </div>

      {/* Strategy Generation Actions */}
      <div className="flex flex-wrap items-center justify-end gap-2.5 rounded-card border border-border bg-surface px-4 py-3">
        <button
          type="button"
          onClick={() => onGenerateStrategy('faithful')}
          disabled={!aiConfigured || generating}
          className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-3.5 py-2 text-xs font-medium text-foreground transition-colors hover:bg-elevated disabled:opacity-50"
        >
          <Scale className="h-3.5 w-3.5" />
          生成「习惯还原版」（A/B 对照）
        </button>
        <button
          type="button"
          onClick={() => onGenerateStrategy('optimized')}
          disabled={!aiConfigured || generating}
          className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-4 py-2 text-xs font-medium text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {generating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
          生成「AI 优化策略」（合入 {acceptedIds.length} 条建议）
        </button>
      </div>
    </div>
  )
}
