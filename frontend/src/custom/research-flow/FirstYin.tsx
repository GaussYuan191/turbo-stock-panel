import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type ResearchFirstYinItem, type ResearchFirstYinState } from '@/lib/api'
import { fmtPrice } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { actionClass, inputClass, SessionTools, tableClass } from './SessionTools'

const states: Record<ResearchFirstYinState, string> = {
  divergence: '首次分歧', waiting: '等待确认', confirmed: '修复确认', failed: '失效', insufficient: '证据不足',
}
const stateKeys = Object.keys(states) as ResearchFirstYinState[]
const percent = (value: number | null) => value == null ? '—' : `${(value * 100).toFixed(1)}%`
const eventKey = (item: ResearchFirstYinItem) => `${item.symbol}/${item.divergence_date}`

function FirstYinEvidence({ item }: { item: ResearchFirstYinItem }) {
  const facts = [
    ['连板高标', `${item.peak_date} · ${item.peak_boards} 板`],
    ['首次分歧', `${item.divergence_date} · ${item.yin == null ? '阴阳线未知' : item.yin ? '阴线' : '非阴线'}`],
    ['分歧日收盘', fmtPrice(item.divergence_close)], ['回看日收盘', fmtPrice(item.latest_close)],
    ['确认线 · 收盘站上', fmtPrice(item.confirm_line)], ['失效线 · 收盘跌破', fmtPrice(item.failure_line)],
    ['回看日修复进度', percent(item.repair)], ['分歧换手', percent(item.turnover)],
    ['换手 / 连板末日', item.turnover_ratio == null ? '—' : `${fmtPrice(item.turnover_ratio)} 倍`],
    ['修复窗口', `${item.sessions} / 3 个交易日`],
  ]
  return <aside className="self-start rounded-card border border-border bg-surface p-4">
    <div className="flex items-center justify-between gap-2">
      <h2 className="text-base font-semibold text-foreground">{item.name || item.symbol} · {states[item.state]}</h2>
      <button type="button" className="text-sm text-accent hover:underline"
        onClick={() => openStockPreview({ symbol: item.symbol, name: item.name ?? undefined })}>查看个股</button>
    </div>
    <p className="mt-2 text-sm text-secondary">{item.reason}{item.result_date && ` · ${item.result_date}`}</p>
    <dl className="my-4 grid grid-cols-2 gap-3">
      {facts.map(([label, value]) => <div key={label}><dt className="text-xs text-secondary">{label}</dt><dd className="font-mono text-sm">{value}</dd></div>)}
    </dl>
    <h3 className="mb-2 text-sm font-medium text-foreground">当前题材归属</h3>
    {item.themes.length ? <div className="flex flex-wrap gap-1.5">
      {item.themes.map(theme => <span key={theme} className="rounded-btn bg-elevated px-2 py-1 text-xs">{theme}</span>)}
    </div> : <p className="text-sm text-secondary">暂无可用的题材映射。</p>}
  </aside>
}

export default function FirstYin() {
  const queryClient = useQueryClient()
  const [date, setDate] = useState('')
  const [state, setState] = useState<ResearchFirstYinState | ''>('')
  const [theme, setTheme] = useState('')
  const [key, setKey] = useState('')
  const session = useQuery({
    queryKey: QK.researchFirstYin(date || undefined),
    queryFn: () => api.researchFirstYin(date || undefined),
    staleTime: 30_000,
  })
  const data = session.data
  const latest = queryClient.getQueryData<Awaited<ReturnType<typeof api.researchFirstYin>>>(QK.researchFirstYin())
  const dates = [...new Set([...(data?.trading_dates ?? []), ...(latest?.trading_dates ?? [])])].sort()
  const items = data?.items ?? []
  const themes = [...new Set(items.flatMap(item => item.themes))].sort((left, right) => left.localeCompare(right, 'zh'))
  const byTheme = items.filter(item => !theme || item.themes.includes(theme))
  const visible = byTheme.filter(item => !state || item.state === state)
  const selected = visible.find(item => eventKey(item) === key) ?? visible[0]
  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="首阴回踩" subtitle="追踪三板及以上首次分歧与其后 3 个交易日的收盘修复" />
    <SessionTools date={date} onDate={value => { setDate(value); setTheme('') }} actual={data?.date} dates={dates}
      busy={session.isFetching} onRefresh={() => void session.refetch()}>
      {themes.length > 0 && <select aria-label="题材筛选" className={inputClass} value={theme} onChange={event => setTheme(event.target.value)}>
        <option value="">全部题材</option>{themes.map(item => <option key={item}>{item}</option>)}
      </select>}
    </SessionTools>
    <div className="min-h-0 flex-1 overflow-auto p-5">
      {session.isPending && <p role="status" className="text-sm text-secondary">正在回放本地连板与日线…</p>}
      {session.isError && <p role="alert" className="text-sm text-danger">首阴回踩读取失败，可刷新重试。</p>}
      {data && <>
        <p className="mb-3 text-sm text-secondary">{data.date} · 回放近 {data.trading_dates.length} 个交易日 · {items.length} 个分歧事件 · 前复权收盘口径</p>
        {data.status === 'waiting_close' && <p className="text-sm text-warning">当日等待收盘；收盘后按日线重新判断。</p>}
        {data.status === 'daily_missing' && <p className="text-sm text-warning">该日缺少可核对的日线或连板记录。</p>}
        {data.status === 'ok' && <>
          <div className="mb-4 flex flex-wrap gap-2">
            <button type="button" className={`${actionClass} ${!state ? 'text-accent' : ''}`} aria-pressed={!state} onClick={() => setState('')}>全部 {byTheme.length}</button>
            {stateKeys.map(value => <button type="button" className={`${actionClass} ${state === value ? 'text-accent' : ''}`}
              key={value} aria-pressed={state === value} onClick={() => setState(value)}>
              {states[value]} {byTheme.filter(item => item.state === value).length}
            </button>)}
          </div>
          {!visible.length && <p className="text-sm text-secondary">当前回看窗口和筛选条件下没有匹配事件。</p>}
          {selected && <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(320px,2fr)]">
            <div className="self-start rounded-card border border-border bg-surface table-scroll">
              <table className={`${tableClass} min-w-[650px]`}>
                <thead><tr>{['证券', '高标', '分歧日', '状态', '确认线', '失效线', '回看日修复进度'].map(label => <th key={label}>{label}</th>)}</tr></thead>
                <tbody>{visible.map(item => <tr key={eventKey(item)} className={eventKey(item) === eventKey(selected) ? 'bg-elevated/60' : ''}>
                  <td><button type="button" className="text-accent hover:underline" aria-pressed={eventKey(item) === eventKey(selected)}
                    onClick={() => setKey(eventKey(item))}>{item.name || item.symbol}</button>
                    {item.name && <div className="text-xs text-muted">{item.symbol}</div>}</td>
                  <td>{item.peak_boards} 板</td><td>{item.divergence_date}</td><td>{states[item.state]}</td>
                  <td className="font-mono">{fmtPrice(item.confirm_line)}</td><td className="font-mono">{fmtPrice(item.failure_line)}</td>
                  <td className="font-mono">{percent(item.repair)}</td>
                </tr>)}</tbody>
              </table>
            </div>
            <FirstYinEvidence item={selected} />
          </div>}
        </>}
      </>}
    </div>
  </section>
}
