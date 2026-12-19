import { CheckCircle2, ClipboardCheck } from 'lucide-react'
import type { JournalPlanVerdict, PlanVerdict } from '@/lib/api'
import { cn } from '@/lib/cn'
import { VERDICT_META } from './helpers'

const VERDICT_ORDER: PlanVerdict[] = ['matched', 'exceeded', 'missed', 'untriggered', 'pending']

export function PrevPlanReviewCard({
  prevPlanDate,
  prevOutlook,
  verdicts,
  onChangeVerdicts,
}: {
  prevPlanDate: string | null
  prevOutlook?: string
  verdicts: JournalPlanVerdict[]
  onChangeVerdicts: (next: JournalPlanVerdict[]) => void
}) {
  const updateItem = (idx: number, patch: Partial<JournalPlanVerdict>) => {
    const next = verdicts.map((item, i) => (i === idx ? { ...item, ...patch } : item))
    onChangeVerdicts(next)
  }

  return (
    <div className="rounded-card border border-border bg-surface/90 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
          <ClipboardCheck className="h-4 w-4 text-accent" />
          昨日预案 → 今日验真
          {prevPlanDate && (
            <span className="rounded border border-border bg-elevated px-1.5 py-0.5 font-mono text-[10px] text-secondary">
              来源 {prevPlanDate}
            </span>
          )}
        </div>
        {verdicts.length > 0 && (
          <span className="inline-flex items-center gap-1 text-[11px] text-secondary">
            <CheckCircle2 className="h-3 w-3 text-emerald-600 dark:text-emerald-400" />
            已核验 {verdicts.filter(v => v.verdict !== 'pending').length} / {verdicts.length}
          </span>
        )}
      </div>

      {!prevPlanDate && verdicts.length === 0 ? (
        <p className="mt-2 text-xs text-muted">
          上一交易日尚无保存的明日预案。今天在下方第 4 段写下「If-Then 预案」后，下个交易日会自动带到这里供验真。
        </p>
      ) : (
        <div className="mt-2.5 space-y-2.5">
          {prevOutlook && (
            <div className="rounded border border-border/70 bg-elevated/40 px-3 py-2 text-xs text-secondary">
              <span className="font-medium text-foreground">前日推演摘要：</span>
              {prevOutlook}
            </div>
          )}

          {verdicts.length === 0 ? (
            <p className="text-xs text-muted">前一日未添加结构化 If-Then 条件行，可对照上方摘要核验当日盘面。</p>
          ) : (
            <div className="space-y-2">
              {verdicts.map((v, idx) => (
                <div
                  key={v.plan_id || idx}
                  className="rounded-btn border border-border/80 bg-elevated/30 p-2.5 space-y-2"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="text-xs leading-relaxed text-foreground">
                      {v.target && (
                        <span className="mr-1.5 rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-medium text-accent">
                          {v.target}
                        </span>
                      )}
                      <span className="text-secondary">若</span> {v.condition || '—'}{' '}
                      <span className="text-secondary">→ 则</span> {v.action || '—'}
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {VERDICT_ORDER.map(code => {
                        const meta = VERDICT_META[code]
                        const active = v.verdict === code
                        return (
                          <button
                            key={code}
                            type="button"
                            onClick={() => updateItem(idx, { verdict: code })}
                            className={cn(
                              'rounded border px-2 py-0.5 text-[10px] transition-colors',
                              active ? meta.activeCls : meta.cls,
                            )}
                          >
                            {meta.label}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                  <input
                    type="text"
                    value={v.note}
                    onChange={e => updateItem(idx, { note: e.target.value })}
                    placeholder="填写盘面实际表现与偏差原因（如：竞价不及预期核按钮，未按计划低吸）…"
                    className="w-full rounded border border-border/70 bg-surface px-2.5 py-1 text-xs text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
