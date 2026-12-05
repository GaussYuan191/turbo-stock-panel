import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, type Lot, type WatchlistQuote } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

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

export function valueHoldings(holdings: Holding[], quotes: WatchlistQuote[]) {
  const bySymbol = new Map(quotes.map(quote => [quote.symbol, quote]))
  return holdings.map(holding => {
    const quote = bySymbol.get(holding.symbol)
    return { holding, quote, returns: holdingReturns(holding, quote), date: quote?.quote_freshness.data_date }
  })
}

export type ValuedHolding = ReturnType<typeof valueHoldings>[number]

export function summarizePortfolio(rows: ValuedHolding[], date?: string) {
  const valuationDate = date ?? rows.reduce((latest, row) => row.date && row.date > latest ? row.date : latest, '')
  const sameDate = rows.filter(row => valuationDate && row.date === valuationDate)
  const profits = sameDate.flatMap(row => row.returns.profit ?? [])
  const changes = sameDate.filter(row => row.returns.dailyChange != null)
  return {
    date: valuationDate,
    profit: profits.length ? profits.reduce((sum, value) => sum + value, 0) : null,
    dailyChange: changes.length ? changes.reduce((sum, row) => sum + row.returns.dailyChange!, 0) : null,
    previousValue: changes.reduce((sum, row) => sum + row.quote!.price! * row.holding.qty - row.returns.dailyChange!, 0),
    profitCount: profits.length,
    changeCount: changes.length,
  }
}

const currency = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2, signDisplay: 'exceptZero' })

export function portfolioAmount(value: number | null) {
  return value == null ? '—' : currency.format(value)
}

export function usePortfolioValuation(enabled = true, mode: 'workbench' | 'closing' | 'intraday' = 'workbench') {
  const refresh = mode === 'intraday' ? 60_000 : mode === 'closing' ? 30_000 : 15_000
  const lots = useQuery({
    queryKey: QK.lots, queryFn: api.lotsList, enabled,
    refetchInterval: enabled && mode !== 'workbench' ? refresh : false,
  })
  const holdings = useMemo(() => aggregateLots(lots.data?.lots ?? []), [lots.data])
  const symbols = useMemo(() => holdings.map(holding => holding.symbol), [holdings])
  const quoteEnabled = enabled && symbols.length > 0
  const quotes = useQuery({
    queryKey: QK.portfolioQuotes(symbols),
    queryFn: api.researchPortfolioQuotes,
    enabled: quoteEnabled,
    refetchInterval: quoteEnabled ? refresh : false,
  })
  const rows = useMemo(() => valueHoldings(holdings, quotes.data?.quotes ?? []), [holdings, quotes.data])
  return { lots, quotes, rows }
}
