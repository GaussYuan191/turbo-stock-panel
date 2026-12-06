import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, type Lot, type PortfolioAccount, type WatchlistQuote } from '@/lib/api'
import { QK } from '@/lib/queryKeys'

export const DEFAULT_ACCOUNT = '默认账户'

export function normalizeAccount(account?: string | null): string {
  const clean = (account ?? '').trim()
  return clean || DEFAULT_ACCOUNT
}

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

export interface AccountHolding {
  account: string
  symbol: string
  qty: number
  batches: number
  averageCost: number | null
  lotIds: string[]
}

export function aggregateLotsByAccount(lots: Lot[]): AccountHolding[] {
  const buckets = new Map<string, { account: string; symbol: string; qty: number; cost: number; batches: number; completeCost: boolean; lotIds: string[] }>()
  for (const lot of lots) {
    const account = normalizeAccount(lot.account)
    const key = `${account}\0${lot.symbol}`
    const bucket = buckets.get(key) ?? {
      account, symbol: lot.symbol, qty: 0, cost: 0, batches: 0, completeCost: true, lotIds: [],
    }
    bucket.batches += 1
    bucket.lotIds.push(lot.id)
    const hasQuantity = Number.isFinite(lot.qty) && lot.qty > 0
    const hasCost = Number.isFinite(lot.cost_price) && lot.cost_price > 0
    if (hasQuantity) bucket.qty += lot.qty
    if (hasQuantity && hasCost) bucket.cost += lot.qty * lot.cost_price
    else bucket.completeCost = false
    buckets.set(key, bucket)
  }
  return [...buckets.values()].map(({ account, symbol, qty, cost, batches, completeCost, lotIds }) => ({
    account,
    symbol,
    qty,
    batches,
    averageCost: qty > 0 && completeCost ? cost / qty : null,
    lotIds,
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

export function valueHoldings<T extends Holding>(holdings: T[], quotes: WatchlistQuote[]) {
  const bySymbol = new Map(quotes.map(quote => [quote.symbol, quote]))
  return holdings.map(holding => {
    const quote = bySymbol.get(holding.symbol)
    return { holding, quote, returns: holdingReturns(holding, quote), date: quote?.quote_freshness.data_date }
  })
}

export type ValuedHolding = ReturnType<typeof valueHoldings<Holding>>[number]
export type ValuedAccountHolding = ReturnType<typeof valueHoldings<AccountHolding>>[number]

export function summarizePortfolio(rows: ValuedHolding[], date?: string) {
  const valuationDate = date ?? rows.reduce((latest, row) => row.date && row.date > latest ? row.date : latest, '')
  const sameDate = rows.filter(row => valuationDate && row.date === valuationDate)
  const profits = sameDate.flatMap(row => row.returns.profit ?? [])
  const changes = sameDate.filter(row => row.returns.dailyChange != null)
  const marketValue = sameDate.reduce(
    (sum, row) => sum + (row.quote?.price != null && row.holding.qty > 0 ? row.quote.price * row.holding.qty : 0),
    0,
  )
  const costValue = sameDate.reduce(
    (sum, row) => sum + (row.returns.profit != null && row.holding.averageCost != null ? row.holding.averageCost * row.holding.qty : 0),
    0,
  )
  return {
    date: valuationDate,
    profit: profits.length ? profits.reduce((sum, value) => sum + value, 0) : null,
    dailyChange: changes.length ? changes.reduce((sum, row) => sum + row.returns.dailyChange!, 0) : null,
    previousValue: changes.reduce((sum, row) => sum + row.quote!.price! * row.holding.qty - row.returns.dailyChange!, 0),
    marketValue,
    costValue,
    returnRatio: profits.length && costValue > 0 ? profits.reduce((s, v) => s + v, 0) / costValue : null,
    profitCount: profits.length,
    changeCount: changes.length,
  }
}

export interface AccountSummaryRow {
  account: string
  color: string
  note: string
  isDefault: boolean
  lotCount: number
  symbolCount: number
  marketValue: number
  costValue: number
  profit: number | null
  returnRatio: number | null
  dailyChange: number | null
  date: string
}

export function summarizeAccountRows(
  lots: Lot[],
  quotes: WatchlistQuote[],
  accounts: PortfolioAccount[] = [],
): AccountSummaryRow[] {
  const accountHoldings = aggregateLotsByAccount(lots)
  const valuedAll = valueHoldings(accountHoldings, quotes)
  const valuationDate = valuedAll.reduce((latest, row) => row.date && row.date > latest ? row.date : latest, '')

  const metaMap = new Map<string, PortfolioAccount>()
  for (const acc of accounts) metaMap.set(acc.name, acc)

  const lotCounts = new Map<string, number>()
  const symbolSets = new Map<string, Set<string>>()
  for (const lot of lots) {
    const acc = normalizeAccount(lot.account)
    lotCounts.set(acc, (lotCounts.get(acc) ?? 0) + 1)
    const set = symbolSets.get(acc) ?? new Set<string>()
    set.add(lot.symbol)
    symbolSets.set(acc, set)
  }

  const names = Array.from(new Set([DEFAULT_ACCOUNT, ...accounts.map(a => a.name), ...lotCounts.keys()]))
    .sort((a, b) => (a === DEFAULT_ACCOUNT ? -1 : b === DEFAULT_ACCOUNT ? 1 : a.localeCompare(b, 'zh')))

  return names.map((name, idx) => {
    const rows = valuedAll.filter(row => row.holding.account === name)
    const summary = summarizePortfolio(rows, valuationDate || undefined)
    const meta = metaMap.get(name)
    const palette = ['blue', 'emerald', 'amber', 'violet', 'rose', 'cyan']
    return {
      account: name,
      color: meta?.color || palette[idx % palette.length],
      note: meta?.note ?? '',
      isDefault: name === DEFAULT_ACCOUNT,
      lotCount: lotCounts.get(name) ?? 0,
      symbolCount: symbolSets.get(name)?.size ?? 0,
      marketValue: summary.marketValue,
      costValue: summary.costValue,
      profit: summary.profit,
      returnRatio: summary.returnRatio,
      dailyChange: summary.dailyChange,
      date: summary.date,
    }
  })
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
