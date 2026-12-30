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
import {
  api,
  type TradeAIABBacktestResult,
  type TradeAISavedStrategyRef,
  type TradeAIStrategyDraft,
  type TradingProfile,
} from '@/lib/api'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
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
  const [researchOnly, setResearchOnly] = useState(true)

  useEffect(() => {
    if (!draft) return
    setResearchOnly(true)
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
                disabled={saving || generating || !draft.valid || !saveId.trim()}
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
                  {savedForCurrent.research_only ? ' · 研究草稿不进入正式策略池；常规回测与选股前须在策略池中明确发布' : ' · 已正式发布'}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Link
                    to={savedForCurrent.research_only ? '/screener' : savedForCurrent.links.screener}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-btn border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent transition-colors hover:bg-accent/20"
                  >
                    <Target className="h-3.5 w-3.5" /> {savedForCurrent.research_only ? '去策略池审核草稿' : '去策略页选股'} <ExternalLink className="h-3 w-3" />
                  </Link>
                  {!savedForCurrent.research_only && <Link
                    to={`/backtest?strategy=${encodeURIComponent(savedForCurrent.strategy_id)}&entry_fill=${encodeURIComponent(profile.entry_fill)}&exit_fill=${encodeURIComponent(profile.exit_fill)}&max_positions=${profile.max_positions}&initial_capital=${profile.initial_capital}`}
                    className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-elevated"
                  >
                    <FlaskConical className="h-3.5 w-3.5" /> 去策略回测验证 <ExternalLink className="h-3 w-3" />
                  </Link>}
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

          {savedOpt && savedBase && (
            <ABRegimeBacktestCard
              faithfulId={savedBase.strategy_id}
              optimizedId={savedOpt.strategy_id}
              profile={profile}
              onApplyRefine={(instruction) => {
                onModeChange('optimized')
                onRefine('optimized', instruction)
              }}
            />
          )}
        </>
      )}
    </div>
  )
}

function fmtMetric(v: number | null | undefined, pct = false) {
  if (v == null || !Number.isFinite(v)) return '—'
  if (pct) return `${(Math.abs(v) <= 3 ? v * 100 : v).toFixed(2)}%`
  return Number(v).toFixed(2)
}

function ABRegimeBacktestCard({
  faithfulId,
  optimizedId,
  profile,
  onApplyRefine,
}: {
  faithfulId: string
  optimizedId: string
  profile: TradingProfile
  onApplyRefine: (instruction: string) => void
}) {
  const today = new Date()
  const yearAgo = new Date(today.getTime() - 365 * 86400_000)
  const [start, setStart] = useState(yearAgo.toISOString().slice(0, 10))
  const [end, setEnd] = useState(today.toISOString().slice(0, 10))
  const [running, setRunning] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<TradeAIABBacktestResult | null>(null)
  const [critiquing, setCritiquing] = useState(false)
  const [critiqueMd, setCritiqueMd] = useState('')
  const [critiqueRec, setCritiqueRec] = useState('')
  const [critiqueRefine, setCritiqueRefine] = useState('')
  const [critiqueErr, setCritiqueErr] = useState<string | null>(null)

  const runAB = async () => {
    setRunning(true)
    setError(null)
    setCritiqueMd('')
    setCritiqueRec('')
    setCritiqueRefine('')
    try {
      const data = await api.tradeAiRunABBacktest({
        faithful_strategy_id: faithfulId,
        optimized_strategy_id: optimizedId,
        start,
        end,
        entry_fill: profile.entry_fill,
        exit_fill: profile.exit_fill,
        max_positions: profile.max_positions,
        initial_capital: profile.initial_capital,
      })
      setResult(data)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setRunning(false)
    }
  }

  const runCritique = async () => {
    if (!result) return
    setCritiquing(true)
    setCritiqueErr(null)
    setCritiqueMd('')
    try {
      const resp = await api.tradeAiStreamCritiqueAB({ ab_result: result, profile })
      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`)
      }
      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop() ?? ''
        for (const line of lines) {
          if (!line.trim()) continue
          const evt = JSON.parse(line)
          if (evt.type === 'delta') setCritiqueMd(prev => prev + String(evt.content || ''))
          else if (evt.type === 'parsed') {
            if (evt.markdown) setCritiqueMd(evt.markdown)
            if (evt.adopt_recommendation) setCritiqueRec(evt.adopt_recommendation)
            if (evt.refine_instruction) setCritiqueRefine(evt.refine_instruction)
          } else if (evt.type === 'error') {
            setCritiqueErr(String(evt.message || 'AI 复核失败'))
          }
        }
      }
    } catch (e) {
      setCritiqueErr((e as Error).message)
    } finally {
      setCritiquing(false)
    }
  }

  return (
    <div className="space-y-3 rounded-card border border-border bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h4 className="text-sm font-semibold text-foreground">A/B 分环境对比回测与过拟合复核</h4>
          <p className="text-[11px] text-muted">
            对比 <code className="font-mono">{faithfulId}</code>（还原版）与 <code className="font-mono">{optimizedId}</code>（优化版）在强势 / 震荡 / 弱势环境与样本外表现
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={start}
            onChange={e => setStart(e.target.value)}
            className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground"
          />
          <input
            type="date"
            value={end}
            onChange={e => setEnd(e.target.value)}
            className="h-8 rounded-btn border border-border bg-base px-2 text-xs text-foreground"
          />
          <button
            type="button"
            disabled={running}
            onClick={runAB}
            className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50"
          >
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FlaskConical className="h-3.5 w-3.5" />}
            {running ? '回测中…' : '一键运行 A/B 回测'}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-btn border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">{error}</div>
      )}

      {result && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            {([
              ['总收益', 'total_return', true],
              ['夏普', 'sharpe', false],
              ['最大回撤', 'max_drawdown', true],
              ['胜率', 'win_rate', true],
              ['交易笔数', 'n_trades', false],
            ] as const).map(([label, key, pct]) => (
              <div key={key} className="rounded-lg border border-border/60 bg-base/40 px-3 py-2 text-xs">
                <div className="text-[10px] text-muted">{label}</div>
                <div className="mt-0.5 font-mono text-foreground">
                  {fmtMetric(result.faithful.stats[key], pct)} → <span className="font-semibold text-accent">{fmtMetric(result.optimized.stats[key], pct)}</span>
                </div>
              </div>
            ))}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border/50 text-[11px] text-muted">
                  <th className="py-1.5 pr-3">市场环境</th>
                  <th className="py-1.5 pr-3">还原版笔数/胜率/均盈</th>
                  <th className="py-1.5 pr-3">优化版笔数/胜率/均盈</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/30">
                {(['strong', 'neutral', 'weak'] as const).map(reg => {
                  const f = result.faithful.by_regime[reg]
                  const o = result.optimized.by_regime[reg]
                  const regLabel = reg === 'strong' ? '强势' : reg === 'weak' ? '弱势' : '震荡'
                  return (
                    <tr key={reg}>
                      <td className="py-1.5 pr-3 font-medium text-foreground">{regLabel}</td>
                      <td className="py-1.5 pr-3 font-mono text-secondary">
                        {f.n_trades} / {f.win_rate_pct != null ? `${f.win_rate_pct}%` : '—'} / {f.avg_pnl_pct != null ? `${f.avg_pnl_pct}%` : '—'}
                      </td>
                      <td className="py-1.5 pr-3 font-mono text-foreground">
                        {o.n_trades} / {o.win_rate_pct != null ? `${o.win_rate_pct}%` : '—'} / {o.avg_pnl_pct != null ? `${o.avg_pnl_pct}%` : '—'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>

          {(result.optimized.overfit_warnings.length > 0 || result.faithful.overfit_warnings.length > 0) && (
            <div className="space-y-1 rounded-btn border border-warning/35 bg-warning/5 px-3 py-2 text-[11px] text-warning">
              {result.optimized.overfit_warnings.map((w, i) => (
                <div key={`o-${i}`}>• 优化版风险：{w}</div>
              ))}
              {result.faithful.overfit_warnings.map((w, i) => (
                <div key={`f-${i}`}>• 还原版风险：{w}</div>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={critiquing}
              onClick={runCritique}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-accent/40 bg-accent/10 px-3 text-xs font-medium text-accent hover:bg-accent/20 disabled:opacity-50"
            >
              {critiquing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              {critiquing ? 'AI 复核中…' : 'AI 复核 A/B 结论'}
            </button>
            {critiqueRefine && (
              <button
                type="button"
                onClick={() => onApplyRefine(critiqueRefine)}
                className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90"
              >
                按 AI 建议迭代优化策略
              </button>
            )}
          </div>

          {critiqueErr && (
            <div className="rounded-btn border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">{critiqueErr}</div>
          )}
          {critiqueRec && (
            <div className="rounded-btn border border-accent/30 bg-accent/5 px-3 py-2 text-xs text-foreground">
              <span className="font-semibold text-accent">评审结论：</span>{critiqueRec}
            </div>
          )}
          {critiqueMd && (
            <div className="rounded-lg border border-border/60 bg-base/40 p-3 text-[13px] text-foreground">
              <MarkdownRenderer content={critiqueMd} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
