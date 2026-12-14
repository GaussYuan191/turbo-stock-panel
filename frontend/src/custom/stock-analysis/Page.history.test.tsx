// @vitest-environment jsdom
import { act, Suspense } from 'react'
import extension from './extension'
import { SignalFollowupPanel } from '@/pages/backtest/SignalFollowupPanel'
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
  vi.spyOn(api, 'extDataList').mockResolvedValue({ items: [] })
  vi.spyOn(api, 'researchScore').mockImplementation(async symbol => ({ symbol, date: '2026-12-11', version: 'v1', total: null, items: [] }))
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

it('研究分同标的展示且切股不保留前一分数', async () => {
  vi.mocked(api.researchScore).mockImplementation(async symbol => ({
    symbol, date: '2026-12-11', version: 'v1', total: symbol === stocks[0].symbol ? 80 : null, items: [],
  }))
  await render(path + '?symbol=' + stocks[0].symbol)
  await act(async () => { await new Promise(r => setTimeout(r, 25)) })
  expect(host.textContent).toContain('80 / 100')
  await search(stocks[1])
  await act(async () => { await new Promise(r => setTimeout(r, 25)) })
  expect(host.textContent).not.toContain('80 / 100')
  expect(host.textContent).toContain('总分不可计算')
})

it('个股详情的研究评分标签与个股分析使用同一日期和评分', async () => {
  const slot = extension.slots!.find(s => s.name === 'stock-preview.tabs')
  if (!slot || slot.name !== 'stock-preview.tabs') throw new Error('缺少评分标签')
  const Tab = slot.component
  const symbol = stocks[0].symbol
  vi.mocked(api.researchScore).mockResolvedValue({ symbol, date: '2026-12-11', version: 'v1', total: 80, items: [] })
  await render(path + '?symbol=' + symbol)
  await act(async () => { await new Promise(r => setTimeout(r, 25)) })
  expect(host.textContent).toContain('80 / 100')
  await act(async () => root.render(<QueryClientProvider client={client}><Suspense fallback={null}>
    <Tab symbol={symbol} name={null} />
  </Suspense></QueryClientProvider>))
  expect(host.textContent).toContain('80 / 100')
  expect(host.textContent).toContain('2026-12-11')
})

it('候选表现区分未成交、缺行情与未到期', async () => {
  await act(async () => root.render(<SignalFollowupPanel report={{ count: 1, filled: 0, coverage: [1,0,0], rows: [{
    symbol: '000001.SZ', date: '2026-12-11', time: '14:30', fill: '涨停拒买', net: null, gap: 0,
    periods: [{ state: '完整', gain: .01, excess: -.01, mae: -.02 }, { state: '缺行情' }, { state: '未到期' }],
  }] }} />))
  expect(host.textContent).toContain('1.00% / -1.00% / -2.00%')
  expect(host.textContent).toContain('缺行情')
  expect(host.textContent).toContain('未到期')
  expect(host.textContent).toContain('涨停拒买—')
})
