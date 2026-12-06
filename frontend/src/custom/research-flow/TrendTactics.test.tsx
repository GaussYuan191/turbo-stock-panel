// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DipBuy from './DipBuy'
import FirstYin from './FirstYin'
import ObservationPool from './ObservationPool'
import TrendEvents from './TrendEvents'
import TrendRadar from './TrendRadar'

const mocks = vi.hoisted(() => ({
  dipBuy: vi.fn(),
  firstYin: vi.fn(),
  workbench: vi.fn(),
  trendArchive: vi.fn(),
  archiveSave: vi.fn(),
  watchlistList: vi.fn(),
  watchlistGroups: vi.fn(),
  watchlistQuotes: vi.fn(),
  watchlistAdd: vi.fn(),
  observationLabels: vi.fn(),
  observationTrends: vi.fn(),
  openStockPreview: vi.fn(),
  toast: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  api: {
    researchDipBuy: mocks.dipBuy,
    researchFirstYin: mocks.firstYin,
    researchTrendWorkbench: mocks.workbench,
    researchTrendArchive: mocks.trendArchive,
    archiveResearchTrendEvents: mocks.archiveSave,
    watchlistList: mocks.watchlistList,
    watchlistGroups: mocks.watchlistGroups,
    watchlistQuotes: mocks.watchlistQuotes,
    watchlistAdd: mocks.watchlistAdd,
    researchObservationLabels: mocks.observationLabels,
    researchObservationTrends: mocks.observationTrends,
    saveResearchObservationLabel: vi.fn(),
  },
}))
vi.mock('@/extensions/stockPreview', () => ({ openStockPreview: mocks.openStockPreview }))
vi.mock('@/components/PageHeader', () => ({ PageHeader: ({ title }: { title: string }) => <h1>{title}</h1> }))
vi.mock('@/components/Toast', () => ({ toast: mocks.toast }))
vi.mock('./SessionTools', () => ({
  SessionTools: ({ children }: { children: ReactNode }) => <div data-testid="session-tools">{children}</div>,
  actionClass: 'btn',
  inputClass: 'input',
  tableClass: 'table',
}))

let host: HTMLDivElement
let root: Root
let queryClient: QueryClient

async function waitFor(predicate: () => void) {
  await vi.waitFor(async () => {
    await act(async () => {
      await new Promise(resolve => setTimeout(resolve, 10))
    })
    predicate()
  })
}

function renderWithProviders(ui: ReactNode) {
  return act(async () => {
    root.render(
      <MemoryRouter>
        <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>
      </MemoryRouter>,
    )
  })
}

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  Object.assign(navigator, { clipboard: { writeText: vi.fn().mockResolvedValue(undefined) } })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  mocks.watchlistList.mockResolvedValue({
    symbols: [
      { symbol: '600519.SH', name: '贵州茅台', note: '', group_ids: ['g1'] },
      { symbol: '300750.SZ', name: '宁德时代', note: '', group_ids: [] },
    ],
  })
  mocks.watchlistGroups.mockResolvedValue({ groups: [{ id: 'g1', name: '主线核心', color: 'blue' }] })
  mocks.watchlistQuotes.mockResolvedValue({
    quotes: [
      { symbol: '600519.SH', price: 1500, change_pct: 0.025, asset_type: 'stock', quote_freshness: { data_date: '2026-12-04' } },
      { symbol: '300750.SZ', price: 220, change_pct: -0.015, asset_type: 'stock', quote_freshness: { data_date: '2026-12-04' } },
    ],
  })
  mocks.observationLabels.mockResolvedValue({
    items: {
      '600519.SH': { category: '核心消费', track: '高端白酒' },
    },
  })
  mocks.observationTrends.mockResolvedValue({
    items: {
      '600519.SH': { state: 'strong', score: 82, score_date: '2026-12-04', bars: 120, coverage_pct: 100, delta_5d: 4 },
      '300750.SZ': { state: 'weakening', score: 54, score_date: '2026-12-04', bars: 120, coverage_pct: 100, delta_5d: -9 },
    },
  })
  mocks.workbench.mockResolvedValue({
    as_of: '2026-12-04',
    items: [
      {
        symbol: '600519.SH',
        name: '贵州茅台',
        held: true,
        observed: true,
        category: '核心消费',
        track: '高端白酒',
        state: 'strong',
        score: 82,
        score_date: '2026-12-04',
        bars: 120,
        coverage_pct: 100,
        delta_5d: 4,
        delta_20d: 10,
        excess_20d: 0.08,
        history: [{ date: '2026-12-03', score: 78 }, { date: '2026-12-04', score: 82 }],
        dimensions: {
          ma_alignment: 100,
          above_ma60: 100,
          relative_strength: 63,
          drawdown_control: 90,
          activity: 75,
          macd_momentum: 100,
          above_ma20: 100,
        },
        metrics: {
          close: 1500,
          ma20: 1450,
          ma60: 1400,
          dist_ma20: 0.034,
          dist_ma60: 0.071,
          drawdown_20d: 0.02,
          turnover_ratio: 1.15,
        },
      },
      {
        symbol: '300750.SZ',
        name: '宁德时代',
        held: false,
        observed: true,
        category: '',
        track: '',
        state: 'broken',
        score: 38,
        score_date: '2026-12-04',
        bars: 120,
        coverage_pct: 100,
        delta_5d: -12,
        delta_20d: -15,
        excess_20d: -0.06,
        history: [{ date: '2026-12-03', score: 42 }, { date: '2026-12-04', score: 38 }],
        dimensions: {
          ma_alignment: 0,
          above_ma60: 0,
          relative_strength: 40,
          drawdown_control: 35,
          activity: 60,
          macd_momentum: 0,
          above_ma20: 0,
        },
        metrics: {
          close: 220,
          ma20: 235,
          ma60: 240,
          dist_ma20: -0.064,
          dist_ma60: -0.083,
          drawdown_20d: 0.13,
          turnover_ratio: 0.9,
        },
      },
    ],
    events: [
      {
        id: 'ev1',
        symbol: '600519.SH',
        name: '贵州茅台',
        held: true,
        date: '2026-12-04',
        rule: 'above_high20',
        trigger_price: 1480,
        threshold: 1470,
        change_since: 0.02,
        state: 'active',
        comparison_date: '2026-12-04',
      },
      {
        id: 'ev2',
        symbol: '300750.SZ',
        name: '宁德时代',
        held: false,
        date: '2026-12-03',
        rule: 'below_ma60',
        trigger_price: 225,
        threshold: 230,
        change_since: -0.03,
        state: 'active',
        comparison_date: '2026-12-04',
      },
    ],
  })
  mocks.dipBuy.mockResolvedValue({
    date: '2026-12-04',
    trading_dates: ['2026-12-03', '2026-12-04'],
    status: 'ok',
    items: [
      {
        symbol: '002230.SZ',
        name: '科大讯飞',
        close: 52.0,
        change: 0.015,
        recent_boards: 3,
        last_board_date: '2026-11-28',
        ma5: 51.8,
        ma10: 51.5,
        ma20: 50.0,
        ma30: 48.0,
        high_20d: 58.0,
        distance10: 0.0097,
        distance20: 0.04,
        vol_ratio_5d: 0.72,
        turnover_rate: 0.068,
        amount: 2.5e9,
        pullback_from_high: -0.103,
        stop_buffer_ma30: 0.0769,
        lower_shadow_ratio: 0.42,
        is_bullish_candle: true,
        ma_bullish: true,
        support_line: 'ma10',
        industry: '软件服务',
        themes: ['国产算力', 'AI应用'],
        setup_score: 84,
        score_breakdown: { volume: 21, risk_reward: 19, structure: 20, candle: 15, pedigree: 9 },
        setup_tags: ['缩量回踩', '均线多头', '收阳企稳', '长下影承接'],
      },
    ],
  })
  mocks.firstYin.mockResolvedValue({
    date: '2026-12-04',
    trading_dates: ['2026-12-02', '2026-12-03', '2026-12-04'],
    status: 'ok',
    items: [
      {
        symbol: '002460.SZ',
        name: '赣锋锂业',
        themes: ['固态电池'],
        peak_date: '2026-12-02',
        peak_boards: 4,
        peak_close: 40.0,
        divergence_date: '2026-12-03',
        confirm_line: 43.0,
        failure_line: 38.0,
        divergence_close: 39.5,
        divergence_change: -0.0125,
        amplitude: 0.125,
        yin: true,
        state: 'confirmed',
        reason: '收盘站上分歧日高点',
        result_date: '2026-12-04',
        sessions: 1,
        latest_close: 43.6,
        dist_to_confirm: -0.0138,
        dist_to_failure: 0.1284,
        repair: 1.12,
        turnover: 0.11,
        turnover_ratio: 0.78,
        volume_pattern: 'shrink',
        daily_closes: [
          { date: '2026-12-02', close: 40.0, high: 40.0, low: 38.0 },
          { date: '2026-12-03', close: 39.5, high: 43.0, low: 38.0 },
          { date: '2026-12-04', close: 43.6, high: 43.8, low: 39.8 },
        ],
      },
    ],
  })
})

afterEach(async () => {
  await act(async () => root.unmount())
  queryClient.clear()
  host.remove()
})

describe('Trend Tactics 5 workbenches', () => {
  it('renders DipBuy plan card, score breakdown and copies trading plan', async () => {
    await renderWithProviders(<DipBuy />)
    await waitFor(() => expect(host.textContent).toContain('科大讯飞'))
    expect(host.textContent).toContain('84')
    expect(host.textContent).toContain('理论盈亏比')
    expect(host.textContent).toContain('五维信号拆解')

    const copyBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.includes('复制计划'))!
    await act(async () => copyBtn.click())
    expect(navigator.clipboard.writeText).toHaveBeenCalled()
    expect(mocks.toast).toHaveBeenCalledWith('已复制交易计划，可粘贴到复盘总结', 'success')
  })

  it('renders FirstYin win-rate KPI, corridor bar and svg without text-base bug', async () => {
    await renderWithProviders(<FirstYin />)
    await waitFor(() => expect(host.textContent).toContain('赣锋锂业'))
    expect(host.textContent).toContain('本窗口首阴修复胜率')
    expect(host.textContent).toContain('100.0%')
    expect(host.textContent).toContain('缩量分歧（筹码锁定佳）')
    expect(host.querySelector('svg[aria-label="首阴修复收盘走势图"]')).not.toBeNull()
    expect(host.innerHTML).not.toContain('text-base')
  })

  it('renders TrendRadar 7-dimension breakdown card and filters risk items', async () => {
    await renderWithProviders(<TrendRadar />)
    await waitFor(() => expect(host.textContent).toContain('贵州茅台'))
    expect(host.textContent).toContain('七维趋势因子拆解')
    expect(host.textContent).toContain('均线多头排列')

    const riskFilterBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.includes('走弱或破位'))!
    await act(async () => riskFilterBtn.click())
    await waitFor(() => expect(host.textContent).toContain('宁德时代'))
  })

  it('renders TrendEvents KPI summary and toggles grouped symbol timeline view', async () => {
    await renderWithProviders(<TrendEvents />)
    await waitFor(() => expect(host.textContent).toContain('活跃 20 日突破机会'))
    const groupedBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent === '按标的聚合')!
    await act(async () => groupedBtn.click())
    expect(host.querySelectorAll('ol').length).toBe(2)
  })

  it('renders ObservationPool category strength strip and filters on click', async () => {
    await renderWithProviders(<ObservationPool />)
    await waitFor(() => expect(host.textContent).toContain('主线分类景气度总览'))
    const catBtn = [...host.querySelectorAll('button')].find(btn => btn.textContent?.includes('核心消费'))!
    await act(async () => catBtn.click())
    expect(host.querySelectorAll('tbody tr').length).toBe(1)
  })
})
