// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Screener } from './Screener'
import { api } from '@/lib/api'
import { useQuoteStream } from '@/lib/useQuoteStream'

const state = vi.hoisted(() => ({
  pool: ['minute', 'daily'],
  prune: vi.fn(),
  builderSaved: null as null | ((id: string, researchOnly?: boolean) => Promise<void>),
  prefs: { screener_auto_run: false },
  status: { enriched: { latest_date: '2026-11-06', earliest_date: '2026-01-01' } },
}))
vi.mock('@/lib/api', async importOriginal => {
  const original = await importOriginal<typeof import('@/lib/api')>()
  return { ...original, api: { ...original.api,
    customSignalsList: vi.fn(async () => ({ signals: [] })),
    screenerStrategies: vi.fn(), screenerCachedSummary: vi.fn(), screenerCachedResult: vi.fn(), screenerCached: vi.fn(),
    screenerRunPreset: vi.fn(), screenerRunAll: vi.fn(),
    screenerPrepare: vi.fn(async () => ({ status: 'ready', as_of: state.status.enriched.latest_date })),
    watchlistList: vi.fn(async () => ({ symbols: [] })),
    monitorRulesList: vi.fn(async () => ({ rules: [] })),
    guardianOverview: vi.fn<typeof original.api.guardianOverview>(async () => ({
      items: [], active_run: null, combinations: null,
      config: { guardian_schedule_enabled: false, guardian_watch_pct: 0.2,
        guardian_retire_pct: 0.5, guardian_k_max: 4, lab_mined_slot_limit: 10 },
    })),
    minuteRefreshStatus: vi.fn(async () => ({ enabled: false, running: false })),
  } }
})
vi.mock('@/lib/useSharedQueries', () => ({
  usePreferences: () => ({ data: state.prefs }),
  useDataStatus: () => ({ data: state.status }),
  useCapabilities: () => ({ data: { capabilities: {} } }),
  useQuoteStatus: () => ({ data: { running: false, is_trading_hours: false } }),
}))
vi.mock('@/lib/useDataVersions', () => ({ useDataVersions: () => {} }))
vi.mock('@/lib/useStrategyPool', () => ({ useStrategyPool: () => ({
  pool: state.pool,
  groups: [],
  groupNames: new Map(),
  metaMap: new Map(state.pool.map(id => [id, { group: null, archived: false, archived_at: null, added_at: '2026-01-01T00:00:00' }])),
  archivedIds: [],
  isLoading: false,
  isError: false,
  addToPool: vi.fn(), removeFromPool: vi.fn(), reorderPool: vi.fn(),
  archiveStrategy: vi.fn(), unarchiveStrategy: vi.fn(), discardRecord: vi.fn(),
  setStrategyGroup: vi.fn(), createGroup: vi.fn(), renameGroup: vi.fn(),
  reorderGroups: vi.fn(), deleteGroup: vi.fn(),
  handleStrategyDeleted: vi.fn(),
  prune: state.prune, isInPool: (id: string) => state.pool.includes(id),
}) }))
vi.mock('@/lib/useSharedMutations', () => ({ useWatchlistBatchAdd: () => ({ mutate: vi.fn(), isPending: false }) }))
vi.mock('@/lib/screener-columns', () => ({
  SCREENER_BUILTIN_COLUMNS: [], SCREENER_COLUMN_GROUPS: [],
  buildExtColumnsParam: () => '', loadScreenerColumnConfig: async () => [],
  saveScreenerColumnConfig: vi.fn(), refreshExtColumns: (columns: unknown) => columns,
}))
vi.mock('@/components/ListColumnCustomizer', () => ({ ListColumnCustomizer: () => null }))
vi.mock('@/components/screener/StrategyBuilderDialog', () => ({ StrategyBuilderDialog: (props: { onSavedId: typeof state.builderSaved }) => {
  state.builderSaved = props.onSavedId
  return null
} }))
vi.mock('@/components/StockPreviewDialog', () => ({ StockPreviewDialog: () => null }))
vi.mock('@/components/screener/ScreenerTable', () => ({
  ScreenerTable: ({ rows }: { rows: { symbol: string; close?: number; change_pct?: number }[] }) => (
    <output>{rows.map(row => `${row.symbol} ${row.close ?? ''} ${row.change_pct ?? ''}`).join(',')}</output>
  ),
}))
vi.mock('@/components/Toast', () => ({ toast: vi.fn() }))

class MockQuoteSource extends EventTarget {
  static current: MockQuoteSource

  constructor() {
    super()
    MockQuoteSource.current = this
  }

  close() {}

  emit(event: string, revision: string) {
    this.dispatchEvent(new MessageEvent(event, { data: JSON.stringify({ revision }) }))
  }
}

function QuoteStream({ enabled }: { enabled: boolean }) {
  useQuoteStream(enabled, undefined)
  return null
}

let host: HTMLDivElement
let root: Root
let client: QueryClient
const day = '2026-11-06'
const errorMessage = '策略参数已变化，请重新计算'

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  vi.useFakeTimers()
  vi.clearAllMocks()
  localStorage.clear()
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} unobserve() {} })
  vi.stubGlobal('fetch', vi.fn(() => { throw new Error('Unexpected network request in Screener test') }))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: [
    { id: 'minute', name: '分钟策略', source: 'custom', asset_types: ['stock'], timeframes: ['1m'] },
    { id: 'daily', name: '日线策略', source: 'custom', asset_types: ['stock'], timeframes: ['1d'] },
  ] } as any)
  vi.mocked(api.screenerCachedSummary).mockResolvedValue({ as_of: day, results: {
    minute: { as_of: day, total: 5 }, daily: { as_of: day, total: 1 },
  }, today_ever_counts: {}, minute_pending: [] } as any)
  vi.mocked(api.screenerCachedResult).mockResolvedValue({ result: {
    as_of: day, strategy: 'daily', total: 1, rows: [{ symbol: '000001.SZ', score: 1 }], elapsed_ms: 0,
  }, strategy_ids_by_symbol: {}, today_ever_rows: null } as any)
  vi.mocked(api.screenerRunPreset).mockRejectedValue(new Error(errorMessage))
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function tick() {
  await act(async () => { await vi.advanceTimersByTimeAsync(20) })
}

async function render(realtimeEnabled?: boolean) {
  await act(async () => root.render(
    <MemoryRouter><QueryClientProvider client={client}>
      {realtimeEnabled !== undefined && <QuoteStream enabled={realtimeEnabled} />}
      <Screener />
    </QueryClientProvider></MemoryRouter>,
  ))
  await tick()
}

it('refreshes the complete daily and minute library before adding a saved minute strategy', async () => {
  const all = (await api.screenerStrategies(undefined, 'all')).presets
  vi.mocked(api.screenerStrategies).mockImplementation(async (_asset, timeframe = '1d') => ({
    presets: timeframe === 'all' ? all : all.filter(item => item.timeframes.includes('1d')),
    load_errors: [], legacy_migration: undefined,
  }))
  await render()
  await act(async () => { await state.builderSaved!('minute', false) })
  expect(api.screenerStrategies).toHaveBeenLastCalledWith(undefined, 'all')
  expect(api.screenerRunAll).not.toHaveBeenCalled()
})

async function clickCard(name: string) {
  const button = [...host.querySelectorAll('button')].find(el => el.textContent?.includes(name))
  expect(button).toBeTruthy()
  await act(async () => button!.click())
  await tick()
}

it('clears a failed minute run when opening a counted daily card, without recalculating the cached strategy', async () => {
  await render()
  await clickCard('分钟策略')
  expect(host.textContent).toContain(errorMessage)

  await clickCard('日线策略')

  expect(api.screenerCachedResult).toHaveBeenCalledWith('daily', undefined)
  expect(host.textContent).toContain('000001.SZ')
  expect(host.textContent).not.toContain(errorMessage)
  expect(api.screenerRunPreset).toHaveBeenCalledTimes(1)
  expect(api.screenerRunAll).not.toHaveBeenCalled()
  expect(api.guardianOverview).toHaveBeenCalledTimes(1)
  expect(fetch).not.toHaveBeenCalled()
})

it('still displays a genuine error from the currently selected strategy', async () => {
  await render()
  await clickCard('分钟策略')
  expect(host.textContent).toContain(errorMessage)
  expect(api.screenerRunPreset).toHaveBeenCalledWith('minute', undefined, undefined, undefined, 'stock', '1m', true)
})

it('does not attach a late failure from the previous card to the cached strategy now being viewed', async () => {
  let rejectRun!: (error: Error) => void
  vi.mocked(api.screenerRunPreset).mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRun = reject }))
  await render()
  await clickCard('分钟策略')
  await clickCard('日线策略')

  await act(async () => rejectRun(new Error(errorMessage)))
  await tick()

  expect(host.textContent).toContain('000001.SZ')
  expect(host.textContent).not.toContain(errorMessage)
  expect(api.screenerRunPreset).toHaveBeenCalledTimes(1)
})

it.each(['single', 'all'] as const)('refreshes %s strategy prices on ordinary quote events', async (view) => {
  vi.stubGlobal('EventSource', MockQuoteSource)
  const row = { symbol: '000001.SZ', close: 10, change_pct: 0.01, score: 1 }
  const daily = { as_of: day, strategy: 'daily', total: 1, elapsed_ms: 0 }
  const result = () => ({ ...daily, rows: [{ ...row }] })
  vi.mocked(api.screenerCachedResult).mockImplementation(async () => ({
    result: result(), strategy_ids_by_symbol: {}, today_ever_rows: null, updated_at: null,
  }))
  vi.mocked(api.screenerCached).mockImplementation(async () => ({
    as_of: day, results: { daily: result() }, today_ever_matched: null, today_ever_rows: null, updated_at: null,
  }))

  await render(false)
  if (view === 'single') {
    await clickCard('日线策略')
  } else {
    const allButton = host.querySelector<HTMLButtonElement>('button[title="显示全部策略个股"]')!
    await act(async () => allButton.click())
    await tick()
  }
  expect(host.querySelector('output')?.textContent).toBe('000001.SZ 10 0.01')
  vi.mocked(api.screenerCachedSummary).mockClear()

  row.close = 11
  row.change_pct = 0.02
  await act(async () => MockQuoteSource.current.emit('quotes_updated', 'disabled'))
  await tick()
  expect(host.querySelector('output')?.textContent).toBe('000001.SZ 10 0.01')

  await render(true)
  await act(async () => MockQuoteSource.current.emit('quotes_updated', 'next'))
  await tick()
  expect(host.querySelector('output')?.textContent).toBe('000001.SZ 11 0.02')
  expect(api.screenerCachedSummary).not.toHaveBeenCalled()
  expect(api.screenerRunPreset).not.toHaveBeenCalled()
  expect(api.screenerRunAll).not.toHaveBeenCalled()

  row.close = 12
  await act(async () => {
    MockQuoteSource.current.emit('quotes_updated', 'second')
    MockQuoteSource.current.emit('strategy_results_updated', 'monitor')
  })
  await tick()
  expect(host.querySelector('output')?.textContent).toBe('000001.SZ 11 0.02')
  await act(async () => { await vi.advanceTimersByTimeAsync(6_000) })
  expect(host.querySelector('output')?.textContent).toBe('000001.SZ 12 0.02')
  expect(api.screenerCachedSummary).toHaveBeenCalledTimes(1)
})

it('分钟数据时间独立于日线，单跑结果不会被旧摘要冒充', async () => {
  vi.mocked(api.screenerRunPreset).mockResolvedValueOnce({
    as_of: '2026-11-09', minute_data_at: '2026-11-09 14:30',
    strategy: 'minute', total: 2, rows: [{ symbol: '000002.SZ' }], elapsed_ms: 2,
  })
  await render()
  await clickCard('分钟策略')
  expect(host.textContent).toContain('日线指标 ' + day)
  expect(host.textContent).toContain('分钟 K 2026-11-09 14:30')
  expect(host.textContent).toContain('结果日 2026-11-09')
  await clickCard('日线策略')
  expect(host.textContent).not.toContain('结果日 2026-11-09')
  expect(host.querySelector('output')?.textContent).toContain('000001.SZ')
})

it('切换资产后忽略上一次尚未返回的分钟结果', async () => {
  let resolve!: (result: Awaited<ReturnType<typeof api.screenerRunPreset>>) => void
  vi.mocked(api.screenerRunPreset).mockReturnValueOnce(new Promise(r => { resolve = r }))
  await render()
  await clickCard('分钟策略')
  await clickCard('ETF')
  await act(async () => resolve({
    as_of: day, strategy: 'minute', total: 1, rows: [{ symbol: '000002.SZ' }], elapsed_ms: 2,
  }))
  await tick()
  expect(host.textContent).not.toContain('000002.SZ')
  expect(host.textContent).not.toContain('日线指标 ' + day)
})

it('后台准备重试中时手动点击日线策略卡片仍发起单跑', async () => {
  vi.mocked(api.screenerCachedSummary).mockResolvedValueOnce({
    as_of: null, results: {}, today_ever_counts: {}, minute_pending: [],
  } as any)
  vi.mocked(api.screenerPrepare).mockResolvedValue({ status: 'retrying', as_of: day })
  vi.mocked(api.screenerRunPreset).mockResolvedValueOnce({
    as_of: day, strategy: 'daily', total: 1, rows: [{ symbol: '000001.SZ', score: 1 }], elapsed_ms: 1,
  })
  await render()
  await clickCard('日线策略')
  expect(api.screenerRunPreset).toHaveBeenCalledWith('daily', undefined, day, undefined, 'stock', '1d', true)
  expect(host.querySelector('output')?.textContent).toContain('000001.SZ')
})

it('支持按市场风格标签筛选并在同标签内按收益率降序排列', async () => {
  state.pool = ['s_low', 's_high', 's_bear']
  vi.mocked(api.screenerStrategies).mockResolvedValueOnce({ presets: [
    {
      id: 's_low', name: '低收益稳健', source: 'builtin', asset_types: ['stock'], timeframes: ['1d'],
      regime_label: '稳健策略',
      validation_summary: { period: '2025-11-28~2026-12-18', total_return_pct: 10.5, annual_return_pct: 9.8, max_drawdown_pct: -8.1, sharpe: 0.9, win_rate_pct: 55, n_trades: 30, active_months: 12, regime_rank: 2 },
    },
    {
      id: 's_high', name: '高收益稳健', source: 'builtin', asset_types: ['stock'], timeframes: ['1d'],
      regime_label: '稳健策略',
      validation_summary: { period: '2025-11-28~2026-12-18', total_return_pct: 38.7, annual_return_pct: 35.1, max_drawdown_pct: -18.0, sharpe: 1.25, win_rate_pct: 60, n_trades: 26, active_months: 13, regime_rank: 1 },
    },
    {
      id: 's_bear', name: '防守策略', source: 'builtin', asset_types: ['stock'], timeframes: ['1d'],
      regime_label: '熊市防守',
      validation_summary: { period: '2025-11-28~2026-12-18', total_return_pct: 4.1, annual_return_pct: 3.9, max_drawdown_pct: -22.6, sharpe: 0.32, win_rate_pct: 50, n_trades: 54, active_months: 13, regime_rank: 1 },
    },
  ] } as any)
  await render()
  const tab = [...host.querySelectorAll('[role="tab"]')].find(el => el.textContent?.includes('稳健策略')) as HTMLButtonElement
  expect(tab).toBeTruthy()
  await act(async () => { tab.click() })
  await tick()
  const text = host.textContent ?? ''
  expect(text).toContain('高收益稳健')
  expect(text).toContain('低收益稳健')
  expect(text).not.toContain('防守策略')
  expect(text.indexOf('高收益稳健')).toBeLessThan(text.indexOf('低收益稳健'))
  state.pool = ['minute', 'daily']
})
