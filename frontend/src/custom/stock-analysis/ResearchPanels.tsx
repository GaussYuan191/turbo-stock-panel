import { lazy, Suspense, useState, type ReactNode } from 'react'
import { CalendarClock, CalendarSearch, Target, type LucideIcon } from 'lucide-react'
import { ApiError } from '@/lib/api'
import { cnToday } from '@/lib/kline'
import {
  EVENT_TYPES, HORIZONS, useResearchJournal, useResearchSnapshot,
  type Earnings, type EventKind, type EventStudy, type Snapshot,
} from './research-api'
import { ResearchJournal } from './ResearchJournal'
import { SortableTable } from '@/components/SortableTable'

const EventTrend = lazy(() => import('./EventTrend').then(module => ({ default: module.EventTrend })))
export const BUTTON = 'shrink-0 rounded-btn border border-border bg-elevated px-2.5 py-1.5 text-xs text-foreground hover:border-accent/50 focus-visible:ring-2 focus-visible:ring-accent/60 disabled:opacity-50'
const number = (value: number | null, digits = 2) => value == null ? '—' : value.toLocaleString('zh-CN', {
  maximumFractionDigits: digits, minimumFractionDigits: digits,
})
const percent = (value: number | null, signed = true) => value == null ? '—' : `${signed && value > 0 ? '+' : ''}${number(value * 100)}%`
const money = (value: number | null) => value == null ? '—' : `${number(value / 1e8)} 亿元`
const positiveColor = (value: number | null) => value == null || value === 0 ? 'text-muted' : value > 0 ? 'text-bull' : 'text-bear'
const heads = (labels: readonly string[]) => <thead className="sticky top-0 bg-elevated text-muted"><tr>
  {labels.map(label => <th scope="col" key={label} className="px-2 py-2 text-left font-medium">{label}</th>)}
</tr></thead>
const rowStyle = 'border-t border-border/60 align-top transition-colors hover:bg-elevated/40 [&>td]:px-2 [&>td]:py-2'

function Panel({ label, icon: Icon, action, children }: { label: string; icon: LucideIcon; action?: ReactNode; children: ReactNode }) {
  return <section className="min-w-0 overflow-hidden rounded-card border border-border/70 bg-surface/80" aria-label={label}>
    <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border/50 px-4 py-3">
      <h2 className="flex items-center gap-2 text-sm font-semibold text-foreground">
        <Icon className="size-4 text-sky-600 dark:text-sky-400" aria-hidden="true" />{label}
      </h2>
      {action}
    </header>
    <div className="space-y-3 p-4">{children}</div>
  </section>
}

function Saved({ snapshot }: { snapshot: Snapshot<Earnings | EventStudy> }) {
  const stamp = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'short' })
    .format(new Date(snapshot.saved_at))
  return <div className="space-y-1 border-t border-border/50 pt-2 text-[11px] text-muted">
    <p>{snapshot.origin} · 已入库 · {stamp}（北京时间）</p>
    {!!snapshot.data.sources.length && <p>{snapshot.data.sources.join(' · ')}</p>}
    {!!(snapshot.warnings?.length || snapshot.data.notes.length) && <ul className="list-disc space-y-0.5 pl-4">
      {[...new Set([...(snapshot.warnings ?? []), ...snapshot.data.notes])].map(note => <li key={note}>{note}</li>)}
    </ul>}
  </div>
}

function ErrorLine({ error }: { error: Error | null }) {
  return error && <p role="status" className="text-xs text-danger">{error.message || '读取失败，请重试。'}</p>
}

function EarningsPanel({ symbol, enabled }: { symbol: string; enabled: boolean }) {
  const { query, busy, error, refresh } = useResearchSnapshot<Earnings>(symbol, 'earnings', enabled)
  const readout = query.data?.data
  const upcoming = readout?.upcoming
  const consensus = readout?.consensus
  const forecast = readout?.forecast
  const reaction = readout?.reaction
  const today = cnToday()
  return <Panel label="财报前瞻与复盘" icon={CalendarClock}
    action={<button type="button" className={BUTTON} onClick={refresh} disabled={!enabled || busy}>{busy ? '取数中…' : '重新获取财报'}</button>}>
    <ErrorLine error={error} />
    {!readout && !error && <p className="text-xs text-muted">{busy || !enabled ? '正在读取财报数据…' : '暂无财报数据。'}</p>}
    {readout && query.data && <>
      <div className="grid gap-2 md:grid-cols-3">
        <div className="rounded-btn border border-border/60 bg-base/35 p-3">
          <p className="text-xs text-muted">下次预约披露</p>
          <p className="mt-1 text-sm font-semibold text-foreground">{upcoming?.date ?? '暂无公告'}</p>
          {upcoming && <p className="mt-1 text-xs text-secondary">
            {upcoming.label}{upcoming.first_date && upcoming.first_date !== upcoming.date ? ` · 首次预约 ${upcoming.first_date}` : ''}
            {upcoming.date < today ? ' · 预约日已过' : ''}
          </p>}
          {upcoming?.note && <p className="mt-1 text-[11px] text-muted">{upcoming.note}</p>}
        </div>
        <div className="rounded-btn border border-border/60 bg-base/35 p-3">
          <p className="text-xs text-muted">{consensus ? `FY${consensus.year} 全年 EPS 一致预期` : '全年 EPS 一致预期'}</p>
          <p className="mt-1 font-mono text-sm font-semibold text-foreground">{consensus ? `${number(consensus.mean)} 元/股` : '暂无覆盖'}</p>
          {consensus && <p className="mt-1 text-xs text-secondary">
            {number(consensus.low)} 至 {number(consensus.high)} 元/股{consensus.count == null ? '' : ` · ${consensus.count} 家机构`}
            {consensus.low != null && consensus.low > 0 && consensus.high != null ? ` · 分歧 ${number(consensus.high / consensus.low)} 倍` : ''}
          </p>}
        </div>
        <div className="rounded-btn border border-border/60 bg-base/35 p-3">
          <p className="text-xs text-muted">下一期归母净利润预告</p>
          <p className="mt-1 font-mono text-sm font-semibold text-foreground">
            {forecast ? [money(forecast.low), money(forecast.high)].join(' 至 ') : '暂无预告'}
          </p>
          {forecast && <p className="mt-1 text-xs text-secondary">{forecast.period} · {forecast.notice_date} 公告{forecast.type && ` · ${forecast.type}`}</p>}
        </div>
      </div>
      {readout.history.length > 0 && <div className="table-scroll">
        <SortableTable className="w-full min-w-[650px] text-xs">
          {heads(['报告期', '正式披露', '反应日', '当日涨跌', '实际归母净利与业绩预告'])}
          <tbody>{readout.history.map(row => {
            const duplicate = row.reaction_date && readout.history.some(other => other.period !== row.period && other.reaction_date === row.reaction_date)
            const surprise = row.surprise
            return <tr key={row.period} className={rowStyle}>
              <td className="font-medium text-foreground">{row.label}</td>
              <td className="font-mono">{row.published}</td>
              <td className="font-mono">{row.reaction_date ?? '待收盘'}{duplicate && <span className="ml-1 text-muted">同日披露</span>}</td>
              <td className={`font-mono ${positiveColor(row.change)}`}>{percent(row.change)}</td>
              <td>{surprise ? `实际 ${money(surprise.actual)} · 预告 ${money(surprise.low)} 至 ${money(surprise.high)} · ${surprise.position}${surprise.ratio == null ? '' : `（较中点 ${percent(surprise.ratio)}）`}` : '—'}</td>
            </tr>
          })}</tbody>
        </SortableTable>
      </div>}
      {reaction?.mean_abs != null && <p className="text-xs text-secondary">
        此前 {reaction.prior_n} 个不同反应日的平均绝对涨跌为 {percent(reaction.mean_abs, false)}
        {reaction.latest_vs_mean != null && `，最近一次为其 ${number(reaction.latest_vs_mean)} 倍`}。
      </p>}
      <p className="text-[11px] text-muted">反应日取正式披露当日或之后首个有收盘价的交易日，涨跌包含大盘影响。同日披露在汇总中合并。</p>
      <Saved snapshot={query.data} />
    </>}
  </Panel>
}

function EventPanel({ symbol, enabled }: { symbol: string; enabled: boolean }) {
  const [kind, setKind] = useState<EventKind>('earnings_forecast')
  const { query, busy, error, refresh } = useResearchSnapshot<EventStudy>(symbol, `events/${kind}`, enabled)
  const study = query.data?.data
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil((study?.events.length ?? 0) / 12))
  const visiblePage = Math.min(page, pages - 1)
  const dateColumn = kind === 'dragon_tiger' ? '上榜日' : kind === 'lockup' ? '解禁日' : kind === 'buyback' ? '首次公告日' : '公告日'
  return <Panel label="事件回看" icon={CalendarSearch}
    action={<button type="button" className={BUTTON} onClick={refresh} disabled={!enabled || busy}>
      {busy ? '读取或计算中…' : study ? '重新回看' : '开始回看'}
    </button>}>
    <div role="group" aria-label="事件类型" className="flex flex-wrap gap-1">
      {EVENT_TYPES.map(([key, label]) => <button type="button" key={key} aria-pressed={key === kind}
        className={`rounded-btn px-2 py-1.5 text-xs ${key === kind ? 'bg-accent/15 text-accent' : 'text-secondary hover:bg-elevated'}`}
        onClick={() => { setKind(key); setPage(0) }}>{label}</button>)}
    </div>
    <p className="text-xs text-muted">
      累加事件前 5 日至后 20 日的个股涨跌与沪深300涨跌之差。{kind === 'dragon_tiger' ? '上榜后首个交易日计为第 0 日。' : '休市日的事件顺延到下一交易日。'}每档至少 8 个有效样本才显示统计。
    </p>
    <ErrorLine error={error} />
    {!study && !busy && !error && <p className="text-xs text-muted">点击「开始回看」取数。结果入库后可直接查看。</p>}
    {study && query.data && <>
      {!!study.upcoming.length && <div className="rounded-btn border border-border/60 p-3 text-xs">
        <h3 className="mb-1 font-medium text-foreground">已排期的限售解禁</h3>
        <ul className="space-y-1">{study.upcoming.map(row => <li key={row.date}>{row.date} · {row.labels.join('、')} {row.details.join('、')}</li>)}</ul>
      </div>}
      {study.events.length ? <>
        <div className="table-scroll">
          <SortableTable className="w-full min-w-[685px] text-xs">
            {heads([dateColumn, '事件 / 反应日', ...HORIZONS.map(([, label]) => label)])}
            <tbody>{study.events.slice(visiblePage * 12, visiblePage * 12 + 12).map(item => (
              <tr className={rowStyle} key={item.day0}>
                <td className="whitespace-nowrap font-mono">{item.dates.join('、')}</td>
                <td>
                  <p className="text-secondary">{item.labels.join('、')}</p>
                  <p className="mt-0.5 text-[11px] text-muted">{item.day0}
                    {item.halted_days > 0 && ` · ${item.halted_days} 天缺价`}{item.overlaps_prev && ' · 窗口重叠'}
                    {item.days_after < 20 && ` · 已有后 ${item.days_after} 日`}
                  </p>
                  {!!item.details.length && <p className="mt-0.5 text-[11px] text-muted">{item.details.join('、')}</p>}
                </td>
                {HORIZONS.map(([key]) => <td key={key} className={`whitespace-nowrap font-mono ${positiveColor(item.horizons[key])}`}>{percent(item.horizons[key])}</td>)}
              </tr>
            ))}</tbody>
          </SortableTable>
        </div>
        {pages > 1 && <div className="flex items-center justify-end gap-2 text-xs text-muted">
          <span>{study.events.length} 次 · 第 {visiblePage + 1}/{pages} 页</span>
          <button type="button" className={BUTTON} disabled={visiblePage === 0} onClick={() => setPage(visiblePage - 1)}>上一页</button>
          <button type="button" className={BUTTON} disabled={visiblePage + 1 >= pages} onClick={() => setPage(visiblePage + 1)}>下一页</button>
        </div>}
        <div className="table-scroll">
          <SortableTable className="w-full min-w-[620px] text-xs">
            {heads(['分组', ...HORIZONS.map(([, label]) => label)])}
            <tbody>{study.summary.map(row => <tr key={row.label} className={rowStyle}>
              <td>{row.label} · {row.n} 次</td>
              {HORIZONS.map(([key]) => {
                const stats = row.horizons[key]
                return <td key={key} className="whitespace-nowrap">
                  <span className="text-muted">{stats.n} 个有效样本</span>
                  {stats.mean != null && <><br />均值 {percent(stats.mean)}<br />中位 {percent(stats.median)}<br />正超额占比 {percent(stats.positive_share, false)}</>}
                </td>
              })}
            </tr>)}</tbody>
          </SortableTable>
        </div>
        {study.trend && <Suspense fallback={<p className="text-xs text-muted">正在加载累计路径图…</p>}><EventTrend trend={study.trend} /></Suspense>}
      </> : <p className="text-xs text-muted">{study.gaps.length ? '本次查到的事件缺少可计算区间。' : '公开源暂无该类历史事件。'}</p>}
      {!!study.gaps.length && <details className="text-xs text-muted">
        <summary className="cursor-pointer">{study.gaps.length} 次事件缺少行情窗口</summary>
        <ul className="mt-1 max-h-40 space-y-1 overflow-auto">
          {study.gaps.map(item => <li key={item.date}>{item.date} · {item.labels.join('、')} · {item.reason}</li>)}
        </ul>
      </details>}
      <Saved snapshot={query.data} />
    </>}
  </Panel>
}

export function ResearchPanels({ symbol }: { symbol: string }) {
  const journal = useResearchJournal(symbol)
  if (journal.query.error instanceof ApiError && journal.query.error.status === 422) return null
  return <div className="space-y-4">
    <EarningsPanel symbol={symbol} enabled={journal.query.isSuccess} />
    <EventPanel symbol={symbol} enabled={journal.query.isSuccess} />
    <Panel label="我的论点与判据" icon={Target}><ResearchJournal journal={journal} /></Panel>
  </div>
}
