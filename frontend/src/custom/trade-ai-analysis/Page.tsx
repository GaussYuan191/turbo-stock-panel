import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Check, Clock, Plus, Sparkles } from 'lucide-react'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import {
  api,
  friendlyStreamError,
  type TradeAIConsistencyRow,
  type TradeAIDiagnosisReport,
  type TradeAIManualInput,
  type TradeAIParseResponse,
  type TradeAISavedStrategyRef,
  type TradeAIStrategyDraft,
  type TradeAISuggestion,
  type TradingProfile,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { TradeInputStep } from './components/TradeInputStep'
import { DiagnosisStep } from './components/DiagnosisStep'
import { AIReportStep } from './components/AIReportStep'
import { StrategyStep } from './components/StrategyStep'
import { SessionDrawer } from './components/SessionDrawer'
import type { AIProgressStatus } from './components/AIProgressBanner'

type Step = 1 | 2 | 3 | 4

const EMPTY_PROFILE: TradingProfile = {
  id: 'pf_short_pullback',
  name: '短线回踩波段',
  holding_style: 'short_swing',
  boards: ['沪主板', '深主板', '创业板'],
  exclude_st: true,
  exclude_new_days: 30,
  price_min: 5,
  price_max: 120,
  amount_min: 50_000_000,
  market_cap_min: 2_000_000_000,
  entry_tags: ['均线回踩', '缩量回调企稳'],
  entry_notes: '',
  entry_fill: 'close_t',
  regime_states: [],
  stop_loss_pct: -6,
  take_profit_pct: 18,
  trailing_stop_pct: 7,
  trailing_tp_activate_pct: 12,
  trailing_tp_drawdown_pct: 5,
  max_hold_days: 10,
  exit_tags: ['跌破均线'],
  exit_notes: '',
  exit_fill: 'close_t',
  max_positions: 4,
  max_exposure_pct: 1,
  initial_capital: 200_000,
  optimization_goal: 'sharpe_balanced',
  forbidden_rules: ['不追当日涨幅>6%', '不买一字涨停'],
  notes: '',
}

const STEPS: { id: Step; label: string }[] = [
  { id: 1, label: '1. 交割单与交易习惯' },
  { id: 2, label: '2. 交割单诊断看板' },
  { id: 3, label: '3. AI 诊断与建议' },
  { id: 4, label: '4. 策略生成与回测' },
]

export function TradeAIAnalysisPage() {
  const qc = useQueryClient()
  const [step, setStep] = useState<Step>(1)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [sessionId, setSessionId] = useState<string | null>(null)

  const [privacyMode, setPrivacyMode] = useState<'strict' | 'standard'>('strict')
  const [profile, setProfile] = useState<TradingProfile>(EMPTY_PROFILE)
  const [parseResult, setParseResult] = useState<TradeAIParseResponse | null>(null)
  const [diagnosis, setDiagnosis] = useState<TradeAIDiagnosisReport | null>(null)

  const [aiMarkdown, setAiMarkdown] = useState('')
  const [consistencyRows, setConsistencyRows] = useState<TradeAIConsistencyRow[]>([])
  const [suggestions, setSuggestions] = useState<TradeAISuggestion[]>([])
  const [acceptedIds, setAcceptedIds] = useState<string[]>([])
  const [aiStreaming, setAiStreaming] = useState(false)
  const [aiError, setAiError] = useState<string | null>(null)
  const [aiStatus, setAiStatus] = useState<AIProgressStatus>('idle')
  const [aiProgress, setAiProgress] = useState(0)
  const [aiStageLabel, setAiStageLabel] = useState('')
  const [aiElapsedSec, setAiElapsedSec] = useState(0)
  const aiAbortRef = useRef<AbortController | null>(null)

  const [drafts, setDrafts] = useState<Partial<Record<'optimized' | 'faithful', TradeAIStrategyDraft>>>({})
  const [activeGenMode, setActiveGenMode] = useState<'optimized' | 'faithful'>('optimized')
  const [generating, setGenerating] = useState(false)
  const [genRunStatus, setGenRunStatus] = useState<AIProgressStatus>('idle')
  const [genProgress, setGenProgress] = useState(0)
  const [genElapsedSec, setGenElapsedSec] = useState(0)
  const [genStatus, setGenStatus] = useState('')
  const [genError, setGenError] = useState<string | null>(null)
  const [refineHistory, setRefineHistory] = useState<{ role: 'user' | 'assistant'; content: string }[]>([])
  const [savedRefs, setSavedRefs] = useState<TradeAISavedStrategyRef[]>([])

  useEffect(() => {
    if (!aiStreaming) return
    const timer = window.setInterval(() => setAiElapsedSec(s => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [aiStreaming])

  useEffect(() => {
    if (!generating) return
    const timer = window.setInterval(() => setGenElapsedSec(s => s + 1), 1000)
    return () => window.clearInterval(timer)
  }, [generating])

  const statusQuery = useQuery({ queryKey: QK.tradeAiStatus, queryFn: api.tradeAiStatus })
  const profilesQuery = useQuery({ queryKey: QK.tradeAiProfiles, queryFn: api.tradeAiListProfiles })
  const sessionsQuery = useQuery({ queryKey: QK.tradeAiSessions, queryFn: () => api.tradeAiListSessions(50) })

  const profiles = profilesQuery.data?.profiles ?? [EMPTY_PROFILE]
  const aiConfigured = statusQuery.data?.ai_configured ?? false

  const persistSession = async (overrides?: Record<string, any>) => {
    try {
      const res = await api.tradeAiSaveSession({
        id: sessionId || undefined,
        title: `${profile.name || '交割单分析'}（${parseResult?.paired_trades.length ?? 0}笔）`,
        paired_trades: parseResult?.paired_trades ?? [],
        open_lots: parseResult?.open_lots ?? [],
        unmatched_sells: parseResult?.unmatched_sells ?? [],
        profile,
        diagnosis,
        ai_report_markdown: aiMarkdown,
        consistency_rows: consistencyRows,
        suggestions,
        accepted_suggestion_ids: acceptedIds,
        generated_strategies: drafts,
        saved_strategies: savedRefs,
        ...overrides,
      })
      setSessionId(res.session.id)
      qc.invalidateQueries({ queryKey: QK.tradeAiSessions })
      return res.session.id
    } catch {
      return sessionId
    }
  }

  const parseMutation = useMutation({
    mutationFn: api.tradeAiParseTrades,
    onSuccess: data => {
      setParseResult(data)
      setDiagnosis(null)
      toast(`解析完成：已配对 ${data.paired_trades.length} 笔回合`, 'success')
    },
  })

  const diagnoseMutation = useMutation({
    mutationFn: api.tradeAiDiagnose,
    onSuccess: data => {
      setDiagnosis(data)
      setStep(2)
      void persistSession({ diagnosis: data })
    },
  })

  const saveProfileMutation = useMutation({
    mutationFn: (p: TradingProfile) => api.tradeAiUpsertProfile(p.id, p),
    onSuccess: res => {
      setProfile(res.profile)
      qc.invalidateQueries({ queryKey: QK.tradeAiProfiles })
      toast('交易画像预设已保存', 'success')
    },
  })

  const deleteProfileMutation = useMutation({
    mutationFn: (id: string) => api.tradeAiDeleteProfile(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QK.tradeAiProfiles })
      setProfile(EMPTY_PROFILE)
      toast('已删除预设', 'success')
    },
  })

  const deleteSessionMutation = useMutation({
    mutationFn: (id: string) => api.tradeAiDeleteSession(id),
    onSuccess: (_, id) => {
      qc.invalidateQueries({ queryKey: QK.tradeAiSessions })
      if (sessionId === id) setSessionId(null)
    },
  })

  const saveStrategyMutation = useMutation({
    mutationFn: async (payload: {
      mode: 'optimized' | 'faithful'
      strategy_id: string
      name: string
      description: string
      research_only: boolean
    }) => {
      const draft = drafts[payload.mode]
      if (!draft) throw new Error('无待保存的策略草案')
      const sid = await persistSession()
      const otherMode = payload.mode === 'optimized' ? 'faithful' : 'optimized'
      const pairRef = savedRefs.find(s => s.gen_mode === otherMode)
      return api.tradeAiSaveStrategy({
        strategy_id: payload.strategy_id,
        code: draft.code,
        name: payload.name,
        description: payload.description,
        mode: 'create',
        gen_mode: payload.mode,
        research_only: payload.research_only,
        session_id: sid,
        pair_strategy_id: pairRef?.strategy_id ?? null,
      })
    },
    onSuccess: (res, vars) => {
      const newRef: TradeAISavedStrategyRef = {
        strategy_id: res.strategy_id,
        name: vars.name || res.strategy_id,
        gen_mode: vars.mode,
        research_only: res.research_only,
        links: res.links,
        saved_at: new Date().toISOString(),
      }
      setSavedRefs(prev => [...prev.filter(x => x.strategy_id !== res.strategy_id), newRef])
      // Invalidate all strategy listing caches so Screener/Backtest immediately see the new strategy
      qc.invalidateQueries({ queryKey: ['screener-strategies'] })
      qc.invalidateQueries({ queryKey: ['screener-cached'] })
      qc.invalidateQueries({ queryKey: ['strategy-link-options'] })
      qc.invalidateQueries({ queryKey: QK.tradeAiSessions })
      toast(`策略 ${res.strategy_id} 已保存到策略库`, 'success')
    },
  })

  const runAIAnalyze = async () => {
    if (!diagnosis || aiStreaming) return
    setStep(3)
    setAiError(null)
    setAiMarkdown('')
    setConsistencyRows([])
    setSuggestions([])
    setAcceptedIds([])
    setAiElapsedSec(0)
    setAiStatus('running')
    setAiProgress(10)
    setAiStageLabel('正在连接 AI 模型并脱敏发送诊断数据…')
    setAiStreaming(true)
    const ctl = new AbortController()
    aiAbortRef.current = ctl

    let md = ''
    let rows: TradeAIConsistencyRow[] = []
    let sugs: TradeAISuggestion[] = []
    let failed = false
    try {
      for await (const evt of api.tradeAiAnalyzeStream({ diagnosis, profile, privacy_mode: privacyMode }, ctl.signal)) {
        if (evt.type === 'meta') {
          setAiProgress(18)
          setAiStageLabel('AI 已连接，正在分析交易习惯与知行偏差…')
        } else if (evt.type === 'delta' && evt.content) {
          md += evt.content
          setAiMarkdown(md)
          const pct = Math.min(88, 20 + Math.floor(md.length / 45))
          setAiProgress(pct)
          setAiStageLabel('正在流式生成分析报告…')
        } else if (evt.type === 'structured') {
          md = evt.markdown ?? md
          rows = evt.consistency_rows ?? []
          sugs = evt.suggestions ?? []
          setAiMarkdown(md)
          setConsistencyRows(rows)
          setSuggestions(sugs)
          setAcceptedIds(sugs.map(s => s.id))
          setAiProgress(96)
          setAiStageLabel('正在整理知行对照表与分级优化建议…')
        } else if (evt.type === 'error') {
          failed = true
          setAiError(evt.message || 'AI 诊断失败')
          setAiStatus('error')
          setAiStageLabel('AI 诊断出现异常')
        }
      }
      if (!failed) {
        setAiProgress(100)
        setAiStatus('success')
        setAiStageLabel(`AI 诊断已完成（共提炼 ${sugs.length} 条优化建议）`)
      }
      if (md) {
        void persistSession({
          ai_report_markdown: md,
          consistency_rows: rows,
          suggestions: sugs,
          accepted_suggestion_ids: sugs.map(s => s.id),
        })
      }
    } catch (err) {
      if ((err as Error)?.name === 'AbortError') {
        setAiStatus('stopped')
        setAiStageLabel('已手动停止生成')
      } else {
        setAiError(friendlyStreamError((err as Error)?.message))
        setAiStatus('error')
        setAiStageLabel('AI 诊断出现异常')
      }
    } finally {
      setAiStreaming(false)
      aiAbortRef.current = null
    }
  }

  const runGenerateStrategy = async (mode: 'optimized' | 'faithful') => {
    if (!diagnosis || generating) return
    setActiveGenMode(mode)
    setStep(4)
    setGenerating(true)
    setGenError(null)
    setGenElapsedSec(0)
    setGenRunStatus('running')
    setGenProgress(15)
    setGenStatus('正在连接 AI 生成策略代码…')

    const accepted = mode === 'optimized'
      ? suggestions.filter(s => acceptedIds.includes(s.id))
      : []

    let completedValid = false
    let failed = false
    try {
      for await (const evt of api.tradeAiGenerateStrategyStream({
        profile,
        diagnosis,
        accepted_suggestions: accepted,
        ai_report_summary: aiMarkdown.slice(0, 2500),
        mode,
        privacy_mode: privacyMode,
      })) {
        if (evt.type === 'status' && evt.message) {
          setGenStatus(evt.message)
          const att = evt.attempt ?? 0
          setGenProgress(att === 0 ? 35 : att === 1 ? 75 : 88)
        } else if (evt.type === 'validation') {
          setGenProgress(evt.valid ? 94 : 68)
          setGenStatus(evt.valid ? '安全与契约校验通过，正在整理规则摘要…' : '校验未通过，准备自动修复…')
        } else if (evt.type === 'result' && evt.strategy_id && evt.code != null) {
          completedValid = Boolean(evt.valid)
          const nextDraft: TradeAIStrategyDraft = {
            strategy_id: evt.strategy_id,
            mode,
            code: evt.code,
            meta: evt.meta ?? {},
            valid: completedValid,
            error: evt.error ?? null,
            name: evt.name || evt.strategy_id,
            description: evt.description || '',
            summary: evt.summary || '',
            quantified_rules: evt.quantified_rules ?? [],
            manual_notes: evt.manual_notes ?? [],
            risk_summary: evt.risk_summary ?? {},
          }
          setDrafts(prev => {
            const merged = { ...prev, [mode]: nextDraft }
            void persistSession({ generated_strategies: merged })
            return merged
          })
          setRefineHistory([])
          setGenProgress(100)
          if (completedValid) {
            setGenRunStatus('success')
            setGenStatus('策略生成完成并已通过安全与契约校验')
            toast('策略已通过安全与契约校验', 'success')
          } else {
            setGenRunStatus('error')
            setGenStatus('策略已生成但未通过校验，请微调修复')
            setGenError(evt.error ?? '校验失败')
          }
        } else if (evt.type === 'error') {
          failed = true
          setGenError(evt.message || '策略生成失败')
          setGenRunStatus('error')
          setGenStatus('策略生成出现异常')
        }
      }
      if (!failed && genRunStatus === 'running' && !completedValid) {
        setGenProgress(100)
      }
    } catch (err) {
      setGenError(friendlyStreamError((err as Error)?.message))
      setGenRunStatus('error')
      setGenStatus('策略生成出现异常')
    } finally {
      setGenerating(false)
    }
  }

  const runRefineStrategy = async (mode: 'optimized' | 'faithful', instruction: string) => {
    const current = drafts[mode]
    if (!current || generating) return
    setGenerating(true)
    setGenError(null)
    setGenElapsedSec(0)
    setGenRunStatus('running')
    setGenProgress(20)
    setGenStatus('正在根据指令微调并重新校验…')
    try {
      for await (const evt of api.tradeAiRefineStrategyStream({
        strategy_id: current.strategy_id,
        code: current.code,
        instruction,
        history: refineHistory,
        profile,
        mode,
      })) {
        if (evt.type === 'status' && evt.message) {
          setGenStatus(evt.message)
          const att = evt.attempt ?? 0
          setGenProgress(att === 0 ? 45 : att === 1 ? 78 : 90)
        } else if (evt.type === 'validation') {
          setGenProgress(evt.valid ? 95 : 70)
        } else if (evt.type === 'result' && evt.code != null) {
          const valid = Boolean(evt.valid)
          const nextDraft: TradeAIStrategyDraft = {
            ...current,
            code: evt.code,
            meta: evt.meta ?? current.meta,
            valid,
            error: evt.error ?? null,
            name: evt.name || current.name,
            description: evt.description || current.description,
            summary: evt.summary || '',
            quantified_rules: evt.quantified_rules?.length ? evt.quantified_rules : current.quantified_rules,
            manual_notes: evt.manual_notes?.length ? evt.manual_notes : current.manual_notes,
            risk_summary: evt.risk_summary ?? current.risk_summary,
          }
          setDrafts(prev => ({ ...prev, [mode]: nextDraft }))
          setRefineHistory(h => [...h, { role: 'user', content: instruction }, { role: 'assistant', content: evt.summary || '已更新代码' }])
          setGenProgress(100)
          if (valid) {
            setGenRunStatus('success')
            setGenStatus('微调完成并通过安全与契约校验')
            toast('微调完成并通过校验', 'success')
          } else {
            setGenRunStatus('error')
            setGenStatus('微调后未通过校验，请继续调整')
            setGenError(evt.error ?? '校验失败')
          }
        } else if (evt.type === 'error') {
          setGenError(evt.message || '微调失败')
          setGenRunStatus('error')
          setGenStatus('微调出现异常')
        }
      }
    } catch (err) {
      setGenError(friendlyStreamError((err as Error)?.message))
      setGenRunStatus('error')
      setGenStatus('微调出现异常')
    } finally {
      setGenerating(false)
    }
  }

  const handleLoadSession = async (id: string) => {
    try {
      const res = await api.tradeAiGetSession(id)
      const s = res.session
      setSessionId(s.id)
      if (s.profile) setProfile(s.profile)
      if (s.paired_trades?.length) {
        setParseResult({
          ok: true,
          source: 'session',
          broker_hint: '历史会话恢复',
          encoding: 'json',
          pair_mode: 'round_trip',
          paired_trades: s.paired_trades,
          open_lots: s.open_lots ?? [],
          unmatched_sells: s.unmatched_sells ?? [],
          duplicate_count: 0,
          skipped_count: 0,
          skipped: [],
          warnings: [],
          raw_buy_count: s.paired_trades.length,
          raw_sell_count: s.paired_trades.length,
        })
      }
      setDiagnosis(s.diagnosis ?? null)
      setAiMarkdown(s.ai_report_markdown ?? '')
      setConsistencyRows(s.consistency_rows ?? [])
      setSuggestions(s.suggestions ?? [])
      setAcceptedIds(s.accepted_suggestion_ids ?? [])
      setDrafts(s.generated_strategies ?? {})
      setSavedRefs(s.saved_strategies ?? [])
      setStep(Object.keys(s.generated_strategies ?? {}).length > 0 ? 4 : s.ai_report_markdown ? 3 : s.diagnosis ? 2 : 1)
    } catch (err) {
      toast((err as Error)?.message || '加载会话失败', 'error')
    }
  }

  const resetAll = () => {
    setSessionId(null)
    setParseResult(null)
    setDiagnosis(null)
    setAiMarkdown('')
    setConsistencyRows([])
    setSuggestions([])
    setAcceptedIds([])
    setDrafts({})
    setSavedRefs([])
    setRefineHistory([])
    setAiError(null)
    setAiStatus('idle')
    setAiProgress(0)
    setAiStageLabel('')
    setAiElapsedSec(0)
    setGenError(null)
    setGenRunStatus('idle')
    setGenProgress(0)
    setGenElapsedSec(0)
    setGenStatus('')
    setStep(1)
  }

  return (
    <div className="flex min-h-full flex-col bg-base">
      <PageHeader
        title="AI 策略分析"
        subtitle="上传交割单 + 交易习惯 → 诊断知行偏差 → 提炼优化策略 → 直达选股与历史回测"
        className="shrink-0 bg-base/95 px-3 lg:px-5"
        titleExtra={(
          <Link
            to="/settings"
            className={cn(
              'hidden sm:inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border px-2 py-0.5 text-[11px] font-medium transition-colors',
              aiConfigured
                ? 'border-success/35 bg-success/10 text-success hover:bg-success/15'
                : 'border-warning/40 bg-warning/10 text-warning hover:bg-warning/15',
            )}
            title={aiConfigured ? `当前模型：${statusQuery.data?.ai_model || statusQuery.data?.ai_provider}` : '前往设置配置 AI'}
          >
            <Sparkles className="h-3 w-3 shrink-0" />
            <span className="max-w-[160px] truncate">
              {aiConfigured ? `AI 就绪 · ${statusQuery.data?.ai_model || statusQuery.data?.ai_provider}` : 'AI 未配置'}
            </span>
          </Link>
        )}
        right={(
          <div className="flex shrink-0 items-center gap-2 whitespace-nowrap">
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-secondary transition-colors hover:border-accent/40 hover:bg-elevated hover:text-foreground"
            >
              <Clock className="h-3.5 w-3.5 shrink-0" /> 历史记录
            </button>
            <button
              type="button"
              onClick={resetAll}
              className="inline-flex h-8 shrink-0 items-center gap-1 whitespace-nowrap rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-secondary transition-colors hover:border-accent/40 hover:bg-elevated hover:text-foreground"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" /> 新建分析
            </button>
          </div>
        )}
      />

      <main className="mx-auto w-full max-w-[1440px] flex-1 space-y-4 p-3 lg:p-5">
        {/* Stepper */}
        <div className="flex flex-wrap gap-2 rounded-card border border-border bg-surface p-1.5">
          {STEPS.map(s => {
            const done = (s.id === 1 && Boolean(parseResult))
              || (s.id === 2 && Boolean(diagnosis))
              || (s.id === 3 && Boolean(aiMarkdown))
              || (s.id === 4 && Object.keys(drafts).length > 0)
            return (
              <button
                key={s.id}
                type="button"
                onClick={() => setStep(s.id)}
                className={cn(
                  'inline-flex flex-1 min-w-[140px] items-center justify-center gap-1.5 whitespace-nowrap rounded-btn px-3 py-2 text-xs font-medium transition-colors',
                  step === s.id
                    ? 'bg-accent text-white shadow-sm'
                    : 'text-secondary hover:bg-elevated hover:text-foreground',
                )}
              >
                <span>{s.label}</span>
                {done && step !== s.id && <Check className="h-3.5 w-3.5 text-success" />}
              </button>
            )
          })}
        </div>

        {step === 1 && (
          <TradeInputStep
            status={statusQuery.data}
            parseResult={parseResult}
            parseError={parseMutation.error ? (parseMutation.error as Error).message : null}
            parsing={parseMutation.isPending}
            profile={profile}
            profiles={profiles}
            privacyMode={privacyMode}
            onPrivacyChange={setPrivacyMode}
            onProfileChange={setProfile}
            onSaveProfile={p => saveProfileMutation.mutate(p)}
            onDeleteProfile={id => deleteProfileMutation.mutate(id)}
            onParseCsv={payload => parseMutation.mutate({ source: 'csv', ...payload })}
            onParseClosed={payload => parseMutation.mutate({ source: 'closed_trades', include_open_lots: true, ...payload })}
            onParseManual={(manual_rows: TradeAIManualInput[], pair_mode) => parseMutation.mutate({ source: 'manual', manual_rows, pair_mode })}
            onStartDiagnose={() => {
              if (!parseResult) return
              diagnoseMutation.mutate({ paired_trades: parseResult.paired_trades, open_lots: parseResult.open_lots })
            }}
            diagnosing={diagnoseMutation.isPending}
          />
        )}

        {step === 2 && (
          <DiagnosisStep
            diagnosis={diagnosis}
            loading={diagnoseMutation.isPending}
            aiConfigured={aiConfigured}
            onRunAI={runAIAnalyze}
            onBack={() => setStep(1)}
          />
        )}

        {step === 3 && (
          <AIReportStep
            markdown={aiMarkdown}
            consistencyRows={consistencyRows}
            suggestions={suggestions}
            acceptedIds={acceptedIds}
            streaming={aiStreaming}
            error={aiError}
            aiConfigured={aiConfigured}
            aiStatus={aiStatus}
            aiProgress={aiProgress}
            aiStageLabel={aiStageLabel}
            aiElapsedSec={aiElapsedSec}
            aiModel={statusQuery.data?.ai_model || statusQuery.data?.ai_provider}
            onToggleSuggestion={id => setAcceptedIds(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])}
            onSelectAllSuggestions={sel => setAcceptedIds(sel ? suggestions.map(s => s.id) : [])}
            onRunAnalyze={runAIAnalyze}
            onStop={() => aiAbortRef.current?.abort()}
            onGenerateStrategy={runGenerateStrategy}
            generating={generating}
          />
        )}

        {step === 4 && (
          <StrategyStep
            drafts={drafts}
            activeMode={activeGenMode}
            onModeChange={setActiveGenMode}
            generating={generating}
            genRunStatus={genRunStatus}
            genProgress={genProgress}
            genStatus={genStatus}
            genElapsedSec={genElapsedSec}
            genError={genError}
            profile={profile}
            savedRefs={savedRefs}
            saving={saveStrategyMutation.isPending}
            onGenerateOther={runGenerateStrategy}
            onRefine={runRefineStrategy}
            onUpdateCode={(mode, code) => setDrafts(prev => prev[mode] ? { ...prev, [mode]: { ...prev[mode]!, code } } : prev)}
            onSave={payload => saveStrategyMutation.mutate(payload)}
          />
        )}
      </main>

      <SessionDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        sessions={sessionsQuery.data?.sessions ?? []}
        activeSessionId={sessionId}
        loading={sessionsQuery.isPending}
        onSelect={handleLoadSession}
        onDelete={id => deleteSessionMutation.mutate(id)}
      />
    </div>
  )
}
