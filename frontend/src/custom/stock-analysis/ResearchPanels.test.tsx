// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { QK } from '@/lib/queryKeys'
import { ResearchPanels } from './ResearchPanels'

const symbol = '002436.SZ'
const emptyEarnings = {
  origin: 'Vibe-Research 迁入', saved_at: '2026-11-28T10:00:00Z',
  data: {
    upcoming: null, forecast: null, consensus: { year: 2026, mean: .37, low: .26, high: .49, count: 8 },
    history: [], reaction: { prior_n: 0, mean_abs: null, latest_vs_mean: null, latest_label: null }, sources: [], notes: [],
  },
}
const eventSnapshot = {
  origin: '公开 A 股数据', saved_at: '2026-11-28T10:00:00Z',
  data: { upcoming: [], events: [], gaps: [], summary: [], trend: null, notes: [], sources: [] },
}

let root: Root, host: HTMLDivElement, client: QueryClient
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(QK.stockResearch(symbol, 'journal'), [])
  client.setQueryData(QK.stockResearch(symbol, 'earnings'), emptyEarnings)
})
afterEach(() => {
  act(() => root.unmount())
  client.clear()
  host.remove()
  vi.unstubAllGlobals()
})

const button = (text: string) => [...host.querySelectorAll('button')].find(node => node.textContent === text)!
const render = () => act(async () => root.render(<QueryClientProvider client={client}><ResearchPanels symbol={symbol} /></QueryClientProvider>))

it('shows migrated financial snapshots and only requests the selected event on demand', async () => {
  const fetchApi = vi.fn(async (_path: string, request: RequestInit) => Response.json(request.method === 'POST' ? eventSnapshot : null))
  vi.stubGlobal('fetch', fetchApi)
  await render()
  expect(host.textContent).toContain('0.37 元/股')
  expect(host.textContent).toContain('Vibe-Research 迁入 · 已入库')
  expect(fetchApi.mock.calls.some(([, request]) => request.method === 'POST')).toBe(false)
  await act(async () => button('龙虎榜').click())
  await act(async () => {})
  await act(async () => button('开始回看').click())
  expect(fetchApi.mock.calls).toContainEqual([expect.stringContaining('/002436.SZ/events/dragon_tiger'), expect.objectContaining({ method: 'POST' })])
})

it('saves a thesis in the selected symbol journal and renders the server record', async () => {
  const fetchApi = vi.fn(async (path: string, init: RequestInit) => {
    if (init.method === 'POST') return Response.json({
      ...JSON.parse(String(init.body)), id: 'saved-1', symbol, created_at: emptyEarnings.saved_at, updated_at: emptyEarnings.saved_at,
    })
    return Response.json(path.endsWith('/journal') ? [] : null)
  })
  vi.stubGlobal('fetch', fetchApi)
  await render()
  await act(async () => button('写论点').click())
  const title = host.querySelector('input[required]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(title, '验证订单兑现')
    title.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await act(async () => button('保存记录').click())
  await act(async () => {})
  expect(fetchApi.mock.calls.some(([path, init]) => path.endsWith('/002436.SZ/journal') &&
    init.method === 'POST' && JSON.parse(String(init.body)).title === '验证订单兑现')).toBe(true)
  expect(host.textContent).toContain('已保存入库')
  expect(host.querySelector('h3')!.textContent).toBe('验证订单兑现')
})
