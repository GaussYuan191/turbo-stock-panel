// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { Indices } from './Indices'

function report(date: string, value: number, latest: boolean) {
  return new Response(JSON.stringify({
    indices: [{ code: '000001.SH', name: '上证指数', date, value,
      ...(latest ? { quote_time: `${date}T14:00:00+08:00` } : {}) }],
    global: latest ? [{ code: 'usDJI', name: '道琼斯', market: '美股', value: 500, source: '腾讯行情' }] : [],
    latest,
    fetched_at: `${date}T14:00:00+08:00`,
    errors: [],
  }))
}

it('所选日期的快照显示正确，刷新绕过缓存，失败后保留有效结果', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.useFakeTimers()
  const today = '2026-12-02'
  const yesterday = '2026-12-01'
  const fetch = vi.fn<typeof globalThis.fetch>()
  vi.stubGlobal('fetch', fetch)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const host = document.createElement('div')
  const root = createRoot(host)
  const select = (asOf: string) => act(() => root.render(
    <QueryClientProvider client={qc}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Indices asOf={asOf} turnover={[]} openStock={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  ))
  const flushQuery = () => act(async () => { await vi.advanceTimersByTimeAsync(10) })
  const waitForText = async (content: string) => {
    await flushQuery()
    expect(host.textContent).toContain(content)
  }

  try {
    fetch.mockResolvedValueOnce(report(today, 110, true))
    select(today)
    await waitForText('110.00')
    expect(host.textContent).toContain(`A 股行情 · ${today}`)
    expect(host.textContent).toContain('14:00 快照')
    expect(host.textContent).toContain('道琼斯')

    const button = host.querySelector<HTMLButtonElement>('[aria-label="刷新主要指数与全球市场"]')!
    let finishRefresh!: (response: Response) => void
    fetch.mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve }))
    act(() => button.click())
    expect(fetch).toHaveBeenLastCalledWith(expect.stringContaining(`as_of=${today}&refresh=true`),
      expect.objectContaining({ cache: 'no-store' }))
    await flushQuery()
    expect(button.disabled).toBe(true)
    expect(host.textContent).toContain('110.00')
    await act(async () => finishRefresh(report(today, 115, true)))
    await waitForText('115.00')

    fetch.mockResolvedValueOnce(new Response('', { status: 503 }))
    act(() => button.click())
    await waitForText('行情更新失败')
    expect(host.textContent).toContain('115.00')

    fetch.mockResolvedValueOnce(report(yesterday, 100, false))
    select(yesterday)
    await waitForText(`A 股收盘 · ${yesterday}`)
    expect(host.textContent).not.toContain('道琼斯')
    expect(host.textContent).not.toContain('115.00')
    expect(fetch).toHaveBeenLastCalledWith(expect.stringMatching(/as_of=2026-12-01$/), expect.anything())
  } finally {
    act(() => root.unmount())
    qc.clear()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  }
})
