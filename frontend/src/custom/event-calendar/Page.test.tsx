// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { EventCalendar } from './Page'
import type { CalendarResult } from './data'

const today = '2026-11-29'
const symbol = '600519.SH'
vi.mock('@/lib/useQuoteClock', () => ({ useQuoteClock: () => Date.parse('2026-11-29T00:00:00Z') }))
const criterion = {
  kind: 'criterion', type: 'falsifier', id: 'criterion-1', symbol,
  statement: '核对产量披露', status: 'pending', due: today, judged_at: null,
  verdict_note: '', note: '', thesis_id: null, created_at: '2026-11-26T00:00:00Z',
  updated_at: '2026-11-27T00:00:00Z',
} as const
const data: CalendarResult = {
  window: { from: today, to: '2026-12-06', days: 7 },
  generated_at: '2026-11-29T00:00:00Z',
  symbols: [{ symbol, name: '贵州茅台', origins: ['自选'] }],
  events: [
    { date: today, kind: 'macro', symbol: null, name: '中国', title: '制造业 PMI', detail: ['预期 0'],
      source: '华尔街见闻 · 全球宏观日历', fetched_at: '2026-11-29T00:00:00Z', time: '09:30' },
    { date: '2026-12-02', kind: 'dividend', symbol, name: '贵州茅台', title: '除权除息日', detail: [],
      source: '东方财富 · 分红送转', fetched_at: '2026-11-29T00:00:00Z' },
  ],
  overdue: [], gaps: ['解禁来源暂未取到数据'],
  verdicts: {
    due: [{ name: '贵州茅台', entry: criterion, thesis: null, since: '2026-11-26' }],
    calibration: [{ type: 'falsifier', met: 0, broken: 0, dropped: 0, due: 1, upcoming: 0, unscheduled: 0 }],
    judged: [],
  },
}

let host: HTMLDivElement, root: Root, client: QueryClient
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})
afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.unstubAllGlobals()
})
const button = (text: string) => [...host.querySelectorAll('button')].find(node => node.textContent?.trim() === text)
const waitFor = async (assertion: () => void) => vi.waitFor(async () => {
  await act(async () => {})
  assertion()
})
const render = () => act(async () => root.render(
  <QueryClientProvider client={client}><MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    <EventCalendar />
  </MemoryRouter></QueryClientProvider>,
))

it('renders public sources, filters categories, and switches date ranges', async () => {
  const fetchApi = vi.fn(async (path: string) => Response.json(path.endsWith('30') ? {
    ...data, window: { ...data.window, to: '2026-12-29', days: 30 },
  } : data))
  vi.stubGlobal('fetch', fetchApi)
  await render()
  await waitFor(() => expect(host.textContent).toContain('制造业 PMI'))
  expect(host.querySelector(`a[href="/stock-analysis?symbol=${symbol}"]`)).not.toBeNull()
  expect(host.textContent).toContain('取数缺口')
  await act(async () => button('宏观 1')!.click())
  expect(host.textContent).not.toContain('制造业 PMI')
  expect(host.textContent).toContain('除权除息日')
  await act(async () => button('30 天')!.click())
  await waitFor(() => expect(host.textContent).toContain('2026-12-29'))
  expect(fetchApi.mock.calls.some(([path]) => path.endsWith('days=30'))).toBe(true)
})

it('saves a verdict through the stock journal with its current revision', async () => {
  let changed = false
  const fetchApi = vi.fn(async (path: string, init: RequestInit) => {
    if (init.method === 'PUT' && path.includes('/journal/')) {
      changed = true
      return Response.json({ ...criterion, status: 'met', judged_at: today })
    }
    return Response.json(changed ? {
      ...data, verdicts: { ...data.verdicts, due: [] },
    } : data)
  })
  vi.stubGlobal('fetch', fetchApi)
  await render()
  await waitFor(() => expect(button('记录判定')).toBeDefined())
  await act(async () => button('记录判定')!.click())
  expect(host.querySelector('select')?.selectedOptions[0].textContent).toBe('到期没触发')
  await act(async () => button('保存判定')!.click())
  await waitFor(() => expect(button('记录判定')).toBeUndefined())
  const [, request] = fetchApi.mock.calls.find(([path]) => path.endsWith('/journal/criterion-1'))!
  expect(request.method).toBe('PUT')
  expect(JSON.parse(String(request.body))).toMatchObject({
    expected_updated_at: criterion.updated_at, entry: { status: 'met', judged_at: today },
  })
})
