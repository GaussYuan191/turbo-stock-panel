// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import MarketResonance from './MarketResonance'

const mocks = vi.hoisted(() => ({
  indices: vi.fn(), local: vi.fn(), benchmark: vi.fn(),
  acquireIndices: vi.fn(), acquireConstituents: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  api: {
    researchIndustryIndices: mocks.indices,
    researchMarketSession: mocks.local,
    researchBenchmark: mocks.benchmark,
    acquireResearchIndustryIndices: mocks.acquireIndices,
    acquireResearchConstituentMinutes: mocks.acquireConstituents,
  },
}))
vi.mock('@/components/PageHeader', () => ({ PageHeader: () => null }))
vi.mock('./SessionTools', () => ({
  SessionTools: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  ResearchChart: () => null,
  actionClass: '', inputClass: '', tableClass: '',
}))

it('compares same-day index or constituent prices and acquires the selected scope', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  const date = '2026-11-30'
  const points = Array.from({ length: 36 }, (_, i) => {
    const minute = 570 + i
    const stamp = `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`
    return [stamp, 100 + i + Math.sin(i)] as const
  })
  mocks.indices.mockResolvedValue({
    date, dates: [date], source: '东方财富行业指数', progress: null,
    items: [{ code: 'BK1283', name: '银行', points, daily_change: null }],
  })
  mocks.local.mockResolvedValue({
    date, times: [], minute_dates: [date], industries: [{ name: '金融行业', members: 11, minute_members: 0, curve: [], daily: null }],
    samples: { dates: [date], items: [{ name: '金融行业', symbols: ['a', 'b', 'c'], points }], progress: null },
  })
  mocks.benchmark.mockResolvedValue({
    date, status: 'acquired', source: '腾讯公开分时', frequency: '1m',
    rows: points.map(([at, price]) => ({ datetime: `${date}T${at}:00`, close: price })),
  })
  mocks.acquireIndices.mockResolvedValue({ date, status: 'running' })
  mocks.acquireConstituents.mockResolvedValue({ date, status: 'running' })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const waitForText = (regex: RegExp) => vi.waitFor(async () => {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 10)) })
    expect(host.textContent).toMatch(regex)
  })
  try {
    await act(async () => root.render(<QueryClientProvider client={queryClient}><MarketResonance /></QueryClientProvider>))
    await waitForText(/1\/1 个行业满足 30 个对齐样本/)
    expect(host.textContent).toContain('BK1283')
    const fetch = [...host.querySelectorAll('button')].find(node => node.textContent === '获取数据')!
    await act(async () => fetch.click())
    expect(mocks.acquireIndices).toHaveBeenCalledWith(date)
    expect(mocks.benchmark).toHaveBeenCalledWith('000300.SH', date, true)

    await waitForText(/已获取 36 根基准分时/)
    const selector = host.querySelector<HTMLSelectElement>('[aria-label="行业数据口径"]')!
    await act(async () => {
      selector.value = 'local'
      selector.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await waitForText(/样本 3\/11 只/)
    expect(host.textContent).toContain('1/1 个行业满足 30 个对齐样本')
    await act(async () => fetch.click())
    expect(mocks.acquireConstituents).toHaveBeenCalledWith(date)
  } finally {
    await act(async () => root.unmount())
    queryClient.clear()
    host.remove()
    vi.unstubAllGlobals()
  }
})
