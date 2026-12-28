// @vitest-environment jsdom
// 回归: 预热/同步/修复期间 (stats_pending / indicators_ready=false) 统计为 null 是未知态,
// 不得误判"缺少指标数据"禁用运行回测按钮 (同 Dashboard 的 warmup 误判一族);
// 真实统计就绪且确无数据时仍要禁用 + 提示。
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { StrategyBacktest } from './StrategyBacktest'
import type { DataStatus, ResearchCandidate, StrategyBacktestResult, StrategyDetail } from '@/lib/api'
import { startBacktest, useBacktestTask } from '@/lib/backtestTask'
import { storage } from '@/lib/storage'
import { QK } from '@/lib/queryKeys'
import { PRO_DYNAMIC_PRICE_PROVIDER } from '@/lib/engineJobTypes'

vi.mock('@/lib/api', () => ({
  api: {
  dataStatus: vi.fn(),
  enginePriceViews: vi.fn(),
  dataIntegrity: vi.fn(async () => ({ report: null, blocking_assets: [], data_revisions: {} })),
  screenerStrategies: vi.fn(async () => ({ presets: [] })),
  strategyGet: vi.fn(async () => ({})),
  watchlistList: vi.fn(async () => ({ items: [] })),
  watchlistGroups: vi.fn(async () => ({ groups: [] })),
  positionPolicyList: vi.fn(async () => ({ policies: [] })),
  factorColumns: vi.fn(async () => ({ columns: [] })),
  factorLibrary: vi.fn(async () => ({ factors: [] })),
  instrumentSearch: vi.fn(async () => ({ results: [] })),
  customSignalsList: vi.fn(async () => ({ signals: [] })),
  customSignalsOptions: vi.fn(async () => ({ fields: [], operators: [] })),
  extDataList: vi.fn(async () => ({ items: [] })),
  capabilities: vi.fn(async () => ({ capabilities: {} })),
  settings: vi.fn(async () => ({ onboarding_completed: true, mode: 'api_key', has_tickflow_key: true })),
  preferences: vi.fn(async () => ({})),
  dataSources: vi.fn(async () => []),
  regimeRecompute: vi.fn(async () => ({ ok: true, computed: 0 })),
  syncIndexDaily: vi.fn(async () => ({ status: 'ok', index_count: 1, rows_written: 1445 })),
  strategySaveConfig: vi.fn(async () => ({ ok: true })),
  researchCandidateCreate: vi.fn(async () => ({})),
  },
  REGIME_STATE_LABELS: { strong: '强势' } as Record<string, string>,
  REGIME_STATE_COLORS: {} as Record<string, string>,
}))
vi.mock('@/lib/backtestTask', () => ({
  startBacktest: vi.fn(),
  stopBacktest: vi.fn(async () => {}),
  tryReconnect: vi.fn(() => false),
  clearBacktest: vi.fn(),
  useBacktestTask: vi.fn(),
}))
vi.mock('./charts/StrategyNavChart', () => ({
  StrategyNavChart: () => <div data-testid="nav-chart" />,
}))

let host: HTMLDivElement
let root: Root
let client: QueryClient

beforeEach(async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  sessionStorage.clear()
  localStorage.clear()
  const { api } = await import('@/lib/api')
  vi.mocked(api.enginePriceViews).mockResolvedValue([])
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: [], load_errors: [], legacy_migration: undefined })
  vi.mocked(useBacktestTask).mockReturnValue(null)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})

afterEach(async () => {
  await act(async () => root.unmount())
  client.clear()
  host.remove()
  vi.restoreAllMocks()
})

const busy = {
  indicators_ready: false, stats_pending: true,
  daily: null, enriched: null, etf_enriched: null,
} as unknown as DataStatus
const readyNoData = {
  indicators_ready: true, stats_pending: false,
  daily: null, enriched: null, etf_enriched: null,
} as unknown as DataStatus

async function renderPage(candidate?: ResearchCandidate) {
  const errors: unknown[] = []
  const spy = vi.spyOn(console, 'error').mockImplementation((...args) => { errors.push(args) })
  await act(async () => root.render(
    <MemoryRouter><QueryClientProvider client={client}><StrategyBacktest loadCandidate={candidate} /></QueryClientProvider></MemoryRouter>,
  ))
  await act(async () => { await new Promise(r => setTimeout(r, 80)) })
  spy.mockRestore()
  return errors
}

function runButton(): HTMLButtonElement | undefined {
  return [...host.querySelectorAll('button')].find(b => b.textContent?.includes('运行回测'))
}

it('叠加条件为空时隐藏回测过滤摘要', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(useBacktestTask).mockReturnValue({
    id: 1, isPending: false, progress: null, error: null, reconnecting: false,
    result: {
      run_id: 'empty-overlay',
      config: { overrides: { overlay_filter: [] } },
      strategy_info: { id: 'grouped', name: '观察组策略' } as StrategyBacktestResult['strategy_info'],
      stats: {}, equity_curve: [], drawdown_curve: [], trades: [], per_symbol_stats: [],
      elapsed_ms: 1, error: null,
    },
  })
  await renderPage()
  const filter = [...host.querySelectorAll('button')]
    .find(button => button.textContent?.startsWith('回测过滤'))!.parentElement!
  const unlabelledText = [...filter.childNodes]
    .filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent?.trim())
  expect(unlabelledText).not.toContain('0')
  expect(filter.textContent).not.toContain('本次回测过滤')
})

it('预热/同步期间统计为 null: 不提示缺数据, 回测按钮可用', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)

  const errors = await renderPage()
  // 核心误判: busy 未知态不得显示"缺少指标数据"横幅 (backtestDataUnavailable=false,
  // 按钮的 disabled 另受"未选策略"影响, 不在此断言)
  expect(host.textContent).not.toContain('缺少股票指标数据')
  // 渲染期 TypeError 防线 (与数据页崩溃修复同族守护)
  expect(errors.some(e => String(e).includes('TypeError'))).toBe(false)
})

it('真实统计就绪且确无数据: 提示缺数据并禁用回测', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(readyNoData)

  await renderPage()
  expect(host.textContent).toContain('缺少股票指标数据')
  expect(runButton()!.disabled).toBe(true)
})

const libraryStrategies = [
  { id: 'grouped', name: '观察组策略', source: 'custom', library: { group: 'g', group_name: '观察组', archived: false } },
  { id: 'ungrouped', name: '未分组策略', source: 'custom' },
  { id: 'archived', name: '归档策略', source: 'ai', library: { group: 'g', group_name: '观察组', archived: true } },
] as unknown as StrategyDetail[]

it('历史回测详情复测时采用单项风格环境和后复权，不被策略默认环境覆盖', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
    backtest_regime_states: ['weak'],
  } as StrategyDetail)
  const config = { strategy_id: 'grouped', price_basis: 'hfq', regime_filter: { states: ['strong', 'lean_strong'] } }
  await renderPage({
    id: 'grouped', name: '观察组策略', kind: 'strategy', source_id: 'grouped', config,
    metrics: {}, data_as_of: null, status: 'pending', created_at: '', updated_at: '',
  })
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining(config))
})

it('选择原策略时使用其市场默认值，切换到无过滤策略时清除默认值', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockImplementation(async id => ({
    ...libraryStrategies.find(s => s.id === id), params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
    backtest_regime_states: id === 'grouped' ? ['strong', 'lean_strong'] : null,
  } as StrategyDetail))
  await renderPage()
  for (const strategy of libraryStrategies.slice(0, 2)) {
    const button = [...host.querySelectorAll('button')].find(b => b.textContent?.includes(strategy.name))!
    await act(async () => button.click())
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 50)) })
    await act(async () => runButton()!.click())
    expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining({
      strategy_id: strategy.id,
      regime_filter: strategy.id === 'grouped' ? { states: ['strong', 'lean_strong'] } : null,
    }))
  }
})

it('回测过滤可从模拟模式下方直接配置', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  storage.strategyBacktestLast.set({ selectedStrategy: 'grouped' } as Parameters<typeof storage.strategyBacktestLast.set>[0])
  await renderPage()

  const buttons = () => [...host.querySelectorAll<HTMLButtonElement>('button')]
  const trigger = buttons().find(button => button.textContent?.startsWith('回测过滤'))!
  const mode = buttons().find(button => button.textContent === '仓位模拟')!
  expect(mode.closest('section')?.contains(trigger)).toBe(true)
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
  await act(async () => trigger.click())
  expect(trigger.getAttribute('aria-expanded')).toBe('true')
  expect(host.querySelector('[role="dialog"]')).toBeNull()

  const source = [...host.querySelectorAll<HTMLSelectElement>('select')]
    .find(control => control.labels?.[0]?.textContent?.includes('市场来源'))!
  await act(async () => {
    source.value = 'builtin'
    source.dispatchEvent(new Event('change', { bubbles: true }))
  })
  await act(async () => buttons().find(button => button.textContent === '强势')!.click())
  await act(async () => trigger.click())
  expect(trigger.textContent).toContain('内置市场环境')
  expect(trigger.getAttribute('aria-expanded')).toBe('false')

  await act(async () => buttons().find(button => button.textContent?.startsWith('回测配置'))!.click())
  const settings = host.querySelector('[role="dialog"]')!
  expect(settings.querySelector('nav')?.textContent).not.toContain('回测过滤')
  await act(async () => host.querySelector<HTMLButtonElement>('[aria-label="关闭回测配置"]')!.click())
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining({ regime_filter: { states: ['strong'] } }))
})

it('策略回测隐藏新选择中的归档策略并支持自定义分组', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  await renderPage()
  expect(host.textContent).toContain('观察组策略')
  expect(host.textContent).toContain('未分组策略')
  expect(host.textContent).not.toContain('归档策略')
  const filter = host.querySelector<HTMLSelectElement>('select[aria-label="策略分组"]')!
  await act(async () => { filter.value = 'g'; filter.dispatchEvent(new Event('change', { bubbles: true })) })
  expect(host.textContent).not.toContain('未分组策略')
  expect(host.textContent).toContain('观察组策略')
})

it('已保存的归档策略仍能载入, 恢复后缓存刷新可重新选择', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[2], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  storage.strategyBacktestLast.set({ selectedStrategy: 'archived' } as Parameters<typeof storage.strategyBacktestLast.set>[0])
  await renderPage()
  expect(host.textContent).toContain('归档策略（已归档）')
  expect(api.strategyGet).toHaveBeenCalledWith('archived')
  await act(async () => client.setQueryData(QK.screenerStrategies('stock', 'all'), {
    presets: libraryStrategies.map(item => item.id === 'archived' ? { ...item, library: { ...item.library, archived: false } } : item),
  }))
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
  expect(host.textContent).not.toContain('归档策略（已归档）')
})


it('普通回测默认前复权，可直接选择后复权运行', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  storage.strategyBacktestLast.set({ selectedStrategy: 'grouped' } as Parameters<typeof storage.strategyBacktestLast.set>[0])
  await renderPage()
  const select = [...host.querySelectorAll<HTMLSelectElement>('select')]
    .find(control => control.closest('label')?.textContent?.includes('复权方式'))!
  expect([...select.options].map(option => option.textContent)).toEqual(['前复权', '后复权'])
  expect(select.value).toBe('qfq')
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining({ price_basis: 'qfq' }))

  await act(async () => { select.value = 'hfq'; select.dispatchEvent(new Event('change', { bubbles: true })) })
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining({ price_basis: 'hfq' }))
})

it('runs authorized dynamic adjustment in the existing strategy form', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  vi.mocked(startBacktest).mockClear()
  storage.strategyBacktestLast.set({ selectedStrategy: 'grouped', symbols: '600000.SH',
    start: '2024-01-02', end: '2024-01-12' } as Parameters<typeof storage.strategyBacktestLast.set>[0])
  vi.mocked(api.enginePriceViews).mockResolvedValue([
    { provider_id: PRO_DYNAMIC_PRICE_PROVIDER, mode: 'extension', state: 'needs_license' },
  ])
  const priceControl = () => [...host.querySelectorAll<HTMLSelectElement>('select')]
    .find(control => control.closest('label')?.textContent?.includes('复权方式'))!
  const changePrice = (value: string) => act(async () => {
    priceControl().value = value
    priceControl().dispatchEvent(new Event('change', { bubbles: true }))
  })
  await renderPage()
  expect([...priceControl().options].map(option => option.value)).toEqual(['qfq', 'hfq'])
  await act(async () => {
    client.setQueryData(QK.enginePriceViews, [
      { provider_id: PRO_DYNAMIC_PRICE_PROVIDER, mode: 'extension', state: 'available', ordinary_backtest: false },
    ])
    await new Promise(resolve => setTimeout(resolve, 0))
  })
  expect([...priceControl().options].map(option => option.value)).toEqual(['qfq', 'hfq'])
  await act(async () => {
    client.setQueryData(QK.enginePriceViews, [
      { provider_id: PRO_DYNAMIC_PRICE_PROVIDER, mode: 'extension', state: 'available', ordinary_backtest: true },
    ])
    await new Promise(resolve => setTimeout(resolve, 0))
  })
  expect([...priceControl().options].map(option => option.value)).toEqual(['qfq', 'hfq', 'dynamic'])
  await changePrice('dynamic')
  expect(host.textContent).toContain('按原始日 K 撮合')
  expect(host.textContent).not.toContain('选择回测归档')
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    strategy_id: 'grouped', price_basis: 'dynamic', symbols: ['600000.SH'],
    start: '2024-01-02', end: '2024-01-12', minute_fill: false,
  }))
  await changePrice('hfq')
  expect(runButton()).toBeDefined()
})

it('默认显示可编辑的「初始」快捷区间（2021-01-04）并支持修改与持久化', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  localStorage.clear()
  await renderPage()

  const initialBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.trim() === '初始')
  expect(initialBtn).toBeTruthy()
  await act(async () => { initialBtn!.click() })
  expect(host.textContent).toContain('初始 (2021-01-04)')

  const settingsBtn = host.querySelector('button[aria-label="设置快捷区间"]') as HTMLButtonElement
  expect(settingsBtn).toBeTruthy()
  await act(async () => { settingsBtn.click() })
  const dateInput = host.querySelector('input[aria-label="初始起始日期"]') as HTMLInputElement
  expect(dateInput).toBeTruthy()
  expect(dateInput.value).toBe('2021-01-04')

  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    setter.call(dateInput, '2022-01-04')
    dateInput.dispatchEvent(new Event('change', { bubbles: true }))
  })
  expect(storage.backtestInitialDate.get('')).toBe('2022-01-04')
  await act(async () => { initialBtn!.click() })
  expect(host.textContent).toContain('初始 (2022-01-04)')
})

it('基准上证指数覆盖不足时提示未全覆盖并支持一键同步重跑', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  vi.mocked(useBacktestTask).mockReturnValue({
    id: 1,
    reconnecting: false,
    isPending: false,
    progress: null,
    error: null,
    result: {
      run_id: 'bm-gap-1',
      config: { start: '2021-01-04', end: '2026-12-18', price_basis: 'qfq' },
      stats: { total_return: 0.25 },
      equity_curve: [
        { date: '2021-01-04', value: 1_000_000 },
        { date: '2026-12-18', value: 1_250_000 },
      ],
      drawdown_curve: [
        { date: '2021-01-04', value: 0 },
        { date: '2026-12-18', value: -0.05 },
      ],
      benchmark_curve: [
        { date: '2025-11-28', value: 3880, close: 3880 },
        { date: '2026-12-18', value: 3620, close: 3620 },
      ],
      trades: [],
      per_symbol_stats: [],
      strategy_info: { id: 'grouped', name: '观察组策略' } as StrategyBacktestResult['strategy_info'],
      elapsed_ms: 100,
      error: null,
    } as StrategyBacktestResult,
  })
  await renderPage()

  expect(host.textContent).toContain('同期上证指数未同步完整')
  expect(host.textContent).toContain('2025-11-28 ~ 2026-12-18')
  expect(host.textContent).toContain('未全覆盖')

  const syncBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.includes('同步上证指数并重跑'))
  expect(syncBtn).toBeTruthy()
  await act(async () => { syncBtn!.click() })
  expect(api.syncIndexDaily).toHaveBeenCalledWith(expect.any(Number), ['000001.SH'])
})

it('策略分析展示汇总条、交易时段与年份分布，并支持筛选、展开和排序', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockResolvedValue({
    ...libraryStrategies[0], params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    scoring_directions: {}, entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail)
  vi.mocked(useBacktestTask).mockReturnValue({
    id: 2,
    reconnecting: false,
    isPending: false,
    progress: null,
    error: null,
    result: {
      run_id: 'picks-1',
      config: { start: '2021-01-04', end: '2026-12-18', price_basis: 'qfq' },
      stats: { total_return: 0.18 },
      equity_curve: [],
      drawdown_curve: [],
      benchmark_curve: [],
      trades: [
        { symbol: '600519.SH', name: '贵州茅台', entry_date: '2021-03-01', exit_date: '2021-03-10', entry_price: 2000, exit_price: 2100, pnl_pct: 0.05, pnl_amount: 10000, duration: 9, exit_reason: 'take_profit' },
        { symbol: '600519.SH', name: '贵州茅台', entry_date: '2022-05-05', exit_date: '2022-05-20', entry_price: 1800, exit_price: 1980, pnl_pct: 0.10, pnl_amount: 20000, duration: 15, exit_reason: 'take_profit' },
        { symbol: '600519.SH', name: '贵州茅台', entry_date: '2024-02-19', exit_date: '2024-03-01', entry_price: 1700, exit_price: 1870, pnl_pct: 0.10, pnl_amount: 15000, duration: 11, exit_reason: 'signal' },
        { symbol: '000001.SZ', name: '平安银行', entry_date: '2023-06-01', exit_date: '2023-06-12', entry_price: 12, exit_price: 11.4, pnl_pct: -0.05, pnl_amount: -5000, duration: 11, exit_reason: 'stop_loss' },
      ],
      per_symbol_stats: [
        { symbol: '000001.SZ', n_trades: 1, total_return: -0.05, win_rate: 0, best: -0.05, worst: -0.05 },
        { symbol: '600519.SH', n_trades: 3, total_return: 0.25, win_rate: 1, best: 0.10, worst: 0.05 },
      ],
      strategy_info: { id: 'grouped', name: '观察组策略' } as StrategyBacktestResult['strategy_info'],
      elapsed_ms: 100,
      error: null,
    } as StrategyBacktestResult,
  })
  await renderPage()

  const picksTab = [...host.querySelectorAll('button')].find(btn => btn.textContent?.includes('策略分析 (2)'))
  expect(picksTab).toBeTruthy()
  await act(async () => { picksTab!.click() })

  expect(host.textContent).toContain('交易跨度 2021-03-01 ~ 2024-03-01')
  expect(host.textContent).toContain('盈利 1 / 亏损 1')
  expect(host.textContent).toContain('2021-03-01 ~ 2024-03-01')
  expect(host.textContent).toContain('2021×1')

  // 默认按总收益降序: 贵州茅台在前
  const bodyRows = () => [...host.querySelectorAll('tbody tr')]
  expect(bodyRows()[0].textContent).toContain('贵州茅台')
  expect(bodyRows()[1].textContent).toContain('平安银行')

  // 切换总收益升序: 平安银行在前
  const retHeaderBtn = [...host.querySelectorAll<HTMLButtonElement>('thead th button')].find(btn => btn.textContent?.includes('总收益'))
  await act(async () => { retHeaderBtn!.click() })
  expect(retHeaderBtn!.closest('th')?.getAttribute('aria-sort')).toBe('ascending')
  expect(bodyRows()[0].textContent).toContain('平安银行')

  // 按交易时段升序: 贵州茅台(2021)在前
  const periodHeaderBtn = [...host.querySelectorAll<HTMLButtonElement>('thead th button')].find(btn => btn.textContent?.includes('交易时段'))
  await act(async () => { periodHeaderBtn!.click() })
  expect(periodHeaderBtn!.closest('th')?.getAttribute('aria-sort')).toBe('ascending')
  expect(bodyRows()[0].textContent).toContain('贵州茅台')

  // 展开明细: 显示 3 笔交易窗口
  const detailBtn = [...host.querySelectorAll<HTMLButtonElement>('tbody button')].find(btn => btn.textContent?.includes('明细'))
  expect(detailBtn).toBeTruthy()
  await act(async () => { detailBtn!.click() })
  expect(host.textContent).toContain('2022-05-05 ~ 2022-05-20')

  // 筛选亏损
  const lossFilterBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.trim() === '亏损 (1)')
  await act(async () => { lossFilterBtn!.click() })
  expect(host.querySelectorAll('tbody tr').length).toBe(1)
  expect(host.querySelector('tbody')?.textContent).toContain('平安银行')
})

it('策略列表同步显示市场风格标签，支持按风格筛选并按收益率降序排列', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  const taggedStrategies = [
    {
      id: 'steady_low', name: '稳健低收益', description: '', source: 'builtin', timeframes: ['1d'],
      regime_label: '稳健策略',
      validation_summary: {
        period: '2021-01-04~2026-12-18', total_return_pct: 35.2, annual_return_pct: 5.2,
        max_drawdown_pct: -20.1, sharpe: 0.43, win_rate_pct: 43.0, n_trades: 683, regime_rank: 2,
      },
    },
    {
      id: 'steady_high', name: '稳健高收益', description: '', source: 'builtin', timeframes: ['1d'],
      regime_label: '稳健策略',
      validation_summary: {
        period: '2021-01-04~2026-12-18', total_return_pct: 140.04, annual_return_pct: 16.0,
        max_drawdown_pct: -27.4, sharpe: 0.96, win_rate_pct: 44.7, n_trades: 742, regime_rank: 1,
      },
    },
    {
      id: 'bull_one', name: '牛市示例', description: '', source: 'builtin', timeframes: ['1d'],
      regime_label: '牛市进攻',
      validation_summary: {
        period: '2021-01-04~2026-12-18', total_return_pct: 53.39, annual_return_pct: 7.5,
        max_drawdown_pct: -43.8, sharpe: 0.41, win_rate_pct: 35.2, n_trades: 614, regime_rank: 1,
      },
    },
  ]
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: taggedStrategies as unknown as StrategyDetail[], load_errors: [], legacy_migration: undefined })
  await renderPage()

  const tablist = host.querySelector('[role="tablist"][aria-label="市场风格筛选"]')
  expect(tablist).not.toBeNull()
  expect(host.textContent).toContain('稳健')
  expect(host.textContent).toContain('牛市')

  const steadyTab = [...tablist!.querySelectorAll<HTMLButtonElement>('button')].find(btn => btn.textContent?.includes('稳健策略'))!
  await act(async () => { steadyTab.click() })
  expect(steadyTab.getAttribute('aria-selected')).toBe('true')

  const pickerButtons = [...steadyTab.closest('.overflow-hidden')!.querySelectorAll<HTMLButtonElement>('.flex-wrap button')]
    .filter(btn => btn.getAttribute('role') !== 'tab')
  expect(pickerButtons.map(btn => btn.textContent)).toEqual([
    expect.stringContaining('稳健高收益'),
    expect.stringContaining('稳健低收益'),
  ])
  expect(pickerButtons[0].getAttribute('title')).toContain('稳健策略 #1')
  expect(pickerButtons[0].getAttribute('title')).toContain('+140.04%')
})

it('新回测用次开；切换策略或新任务失败时绝不显示旧收益、run_id 或导出', async () => {
  const { api } = await import('@/lib/api')
  vi.mocked(api.dataStatus).mockResolvedValue(busy)
  vi.mocked(api.screenerStrategies).mockResolvedValue({ presets: libraryStrategies, load_errors: [], legacy_migration: undefined })
  vi.mocked(api.strategyGet).mockImplementation(async id => ({
    ...libraryStrategies.find(s => s.id === id), params: [], params_defaults: {}, basic_filter: {}, scoring: {},
    entry_signals: [], exit_signals: [], asset_types: ['stock'], timeframes: ['1d'],
  } as StrategyDetail))
  await renderPage()
  const select = async (name: string) => {
    const button = [...host.querySelectorAll('button')].find(b => b.textContent?.includes(name))!
    await act(async () => button.click())
    await act(async () => { await new Promise(r => setTimeout(r, 75)) })
  }
  await select('观察组策略')
  await act(async () => runButton()!.click())
  expect(startBacktest).toHaveBeenLastCalledWith(expect.objectContaining({ entry_fill: 'open_t+1', exit_fill: 'open_t+1' }))
  const task = {
    id: 42, isPending: false, reconnecting: false, progress: null, error: null,
    result: { config: { strategy_id: 'grouped', start: '2025-01-01', end: '2025-02-01' }, run_id: 'first-only-evidence',
      strategy_info: { id: 'grouped', name: '观察组策略', description: '', entry_signals: [], exit_signals: [], stop_loss: null, take_profit: null, trailing_stop: null, trailing_take_profit_activate: null, trailing_take_profit_drawdown: null, score_min: null, score_max: null, max_hold_days: null, source: 'builtin' }, stats: { total_return: .2717 },
      trades: [], per_symbol_stats: [], equity_curve: [], drawdown_curve: [], elapsed_ms: 1, error: null } as StrategyBacktestResult,
  }
  vi.mocked(useBacktestTask).mockReturnValue(task)
  await renderPage()
  expect(host.textContent).toContain('27.17%')
  await select('未分组策略')
  expect(host.textContent).not.toContain('27.17%')
  await act(async () => runButton()!.click())
  vi.mocked(useBacktestTask).mockReturnValue({ ...task, id: 43, result: null, error: '缺少财务数据' })
  await renderPage()
  expect(host.textContent).toContain('缺少财务数据')
  expect(host.textContent).not.toContain('27.17%')
  expect(host.textContent).not.toContain('first-only-evidence')
})
