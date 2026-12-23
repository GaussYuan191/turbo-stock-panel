import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { DatePicker } from '@/components/DatePicker'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type LimitLadderResult } from '@/lib/api'
import { fmtPct, fmtVolume, priceColorClass } from '@/lib/format'
import { cnToday } from '@/lib/kline'
import { QK } from '@/lib/queryKeys'
import { SortableTable } from '@/components/SortableTable'

export function buildBoardLadder(data?: LimitLadderResult, minimum = 2) {
  const rows = (data?.tiers ?? []).flatMap(tier => tier.stocks.map(stock => ({ ...stock, height: tier.boards })))
    .filter(stock => stock.height >= minimum)
  const heights = new Map<number, number>()
  for (const stock of rows) {
    if (stock.status !== 'limit_up') continue
    heights.set(stock.height, (heights.get(stock.height) ?? 0) + 1)
  }
  return { rows, heights: [...heights.entries()].sort(([left], [right]) => right - left) }
}

const statuses = { limit_up: '涨停', broken: '炸板', failed: '断板' }

export default function BoardLeaders({ monitor = false }: { monitor?: boolean }) {
  const [params] = useSearchParams()
  const linkedDate = params.get('date') ?? ''
  const [date, setDate] = useState(/^\d{4}-\d{2}-\d{2}$/.test(linkedDate) ? linkedDate : '')
  const [height, setHeight] = useState<number | null>(null)
  const [status, setStatus] = useState(monitor ? '' : 'limit_up')
  const [theme, setTheme] = useState('')
  const asOf = date || undefined
  const ladder = useQuery({
    queryKey: [...QK.limitLadder(asOf), undefined, 'up'],
    queryFn: () => api.limitLadder(asOf, undefined, 'up'),
    staleTime: 20_000,
  })
  const data = ladder.data
  const actual = data?.as_of ?? ''
  const context = useQuery({
    queryKey: QK.researchBoardContext(actual),
    queryFn: () => api.researchBoardContext(actual),
    enabled: !!actual,
    staleTime: 30_000,
  })
  const evidence = context.data?.date === actual ? context.data.items : undefined
  const { rows, heights } = buildBoardLadder(data, monitor ? 1 : 2)
  const themeCounts = new Map<string, number>()
  for (const row of rows.filter(item => item.status === 'limit_up')) {
    for (const name of evidence?.[row.symbol]?.themes ?? []) themeCounts.set(name, (themeCounts.get(name) ?? 0) + 1)
  }
  const topThemes = [...themeCounts.entries()].sort(([a, left], [b, right]) => right - left || a.localeCompare(b, 'zh')).slice(0, 12)
  const filtered = rows.filter(row => (height == null || row.height === height) && (!status || row.status === status)
    && (!theme || evidence?.[row.symbol]?.themes.includes(theme)))
    .sort((left, right) => right.height - left.height || left.symbol.localeCompare(right.symbol))
  const navList = filtered.map(({ symbol, name }) => ({ symbol, name }))
  const maxHeight = heights[0]?.[0]

  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title={monitor ? '涨停板监控' : '连板龙头'} subtitle={monitor ? '查看首板、连板、炸板和封单证据' : '二板及以上梯队 · 比较换手与题材竞争'}
      right={<Link to="/limit-ladder" className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm text-accent">查看完整涨停梯队</Link>} />
    <div className="flex flex-wrap items-center gap-2 border-b border-border bg-surface/50 px-5 py-2.5 text-xs">
      <div className="inline-flex items-center gap-2">
        <span className="text-secondary">交易日</span>
        <DatePicker
          value={date || actual}
          onChange={v => { setDate(v); setHeight(null); setTheme('') }}
          max={cnToday()}
          ariaLabel="连板交易日"
          align="left"
          buttonClassName="h-8 text-xs"
        />
      </div>
      <button type="button" onClick={() => { setDate(''); setHeight(null); setTheme('') }}
        className="inline-flex h-8 items-center rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-secondary transition-colors hover:border-accent/50 hover:bg-elevated hover:text-foreground">最新</button>
      <select aria-label="板态" value={status} onChange={event => { setStatus(event.target.value); setHeight(null) }}
        className="h-8 rounded-btn border border-border bg-surface px-2.5 text-xs text-foreground transition-colors hover:border-accent/40 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20">
        <option value="">全部板态</option>
        {Object.entries(statuses).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <button type="button" onClick={() => { void ladder.refetch(); if (actual) void context.refetch() }} disabled={ladder.isFetching}
        className="inline-flex h-8 items-center rounded-btn border border-border bg-surface px-2.5 text-xs font-medium text-secondary transition-colors hover:border-accent/50 hover:bg-elevated hover:text-foreground disabled:opacity-50">刷新梯队</button>
    </div>
    <div className="flex min-h-0 flex-1 flex-col overflow-auto p-5">
      {ladder.isPending && <p role="status" className="text-sm text-secondary">正在加载连板梯队…</p>}
      {ladder.isError && <p role="alert" className="mb-3 text-sm text-danger">梯队读取失败，可刷新重试。</p>}
      {data && <>
        <div className="flex flex-wrap gap-3 text-sm text-secondary">
          <span>数据日 {data.as_of}</span>
          <span>最高连板 <strong className="text-foreground">{maxHeight == null ? '—' : `${maxHeight} 板`}</strong></span>
          <span>连板层数 <strong className="text-foreground">{heights.length}</strong></span>
          {monitor && <span>涨停 {data.counts?.up ?? '—'} · 跌停 {data.counts?.down ?? '—'}</span>}
          <span className={data.sealed_ready ? '' : 'text-warning'}>
            {data.sealed_ready ? '已取得封单证据' : (
              <>
                封单证据不足
                <Link to="/settings?tab=data-sources" className="ml-1.5 text-accent hover:underline">配置数据源</Link>
              </>
            )}
          </span>
        </div>
        {context.isError && <p className="mb-3 text-sm text-warning">题材与换手读取失败，仍可查看梯队。</p>}
        {topThemes.length > 0 && <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-secondary">当前题材 · {monitor ? '涨停' : '连板'}家数</span>
          {topThemes.map(([name, count]) => <button type="button" key={name} aria-pressed={theme === name}
            className={`rounded-btn border px-2.5 py-1 ${theme === name ? 'border-accent text-accent' : 'border-border text-secondary'}`}
            onClick={() => setTheme(theme === name ? '' : name)}>{name} {count}</button>)}
        </div>}
        <div className="my-3 flex flex-wrap gap-2">
          {heights.map(([level, count]) => <button type="button" key={level} aria-pressed={height === level}
            onClick={() => setHeight(height === level ? null : level)}
            className={`rounded-btn border px-3 py-1.5 text-sm ${height === level ? 'border-accent text-accent' : 'border-border text-secondary'}`}>
            {level} 板 · {count} 只
          </button>)}
        </div>
        {!filtered.length && (
          rows.length > 0 ? (
            <p className="text-sm text-secondary">当前交易日和筛选条件下暂无符合的连板记录。</p>
          ) : (
            <DataRecoveryHint
              message="当前交易日暂无连板记录或本地行情尚未就绪。"
              actions={[
                { label: '前往数据同步', to: '/data', primary: true },
                { label: '刷新梯队', onClick: () => { void ladder.refetch(); if (actual) void context.refetch() } },
              ]}
            />
          )
        )}
        {filtered.length > 0 && <div className="flex min-h-[24rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
          <div className="table-scroll min-h-0 flex-1 !max-h-none">
          <SortableTable className="w-full min-w-[570px] text-left text-xs">
            <thead className="bg-elevated text-secondary"><tr>
              {['证券', '梯队高度', '板态', '涨跌幅', '封单量（手）', '当日 / 前日换手', '当前题材'].map(title =>
                <th key={title} scope="col" className="whitespace-nowrap px-3 py-2.5 font-medium">{title}</th>,
              )}
            </tr></thead>
            <tbody className="divide-y divide-border/60">
              {filtered.map(stock => <tr key={stock.symbol}>
                <td className="px-3 py-2.5">
                  <button type="button" className="text-accent hover:underline"
                    onClick={() => openStockPreview({ symbol: stock.symbol, name: stock.name, navList })}>{stock.name || stock.symbol}</button>
                  <div className="text-xs text-muted">{stock.symbol}</div>
                </td>
                <td className="px-3 py-2.5 font-mono">{stock.height} 板</td>
                <td className="px-3 py-2.5">{stock.status && stock.status in statuses ? statuses[stock.status as keyof typeof statuses] : '—'}{stock.is_one_word ? ' · 一字板' : ''}</td>
                <td className={`px-3 py-2.5 font-mono ${priceColorClass(stock.change_pct)}`}>{fmtPct(stock.change_pct)}</td>
                <td className="px-3 py-2.5 font-mono">{data.sealed_ready && stock.sealed_status === 'real' && stock.sealed_vol != null
                  ? fmtVolume(stock.sealed_vol) : '—'}</td>
                <td className="whitespace-nowrap px-3 py-2.5 font-mono">{fmtPct(evidence?.[stock.symbol]?.turnover)} / {fmtPct(evidence?.[stock.symbol]?.previous_turnover)}</td>
                <td className="px-3 py-2.5 text-secondary" title={evidence?.[stock.symbol]?.themes.join('、')}>
                  {evidence?.[stock.symbol]?.themes.slice(0, 3).join('、') || '—'}
                </td>
              </tr>)}
            </tbody>
          </SortableTable>
          </div>
        </div>}
      </>}
    </div>
  </section>
}
