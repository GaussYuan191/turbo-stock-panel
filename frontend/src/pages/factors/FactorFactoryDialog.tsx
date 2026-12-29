import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowRight,
  Check,
  CheckCircle2,
  FileText,
  FlaskConical,
  Loader2,
  Save,
  Settings2,
  ShieldAlert,
  Sparkles,
  Upload,
  Wrench,
  X,
} from 'lucide-react'
import { Modal } from '@/components/Modal'
import { toast } from '@/components/Toast'
import {
  api,
  type FactorFactoryCandidate,
  type FactorFactoryResponse,
} from '@/lib/api'
import { refreshResourceQueries } from '@/lib/importCenter'

const MAX_PDF_BYTES = 20 * 1024 * 1024

const STATUS_META: Record<FactorFactoryCandidate['screen_status'], { label: string; cls: string }> = {
  passed: { label: '通过初筛', cls: 'bg-success/10 text-success border-success/25' },
  high_corr: { label: '相关性过高', cls: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/25' },
  weak_signal: { label: '信号弱', cls: 'bg-elevated text-muted border-border' },
  high_null: { label: '空值率过高', cls: 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border-amber-500/25' },
  infeasible: { label: '缺少数据源', cls: 'bg-danger/10 text-danger border-danger/25' },
  compile_failed: { label: '编译失败', cls: 'bg-danger/10 text-danger border-danger/25' },
  trial_failed: { label: '试算失败', cls: 'bg-danger/10 text-danger border-danger/25' },
}

const fmtNum = (val: number | null | undefined, digits = 4) =>
  val == null || !Number.isFinite(val) ? '—' : val.toFixed(digits)

const fmtPct = (val: number | null | undefined) =>
  val == null || !Number.isFinite(val) ? '—' : `${(val * 100).toFixed(1)}%`

export function FactorFactoryDialog({
  open,
  onClose,
  onInspect,
}: {
  open: boolean
  onClose: () => void
  onInspect?: (factorId: string) => void
}) {
  const queryClient = useQueryClient()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [mode, setMode] = useState<'topic' | 'report'>('topic')
  const [topic, setTopic] = useState('')
  const [count, setCount] = useState(3)
  const [assetType, setAssetType] = useState<'stock' | 'etf'>('stock')
  const [days, setDays] = useState(40)
  const [reportInputType, setReportInputType] = useState<'text' | 'pdf'>('text')
  const [reportText, setReportText] = useState('')
  const [reportFile, setReportFile] = useState<File | null>(null)
  const [sourceName, setSourceName] = useState('')

  const [aiConfigured, setAiConfigured] = useState<boolean | null>(null)
  const [running, setRunning] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<FactorFactoryResponse | null>(null)
  const [selectedIdx, setSelectedIdx] = useState(0)
  const [checkedIds, setCheckedIds] = useState<Set<string>>(new Set())
  const [savedIds, setSavedIds] = useState<string[]>([])

  useEffect(() => {
    if (!open) return
    setMode('topic')
    setTopic('')
    setCount(3)
    setAssetType('stock')
    setDays(40)
    setReportInputType('text')
    setReportText('')
    setReportFile(null)
    setSourceName('')
    setError('')
    setResult(null)
    setSelectedIdx(0)
    setCheckedIds(new Set())
    setSavedIds([])
    let active = true
    setAiConfigured(null)
    api.strategyAiStatus()
      .then(s => { if (active) setAiConfigured(Boolean(s.configured)) })
      .catch(() => { if (active) setAiConfigured(false) })
    return () => { active = false }
  }, [open])

  if (!open) return null

  const candidates = result?.candidates ?? []
  const activeCandidate = candidates[selectedIdx] ?? null

  const applyResponse = (resp: FactorFactoryResponse) => {
    setResult(resp)
    setSelectedIdx(0)
    setSavedIds([])
    const passedSet = new Set(
      resp.candidates
        .filter(c => c.passed_screen && c.compiled_ok && c.feasible)
        .map(c => c.suggested_id),
    )
    setCheckedIds(passedSet)
  }

  const handleRun = async () => {
    setError('')
    setRunning(true)
    try {
      if (mode === 'topic') {
        if (!topic.trim()) {
          setError('请输入研究主题')
          return
        }
        const resp = await api.factorAiGenerate({
          topic: topic.trim(),
          count,
          asset_type: assetType,
          days,
        })
        applyResponse(resp)
      } else if (reportInputType === 'pdf') {
        if (!reportFile) {
          setError('请选择 PDF 研报文件')
          return
        }
        if (reportFile.size > MAX_PDF_BYTES) {
          setError('PDF 文件超过 20 MB 限制')
          return
        }
        const fd = new FormData()
        fd.append('file', reportFile)
        fd.append('asset_type', assetType)
        fd.append('days', String(days))
        fd.append('max_factors', '6')
        if (sourceName.trim()) fd.append('source_name', sourceName.trim())
        const resp = await api.factorAiFromReportPdf(fd)
        applyResponse(resp)
      } else {
        if (!reportText.trim()) {
          setError('请粘贴研报文本或公式描述')
          return
        }
        const resp = await api.factorAiFromReportText({
          text: reportText.trim(),
          source_name: sourceName.trim() || '粘贴文本',
          asset_type: assetType,
          days,
          max_factors: 6,
        })
        applyResponse(resp)
      }
    } catch (e: any) {
      setError(String(e?.message ?? '执行失败'))
    } finally {
      setRunning(false)
    }
  }

  const toggleCheck = (id: string) => {
    setCheckedIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const handleSaveDrafts = async () => {
    const picked = candidates.filter(c => checkedIds.has(c.suggested_id) && c.compiled_ok && c.feasible)
    if (picked.length === 0) {
      setError('请至少勾选一个可编译的候选因子')
      return
    }
    setSaving(true)
    setError('')
    try {
      const resp = await api.factorAiSaveDrafts({
        asset_type: assetType,
        items: picked.map(c => ({
          suggested_id: c.suggested_id,
          label: c.name,
          group: 'AI工厂',
          lang: c.lang,
          formula: c.formula,
          description: c.economic_rationale,
          direction: c.direction_hint,
          provenance: {
            source_mode: result?.mode ?? mode,
            source_name: result?.source_name ?? '',
            math_formula: c.math_formula,
            effective_end: result?.effective_end ?? null,
            ic_mean: c.metrics?.ic_mean ?? null,
            ir: c.metrics?.ir ?? null,
            t_newey_west: c.metrics?.t_newey_west ?? null,
            max_corr_with_existing: c.max_corr_with_existing,
          },
        })),
      })
      const ids = resp.saved.map(s => s.id)
      setSavedIds(ids)
      await refreshResourceQueries(queryClient)
      toast(
        resp.failed.length > 0
          ? `已保存 ${ids.length} 个草稿，${resp.failed.length} 个未通过服务端校验`
          : `已保存 ${ids.length} 个因子草稿（status=draft）`,
        'success',
      )
    } catch (e: any) {
      setError(String(e?.message ?? '保存草稿失败'))
    } finally {
      setSaving(false)
    }
  }

  const handleFilePick = (file: File | null) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError('仅支持 .pdf 格式文件')
      return
    }
    if (file.size > MAX_PDF_BYTES) {
      setError('PDF 文件超过 20 MB 限制')
      return
    }
    setError('')
    setReportFile(file)
    if (!sourceName.trim()) setSourceName(file.name)
  }

  return (
    <Modal
      onClose={onClose}
      labelledBy="factor-factory-title"
      panelClassName="flex max-h-[90vh] w-[96vw] max-w-[1180px] flex-col overflow-hidden rounded-2xl border border-border bg-surface shadow-2xl"
    >
      {/* 顶部栏 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent/10 text-accent">
            <FlaskConical className="h-4 w-4" />
          </div>
          <div>
            <h2 id="factor-factory-title" className="text-sm font-semibold text-foreground">
              AI 因子工厂 / 研报提取
            </h2>
            <p className="text-[10px] text-muted">
              自动生成公式 → 编译自修复 → Holdout 钳制试算与去重 → 保存为草稿（draft）
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-btn border border-border bg-base p-0.5">
            <button
              type="button"
              onClick={() => setMode('topic')}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium transition-colors ${mode === 'topic' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              <Sparkles className="h-3 w-3" />按主题生成
            </button>
            <button
              type="button"
              onClick={() => setMode('report')}
              className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-xs font-medium transition-colors ${mode === 'report' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              <FileText className="h-3 w-3" />从研报提取
            </button>
          </div>
          <button type="button" aria-label="关闭" onClick={onClose} className="rounded-lg p-1.5 hover:bg-elevated">
            <X className="h-4 w-4 text-muted" />
          </button>
        </div>
      </div>

      {/* 输入区 */}
      <div className="border-b border-border bg-base/40 px-4 py-3 space-y-2.5">
        {aiConfigured === false && (
          <div className="flex items-center gap-2 rounded-lg border border-amber-400/30 bg-amber-400/5 px-3 py-2 text-xs text-amber-500">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            <span className="flex-1">AI API Key 未配置，无法执行自动生成与研报抽取。</span>
            <button
              type="button"
              onClick={() => { window.location.href = `${import.meta.env.BASE_URL}settings?tab=ai` }}
              className="inline-flex items-center gap-1 rounded border border-amber-400/30 bg-amber-400/15 px-2 py-1 text-[11px] font-medium hover:bg-amber-400/25"
            >
              <Settings2 className="h-3 w-3" />去配置
            </button>
          </div>
        )}

        {mode === 'topic' ? (
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={topic}
              onChange={e => setTopic(e.target.value)}
              placeholder="输入研究主题，例如：低波动换手稳定反转、缩量回调突破…"
              className="min-w-[240px] flex-1 rounded-input border border-border bg-surface px-3 py-1.5 text-xs focus:border-accent focus:outline-none"
            />
            <select
              value={count}
              onChange={e => setCount(Number(e.target.value))}
              aria-label="候选数量"
              className="rounded-input border border-border bg-surface px-2 py-1.5 text-xs"
            >
              {[1, 2, 3, 4, 5, 6].map(n => <option key={n} value={n}>{n} 个候选</option>)}
            </select>
            <select
              value={assetType}
              onChange={e => setAssetType(e.target.value as 'stock' | 'etf')}
              aria-label="资产类型"
              className="rounded-input border border-border bg-surface px-2 py-1.5 text-xs"
            >
              <option value="stock">股票</option>
              <option value="etf">ETF</option>
            </select>
            <select
              value={days}
              onChange={e => setDays(Number(e.target.value))}
              aria-label="试算天数"
              className="rounded-input border border-border bg-surface px-2 py-1.5 text-xs"
            >
              {[20, 40, 60, 90].map(d => <option key={d} value={d}>近 {d} 日</option>)}
            </select>
            <button
              type="button"
              onClick={() => void handleRun()}
              disabled={running || aiConfigured === false || !topic.trim()}
              className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-40"
            >
              {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              {running ? '生成与试算中…' : '生成并试算'}
            </button>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-btn border border-border bg-surface p-0.5 text-[11px]">
                <button
                  type="button"
                  onClick={() => setReportInputType('text')}
                  className={`rounded px-2 py-1 ${reportInputType === 'text' ? 'bg-accent/10 font-medium text-accent' : 'text-secondary'}`}
                >粘贴文本</button>
                <button
                  type="button"
                  onClick={() => setReportInputType('pdf')}
                  className={`rounded px-2 py-1 ${reportInputType === 'pdf' ? 'bg-accent/10 font-medium text-accent' : 'text-secondary'}`}
                >上传 PDF</button>
              </div>
              <input
                type="text"
                value={sourceName}
                onChange={e => setSourceName(e.target.value)}
                placeholder="来源名称（可选）"
                className="w-44 rounded-input border border-border bg-surface px-2.5 py-1 text-xs focus:border-accent focus:outline-none"
              />
              <select
                value={assetType}
                onChange={e => setAssetType(e.target.value as 'stock' | 'etf')}
                aria-label="资产类型"
                className="rounded-input border border-border bg-surface px-2 py-1 text-xs"
              >
                <option value="stock">股票</option>
                <option value="etf">ETF</option>
              </select>
              <select
                value={days}
                onChange={e => setDays(Number(e.target.value))}
                aria-label="试算天数"
                className="rounded-input border border-border bg-surface px-2 py-1 text-xs"
              >
                {[20, 40, 60, 90].map(d => <option key={d} value={d}>近 {d} 日</option>)}
              </select>
              <button
                type="button"
                onClick={() => void handleRun()}
                disabled={running || aiConfigured === false || (reportInputType === 'text' ? !reportText.trim() : !reportFile)}
                className="ml-auto inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-40"
              >
                {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileText className="h-3.5 w-3.5" />}
                {running ? '抽取与试算中…' : '提取并试算'}
              </button>
            </div>
            {reportInputType === 'text' ? (
              <textarea
                value={reportText}
                onChange={e => setReportText(e.target.value)}
                placeholder="粘贴研报段落、因子定义或数学公式描述…"
                className="h-20 w-full resize-none rounded-input border border-border bg-surface px-3 py-2 text-xs focus:border-accent focus:outline-none"
              />
            ) : (
              <div className="flex items-center gap-2 rounded-input border border-dashed border-border bg-surface px-3 py-2.5 text-xs">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  className="hidden"
                  onChange={e => handleFilePick(e.target.files?.[0] ?? null)}
                />
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 rounded-btn border border-border bg-elevated px-2.5 py-1 text-[11px] font-medium hover:border-accent/40 hover:text-accent"
                >
                  <Upload className="h-3.5 w-3.5" />选择 PDF 文件
                </button>
                <span className="truncate text-muted">
                  {reportFile
                    ? `${reportFile.name} (${(reportFile.size / (1024 * 1024)).toFixed(2)} MB)`
                    : '支持 ≤20 MB / ≤120 页纯文本型 PDF 研报'}
                </span>
              </div>
            )}
          </div>
        )}

        {error && (
          <div role="alert" className="rounded-lg border border-danger/25 bg-danger/10 px-3 py-1.5 text-[11px] text-danger">
            {error}
          </div>
        )}
      </div>

      {/* 三栏主体 */}
      <div className="grid min-h-[320px] flex-1 grid-cols-1 divide-y divide-border overflow-hidden lg:grid-cols-[260px_1fr_280px] lg:divide-x lg:divide-y-0">
        {/* 左栏：候选列表 */}
        <div className="min-h-0 overflow-y-auto p-3 space-y-1.5">
          <div className="flex items-center justify-between text-[10px] text-muted pb-1">
            <span>候选因子 ({candidates.length})</span>
            {result && <span>通过 {result.n_passed} / 试算 {result.n_trialed}</span>}
          </div>
          {candidates.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border p-4 text-center text-[11px] text-muted">
              {running ? '正在生成、修复编译错误并试算…' : (result?.skipped_reason || '运行后在此展示候选因子列表')}
            </div>
          ) : (
            candidates.map((cand, idx) => {
              const meta = STATUS_META[cand.screen_status] ?? STATUS_META.trial_failed
              const canPick = cand.compiled_ok && cand.feasible
              const checked = checkedIds.has(cand.suggested_id)
              const active = idx === selectedIdx
              return (
                <div
                  key={`${cand.suggested_id}-${idx}`}
                  onClick={() => setSelectedIdx(idx)}
                  className={`cursor-pointer rounded-lg border p-2 transition-colors ${active ? 'border-accent bg-accent/5' : 'border-border bg-base/40 hover:border-accent/40'}`}
                >
                  <div className="flex items-start gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!canPick}
                      onChange={e => { e.stopPropagation(); toggleCheck(cand.suggested_id) }}
                      onClick={e => e.stopPropagation()}
                      aria-label={`选择 ${cand.name}`}
                      className="mt-0.5 h-3.5 w-3.5 rounded border-border accent-accent disabled:opacity-40"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-medium text-foreground">{cand.name}</div>
                      <div className="truncate font-mono text-[10px] text-muted">{cand.suggested_id}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-1">
                        <span className={`inline-flex rounded border px-1.5 py-0.5 text-[9px] font-medium ${meta.cls}`}>
                          {meta.label}
                        </span>
                        <span className="rounded bg-elevated px-1 py-0.5 font-mono text-[9px] text-secondary">
                          {cand.lang.toUpperCase()}
                        </span>
                      </div>
                    </div>
                  </div>
                </div>
              )
            })
          )}
        </div>

        {/* 中栏：代码与修复轨迹 */}
        <div className="min-h-0 overflow-y-auto p-3 space-y-3">
          {!activeCandidate ? (
            <div className="flex h-full items-center justify-center text-xs text-muted">
              选择左侧候选因子查看公式代码与修复轨迹
            </div>
          ) : (
            <>
              <div>
                <div className="text-xs font-semibold text-foreground">{activeCandidate.name}</div>
                <div className="mt-0.5 text-[11px] leading-relaxed text-secondary">
                  {activeCandidate.economic_rationale || '（无金融逻辑说明）'}
                </div>
                {activeCandidate.math_formula && (
                  <div className="mt-1 text-[10px] text-muted">原始定义：{activeCandidate.math_formula}</div>
                )}
              </div>

              {!activeCandidate.feasible && (
                <div className="flex items-start gap-2 rounded-lg border border-danger/25 bg-danger/10 p-2.5 text-[11px] text-danger">
                  <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <div>
                    <div className="font-medium">缺少本地所需数据字段</div>
                    <div className="mt-0.5 font-mono text-[10px]">{activeCandidate.missing_fields.join(', ')}</div>
                  </div>
                </div>
              )}

              <div>
                <div className="mb-1 flex items-center justify-between text-[10px] text-muted">
                  <span>生成代码 ({activeCandidate.lang === 'python' ? 'T2 Python' : 'T1 DSL'})</span>
                  <span className={activeCandidate.compiled_ok ? 'text-success' : 'text-danger'}>
                    {activeCandidate.compiled_ok ? '编译通过' : '编译未通过'}
                  </span>
                </div>
                <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded-lg border border-border bg-base p-2.5 font-mono text-[11px] text-foreground">
                  {activeCandidate.formula || '（未生成代码）'}
                </pre>
              </div>

              {activeCandidate.errors.length > 0 && (
                <div className="rounded-lg border border-danger/25 bg-danger/5 p-2.5 space-y-1">
                  <div className="text-[10px] font-medium text-danger">编译错误</div>
                  {activeCandidate.errors.map((err, i) => (
                    <div key={i} className="font-mono text-[10px] text-danger/90">
                      [{err.code}] {err.message}
                    </div>
                  ))}
                </div>
              )}

              {activeCandidate.repair_trace.length > 0 && (
                <div className="space-y-1.5">
                  <div className="flex items-center gap-1 text-[10px] font-medium text-secondary">
                    <Wrench className="h-3 w-3 text-accent" />
                    自动修复轨迹 ({activeCandidate.repair_trace.length} 轮)
                  </div>
                  {activeCandidate.repair_trace.map(step => (
                    <div key={step.round} className="rounded-lg border border-border bg-base/50 p-2 text-[10px] space-y-1">
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-secondary">第 {step.round} 轮修复</span>
                        <span className="font-mono text-danger">
                          {step.errors.map(e => e.code).join(', ')}
                        </span>
                      </div>
                      <pre className="overflow-x-auto whitespace-pre-wrap font-mono text-muted">{step.formula}</pre>
                      {step.fix_summary && <div className="text-accent">{step.fix_summary}</div>}
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </div>

        {/* 右栏：钳制试算指标与去重 */}
        <div className="min-h-0 overflow-y-auto p-3 space-y-3">
          {result && (
            <div className={`rounded-lg border px-2.5 py-2 text-[10px] ${result.vault_clamped ? 'border-amber-400/30 bg-amber-400/10 text-amber-600 dark:text-amber-400' : 'border-border bg-base/50 text-muted'}`}>
              <div className="font-medium">
                {result.vault_clamped ? 'Holdout Vault 已钳制试算窗口' : '试算截止日期'}
              </div>
              <div className="mt-0.5 font-mono">
                effective_end = {result.effective_end}
                {result.cutoff_date ? ` (cutoff ${result.cutoff_date})` : ''}
              </div>
            </div>
          )}

          {!activeCandidate ? (
            <div className="text-center text-xs text-muted pt-8">暂无试算指标</div>
          ) : (
            <div className="space-y-2.5">
              <div className="text-[10px] font-medium text-secondary">钳制期截面试算指标</div>
              <div className="grid grid-cols-2 gap-2">
                {[
                  ['IC 均值', fmtNum(activeCandidate.metrics?.ic_mean, 4)],
                  ['IC 标准差', fmtNum(activeCandidate.metrics?.ic_std, 4)],
                  ['IR', fmtNum(activeCandidate.metrics?.ir, 3)],
                  ['Newey-West t', fmtNum(activeCandidate.metrics?.t_newey_west, 3)],
                  ['IC 胜率', fmtPct(activeCandidate.metrics?.ic_win_rate)],
                  ['空值率', fmtPct(activeCandidate.metrics?.null_ratio)],
                  ['有效截面', activeCandidate.metrics?.n_dates != null ? `${activeCandidate.metrics.n_dates} 日` : '—'],
                  ['最大相关性', activeCandidate.max_corr_with_existing != null ? fmtNum(activeCandidate.max_corr_with_existing, 3) : '—'],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-lg border border-border bg-base/40 px-2.5 py-1.5">
                    <div className="text-[9px] text-muted">{label}</div>
                    <div className="mt-0.5 font-mono text-xs font-medium text-foreground">{value}</div>
                  </div>
                ))}
              </div>
              {activeCandidate.most_similar_factor && (
                <div className="rounded-lg border border-border bg-base/40 px-2.5 py-1.5 text-[10px]">
                  <span className="text-muted">最相似因子：</span>
                  <span className="font-mono text-foreground">{activeCandidate.most_similar_factor}</span>
                </div>
              )}
              {activeCandidate.screen_reasons.length > 0 && (
                <div className="rounded-lg border border-border bg-base/40 px-2.5 py-2 text-[10px] space-y-1">
                  <div className="font-medium text-secondary">初筛结论</div>
                  {activeCandidate.screen_reasons.map((r, i) => (
                    <div key={i} className={activeCandidate.passed_screen ? 'text-success' : 'text-muted'}>{r}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 底部操作栏 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface/80 px-4 py-2.5">
        <div className="flex items-center gap-2 text-[11px] text-muted">
          <span>已勾选 <strong className="text-foreground">{checkedIds.size}</strong> 个候选因子（保存时强制为草稿）</span>
          {savedIds.length > 0 && (
            <span className="inline-flex items-center gap-1 rounded bg-success/10 px-2 py-0.5 text-[10px] text-success">
              <CheckCircle2 className="h-3 w-3" />已保存 {savedIds.length} 个草稿
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {savedIds.length > 0 && onInspect && (
            <button
              type="button"
              onClick={() => { onInspect(savedIds[0]); onClose() }}
              className="inline-flex h-8 items-center gap-1 rounded-btn border border-accent/40 bg-accent/10 px-3 text-xs font-medium text-accent hover:bg-accent/20"
            >
              去因子回测 <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="h-8 rounded-btn border border-border px-3 text-xs text-secondary hover:text-foreground"
          >
            关闭
          </button>
          <button
            type="button"
            onClick={() => void handleSaveDrafts()}
            disabled={saving || checkedIds.size === 0}
            className="inline-flex h-8 items-center gap-1.5 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-40"
          >
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : (savedIds.length > 0 ? <Check className="h-3.5 w-3.5" /> : <Save className="h-3.5 w-3.5" />)}
            {saving ? '保存中…' : '保存为草稿'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
