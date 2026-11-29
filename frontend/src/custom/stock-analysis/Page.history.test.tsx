// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { storage } from '@/lib/storage'
import type { StockRef } from '@/lib/useLastStock'
import { StockAnalysis } from './Page'

const stocks = [
  { symbol: '600000.SH', name: '浦发银行' },
  { symbol: '000001.SZ', name: '平安银行' },
  { symbol: '000021.SZ', name: '深科技' },
  { symbol: '002436.SZ', name: '兴森科技' },
  { symbol: '688120.SH', name: '华海清科' },
]

vi.mock('@/components/financials/StockFinancialSearch', () => ({
  StockFinancialSearch: ({ onSelect }: { onSelect: (symbol: string, name: string) => void }) => (
    <div>{stocks.map(stock => (
      <button key={stock.symbol} onClick={() => onSelect(stock.symbol, stock.name)}>搜索 {stock.name}</button>
    ))}</div>
  ),
}))
vi.mock('@/components/StockPreviewDialog', () => ({ StockPreviewDialog: () => null }))
vi.mock('@/components/charts/CustomChart', () => ({
  useChartIndicators: () => ({}),
  ChartIndicatorControls: () => null,
}))
vi.mock('./ResearchPanels', () => ({ ResearchPanels: () => null }))
vi.mock('@/lib/stockAnalysisStore', () => ({ loadHistory: () => {}, useHistoryReports: () => [] }))
vi.mock('@/lib/useMediaQuery', () => ({ useMediaQuery: () => false }))

let host: HTMLDivElement, root: Root, client: QueryClient
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  localStorage.clear()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  vi.spyOn(api, 'klineDaily').mockRejectedValue(new Error('test: no quotes'))
  vi.spyOn(api, 'stockAnalysisLevels').mockRejectedValue(new Error('test: no levels'))
})
afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
})

const path = '/stock-analysis'
const list = () => storage.stockAnalysisHistory.get([])?.map(stock => stock.symbol)
const history = () => host.querySelector('section[aria-label="历史搜索"]')
const click = (button: HTMLElement) => act(async () => button.click())
const search = (stock: StockRef) => click(
  [...host.querySelectorAll('button')].find(button => button.textContent === `搜索 ${stock.name}`)!,
)

async function render(entry = path) {
  await act(async () => root.render(
    <QueryClientProvider client={client}>
      <MemoryRouter key={entry} initialEntries={[entry]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/" element={<Link to={`${path}?symbol=${stocks[0].symbol}`} state={stocks[0]}>个股分析</Link>} />
          <Route path={path} element={<StockAnalysis />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  ))
}

it('keeps first-search order and removes only the oldest entry when adding beyond two rows', async () => {
  await render('/')
  await click(host.querySelector('a')!)
  for (const stock of stocks.slice(1, 4)) await search(stock)
  const first = stocks[0]
  await search(first)
  expect(list()).toEqual(stocks.slice(0, 4).reverse().map(stock => stock.symbol))
  expect(history()?.querySelector('[aria-current="true"]')?.textContent).toContain(first.symbol)

  await search(stocks[4])
  expect(list()).toEqual(stocks.slice(1).reverse().map(stock => stock.symbol))
  expect(history()?.querySelectorAll('li')).toHaveLength(4)
})

it('keeps a deleted current stock out of history after refresh until an explicit search', async () => {
  const first = stocks[0]
  localStorage.setItem('last_stock:stock-analysis', JSON.stringify(first))
  await render()
  expect(list()).toEqual([first.symbol])

  await click(history()!.querySelector<HTMLButtonElement>(`button[aria-label="删除历史记录：${first.name}"]`)!)
  expect(history()).toBeNull()
  expect(host.querySelector('[title="查看个股日 K 详情"]')?.textContent).toContain(first.symbol)

  await render(`${path}?symbol=${first.symbol}`)
  expect(list()).toEqual([])
  await search(first)
  expect(list()).toEqual([first.symbol])
})
