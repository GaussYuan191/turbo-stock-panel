import { useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { Landmark } from 'lucide-react'
import { DatePicker } from '@/components/DatePicker'
import { EmptyState } from '@/components/EmptyState'
import { PageHeader } from '@/components/PageHeader'
import { api, type KlineRow } from '@/lib/api'
import { cnToday, klineDateRange } from '@/lib/kline'
import { QK } from '@/lib/queryKeys'
import { etfMetrics, useNationalTeamReport, type EtfDay } from './data'
import { TrendsChart } from './TrendsChart'
import { SortableTable } from '@/components/SortableTable'

const ARCHIVE = 'https://github.com/H-Jett/etf-radar#-数据源'
const EARLIEST = '2016-01-01'
const DEFAULT_INDEX = '000001.SH'
const EMPTY_BARS: KlineRow[] = []
const EMPTY_ETF_DAYS: EtfDay[] = []
const EMPTY_SAMPLE: Record<string, string[]> = {}
const panel = 'min-w-0 rounded-card border border-border bg-surface'
const field = 'min-w-0 rounded-btn border border-border bg-base px-2.5 py-1.5 text-sm text-foreground focus:border-accent focus:outline-none'
const button = 'rounded-btn border border-border px-3 py-1.5 text-sm text-secondary hover:border-accent hover:text-foreground disabled:opacity-50'
const fixed2 = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function formatYi(value: number | null | undefined, unit: '亿元' | '亿份', signed = false) {
  if (value == null) return '—'
  return `${signed && value > 0 ? '+' : ''}${fixed2.format(value / 1e8)} ${unit}`
}

function QueryStatus({ children, retry }: { children: ReactNode; retry?: () => void }) {
  return <div role={retry ? 'alert' : 'status'} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm text-secondary">
    {children}
    {retry && <button type="button" className={button} onClick={retry}>重试</button>}
  </div>
}

export function NationalTeam() {
  const [range, setRange] = useState(klineDateRange)
  const [draft, setDraft] = useState(range)
  const [symbol, setSymbol] = useState(DEFAULT_INDEX)
  const [group, setGroup] = useState('')
  const [reportDate, setReportDate] = useState('')
  const today = cnToday()
  const valid = draft.start >= EARLIEST && draft.start <= draft.end && draft.end <= today
    && (Date.parse(draft.end) - Date.parse(draft.start)) / 86_400_000 <= 2000
  const unchanged = draft.start === range.start && draft.end === range.end

  const etf = useNationalTeamReport('daily', range)
  const holdings = useNationalTeamReport('holdings', range)
  const catalog = useQuery({ queryKey: QK.indexCatalog, queryFn: api.indexCatalog, staleTime: Infinity })
  const index = useQuery({
    queryKey: QK.indexDaily(symbol, range.start, range.end),
    queryFn: () => api.indexDaily(symbol, 365, range),
  })
  const sample = etf.data?.sample ?? EMPTY_SAMPLE
  const groups = useMemo(() => Object.keys(sample), [sample])
  const activeGroup = groups.includes(group) ? group : ''
  const days = etf.data?.rows ?? EMPTY_ETF_DAYS
  const bars = index.data?.rows ?? EMPTY_BARS
  const lastDay = days.findLast(day => etfMetrics(day, activeGroup)?.shares != null)
  const latest = lastDay && etfMetrics(lastDay, activeGroup)
  const reportDates = [...new Set(holdings.data?.rows.map(row => row.date))]
  const activeReport = reportDates.includes(reportDate) ? reportDate : reportDates[0]
  const disclosed = holdings.data?.rows.filter(row => row.date === activeReport) ?? []
  const summary = [
    { label: '单日净申赎', value: latest?.flow },
    { label: '近 5 个交易日', value: latest?.flow_5d },
    { label: '近 20 个交易日', value: latest?.flow_20d },
  ]

  return <div className="min-w-0 pb-6">
    <PageHeader title="国家队持仓" subtitle="基金报告与样本 ETF 日频跟踪" className="max-md:pl-16" />
    <section className="space-y-4 px-3 pt-4 sm:px-5">
      <form className={`${panel} flex flex-wrap items-center gap-x-3 gap-y-2 p-3`} onSubmit={event => {
        event.preventDefault()
        if (valid) setRange(draft)
      }}>
        <span className="text-sm font-medium text-foreground">查询日期</span>
        <DatePicker
          editable
          required
          ariaLabel="开始日期"
          align="left"
          min={EARLIEST}
          max={today}
          value={draft.start}
          onChange={start => setDraft(previous => ({ ...previous, start }))}
          buttonClassName="h-9 w-36 bg-base text-sm"
        />
        <span className="text-sm text-muted">至</span>
        <DatePicker
          editable
          required
          ariaLabel="结束日期"
          align="left"
          min={EARLIEST}
          max={today}
          value={draft.end}
          onChange={end => setDraft(previous => ({ ...previous, end }))}
          buttonClassName="h-9 w-36 bg-base text-sm"
        />
        <button type="submit" disabled={!valid || unchanged} className={`${button} border-accent/40 text-accent`}>应用</button>
        <button type="button" className={button} onClick={() => {
          const next = klineDateRange()
          setDraft(next)
          setRange(next)
        }}>近一年</button>
        {!valid && <span role="alert" className="basis-full text-xs text-danger">请选择有效日期，范围最长 2000 天。</span>}
      </form>

      <section className={panel} aria-label="样本 ETF 净申赎">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-foreground">样本 ETF 净申赎</h2>
            <p className="mt-1 text-xs text-muted">按样本 ETF 全体持有人份额变化与当日收盘价估算</p>
          </div>
          {groups.length > 0 && <label className="flex items-center gap-2 text-xs text-muted">
            统计范围
            <select className={field} value={activeGroup} onChange={event => setGroup(event.target.value)}>
              <option value="">样本合计</option>
              {groups.map(name => <option key={name}>{name}</option>)}
            </select>
          </label>}
        </div>
        {etf.isPending && <QueryStatus>正在加载 ETF 日频数据…</QueryStatus>}
        {etf.isError && <QueryStatus retry={() => void etf.refetch()}>ETF 日频数据加载失败。</QueryStatus>}
        {etf.data && (lastDay ? (
          <dl className="grid gap-px bg-border sm:grid-cols-2 xl:grid-cols-4">
            {summary.map(({ label, value }) => <div key={label} className="bg-surface px-4 py-3">
              <dt className="text-xs text-muted">{label}</dt>
              <dd className={`mt-1 font-mono text-lg font-semibold tabular-nums ${value ? (value > 0 ? 'text-bull' : 'text-bear') : 'text-foreground'}`}>
                {formatYi(value, '亿元', true)}
              </dd>
            </div>)}
            <div className="bg-surface px-4 py-3">
              <dt className="text-xs text-muted">样本规模估算 · {lastDay.date}</dt>
              <dd className="mt-1 font-mono text-lg font-semibold tabular-nums text-foreground">{formatYi(latest?.size, '亿元')}</dd>
            </div>
          </dl>
        ) : (
          <QueryStatus retry={() => void etf.refetch()}>
            {days.length ? '该统计范围缺少完整的样本份额，可查看单个指数分组。' : '所选日期内暂无 ETF 日频记录。'}
          </QueryStatus>
        ))}
        {etf.data?.incomplete && <QueryStatus>部分样本档案暂不可用，缺失日期在图表中留空。</QueryStatus>}
        {groups.length > 0 && <details className="px-4 py-2 text-xs leading-loose text-muted">
          <summary className="w-fit cursor-pointer">查看样本范围</summary>
          <div className="flex flex-wrap gap-x-4">
            {groups.map(name => <span key={name}>{name} <span className="font-mono">{sample[name].join(' / ')}</span></span>)}
          </div>
        </details>}
      </section>

      <section className="min-w-0 space-y-3" aria-label="指数与 ETF 走势">
        <div className={panel}>
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
            <h2 className="text-sm font-semibold text-foreground">指数与 ETF 走势</h2>
            <label className="flex items-center gap-2 text-xs text-muted">
              对照指数
              <select className={field} value={symbol} onChange={event => setSymbol(event.target.value)}>
                {(catalog.data?.rows ?? [{ symbol: DEFAULT_INDEX, name: '上证指数' }]).map(item =>
                  <option key={item.symbol} value={item.symbol}>{item.name}</option>)}
              </select>
            </label>
          </div>
          {index.isPending && <QueryStatus>正在加载指数日K…</QueryStatus>}
          {index.isError && <QueryStatus retry={() => void index.refetch()}>指数日K加载失败。</QueryStatus>}
          {index.isSuccess && !bars.length && (
            <QueryStatus retry={() => void index.refetch()}>
              所选日期内暂无指数日K，
              <Link to="/data?open=index" className="text-accent hover:underline">前往同步指数日 K</Link>。
            </QueryStatus>
          )}
        </div>
        {bars.length > 0 || days.length > 0 ? <TrendsChart
          key={`${range.start}/${range.end}`} bars={bars} days={days} groups={groups} group={activeGroup}
        /> : !index.isPending && !etf.isPending && <div className={panel}>
          <EmptyState
            icon={Landmark}
            title="暂无可绘制的行情"
            hint="试试包含交易日的日期区间，或先同步指数日 K。"
            action={
              <>
                <Link
                  to="/data?open=index"
                  className="inline-flex items-center rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:brightness-110"
                >
                  前往同步指数日 K
                </Link>
                <button
                  type="button"
                  onClick={() => { void index.refetch(); void etf.refetch() }}
                  className="inline-flex items-center rounded-btn border border-border bg-surface px-3 py-1.5 text-xs font-medium text-secondary hover:border-accent/40 hover:text-accent"
                >
                  重新获取
                </button>
              </>
            }
          />
        </div>}
      </section>

      <section className={panel} aria-label="基金报告披露持仓">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-foreground">基金报告披露持仓</h2>
            <p className="mt-1 text-xs text-muted">汇总样本基金前十名持有人中具名披露的汇金、证金和社保等机构。日期为报告期末。</p>
          </div>
          {activeReport && <label className="flex items-center gap-2 text-xs text-muted">
            报告期
            <select className={field} value={activeReport} onChange={event => setReportDate(event.target.value)}>
              {reportDates.map(day => <option key={day}>{day}</option>)}
            </select>
          </label>}
        </div>
        {holdings.isPending && <QueryStatus>正在加载基金报告…</QueryStatus>}
        {holdings.isError && <QueryStatus retry={() => void holdings.refetch()}>基金报告加载失败。</QueryStatus>}
        {holdings.data?.incomplete && <QueryStatus>部分基金的报告档案暂不可用。</QueryStatus>}
        {holdings.data && !disclosed.length && <QueryStatus>所选日期范围内暂无样本 ETF 披露记录。</QueryStatus>}
        {disclosed.length > 0 && <div className="table-scroll">
          <SortableTable className="w-full min-w-[400px] text-left text-sm">
            <thead className="bg-elevated text-xs text-muted">
              <tr>
                <th scope="col" className="px-4 py-2 font-medium">跟踪指数</th>
                <th scope="col" className="px-4 py-2 font-medium">ETF 代码</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">披露持有份额</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">披露持有比例</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border text-secondary">
              {disclosed.map(row => <tr key={row.code}>
                <td className="px-4 py-2">{row.group}</td>
                <td className="px-4 py-2 font-mono">{row.code}</td>
                <td className="px-4 py-2 text-right font-mono tabular-nums text-foreground">{formatYi(row.shares, '亿份')}</td>
                <td className="px-4 py-2 text-right font-mono tabular-nums">{fixed2.format(row.ratio_pct)}%</td>
              </tr>)}
            </tbody>
          </SortableTable>
        </div>}
      </section>
      <p className="text-xs leading-relaxed text-muted">
        ETF 档案汇集沪深交易所份额、东方财富收盘价和基金定期报告持有人数据。指数日K来自本工作台行情。
        {' '}<a href={ARCHIVE} target="_blank" rel="noreferrer" className="text-accent hover:underline">数据来源</a>
      </p>
    </section>
  </div>
}
