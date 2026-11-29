// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { StockMessages } from './StockMessages'

it('公告和新闻独立显示，切股不会复用上一只的结果', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(QK.capabilityMatrix, { capabilities: [{ id: 'stock_messages', usable: true, effective: 'public_cn' }] })
  const matrix = vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ tickflow_tier: 'none', capabilities: [{ id: 'stock_messages', usable: true, effective: 'public_cn' }] } as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const fetcher = vi.spyOn(api, 'stockMessages').mockImplementation(async (symbol, kind) => {
    if (kind === 'news') throw new Error('接口暂不可用')
    return { items: [{ id: '1', title: `${symbol} 公告`, source: '公告源', published_at: '2026-11-27', url: 'https://example.com/' }] }
  })
  const render = (symbol: string) => root.render(<QueryClientProvider client={client}><StockMessages symbol={symbol} /></QueryClientProvider>)
  await act(async () => { render('600000.SH'); await new Promise(resolve => setTimeout(resolve, 30)) })
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 30)) })
  expect(host.textContent).toContain('600000.SH 公告')
  expect(host.textContent).toContain('加载失败：接口暂不可用')
  expect(host.querySelector('[aria-label="公告内容"]')?.className).toContain('overflow-y-auto')
  expect(host.querySelector('[aria-label="新闻内容"]')?.className).toContain('overflow-y-auto')
  expect(host.querySelector('[aria-label="公告内容"]')).not.toBe(host.querySelector('[aria-label="新闻内容"]'))
  await act(async () => { render('000001.SZ'); await new Promise(resolve => setTimeout(resolve, 30)) })
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 30)) })
  expect(host.textContent).toContain('000001.SZ 公告')
  expect(host.textContent).not.toContain('600000.SH 公告')
  act(() => root.unmount())
  fetcher.mockRestore()
  matrix.mockRestore()
  client.clear()
  host.remove()
})

it('旧能力缓存缺少消息时重新获取矩阵并加载消息', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const host = document.createElement('div')
  const root = createRoot(host)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(QK.capabilityMatrix, { capabilities: [] })
  const matrix = vi.spyOn(api, 'capabilityMatrix').mockResolvedValue({ tickflow_tier: 'none', capabilities: [{ id: 'stock_messages', usable: true, effective: 'public_cn' }] } as Awaited<ReturnType<typeof api.capabilityMatrix>>)
  const fetcher = vi.spyOn(api, 'stockMessages').mockResolvedValue({ items: [] })
  await act(async () => { root.render(<QueryClientProvider client={client}><StockMessages symbol="600000.SH" /></QueryClientProvider>); await new Promise(resolve => setTimeout(resolve, 30)) })
  for (let i = 0; i < 10 && !host.textContent?.includes('暂无新闻'); i++) {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 30)) })
  }
  expect(matrix).toHaveBeenCalled()
  expect(host.textContent).toContain('暂无公告')
  expect(host.textContent).toContain('暂无新闻')
  act(() => root.unmount())
  matrix.mockRestore(); fetcher.mockRestore(); client.clear()
})
