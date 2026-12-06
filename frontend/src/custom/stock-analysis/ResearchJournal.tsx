import { useRef, useState, type FormEvent } from 'react'
import { CalendarClock, Pencil, Plus, ShieldAlert } from 'lucide-react'
import { DatePicker } from '@/components/DatePicker'
import { cnToday } from '@/lib/kline'
import type { CriterionStatus, EntryDraft, JournalEntry, ThesisStatus, useResearchJournal } from './research-api'

const BUTTON = 'rounded-btn border border-border bg-elevated px-2.5 py-1.5 text-xs text-foreground hover:border-accent/50 focus-visible:ring-2 focus-visible:ring-accent/60 disabled:opacity-50'
const INPUT = 'w-full min-w-0 rounded-btn border border-border bg-base px-2.5 py-1.5 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60'
const THESIS: Record<ThesisStatus, string> = { active: '跟踪中', paused: '暂停', closed: '已结束' }
const CRITERION: Record<CriterionStatus, string> = { pending: '待判定', met: '成立', broken: '证伪', dropped: '已搁置' }
const TYPE = { decision_point: '裁决点', falsifier: '证伪条件' }

const emptyDraft = (kind: EntryDraft['kind']): EntryDraft => kind === 'thesis'
  ? { kind, title: '', statement: '', review_by: null, status: 'active', note: '' }
  : { kind, type: 'decision_point', statement: '', thesis_id: null, due: null, status: 'pending', judged_at: null, verdict_note: '', note: '' }

export function ResearchJournal({ journal }: { journal: ReturnType<typeof useResearchJournal> }) {
  const { query, save } = journal
  const [editor, setEditor] = useState<{ draft: EntryDraft; original?: JournalEntry }>()
  const [saved, setSaved] = useState(false)
  const submitting = useRef(false)
  const rows = query.data ?? []
  const theses = rows.filter(row => row.kind === 'thesis')
  const criteria = rows.filter(row => row.kind === 'criterion').sort((a, b) =>
    (a.due ?? '9999').localeCompare(b.due ?? '9999'))
  const next = criteria.find(item => item.type === 'decision_point' && item.status === 'pending' && item.due)
  const today = cnToday()
  const draft = editor?.draft

  function open(value: EntryDraft, original?: JournalEntry) {
    if (submitting.current) return
    save.reset()
    setSaved(false)
    setEditor({ draft: value, original })
  }

  function change(value: EntryDraft) {
    setEditor(previous => previous && { ...previous, draft: value })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!editor || submitting.current) return
    submitting.current = true
    save.mutate({ entry: editor.draft, original: editor.original }, {
      onSuccess: () => { setEditor(undefined); setSaved(true) },
      onSettled: () => { submitting.current = false },
    })
  }

  if (query.isPending) return <p role="status" className="text-xs text-muted">正在读取研究记录…</p>
  if (query.isError) return <p role="status" className="text-xs text-danger">
    研究记录读取失败。
    <button className="ml-1 text-accent underline" type="button" onClick={() => void query.refetch()}>重新读取</button>
  </p>

  return <>
    {next?.due && <p className="inline-flex items-center gap-2 rounded-btn bg-accent/10 px-2.5 py-1.5 text-xs text-accent">
      <CalendarClock className="size-3.5" aria-hidden="true" />
      下个裁决日 {next.due}{next.due < today ? ' · 已到期' : next.due === today ? ' · 今天' : ''}
    </p>}
    {!rows.length && <p className="text-xs text-muted">还没有这只股票的论点或判据。</p>}
    <div className="grid gap-2 md:grid-cols-2">
      {theses.map(item => <div key={item.id} className="rounded-btn border border-border/60 bg-base/35 p-3 text-xs">
        <div className="flex items-start gap-2">
          <h3 className="min-w-0 flex-1 break-words text-sm font-medium text-foreground">{item.title}</h3>
          <span className="text-muted">{THESIS[item.status]}</span>
          <button type="button" onClick={() => open(item, item)} disabled={save.isPending} aria-label={`编辑论点 ${item.title}`}
            className="rounded p-0.5 text-secondary hover:text-accent"><Pencil className="size-3.5" aria-hidden="true" /></button>
        </div>
        {item.statement && <p className="mt-1 whitespace-pre-wrap break-words text-secondary">{item.statement}</p>}
        {item.review_by && <p className="mt-1 font-mono text-muted">复核日 {item.review_by}</p>}
        {item.note && <p className="mt-1 whitespace-pre-wrap break-words text-muted">{item.note}</p>}
      </div>)}
    </div>
    {(Object.keys(TYPE) as (keyof typeof TYPE)[]).map(type => {
      const entries = criteria.filter(item => item.type === type)
      if (!entries.length) return null
      const Icon = type === 'decision_point' ? CalendarClock : ShieldAlert
      return <div key={type}>
        <h3 className="mb-1 flex items-center gap-2 text-xs font-medium text-foreground"><Icon className="size-3.5 text-muted" aria-hidden="true" />{TYPE[type]}</h3>
        {entries.map(item => <div key={item.id} className="flex items-start gap-2 border-t border-border/50 px-1 py-2 text-xs">
          <div className="min-w-0 flex-1 space-y-1 break-words">
            <p className="whitespace-pre-wrap text-secondary">{item.statement}</p>
            <p className="font-mono text-muted">
              {theses.find(thesis => thesis.id === item.thesis_id)?.title ?? ''}
              {item.due ? ` · 到期 ${item.due}` : ''}{item.judged_at ? ` · 判定 ${item.judged_at}` : ''}
            </p>
            {item.verdict_note && <p className="whitespace-pre-wrap text-muted">{item.verdict_note}</p>}
            {item.note && <p className="whitespace-pre-wrap text-muted">{item.note}</p>}
          </div>
          <span className="shrink-0 text-muted">{CRITERION[item.status]}</span>
          <button type="button" onClick={() => open(item, item)} disabled={save.isPending} aria-label={`编辑判据 ${item.statement}`}
            className="rounded p-0.5 text-secondary hover:text-accent"><Pencil className="size-3.5" aria-hidden="true" /></button>
        </div>)}
      </div>
    })}
    <div className="flex flex-wrap gap-2">
      <button type="button" className={`${BUTTON} inline-flex items-center gap-1`} disabled={save.isPending}
        onClick={() => open(emptyDraft('thesis'))}><Plus className="size-3.5" aria-hidden="true" />写论点</button>
      <button type="button" className={`${BUTTON} inline-flex items-center gap-1`} disabled={save.isPending}
        onClick={() => open(emptyDraft('criterion'))}><Plus className="size-3.5" aria-hidden="true" />加判据</button>
    </div>
    {draft && <form onSubmit={submit} className="space-y-3 rounded-btn border border-border/60 bg-base/35 p-3">
      <fieldset disabled={save.isPending} className="space-y-3">
        {draft.kind === 'thesis' ? <label className="block space-y-1 text-xs text-secondary">
          <span>论点标题</span>
          <input required maxLength={120} value={draft.title} onChange={event => change({ ...draft, title: event.target.value })} className={INPUT} />
        </label> : <div className="grid gap-2 sm:grid-cols-2">
          <label className="block space-y-1 text-xs text-secondary">
            <span>判据类型</span>
            <select value={draft.type} onChange={event => change({ ...draft, type: event.target.value as typeof draft.type })} className={INPUT}>
              <option value="decision_point">裁决点</option><option value="falsifier">证伪条件</option>
            </select>
          </label>
          <label className="block space-y-1 text-xs text-secondary">
            <span>关联论点</span>
            <select value={draft.thesis_id ?? ''} onChange={event => change({ ...draft, thesis_id: event.target.value || null })} className={INPUT}>
              <option value="">独立判据</option>
              {theses.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
            </select>
          </label>
        </div>}
        <label className="block space-y-1 text-xs text-secondary">
          <span>{draft.kind === 'thesis' ? '论点内容' : '判据内容'}</span>
          <textarea required={draft.kind === 'criterion'} rows={3} maxLength={draft.kind === 'thesis' ? 4000 : 1000}
            value={draft.statement} onChange={event => change({ ...draft, statement: event.target.value })} className={INPUT} />
        </label>
        <div className="grid gap-2 sm:grid-cols-2">
          {draft.kind === 'thesis' ? <>
            <div className="space-y-1 text-xs text-secondary">
              <div>复核日</div>
              <DatePicker
                clearable
                ariaLabel="复核日"
                align="left"
                value={draft.review_by ?? ''}
                onChange={value => change({ ...draft, review_by: value || null })}
                className="w-full"
                buttonClassName="h-9 w-full bg-base text-sm"
              />
            </div>
            <label className="block space-y-1 text-xs text-secondary">
              <span>论点状态</span><select className={INPUT} value={draft.status}
                onChange={event => change({ ...draft, status: event.target.value as ThesisStatus })}>
                {Object.entries(THESIS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          </> : <>
            <div className="space-y-1 text-xs text-secondary">
              <div>到期日</div>
              <DatePicker
                clearable
                ariaLabel="到期日"
                align="left"
                value={draft.due ?? ''}
                onChange={value => change({ ...draft, due: value || null })}
                className="w-full"
                buttonClassName="h-9 w-full bg-base text-sm"
              />
            </div>
            <label className="block space-y-1 text-xs text-secondary">
              <span>判据状态</span><select className={INPUT} value={draft.status}
                onChange={event => change({ ...draft, status: event.target.value as CriterionStatus })}>
                {Object.entries(CRITERION).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          </>}
        </div>
        {draft.kind === 'criterion' && draft.status !== 'pending' && <label className="block space-y-1 text-xs text-secondary">
          <span>判定备注</span>
          <textarea rows={2} maxLength={1000} className={INPUT} value={draft.verdict_note}
            onChange={event => change({ ...draft, verdict_note: event.target.value })} />
        </label>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className={BUTTON} onClick={() => { setEditor(undefined); save.reset() }}>取消</button>
          <button type="submit" className={BUTTON}>{save.isPending ? '保存中…' : '保存记录'}</button>
        </div>
      </fieldset>
    </form>}
    {save.isError && <p role="status" className="text-xs text-danger">{save.error.message || '保存失败，草稿已保留。'}</p>}
    {saved && <p role="status" className="text-xs text-accent">已保存入库。</p>}
  </>
}
