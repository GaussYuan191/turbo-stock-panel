// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import type { WatchlistQuoteSnapshot } from '@/lib/api'
import { DEFAULT_PET_SETTINGS, type DesktopWatchPreferences } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { DesktopWatch } from './DesktopWatch'
import { CORE_ACTIONS, GARDEN_IDLE_ACTIONS, type PetManifest } from './pet/contracts'

vi.mock('@/lib/theme', () => ({ useTheme: () => 'dark' }))

it('pages by whole visible cards and recalculates the page size when the width changes', () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const client = new QueryClient()
  client.setQueryData(QK.personalWatchQuotes, { enabled: false, targets: [] })
  const names = ['甲', '乙', '丙', '丁', '戊', '己', '庚']
  let width = 0
  let measure!: () => void
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width)
  vi.stubGlobal('EventSource', class extends EventTarget { close() {} })
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: () => void) { measure = callback }
    observe() {}
    disconnect() {}
  })
  client.setQueryData(QK.watchlistQuotes(null), {
    groups: [],
    group_id: null,
    quotes: names.map((name, index) => ({
      symbol: `60000${index}.SH`, name, asset_type: 'stock', price: 10, change_pct: 0, change_amount: 0,
      quote_freshness: { state: 'historical', message: '', data_date: null, quote_ts: null, checked_at: Date.now(), max_age_ms: 60_000 },
    })),
  } satisfies WatchlistQuoteSnapshot)

  const button = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!
  const cards = () => [...host.querySelectorAll('[aria-label="自选行情"] button')].map(card => card.getAttribute('aria-label'))
  try {
    act(() => root.render(<QueryClientProvider client={client}><DesktopWatch /></QueryClientProvider>))
    expect(cards()).toEqual(['查看 甲', '查看 乙', '查看 丙'])
    width = 480
    act(() => measure())
    expect(cards()).toEqual(['查看 甲', '查看 乙', '查看 丙'])
    const ticker = host.querySelector('main')!
    expect(ticker.dataset.toolbarVisible).toBe('false')
    act(() => ticker.dispatchEvent(new MouseEvent('pointermove', { bubbles: true })))
    expect(ticker.dataset.toolbarVisible).toBe('false')
    act(() => ticker.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true })))
    expect(ticker.dataset.toolbarVisible).toBe('false')
    act(() => button('展开顶部菜单').click())
    expect(ticker.dataset.toolbarVisible).toBe('true')
    act(() => ticker.dispatchEvent(new MouseEvent('pointerout', { bubbles: true })))
    expect(ticker.dataset.toolbarVisible).toBe('true')
    act(() => ticker.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(ticker.dataset.toolbarVisible).toBe('true')
    act(() => button('收起顶部菜单').click())
    expect(ticker.dataset.toolbarVisible).toBe('false')
    expect(button('向左查看更多').disabled).toBe(true)
    act(() => button('向右查看更多').click())
    expect(cards()).toEqual(['查看 丁', '查看 戊', '查看 己'])
    act(() => button('向右查看更多').click())
    expect(cards()).toEqual(['查看 庚'])
    expect(button('向右查看更多').disabled).toBe(true)
    act(() => button('向左查看更多').click())
    expect(cards()).toEqual(['查看 丁', '查看 戊', '查看 己'])
    width = 650
    act(() => measure())
    expect(cards()).toEqual(['查看 甲', '查看 乙', '查看 丙', '查看 丁'])
    act(() => button('向右查看更多').click())
    expect(cards()).toEqual(['查看 戊', '查看 己', '查看 庚'])
  } finally {
    act(() => root.unmount())
    client.clear()
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})

it.each([
  ['tsp-garden-panda', '扶一扶头花'],
  ['tsp-zhenpan-tiger', '巡岗竖耳'],
  ['tsp-bow-panda', '扶正蝴蝶结'],
  ['tsp-bronze-yak', '轻晃金铃'],
])('opens the pet panel and plays actions through the native bridge for %s', async (skin, firstRoutine) => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const location = window.location.href
  window.history.replaceState(null, '', '/desktop-watch?native=1&mode=pet')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const client = new QueryClient()
  const personalMode = skin === 'tsp-bronze-yak'
  const quote = {
    symbol: '600000.SH', name: '浦发银行', asset_type: 'stock', price: 10, change_pct: 0, change_amount: 0,
    quote_freshness: { state: 'historical', message: '', data_date: null, quote_ts: null, checked_at: Date.now(), max_age_ms: 60_000 },
  } as const
  client.setQueryData(QK.personalWatchQuotes, {
    enabled: personalMode,
    targets: personalMode ? [{ symbol: quote.symbol, qty: 100 }] : [],
    quotes: personalMode ? [quote] : [],
  })
  let stream: EventTarget | undefined
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  client.setQueryData(QK.desktopPets, { items: [{
    format: 'tick-desktop-pet', version: 1, id: skin, name: '测试桌宠', render_mode: 'sticker_rig',
    sheets: { 'sprite.png': { rows: 1, cols: 1 } }, fallback: {},
    actions: Object.fromEntries([...CORE_ACTIONS, ...GARDEN_IDLE_ACTIONS]
      .map(slot => [slot, { sheet: 'sprite.png', start: 0, frames: 1, fps: 1, loop: true }])),
  } satisfies PetManifest] })
  vi.stubGlobal('EventSource', class extends EventTarget {
    constructor() { super(); stream = this }
    close() {}
  })
  const openStock = vi.fn(async () => true)
  const expand = vi.fn(async () => true)
  const setPet = vi.fn(async () => true)
  vi.stubGlobal('pywebview', { api: {
    watch_open_stock: openStock,
    watch_set_expanded: expand,
    watch_set_pet: setPet,
    watch_state: async (): Promise<DesktopWatchPreferences> => ({
      group_id: 'sample', visible: true, resident: false, tray: true, through: false, expanded: false,
      composited: true, shortcut: null, pet_edge: 'left', trading_day: false, opacity: { ball: 88, panel: 88, ticker: 92 },
      ticker_layout: { dock: 'free', columns: 6, max_columns: 20, auto_scroll: false },
      pet: { ...DEFAULT_PET_SETTINGS, pet_id: skin, market_alerts: personalMode },
    }),
  } })
  client.setQueryData(QK.watchlistQuotes('sample'), {
    groups: [], group_id: 'sample', quotes: personalMode ? [{ ...quote, symbol: '600001.SH' }] : [quote],
  } satisfies WatchlistQuoteSnapshot)
  const send = (symbol: string) => stream!.dispatchEvent(new MessageEvent('strategy_alert', {
    data: JSON.stringify({ alerts: [{ source: 'price', symbol, name: '浦发银行' }] }),
  }))
  try {
    await act(async () => root.render(<QueryClientProvider client={client}><DesktopWatch /></QueryClientProvider>))
    expect(host.querySelector('.watch-pet')?.getAttribute('data-edge')).toBe('left')
    act(() => { send('600001.SH') })
    expect(host.querySelector('.watch-pet-notice')).toBeNull()
    act(() => { send('600000.SH') })
    expect(host.querySelector('.watch-pet-sprite')?.getAttribute('data-pose')).toBe('alert')
    await act(async () => host.querySelector<HTMLButtonElement>('.watch-pet-notice')!.click())
    expect(openStock).toHaveBeenCalledWith('600000.SH')
    expect(host.querySelector('.watch-pet-notice')).toBeNull()
    await act(async () => host.querySelector<HTMLButtonElement>('.watch-pet-target')!.click())
    expect(expand).toHaveBeenCalledWith(true)
    expect(host.querySelector('[aria-label="桌宠自选行情"]')).not.toBeNull()
    expect(host.querySelector('header h1')).toBeNull()
    const config = [...host.querySelectorAll('button')].find(button => button.textContent === '盯盘联动配置')!
    act(() => config.click())
    const actions = [...host.querySelectorAll('select')].find(select => select.options[0]?.text === '选择一个动作')!
    expect([...actions.options].slice(1).map(option => option.value).sort()).toEqual([...GARDEN_IDLE_ACTIONS].sort())
    expect(actions.options[1].text).toBe(firstRoutine)
    await act(async () => {
      actions.value = 'garden_family'
      actions.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(expand).toHaveBeenLastCalledWith(false)
    expect(host.querySelector('.watch-pet-sprite')?.getAttribute('data-pose')).toBe('garden_family')
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('最对不起的是家人')
    await act(async () => host.querySelector<HTMLButtonElement>('.watch-pet-target')!.click())
    const switchMode = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '切换悬浮球')!
    expect(switchMode.closest('header')).toBeNull()
    await act(async () => switchMode.click())
    expect(setPet).toHaveBeenCalledWith({ ball_style: 'ball' })
  } finally {
    act(() => root.unmount())
    client.clear()
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    window.history.replaceState(null, '', location)
  }
})
