// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { notifyManager, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { api } from '@/lib/api'
import { DEFAULT_PET_SETTINGS } from '@/lib/desktopWatchBridge'
import { usePortfolioCloseSignal } from './usePortfolioCloseSignal'

it('loads a real trading day close once and retries if a higher priority signal wins', async () => {
  const close = Date.parse('2026-12-04T15:00:00+08:00')
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  notifyManager.setNotifyFunction(callback => { act(callback) })
  vi.spyOn(Date, 'now').mockReturnValue(close + 61_000)
  vi.stubGlobal('localStorage', {
    getItem: vi.fn(() => null),
    setItem: vi.fn(),
  })
  const lots = vi.spyOn(api, 'lotsList').mockResolvedValue({ lots: [
    { id: 'batch', symbol: '600000.SH', qty: 100, cost_price: 11, target_pct: 0, stop_pct: 0, lead_days: 1 },
  ] })
  const quotes = vi.spyOn(api, 'researchPortfolioQuotes').mockResolvedValue({ quotes: [
    { symbol: '600000.SH', name: null, asset_type: 'stock', price: 9.6, change_amount: -0.4, change_pct: -0.04,
      quote_freshness: { state: 'historical', data_date: '2026-12-04', checked_at: close, quote_ts: close, max_age_ms: 90_000, message: '' } },
  ] })
  const emit = vi.fn(() => true).mockReturnValueOnce(false)
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const root = createRoot(document.createElement('div'))
  function Observer({ tradingDay, now }: { tradingDay?: boolean; now: number }) {
    usePortfolioCloseSignal(true, tradingDay, now, DEFAULT_PET_SETTINGS, emit)
    return null
  }
  const render = async (tradingDay: boolean | undefined, now: number) => {
    await act(async () => root.render(<QueryClientProvider client={client}><Observer tradingDay={tradingDay} now={now} /></QueryClientProvider>))
  }
  try {
    await render(undefined, close + 61_000)
    await render(false, close + 61_000)
    await render(true, close + 59_000)
    expect(lots).not.toHaveBeenCalled()
    expect(quotes).not.toHaveBeenCalled()

    await render(true, close + 61_000)
    await vi.waitFor(() => expect(emit).toHaveBeenCalledTimes(1))
    expect(localStorage.setItem).not.toHaveBeenCalled()
    await render(true, close + 62_000)
    expect(emit).toHaveBeenCalledTimes(2)
    expect(localStorage.setItem).toHaveBeenCalledWith('tsp-desktop-pet-portfolio-close-date', '2026-12-04')
    await render(true, close + 63_000)
    expect(emit).toHaveBeenCalledTimes(2)
  } finally {
    act(() => root.unmount())
    client.clear()
    notifyManager.setNotifyFunction(callback => callback())
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
