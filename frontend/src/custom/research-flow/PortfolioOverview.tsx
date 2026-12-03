import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type Lot, type WatchlistQuote } from '@/lib/api'
import { fmtAssetPrice, fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { isTrendRisk, scoreDelta, TrendBadge, TrendNavigation, useTrendWorkbench } from './trendWorkbench'

export function aggregateLots(lots: Lot[]) {
  const holdings = new Map<string, { symbol: string; qty: number; cost: number; batches: number; completeCost: boolean }>()
  for (const lot of lots) {
    const holding = holdings.get(lot.symbol) ?? {
      symbol: lot.symbol, qty: 0, cost: 0, batches: 0, completeCost: true,
    }
    holding.batches += 1
    const hasQuantity = Number.isFinite(lot.qty) && lot.qty > 0
    const hasCost = Number.isFinite(lot.cost_price) && lot.cost_price > 0
    if (hasQuantity) holding.qty += lot.qty
    if (hasQuantity && hasCost) holding.cost += lot.qty * lot.cost_price
    else holding.completeCost = false
    holdings.set(lot.symbol, holding)
  }
  return [...holdings.values()].map(({ symbol, qty, cost, batches, completeCost }) => ({
    symbol, qty, batches,
    averageCost: qty > 0 && completeCost ? cost / qty : null,
  }))
}

type Holding = ReturnType<typeof aggregateLots>[number]

export function holdingReturns(holding: Holding, quote?: WatchlistQuote) {
  const { averageCost, qty } = holding
  const price = quote?.price
  const usablePrice = price != null && Number.isFinite(price) && price > 0
  const difference = usablePrice && averageCost != null ? price - averageCost : null
  const change = quote?.change_amount
  return {
    profit: difference == null ? null : difference * qty,
    returnRatio: difference == null || averageCost == null ? null : difference / averageCost,
    dailyChange: usablePrice && qty > 0 && change != null && Number.isFinite(change) ? change * qty : null,
  }
}

const currency = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' })

function amount(value: number | null) {
  return value == null ? '—' : currency.format(value)
}

export default function PortfolioOverview() {
  const lots = useQuery({ queryKey: QK.lots, queryFn: api.lotsList })
  const workbench = useTrendWorkbench()
  const holdings = aggregateLots(lots.data?.lots ?? [])
  const symbols = holdings.map(holding => holding.symbol)
  const quotes = useQuery({
    queryKey: QK.portfolioQuotes(symbols),
    queryFn: api.researchPortfolioQuotes,
    enabled: symbols.length > 0,
    refetchInterval: 15_000,
  })
  const quotesBySymbol = new Map(quotes.data?.quotes.map(quote => [quote.symbol, quote]))
  const trends = new Map(workbench.data?.items.map(item => [item.symbol, item]))
  const signals = new Set(workbench.data?.events
    .filter(event => event.state === 'active' && event.rule !== 'above_high20').map(event => event.symbol))
  const rows = holdings.map(holding => {
    const quote = quotesBySymbol.get(holding.symbol)
    const trend = trends.get(holding.symbol)
    const risk = isTrendRisk(trend?.state) || signals.has(holding.symbol)
    return { holding, quote, trend, risk, returns: holdingReturns(holding, quote), date: quote?.quote_freshness.data_date }
  }).sort((left, right) => Number(right.risk) - Number(left.risk) || left.holding.symbol.localeCompare(right.holding.symbol))
  const navList = rows.map(({ holding, quote }) => ({ symbol: holding.symbol, name: quote?.name }))
  const valuationDate = rows.reduce((latest, row) => row.date && row.date > latest ? row.date : latest, '')
  const sameDate = rows.filter(row => valuationDate && row.date === valuationDate)
  const profitRows = sameDate.flatMap(row => row.returns.profit ?? [])
  const changeRows = sameDate.flatMap(row => row.returns.dailyChange ?? [])

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader title="长线趋势 · 持仓总览" subtitle="按登记数量和未复权报价估算，未计费用及已实现盈亏"
        right={<Link to="/lots" className="shrink-0 rounded-btn border border-border px-3 py-2 text-sm text-accent hover:bg-elevated">管理持仓批次</Link>} />
      <TrendNavigation />
      <div className="min-h-0 flex-1 overflow-auto px-5 py-4">
        {lots.isPending && <p role="status" className="text-sm text-secondary">正在读取持仓批次…</p>}
        {lots.isError && <p role="alert" className="mb-3 text-sm text-danger">
          持仓批次读取失败。 <button type="button" onClick={() => void lots.refetch()} className="underline">重试</button>
        </p>}
        {lots.isSuccess && holdings.length === 0 && <p className="text-sm text-secondary">暂无登记的持仓批次。</p>}
        {holdings.length > 0 && quotes.isPending && <p role="status" className="mb-3 text-sm text-secondary">正在读取报价…</p>}
        {quotes.isError && <p role="alert" className="mb-3 text-sm text-danger">
          报价更新失败。 <button type="button" onClick={() => void quotes.refetch()} className="underline">重试</button>
        </p>}
        {workbench.isError && <p role="alert" className="mb-3 text-sm text-danger">
          趋势研判读取失败。 <button type="button" onClick={() => void workbench.refetch()} className="underline">重试</button>
        </p>}
        {holdings.length > 0 && (
          <>
          <div className="mb-3 grid max-w-2xl grid-cols-1 gap-2 sm:grid-cols-2">
            {[
              { label: '同日浮动盈亏合计', values: profitRows },
              { label: '同日市值变动合计', values: changeRows },
            ].map(({ label, values }) => {
              const total = values.length ? values.reduce((sum, value) => sum + value, 0) : null
              return <div key={label} className="rounded-card border border-border bg-surface p-3">
                <div className="text-xs text-secondary">{label}（元）</div>
                <div className={`mt-1 font-mono text-lg ${priceColorClass(total)}`}>{amount(total)}</div>
                <div className="text-xs text-muted">{valuationDate || '暂无报价日期'} · 覆盖 {values.length}/{rows.length} 只</div>
              </div>
            })}
          </div>
          <div className="overflow-x-auto rounded-card border border-border bg-surface">
            <table className="w-full min-w-[1040px] text-sm">
              <thead className="border-b border-border bg-elevated/40 text-secondary">
                <tr>{['证券', '趋势研判', '批次数', '登记数量', '加权成本', '最新报价', '浮动盈亏（元）', '浮动收益率', '单日涨跌幅', '单日市值变动（元）', '行情日期'].map(label => (
                  <th key={label} scope="col" className="px-4 py-2.5 text-left font-medium">{label}</th>
                ))}</tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {rows.map(({ holding, quote, trend, risk, returns, date }) => {
                  const { symbol, qty, batches, averageCost } = holding
                  const name = quote?.name ?? trend?.name
                  return (
                    <tr key={symbol}>
                      <td className="px-4 py-2.5">
                        <button type="button" className="text-accent hover:underline"
                          onClick={() => openStockPreview({ symbol, name, navList })}>{name || symbol}</button>
                        {name && <span className="ml-2 text-xs text-muted">{symbol}</span>}
                      </td>
                      <td className="whitespace-nowrap px-4 py-2.5">
                        {trend ? <TrendBadge state={trend.state} /> : '—'}
                        {risk && <Link to="/research/trend-events" className="ml-2 text-xs text-warning hover:underline">待复核</Link>}
                        {trend?.score != null && <div className="mt-1 text-xs text-muted" title={trend.score_date ?? undefined}>
                          评分 {trend.score} · 5 日 {scoreDelta(trend.delta_5d)}
                        </div>}
                      </td>
                      <td className="px-4 py-2.5 font-mono">{batches}</td>
                      <td className="px-4 py-2.5 font-mono">{qty > 0 ? qty.toLocaleString('zh-CN') : '—'}</td>
                      <td className="px-4 py-2.5 font-mono">{averageCost == null ? (
                        <span className="text-xs text-secondary">数量或成本缺失</span>
                      ) : fmtPrice(averageCost, 3)}</td>
                      <td className="px-4 py-2.5 font-mono">{fmtAssetPrice(quote?.price, quote?.asset_type)}</td>
                      <td className={`px-4 py-2.5 font-mono ${priceColorClass(returns.profit)}`}>{amount(returns.profit)}</td>
                      <td className={`px-4 py-2.5 font-mono ${priceColorClass(returns.returnRatio)}`}>{fmtPct(returns.returnRatio)}</td>
                      <td className={`px-4 py-2.5 font-mono ${priceColorClass(quote?.change_pct)}`}>{fmtPct(quote?.change_pct)}</td>
                      <td className={`px-4 py-2.5 font-mono ${priceColorClass(returns.dailyChange)}`}>{amount(returns.dailyChange)}</td>
                      <td className="px-4 py-2.5 whitespace-nowrap text-secondary" title={quote?.quote_freshness.message}>{date ?? '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          </>
        )}
      </div>
    </section>
  )
}
