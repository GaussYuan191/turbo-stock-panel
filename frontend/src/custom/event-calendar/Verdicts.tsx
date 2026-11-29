import { useState, type FormEvent } from 'react'
import { History } from 'lucide-react'
import { Link } from 'react-router-dom'
import { ApiError } from '@/lib/api'
import { stockAnalysisSearch } from '@/lib/stockAnalysisSearch'
import { useSaveResearchEntry } from '../stock-analysis/research-api'
import { VERDICTS, useVerdictFacts, type CalendarResult, type CriterionEntry, type VerdictRow } from './data'

const fieldClass = 'rounded-btn border border-border bg-base px-2.5 py-1.5 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60'

function verdictText(entry: CriterionEntry) {
  if (entry.status === 'pending') return '待判'
  if (entry.status === 'dropped') return '不再跟踪'
  return VERDICTS[entry.type][entry.status]
}

function EntryLink({ row }: { row: VerdictRow }) {
  return <Link className="font-medium text-accent hover:underline" state={{ name: row.name, symbol: row.entry.symbol }}
    to={{ pathname: '/stock-analysis', search: stockAnalysisSearch(row.entry.symbol) }}>
    {row.name} <span className="font-mono text-[10px] text-muted">{row.name !== row.entry.symbol && row.entry.symbol}</span>
  </Link>
}

function Announcements({ symbol, since, today }: { symbol: string; since: string; today: string }) {
  const [open, setOpen] = useState(false)
  const facts = useVerdictFacts(symbol, since, today, open)
  return <details className="space-y-2 text-xs text-secondary" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer font-medium hover:text-foreground">核对 {since} 以来的公告</summary>
    {facts.isFetching && <p role="status" className="text-muted">正在读取公告…</p>}
    {facts.isError && <p role="alert" className="text-danger">公告读取失败。 <button type="button"
      className="underline" onClick={() => void facts.refetch()}>重试</button></p>}
    {facts.data && <>
      {facts.data.note && <p className="text-warning">{facts.data.note}</p>}
      {facts.data.items.length ? <ul className="space-y-1.5">
        {facts.data.items.map(item => <li key={`${item.date}:${item.id}`} className="flex flex-wrap gap-x-2">
          <time className="font-mono text-muted">{item.date}</time>
          {/^(https?):\/\//i.test(item.url) ? <a href={item.url} target="_blank" rel="noreferrer"
            className="text-accent hover:underline">{item.title}</a> : <span>{item.title}</span>}
        </li>)}
      </ul> : !facts.data.note && <p className="text-muted">来源在该区间暂无公告。</p>}
      {facts.data.total > facts.data.items.length && <p className="text-muted">共 {facts.data.total} 条，显示最近 {facts.data.items.length} 条。</p>}
    </>}
  </details>
}

function ReviewCard({ row, since, today }: { row: VerdictRow; since?: string; today: string }) {
  const { entry } = row
  const [editing, setEditing] = useState(false)
  const [status, setStatus] = useState<CriterionEntry['status']>(entry.status === 'pending' ? 'met' : entry.status)
  const [note, setNote] = useState(entry.verdict_note)
  const save = useSaveResearchEntry(entry.symbol)
  const labels = VERDICTS[entry.type]

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    save.mutate({
      entry: { ...entry, status, judged_at: status === 'pending' ? null : today, verdict_note: note },
      original: entry,
    }, { onSuccess: () => setEditing(false) })
  }
  return <li className="space-y-3 rounded-btn border border-border/65 bg-base/35 px-3 py-2.5">
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      <span className="rounded bg-elevated px-1.5 py-0.5 text-secondary">{labels.label}</span>
      <EntryLink row={row} />
      {entry.due && <time dateTime={entry.due} className="text-muted">到期 {entry.due}</time>}
      {entry.status !== 'pending' && <span className="text-secondary">{verdictText(entry)}{entry.judged_at && ` · ${entry.judged_at}`}</span>}
      <button type="button" aria-expanded={editing} onClick={() => setEditing(!editing)}
        className="ml-auto rounded-btn px-2 py-1 font-medium text-accent hover:bg-accent/10">
        {editing ? '收起判定' : entry.status === 'pending' ? '记录判定' : '修改判定'}
      </button>
    </div>
    <p className="whitespace-pre-wrap break-words text-sm text-foreground">{entry.statement}</p>
    {row.thesis && <p className="text-xs text-muted">关联论点 · {row.thesis}</p>}
    {entry.verdict_note && !editing && <p className="whitespace-pre-wrap break-words text-xs text-secondary">{entry.verdict_note}</p>}
    {since && <Announcements symbol={entry.symbol} since={since} today={today} />}
    {editing && <form onSubmit={onSubmit} className="space-y-2 text-xs">
      <fieldset disabled={save.isPending} className="flex min-w-0 flex-wrap items-end gap-2">
        <label className="grid gap-1 text-muted">判定结果
          <select className={fieldClass} value={status} onChange={event => setStatus(event.target.value as CriterionEntry['status'])}>
            <option value="met">{labels.met}</option>
            <option value="broken">{labels.broken}</option>
            <option value="dropped">不再跟踪</option>
            {entry.status !== 'pending' && <option value="pending">改回待判</option>}
          </select>
        </label>
        {status !== 'pending' && <label className="grid min-w-0 flex-1 basis-40 gap-1 text-muted">判定备注
          <input className={fieldClass} value={note} maxLength={1000} onChange={event => setNote(event.target.value)} />
        </label>}
        <button type="submit" className="rounded-btn bg-accent/15 px-3 py-2 text-accent hover:bg-accent/25 disabled:opacity-50">
          {save.isPending ? '保存中…' : '保存判定'}
        </button>
      </fieldset>
      {save.isError && <p role="alert" className="text-danger">
        {save.error instanceof ApiError && save.error.status === 409 ? '记录已更新，请重新读取后再判定。' : '判定保存失败，请重试。'}
      </p>}
    </form>}
  </li>
}

export function Verdicts({ data, today }: { data: CalendarResult['verdicts']; today: string }) {
  const hasRecords = data.calibration.some(row => row.met + row.broken + row.dropped + row.due + row.upcoming + row.unscheduled > 0)
  return <section aria-labelledby="calendar-verdicts" className="space-y-3 rounded-card border border-border bg-surface p-4">
    <h2 id="calendar-verdicts" className="flex items-center gap-2 text-sm font-semibold">
      <History className="size-4 text-accent" aria-hidden="true" />判据回看
    </h2>
    {hasRecords ? <>
      <div className="grid gap-2 sm:grid-cols-2">
        {data.calibration.map(row => <div key={row.type} className="rounded-btn border border-border/60 bg-base/40 p-3 text-xs">
          <h3 className="mb-1 font-medium">{VERDICTS[row.type].label}</h3>
          <p className="leading-relaxed text-secondary">{VERDICTS[row.type].met} {row.met} · {VERDICTS[row.type].broken} {row.broken} · 不再跟踪 {row.dropped}</p>
          <p className="leading-relaxed text-muted">到期待判 {row.due} · 未到期 {row.upcoming} · 无到期日 {row.unscheduled}</p>
        </div>)}
      </div>
      {data.due.length ? <ul aria-label="到期判据" className="space-y-2">
        {data.due.map(row => <ReviewCard key={row.entry.id} row={row} since={row.since} today={today} />)}
      </ul> : <p className="text-xs text-muted">暂无到期待判的记录。</p>}
      {!!data.judged.length && <details className="space-y-2 text-xs">
        <summary className="cursor-pointer text-secondary">最近判定 · {data.judged.length} 条</summary>
        <ul className="space-y-2">{data.judged.map(row => <ReviewCard key={row.entry.id} row={row} today={today} />)}</ul>
      </details>}
    </> : <p className="text-xs text-muted">还没有判据。可在<Link className="mx-1 text-accent hover:underline" to="/stock-analysis">个股分析</Link>的「我的论点与判据」添加。</p>}
  </section>
}
