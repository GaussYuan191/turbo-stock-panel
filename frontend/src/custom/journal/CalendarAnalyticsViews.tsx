import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  Award,
  BarChart3,
  Calendar as CalendarIcon,
  ChevronLeft,
  ChevronRight,
  Download,
  RefreshCw,
  Sparkles,
  Square,
  Target,
} from 'lucide-react'
import { api, friendlyStreamError, type JournalStats, type WeeklyCoachReport } from '@/lib/api'
import { MarkdownRenderer } from '@/components/financials/MarkdownRenderer'
import { toast } from '@/components/Toast'
import { cn } from '@/lib/cn'
import { disciplineBadgeCls } from './helpers'

function monthMatrix(year: number, monthIndex0: number): Array<string | null> {
  const first = new Date(year, monthIndex0, 1)
  const firstWeekday = (first.getDay() + 6) % 7 // Monday = 0 .. Sunday = 6
  const daysInMonth = new Date(year, monthIndex0 + 1, 0).getDate()
  const cells: Array<string | null> = []
  for (let i = 0; i < firstWeekday; i++) cells.push(null)
  for (let d = 1; d <= daysInMonth; d++) {
    const mm = String(monthIndex0 + 1).padStart(2, '0')
    const dd = String(d).padStart(2, '0')
    cells.push(`${year}-${mm}-${dd}`)
  }
  while (cells.length % 7 !== 0) cells.push(null)
  return cells
}

export function JournalCalendarView({
  stats,
  selectedDate,
  onOpenDate,
}: {
  stats?: JournalStats | null
  selectedDate: string
  onOpenDate: (date: string) => void
}) {
  const initial = selectedDate ? new Date(`${selectedDate}T00:00:00`) : new Date()
  const [cursor, setCursor] = useState<{ year: number; month: number }>(() => ({
    year: Number.isNaN(initial.getTime()) ? new Date().getFullYear() : initial.getFullYear(),
    month: Number.isNaN(initial.getTime()) ? new Date().getMonth() : initial.getMonth(),
  }))
  const [focusedDay, setFocusedDay] = useState<string>(selectedDate)

  const byDate = useMemo(() => {
    const m = new Map<string, JournalStats['calendar_days'][number]>()
    for (const d of stats?.calendar_days ?? []) {
      m.set(d.trade_date, d)
    }
    return m
  }, [stats])

  const cells = useMemo(() => monthMatrix(cursor.year, cursor.month), [cursor.year, cursor.month])

  const shiftMonth = (delta: number) => {
    const d = new Date(cursor.year, cursor.month + delta, 1)
    setCursor({ year: d.getFullYear(), month: d.getMonth() })
  }

  const focusedRec = focusedDay ? byDate.get(focusedDay) : undefined

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_20rem]">
      <div className="rounded-card border border-border bg-surface/90 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <CalendarIcon className="h-4 w-4 text-accent" />
            <span className="text-sm font-semibold text-foreground">
              {cursor.year} 年 {cursor.month + 1} 月 · 交易复盘日历
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => shiftMonth(-1)}
              className="rounded-btn border border-border bg-elevated p-1.5 text-secondary hover:text-foreground"
              aria-label="上一月"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => shiftMonth(1)}
              className="rounded-btn border border-border bg-elevated p-1.5 text-secondary hover:text-foreground"
              aria-label="下一月"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-7 gap-1.5 text-center text-[11px] font-medium text-muted mb-1.5">
          {['一', '二', '三', '四', '五', '六', '日'].map(w => (
            <div key={w} className="py-1">周{w}</div>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-1.5">
          {cells.map((dayStr, i) => {
            if (!dayStr) {
              return <div key={`empty_${i}`} className="h-20 rounded-btn bg-elevated/20" />
            }
            const rec = byDate.get(dayStr)
            const dayNum = dayStr.slice(-2)
            const isSelected = focusedDay === dayStr
            return (
              <button
                key={dayStr}
                type="button"
                onClick={() => setFocusedDay(dayStr)}
                onDoubleClick={() => onOpenDate(dayStr)}
                className={cn(
                  'flex h-20 flex-col justify-between rounded-btn border p-2 text-left transition-all',
                  rec
                    ? 'border-accent/30 bg-elevated/70 hover:border-accent'
                    : 'border-border/60 bg-surface hover:border-border',
                  isSelected && 'ring-2 ring-accent/60',
                )}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className={cn('font-mono text-xs', rec ? 'font-semibold text-foreground' : 'text-muted')}>
                    {dayNum}
                  </span>
                  {rec && (
                    <span className={cn('rounded border px-1 text-[10px] font-mono', disciplineBadgeCls(rec.discipline_score))}>
                      {rec.discipline_score}★
                    </span>
                  )}
                </div>
                {rec ? (
                  <div className="space-y-0.5">
                    <div className="truncate text-[10px] text-secondary">{rec.market_cycle || '已复盘'}</div>
                    <div className="flex items-center justify-between text-[10px]">
                      <span className="text-muted">情绪 {rec.emotion_score != null ? Math.round(rec.emotion_score) : '—'}</span>
                      {rec.mistake_count > 0 && (
                        <span className="text-rose-700 dark:text-rose-400">-{rec.mistake_count}错</span>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="text-[10px] text-muted/60">未记录</div>
                )}
              </button>
            )
          })}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-3 text-[11px] text-secondary">
          <span>图例：</span>
          <span className="rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 text-emerald-700 dark:text-emerald-400">4-5★ 知行合一</span>
          <span className="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-amber-700 dark:text-amber-400">3★ 纪律一般</span>
          <span className="rounded border border-rose-500/35 bg-rose-500/10 px-1.5 py-0.5 text-rose-700 dark:text-rose-400">1-2★ 情绪失控</span>
          <span className="text-muted">（双击日期格可直接打开编辑）</span>
        </div>
      </div>

      {/* 右侧日期详情 */}
      <div className="rounded-card border border-border bg-surface/90 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <span className="font-mono text-sm font-semibold text-foreground">{focusedDay || '选择日期'}</span>
          {focusedDay && (
            <button
              type="button"
              onClick={() => onOpenDate(focusedDay)}
              className="rounded-btn bg-accent px-3 py-1 text-xs font-medium text-white hover:bg-accent/90"
            >
              {focusedRec ? '打开编辑' : '补写总结'}
            </button>
          )}
        </div>
        {focusedRec ? (
          <div className="space-y-2 text-xs">
            <div className="font-medium text-foreground">{focusedRec.title || '（未填写一句话标题）'}</div>
            <div className="flex flex-wrap gap-1.5">
              <span className={cn('rounded border px-1.5 py-0.5 text-[11px]', disciplineBadgeCls(focusedRec.discipline_score))}>
                纪律 {focusedRec.discipline_score}/5
              </span>
              {focusedRec.market_cycle && (
                <span className="rounded border border-border bg-elevated px-1.5 py-0.5 text-[11px] text-secondary">
                  {focusedRec.market_cycle}
                </span>
              )}
              {focusedRec.emotion_score != null && (
                <span className="rounded border border-accent/30 bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent">
                  市场情绪 {Math.round(focusedRec.emotion_score)} ({focusedRec.emotion_label})
                </span>
              )}
            </div>
            <div className="text-[11px] text-secondary">
              正向纪律 {focusedRec.good_count} 项 · 错题记录 {focusedRec.mistake_count} 项
            </div>
          </div>
        ) : (
          <p className="text-xs text-muted">当日暂无已保存的复盘总结，点击右上角即可补录。</p>
        )}
      </div>
    </div>
  )
}

export function JournalAnalyticsView({
  stats,
  windowDays,
  onChangeWindowDays,
}: {
  stats?: JournalStats | null
  windowDays: number
  onChangeWindowDays: (days: number) => void
}) {
  const [aiReport, setAiReport] = useState('')
  const [aiStreaming, setAiStreaming] = useState(false)
  const [aiError, setAiError] = useState('')
  const [abortCtrl, setAbortCtrl] = useState<AbortController | null>(null)
  const [coachDays, setCoachDays] = useState(7)
  const [coachUseAi, setCoachUseAi] = useState(true)
  const [coachLoading, setCoachLoading] = useState(false)
  const [coachReport, setCoachReport] = useState<WeeklyCoachReport | null>(null)
  const [coachError, setCoachError] = useState('')

  const runWeeklyCoach = async () => {
    if (coachLoading) return
    setCoachLoading(true)
    setCoachError('')
    try {
      const res = await api.journalWeeklyCoach({ days: coachDays, use_ai: coachUseAi })
      setCoachReport(res)
      toast(res.ai_enhanced ? 'AI 教练周报已生成' : '纯统计结构化周报已生成', 'success')
    } catch (err) {
      setCoachError(err instanceof Error ? err.message : String(err))
    } finally {
      setCoachLoading(false)
    }
  }

  const exportWeeklyCoach = () => {
    if (!coachReport) return
    const blob = new Blob([coachReport.markdown], { type: 'text/markdown;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `周度交易体检_${coachReport.period_start}_${coachReport.period_end}.md`
    a.click()
    URL.revokeObjectURL(url)
    toast('已导出周度体检周报', 'success')
  }

  const runAiSummary = async () => {
    if (aiStreaming) return
    const ctrl = new AbortController()
    setAbortCtrl(ctrl)
    setAiStreaming(true)
    setAiError('')
    setAiReport('')
    let buf = ''
    try {
      for await (const evt of api.journalPeriodSummaryStream(windowDays)) {
        if (ctrl.signal.aborted) break
        if (evt.type === 'delta' && evt.content) {
          buf += evt.content
          setAiReport(buf)
        } else if (evt.type === 'error') {
          setAiError(evt.message || '周期体检失败')
          break
        }
      }
    } catch (err) {
      setAiError(friendlyStreamError(err instanceof Error ? err.message : String(err)))
    } finally {
      setAiStreaming(false)
      setAbortCtrl(null)
    }
  }

  const stopAiSummary = () => {
    abortCtrl?.abort()
    setAiStreaming(false)
  }

  const handleExportPeriod = async () => {
    try {
      const res = await api.journalExport({ days: windowDays })
      const blob = new Blob([res.markdown], { type: 'text/markdown;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = res.filename
      a.click()
      URL.revokeObjectURL(url)
      toast(`已导出 ${res.filename}`, 'success')
    } catch {
      toast('导出失败', 'error')
    }
  }

  const series = stats?.trend_series ?? []
  const svgWidth = 540
  const svgHeight = 140
  const padX = 24
  const padY = 16

  const chartPoints = useMemo(() => {
    if (series.length === 0) return { discPath: '', emoPath: '', dots: [] as { x: number; y: number; date: string; disc: number; emo: number | null }[] }
    const step = series.length > 1 ? (svgWidth - padX * 2) / (series.length - 1) : 0
    const dots = series.map((pt, idx) => {
      const x = series.length > 1 ? padX + idx * step : svgWidth / 2
      const yDisc = svgHeight - padY - ((pt.discipline_score - 1) / 4) * (svgHeight - padY * 2)
      const yEmo = pt.emotion_score != null
        ? svgHeight - padY - (Math.max(0, Math.min(100, pt.emotion_score)) / 100) * (svgHeight - padY * 2)
        : null
      return { x, y: yDisc, yEmo, date: pt.trade_date, disc: pt.discipline_score, emo: pt.emotion_score }
    })
    const discPath = dots.map((d, i) => `${i === 0 ? 'M' : 'L'}${d.x.toFixed(1)},${d.y.toFixed(1)}`).join(' ')
    const emoDots = dots.filter(d => d.yEmo != null)
    const emoPath = emoDots.map((d, i) => `${i === 0 ? 'M' : 'L'}${d.x.toFixed(1)},${(d.yEmo as number).toFixed(1)}`).join(' ')
    return { discPath, emoPath, dots }
  }, [series])

  const totalMistakes = (stats?.mistake_counts ?? []).reduce((acc, m) => acc + m.count, 0)
  const hitRate = stats?.plan_verdict_summary?.hit_rate_pct

  return (
    <div className="space-y-4">
      {/* 窗口切换与周报导出 */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-surface/90 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <BarChart3 className="h-4 w-4 text-accent" />
          <span className="text-sm font-semibold text-foreground">周期行为体检与归因</span>
          <div className="ml-2 flex items-center gap-1">
            {[
              { days: 5, label: '近5篇 · 周报' },
              { days: 20, label: '近20篇 · 月报' },
              { days: 60, label: '近60篇 · 季报' },
            ].map(opt => (
              <button
                key={opt.days}
                type="button"
                onClick={() => onChangeWindowDays(opt.days)}
                className={cn(
                  'rounded-btn border px-2.5 py-1 text-xs transition-colors',
                  windowDays === opt.days
                    ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                    : 'border-border bg-elevated text-secondary hover:text-foreground',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleExportPeriod}
            disabled={!stats || stats.window_entries === 0}
            className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-3 py-1.5 text-xs text-secondary hover:text-foreground disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5" />导出周期汇总 .md
          </button>
          {aiStreaming ? (
            <button
              type="button"
              onClick={stopAiSummary}
              className="inline-flex items-center gap-1 rounded-btn border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-700 dark:text-rose-400"
            >
              <Square className="h-3.5 w-3.5" />停止体检
            </button>
          ) : (
            <button
              type="button"
              onClick={runAiSummary}
              disabled={!stats || stats.window_entries === 0}
              className="inline-flex items-center gap-1 rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-40"
            >
              <Sparkles className="h-3.5 w-3.5" />AI 生成周期体检报告
            </button>
          )}
        </div>
      </div>

      {/* 4 KPI 指标卡 */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-card border border-border bg-surface/90 p-3.5">
          <div className="text-xs text-secondary">窗口复盘篇数 / 总归档</div>
          <div className="mt-1 font-mono text-xl font-bold text-foreground">
            {stats?.window_entries ?? 0} <span className="text-xs font-normal text-muted">/ {stats?.total_entries ?? 0}</span>
          </div>
        </div>
        <div className="rounded-card border border-border bg-surface/90 p-3.5">
          <div className="text-xs text-secondary">平均纪律评分</div>
          <div className="mt-1 font-mono text-xl font-bold text-accent">
            {stats?.avg_discipline_score ?? 0} <span className="text-xs font-normal text-muted">/ 5.0</span>
          </div>
        </div>
        <div className="rounded-card border border-border bg-surface/90 p-3.5">
          <div className="text-xs text-secondary">昨日预案兑现率</div>
          <div className="mt-1 font-mono text-xl font-bold text-emerald-700 dark:text-emerald-400">
            {hitRate != null ? `${hitRate}%` : '—'}
          </div>
          <div className="text-[11px] text-muted">已核验 {stats?.plan_verdict_summary?.total ?? 0} 条预案</div>
        </div>
        <div className="rounded-card border border-border bg-surface/90 p-3.5">
          <div className="text-xs text-secondary">窗口错题触发次数</div>
          <div className="mt-1 font-mono text-xl font-bold text-rose-700 dark:text-rose-400">{totalMistakes}</div>
        </div>
      </div>

      {/* 纪律分 vs 市场情绪曲线 + 高频错题分析 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-card border border-border bg-surface/90 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground">
              <Target className="h-4 w-4 text-accent" />
              纪律分 (实线) vs 市场情绪分 (虚线)
            </span>
            <span className="text-[11px] text-muted">最近 {series.length} 篇</span>
          </div>
          {series.length === 0 ? (
            <div className="py-12 text-center text-xs text-muted">保存复盘总结后将自动绘制纪律与市场情绪对照轨迹</div>
          ) : (
            <svg viewBox={`0 0 ${svgWidth} ${svgHeight}`} className="w-full overflow-visible">
              {[1, 2, 3, 4, 5].map(level => {
                const y = svgHeight - padY - ((level - 1) / 4) * (svgHeight - padY * 2)
                return (
                  <g key={level}>
                    <line x1={padX} y1={y} x2={svgWidth - padX} y2={y} stroke="currentColor" className="text-border/50" strokeDasharray="3 3" />
                    <text x={4} y={y + 4} className="fill-muted text-[10px] font-mono">{level}★</text>
                  </g>
                )
              })}
              {chartPoints.emoPath && (
                <path d={chartPoints.emoPath} fill="none" stroke="#F59E0B" strokeWidth={1.6} strokeDasharray="4 4" />
              )}
              {chartPoints.discPath && (
                <path d={chartPoints.discPath} fill="none" stroke="#3B82F6" strokeWidth={2.2} />
              )}
              {chartPoints.dots.map(d => (
                <circle key={d.date} cx={d.x} cy={d.y} r={3.5} fill="#3B82F6">
                  <title>{`${d.date} · 纪律 ${d.disc}★${d.emo != null ? ` · 情绪 ${Math.round(d.emo)}` : ''}`}</title>
                </circle>
              ))}
            </svg>
          )}
        </div>

        <div className="rounded-card border border-border bg-surface/90 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-foreground">
              <AlertTriangle className="h-4 w-4 text-rose-600 dark:text-rose-400" />
              高频失误榜 × 市场情绪交叉关联
            </span>
          </div>
          {(stats?.mistake_counts ?? []).length === 0 ? (
            <div className="py-12 text-center text-xs text-muted">窗口内暂无失误标签记录</div>
          ) : (
            <div className="space-y-2.5">
              {stats!.mistake_counts.slice(0, 6).map(m => (
                <div key={m.tag} className="space-y-1">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-medium text-foreground">{m.tag}</span>
                    <span className="text-[11px] text-secondary">
                      {m.count} 次 ({m.pct}%)
                      {m.avg_emotion_score != null && ` · 常出现在情绪分 ${m.avg_emotion_score}`}
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-elevated">
                    <div
                      className="h-full rounded-full bg-rose-500/80"
                      style={{ width: `${Math.min(100, Math.max(8, m.pct))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* 正向纪律亮点 + 周期/心态分布 */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-card border border-border bg-surface/90 p-4 space-y-2.5">
          <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
            <Award className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
            正向纪律打卡排行
          </div>
          {(stats?.good_tag_counts ?? []).length === 0 ? (
            <div className="text-xs text-muted">暂无正向纪律标签，建议每次做到「知行合一」「严守止损」都给自己打卡。</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {stats!.good_tag_counts.map(g => (
                <span key={g.tag} className="rounded-btn border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-700 dark:text-emerald-400">
                  {g.tag} · {g.count}次 ({g.pct}%)
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-card border border-border bg-surface/90 p-4 space-y-2.5">
          <div className="text-xs font-medium text-foreground">心态与纪律分分布</div>
          {(stats?.mindset_distribution ?? []).length === 0 ? (
            <div className="text-xs text-muted">暂无数据</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {stats!.mindset_distribution.map(ms => (
                <div key={ms.mindset} className="rounded-btn border border-border bg-elevated/60 px-2.5 py-1 text-xs">
                  <span className="text-foreground">{ms.mindset}</span>
                  <span className="ml-1.5 font-mono text-[11px] text-secondary">
                    {ms.count}天 · 均分 {ms.avg_discipline}★
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* T07: 行为/错题标签实盘盈亏金额化归因 */}
      <div className="rounded-card border border-border bg-surface/90 p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs font-medium text-foreground">行为标签实盘盈亏归因（错题金额化）</div>
          {stats?.realized_summary && stats.realized_summary.total_trades > 0 && (
            <div className="text-[11px] font-mono text-muted">
              已平仓 {stats.realized_summary.total_trades} 笔 · 累计净盈亏{' '}
              <span className={(stats.realized_summary.total_realized_pnl ?? 0) >= 0 ? 'text-bull' : 'text-bear'}>
                ¥{(stats.realized_summary.total_realized_pnl ?? 0).toLocaleString()}
              </span>
              {stats.realized_summary.avg_r_multiple != null && ` · 均值 ${stats.realized_summary.avg_r_multiple}R`}
            </div>
          )}
        </div>
        {(stats?.behavior_pnl_attribution ?? []).length === 0 ? (
          <div className="text-xs text-muted">暂无带标签的已平仓交易记录。在「持仓提醒 → 平仓/减仓」或每日复盘中标记行为标签后自动汇总真实损益金额。</div>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {stats!.behavior_pnl_attribution!.map(item => (
              <div key={item.tag} className="rounded-btn border border-border bg-elevated/40 px-3 py-2 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className={item.is_good ? 'font-medium text-emerald-600 dark:text-emerald-400' : 'font-medium text-amber-600 dark:text-amber-400'}>
                    {item.tag}
                  </span>
                  <span className={item.total_pnl >= 0 ? 'font-mono font-semibold text-bull' : 'font-mono font-semibold text-bear'}>
                    {item.total_pnl >= 0 ? '+' : ''}¥{item.total_pnl.toLocaleString()}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-muted font-mono">
                  <span>{item.trade_count}笔 ({item.win_count}胜/{item.loss_count}负)</span>
                  <span>均 {item.avg_pnl >= 0 ? '+' : ''}¥{item.avg_pnl.toLocaleString()}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* T10: 周度个人交易体检教练 */}
      <div className="rounded-card border border-accent/30 bg-surface/90 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 text-accent" />
            <span className="text-sm font-semibold text-foreground">周度个人交易体检教练</span>
            <div className="flex items-center gap-1 rounded-btn border border-border bg-base p-0.5">
              {[7, 14, 30].map(d => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setCoachDays(d)}
                  className={cn(
                    'rounded-[5px] px-2 py-0.5 text-[11px] font-medium transition-colors',
                    coachDays === d ? 'bg-accent text-white' : 'text-secondary hover:text-foreground',
                  )}
                >
                  近 {d} 天
                </button>
              ))}
            </div>
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-secondary">
              <input
                type="checkbox"
                checked={coachUseAi}
                onChange={e => setCoachUseAi(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-border accent-accent"
              />
              AI 深度增强
            </label>
          </div>
          <div className="flex items-center gap-2">
            {coachReport && (
              <button
                type="button"
                onClick={exportWeeklyCoach}
                className="inline-flex items-center gap-1 rounded-btn border border-border bg-elevated px-2.5 py-1 text-xs text-secondary hover:text-foreground"
              >
                <Download className="h-3.5 w-3.5" /> 导出周报 MD
              </button>
            )}
            <button
              type="button"
              onClick={runWeeklyCoach}
              disabled={coachLoading}
              className="inline-flex items-center gap-1.5 rounded-btn bg-accent px-3 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40"
            >
              {coachLoading ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              {coachLoading ? '生成中…' : '生成周度体检报告'}
            </button>
          </div>
        </div>

        {coachError && (
          <div className="rounded-btn border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
            {coachError}
          </div>
        )}

        {!coachReport && !coachLoading && !coachError && (
          <div className="text-xs text-muted">
            一键汇总本周期已平仓战绩、错题标签真实金额漏损、下周持仓事件雷区与策略守护状态；未配置 AI Key 时自动输出纯统计结构化体检周报。
          </div>
        )}

        {coachReport && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span
                className={cn(
                  'rounded-full border px-2 py-0.5 font-medium',
                  coachReport.ai_enhanced
                    ? 'border-accent/40 bg-accent/10 text-accent'
                    : 'border-border bg-elevated text-secondary',
                )}
              >
                {coachReport.ai_enhanced ? 'AI 教练增强' : '纯统计结构化周报'}
              </span>
              {coachReport.ai_note && <span className="text-muted">{coachReport.ai_note}</span>}
            </div>

            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              <div className="rounded-btn border border-border bg-elevated/40 px-3 py-2">
                <div className="text-[11px] text-secondary">本周期平仓净盈亏</div>
                <div className={cn('mt-0.5 font-mono text-sm font-bold', coachReport.closed_trades_summary.total_pnl >= 0 ? 'text-bull' : 'text-bear')}>
                  {coachReport.closed_trades_summary.total_pnl >= 0 ? '+' : ''}¥{coachReport.closed_trades_summary.total_pnl.toLocaleString()}
                </div>
                <div className="text-[10px] text-muted">
                  {coachReport.closed_trades_summary.count} 笔 · 胜率 {coachReport.closed_trades_summary.win_rate_pct != null ? `${coachReport.closed_trades_summary.win_rate_pct}%` : '—'}
                  {coachReport.closed_trades_summary.avg_r_multiple != null ? ` · ${coachReport.closed_trades_summary.avg_r_multiple}R` : ''}
                </div>
              </div>
              <div className="rounded-btn border border-border bg-elevated/40 px-3 py-2">
                <div className="text-[11px] text-secondary">头号错题漏损</div>
                <div className="mt-0.5 truncate font-mono text-sm font-bold text-bear">
                  {coachReport.top_costly_mistakes[0]
                    ? `¥${coachReport.top_costly_mistakes[0].total_pnl.toLocaleString()}`
                    : '—'}
                </div>
                <div className="truncate text-[10px] text-muted">
                  {coachReport.top_costly_mistakes[0]?.tag ?? '暂无负向标签'}
                </div>
              </div>
              <div className="rounded-btn border border-border bg-elevated/40 px-3 py-2">
                <div className="text-[11px] text-secondary">下周持仓事件雷区</div>
                <div className="mt-0.5 font-mono text-sm font-bold text-warning">
                  {coachReport.upcoming_events_count} 项
                </div>
                <div className="text-[10px] text-muted">覆盖 {coachReport.open_symbols_count} 只在持标的</div>
              </div>
              <div className="rounded-btn border border-border bg-elevated/40 px-3 py-2">
                <div className="text-[11px] text-secondary">策略守护警示</div>
                <div className={cn('mt-0.5 font-mono text-sm font-bold', coachReport.guardian_summary.watch + coachReport.guardian_summary.retired > 0 ? 'text-warning' : 'text-emerald-600 dark:text-emerald-400')}>
                  {coachReport.guardian_summary.watch + coachReport.guardian_summary.retired} 个
                </div>
                <div className="text-[10px] text-muted">
                  观察 {coachReport.guardian_summary.watch} · 退役 {coachReport.guardian_summary.retired}
                </div>
              </div>
            </div>

            {coachReport.action_items.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {coachReport.action_items.map((item, idx) => (
                  <span
                    key={idx}
                    title={item.detail}
                    className={cn(
                      'inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px]',
                      item.severity === 'danger'
                        ? 'border-danger/35 bg-danger/10 text-danger'
                        : item.severity === 'warning'
                          ? 'border-warning/35 bg-warning/10 text-warning'
                          : 'border-border bg-elevated text-secondary',
                    )}
                  >
                    {item.title}
                  </span>
                ))}
              </div>
            )}

            <div className="rounded-btn border border-border/70 bg-base/40 p-3 text-xs">
              <MarkdownRenderer content={coachReport.markdown} />
            </div>
          </div>
        )}
      </div>

      {/* AI 周期体检流式结果 */}
      {(aiStreaming || aiReport || aiError) && (
        <div className="rounded-card border border-accent/30 bg-surface/90 p-4 space-y-2">
          <div className="flex items-center gap-2 text-xs font-medium text-foreground">
            {aiStreaming ? <RefreshCw className="h-3.5 w-3.5 animate-spin text-accent" /> : <Sparkles className="h-3.5 w-3.5 text-accent" />}
            AI 周期交易行为体检报告
          </div>
          {aiError ? (
            <div className="text-xs text-amber-700 dark:text-amber-400">{aiError}</div>
          ) : (
            <div className="text-xs">
              <MarkdownRenderer content={aiReport || '…'} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
