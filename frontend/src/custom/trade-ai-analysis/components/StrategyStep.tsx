import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  ExternalLink,
  FlaskConical,
  History,
  Loader2,
  Save,
  Send,
  Sparkles,
  Target,
} from 'lucide-react'
import type { TradeAISavedStrategyRef, TradeAIStrategyDraft, TradingProfile } from '@/lib/api'
import { cn } from '@/lib/cn'
import { AIProgressBanner, type AIProgressStatus } from './AIProgressBanner'

interface Props {
  drafts: Partial<Record<'optimized' | 'faithful', TradeAIStrategyDraft>>
  activeMode: 'optimized' | 'faithful'
  onModeChange: (mode: 'optimized' | 'faithful') => void
  generating: boolean
  genRunStatus: AIProgressStatus
  genProgress: number
  genStatus: string
  genElapsedSec: number
  genError: string | null
  profile: TradingProfile
  savedRefs: TradeAISavedStrategyRef[]
  saving: boolean
  onGenerateOther: (mode: 'optimized' | 'faithful') => void
  onRefine: (mode: 'optimized' | 'faithful', instruction: string) => void
  onUpdateCode: (mode: 'optimized' | 'faithful', code: string) => void
  onSave: (payload: {
    mode: 'optimized' | 'faithful'
    strategy_id: string
    name: string
    description: string
    research_only: boolean
  }) => void
}

function fmtRiskPct(v: number | undefined, signed = false) {
  if (v == null || !Number.isFinite(v)) return '—'
  const pct = (v * 100).toFixed(1)
  return `${signed && v > 0 ? '+' : ''}${pct}%`
}

export function StrategyStep({
  drafts,
  activeMode,
  onModeChange,
  generating,
  genRunStatus,
  genProgress,
  genStatus,
  genElapsedSec,
  genError,
  profile,
  savedRefs,
  saving,
  onGenerateOther,
  onRefine,
  onUpdateCode,
  onSave,
}: Props) {
  const draft = drafts[activeMode]
  const [codeExpanded, setCodeExpanded] = useState(false)
  const [refineInput, setRefineInput] = useState('')
  const [saveName, setSaveName] = useState('')
  const [saveId, setSaveId] = useState('')
  const [saveDesc, setSaveDesc] = useState('')
  const [researchOnly, setResearchOnly] = useState(false)

  useEffect(() => {
    if (!draft) return
    setSaveName(draft.name || draft.strategy_id)
    setSaveId(draft.strategy_id)
    setSaveDesc(draft.description || '')
  }, [draft?.strategy_id, draft?.mode, draft?.name, draft?.description])

  const savedForCurrent = savedRefs.find(s => s.strategy_id === (saveId || draft?.strategy_id))
  const savedOpt = savedRefs.find(s => s.gen_mode === 'optimized')
  const savedBase = savedRefs.find(s => s.gen_mode === 'faithful')
  const abHistoryLink = savedOpt && savedBase
    ? `/backtest-history?strategy=${encodeURIComponent(`${savedOpt.strategy_id},${savedBase.strategy_id}`)}`
    : savedForCurrent?.links.backtest_history

  const handleRefine = () => {
    const q = refineInput.trim()
    if (!q || !draft) return
    onRefine(activeMode, q)
    setRefineInput('')
  }

  return (
    <div className="space-y-4">
      {/* Mode switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() => onModeChange('optimized')}
            className={cn(
              'whitespace-nowrap rounded-btn px-3 py-1.5 font-medium transition-colors',
              activeMode === 'optimized'
                ? 'bg-accent text-white'
                : 'text-secondary hover:bg-elevated hover:text-foreground',
            )}
          >
            AI 优化策略 {drafts.optimized ? '✓' : ''}
          </button>
          <button
            type="button"
            onClick={() => onModeChange('faithful')}
            className={cn(
              'whitespace-nowrap rounded-btn px-3 py-1.5 font-medium transition-colors',
              activeMode === 'faithful'
                ? 'bg-accent text-white'
                : 'text-secondary hover:bg-elevated hover:text-foreground',
            )}
          >
            习惯还原版（A/B 对照） {drafts.faithful ? '✓' : ''}
          </button>
        </div>
        {!drafts[activeMode === 'optimized' ? 'faithful' : 'optimized'] && (
          <button
            type="button"
            disabled={generating}
            onClick={() => onGenerateOther(activeMode === 'optimized' ? 'faithful' : 'optimized')}
            className="whitespace-nowrap text-xs text-accent hover:underline disabled:opacity-50"
          >
            + 同步生成{activeMode === 'optimized' ? '习惯还原版' : 'AI 优化版'}用于 A/B 对比
          </button>
        )}
      </div>

      {/* Live Generation Progress Banner */}
      <AIProgressBanner
        status={genRunStatus}
        progress={genProgress}
        stageLabel={genStatus || (generating ? '正在生成并校验策略代码…' : '策略生成完成')}
        detail={genError || undefined}
        elapsedSec={genElapsedSec}
        onRetry={() => onGenerateOther(activeMode)}
      />

      {!draft && !generating && (
        <div className="space-y-3 rounded-card border border-dashed border-border bg-surface p-10 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-muted" />
          <div className="text-sm text-secondary">
            尚未生成「{activeMode === 'optimized' ? 'AI 优化策略' : '习惯还原版策略'}」
          </div>
          <button
            type="button"
            onClick={() => onGenerateOther(activeMode)}
            className="rounded-btn bg-accent px-4 py-2 text-xs font-medium text-white transition-opacity hover:opacity-90"
          >
            立即生成
          </button>
        </div>
      )}

      {draft && (
        <>
          {/* Validation & Strategy card */}
          <div className="space-y-4 rounded-card border border-border bg-surface p-4 sm:p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-[16px] leading-6 font-semibold text-foreground">
                    {draft.name || draft.strategy_id}
                  </h3>
                  {draft.valid ? (
                    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border border-success/35 bg-success/10 px-2 py-0.5 text-[11px] font-medium text-success">
                      <CheckCircle2 className="h-3 w-3" /> 安全与契约校验通过
                    </span>
                  ) : (
                    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border border-danger/35 bg-danger/10 px-2 py-0.5 text-[11px] font-medium text-danger">
                      <AlertTriangle className="h-3 w-3" /> 校验未通过
                    </span>
                  )}
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-secondary">{draft.description || '—'}</p>
              </div>
              <span className="shrink-0 rounded border border-border bg-elevated px-2 py-0.5 font-mono text-[11px] text-secondary">
                {draft.strategy_id}
              </span>
            </div>

            {!draft.valid && draft.error && (
              <div className="rounded-btn border border-danger/30 bg-danger/10 p-2.5 text-xs text-danger">
                校验错误：{draft.error}（可通过下方微调对话框要求 AI 修复，或展开源码手工调整）
              </div>
            )}

            {/* Risk summary */}
            <div className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">固定止损</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-bear">
                  {fmtRiskPct(draft.risk_summary.stop_loss, true)}
                </div>
              </div>
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">固定止盈</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-bull">
                  {fmtRiskPct(draft.risk_summary.take_profit, true)}
                </div>
              </div>
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">移动止损</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
                  {fmtRiskPct(draft.risk_summary.trailing_stop)}
                </div>
              </div>
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">移盈激活</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
                  {fmtRiskPct(draft.risk_summary.trailing_take_profit_activate, true)}
                </div>
              </div>
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">移盈回撤</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
                  {fmtRiskPct(draft.risk_summary.trailing_take_profit_drawdown)}
                </div>
              </div>
              <div className="rounded-card border border-border bg-elevated/40 p-2.5">
                <div className="text-[10px] text-muted">最长持有</div>
                <div className="mt-1 font-mono text-[14px] font-semibold tabular-nums text-foreground">
                  {draft.risk_summary.max_hold_days != null ? `${draft.risk_summary.max_hold_days} 日` : '—'}
                </div>
              </div>
            </div>

            {/* Quantifiable Boundary Transparency */}
            <div className="grid grid-cols-1 gap-3 text-xs md:grid-cols-2">
              <div className="rounded-card border border-success/30 bg-success/5 p-3">
                <div className="font-medium text-success">已代码化规则（日线自动执行）</div>
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-secondary">
                  {(draft.quantified_rules.length > 0 ? draft.quantified_rules : ['具体规则详见下方策略源码 RULES 说明']).map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
              <div className="rounded-card border border-warning/30 bg-warning/5 p-3">
                <div className="font-medium text-warning">人工 / 盘中配合项（日线不可直接量化）</div>
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-secondary">
                  {(draft.manual_notes.length > 0 ? draft.manual_notes : ['无额外不可量化条件；实盘请结合盘口与公告复核']).map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            </div>

            {/* Expandable code */}
            <div className="border-t border-border/70 pt-3">
              <button
                type="button"
                onClick={() => setCodeExpanded(v => !v)}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-secondary transition-colors hover:text-foreground"
              >
                {codeExpanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                <Code2 className="h-3.5 w-3.5" />
                {codeExpanded ? '收起策略源码' : '展开查看 / 手动编辑 Python 源码'}
              </button>
              {codeExpanded && (
                <textarea
                  value={draft.code}
                  onChange={e => onUpdateCode(activeMode, e.target.value)}
                  rows={18}
                  className="mt-2 w-full rounded-btn border border-border bg-base p-3 font-mono text-[11px] leading-relaxed text-foreground focus:border-accent focus:outline-none"
                />
              )}
            </div>

            {/* Multi-turn refine */}
            <div className="flex gap-2 border-t border-border/70 pt-3">
              <input
                value={refineInput}
                onChange={e => setRefineInput(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); handleRefine() } }}
                placeholder="输入微调指令，如：把均线从 MA20 改成 MA10，并限制单日换手率不超过 15%…"
                className="flex-1 rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
              />
              <button
                type="button"
                disabled={generating || !refineInput.trim()}
                onClick={handleRefine}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" /> AI 微调
              </button>
            </div>
          </div>

          {/* Save to Strategy Library */}
          <div className="space-y-3 rounded-card border border-border bg-surface p-4 text-xs sm:p-5">
            <div className="font-semibold text-foreground">保存到策略库（接入选股页与历史回测）</div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-muted">策略名称</label>
                <input
                  value={saveName}
                  onChange={e => setSaveName(e.target.value)}
                  className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-muted">策略 ID（ai_ 开头）</label>
                <input
                  value={saveId}
                  onChange={e => setSaveId(e.target.value)}
                  className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-muted">保存形态</label>
                <select
                  value={researchOnly ? 'draft' : 'publish'}
                  onChange={e => setResearchOnly(e.target.value === 'draft')}
                  className="h-[34px] w-full rounded-btn border border-border bg-base px-2.5 text-xs text-foreground focus:border-accent focus:outline-none"
                >
                  <option value="publish">正式发布（立即进入选股/回测/历史回测）</option>
                  <option value="draft">研究草稿（验收后再手动发布）</option>
                </select>
              </div>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">策略简介</label>
              <input
                value={saveDesc}
                onChange={e => setSaveDesc(e.target.value)}
                className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="text-[11px] text-muted">
                保存后自动执行：安全校验 → 写盘 <code className="rounded bg-elevated px-1 py-0.5 font-mono text-[10px]">data/strategies/ai/</code> → 重载引擎 → 清理缓存
              </div>
              <button
                type="button"
                disabled={saving || generating || !saveId.trim()}
                onClick={() => onSave({
                  mode: activeMode,
                  strategy_id: saveId.trim(),
                  name: saveName.trim(),
                  description: saveDesc.trim(),
                  research_only: researchOnly,
                })}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-4 py-2 text-xs font-medium text-white shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                保存到策略库
              </button>
            </div>

            {savedForCurrent && (
              <div className="mt-3 space-y-2.5 rounded-card border border-success/35 bg-success/5 p-3">
                <div className="flex items-center gap-1.5 text-xs font-medium text-success">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  已入库：{savedForCurrent.name}（{savedForCurrent.strategy_id}）
                  {savedForCurrent.research_only ? ' · 当前为研究草稿' : ' · 已正式发布'}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Link
                    to={savedForCurrent.links.screener}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-btn border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent transition-colors hover:bg-accent/20"
                  >
                    <Target className="h-3.5 w-3.5" /> 去策略页选股 <ExternalLink className="h-3 w-3" />
                  </Link>
                  <Link
                    to={`/backtest?strategy=${encodeURIComponent(savedForCurrent.strategy_id)}&entry_fill=${encodeURIComponent(profile.entry_fill)}&exit_fill=${encodeURIComponent(profile.exit_fill)}&max_positions=${profile.max_positions}&initial_capital=${profile.initial_capital}`}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated"
                  >
                    <FlaskConical className="h-3.5 w-3.5" /> 去策略回测验证 <ExternalLink className="h-3 w-3" />
                  </Link>
                  <Link
                    to={abHistoryLink || savedForCurrent.links.backtest_history}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated"
                  >
                    <History className="h-3.5 w-3.5" />
                    {savedOpt && savedBase ? '去历史回测 A/B 对比' : '去历史回测对比'}
                    <ExternalLink className="h-3 w-3" />
                  </Link>
                </div>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  )
}
