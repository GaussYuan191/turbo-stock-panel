// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useDailyIntegrity, useDataStatus } from '@/lib/useSharedQueries'
import { DailyDataHealthNotice, DailyResultStaleNotice } from './DailyDataHealthNotice'

vi.mock('@/lib/useSharedQueries', () => ({ useDailyIntegrity: vi.fn(), useDataStatus: vi.fn(() => ({})) }))
let host: HTMLDivElement
let root: Root
let client: QueryClient
beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient()
})
afterEach(async () => { await act(async () => root.unmount()); client.clear(); host.remove() })

function health(blocking: string[] = [], stock = 'new', etf = '0') {
  vi.mocked(useDailyIntegrity).mockReturnValue({ data: {
    report: null, blocking_assets: blocking, data_revisions: { stock, etf },
  } } as ReturnType<typeof useDailyIntegrity>)
}

it('已知异常可在其他页面看到处理入口', async () => {
  health(['stock'])
  await act(async () => root.render(<QueryClientProvider client={client}><MemoryRouter><DailyDataHealthNotice /></MemoryRouter></QueryClientProvider>))
  expect(host.textContent).toContain('股票日K存在未完成的修补或重算')
  expect(host.querySelector('a')?.getAttribute('href')).toBe('/data')
})

it('仅对应资产的数据修正使结果过期', async () => {
  health()
  const result = { daily_data_revisions: { stock: 'old', etf: '0' } }
  await act(async () => root.render(<DailyResultStaleNotice result={result} assetType="stock" />))
  expect(host.textContent).toContain('仍基于旧数据')
  await act(async () => root.render(<DailyResultStaleNotice result={result} assetType="etf" />))
  expect(host.textContent).toBe('')
})

it('基于修正后数据的新结果不显示过期提示', async () => {
  health()
  await act(async () => root.render(<DailyResultStaleNotice result={{ daily_data_revisions: { stock: 'new' } }} />))
  expect(host.textContent).toBe('')
})

it('ETF 修补与股票日线、分钟和指标日期分别显示，休市不推算过期', async () => {
  health(['etf'])
  const ds = { daily: { latest_date: '2026-12-11' }, enriched: { latest_date: '2026-12-09' },
    minute: { latest_date: '2026-12-11' }, financials: { rows: 82 } }
  vi.mocked(useDataStatus).mockReturnValue({ data: ds } as unknown as ReturnType<typeof useDataStatus>)
  const render = () => act(async () => root.render(<QueryClientProvider client={client}><MemoryRouter><DailyDataHealthNotice /></MemoryRouter></QueryClientProvider>))
  await render()
  expect(host.textContent).toContain('ETF日K')
  expect(host.textContent).not.toContain('股票日K存在')
  expect(host.querySelector('details')?.textContent).toContain('股票指标 2026-12-09')
  expect(host.textContent).toContain('分钟 K 2026-12-11')
  expect(host.textContent).toContain('财务')
  health([])
  await render()
  expect(host.textContent).toContain('股票指标落后于日 K')
  ds.enriched.latest_date = ds.daily.latest_date
  await render()
  expect(host.textContent).toBe('')
})
