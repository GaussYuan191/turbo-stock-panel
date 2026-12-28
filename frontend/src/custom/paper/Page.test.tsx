// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, type PaperCompareResponse } from '@/lib/api'
import { Paper } from './Page'
import { SettingsAboutPanel } from '@/pages/settings/About'

const mockCompareResponse: PaperCompareResponse = {
  accounts: [
    {
      account: 'strat_aaa111',
      name: '布林突破',
      strategy_id: 'boll_breakout',
      status: 'active',
      initial_cash: 1_000_000,
      fees: { commission_pct: 0.00025, stamp_tax_pct: 0.001, slippage_bps: 5 },
      total: 1_050_000,
      cash: 850_000,
      market_value: 200_000,
      total_pnl: 50_000,
      pnl_pct: 5.0,
      rounds: 2,
      win_rate: 100,
      profit_loss_ratio: 2.5,
      avg_holding_days: 4,
      realized_pnl: 30_000,
      max_drawdown: 1.2,
      nav: [],
      holdings_count: 1,
      last_nav_date: '2026-12-26',
      day_change_pct: 1.2,
      auto_rules: [
        { name: '策略·布林突破', match_kind: 'strategy', match_id: 'boll_breakout', side: 'auto', enabled: true },
      ],
      auto_enabled: 1,
      order_type: 'market',
      sync_state: {
        last_run_date: '2026-12-26',
        last_signal_count: 3,
        last_buy_count: 2,
        last_sell_count: 0,
      },
    },
    {
      account: 'strat_bbb222',
      name: '趋势突破',
      strategy_id: 'trend_breakout',
      status: 'active',
      initial_cash: 1_000_000,
      fees: { commission_pct: 0.00025, stamp_tax_pct: 0.001, slippage_bps: 5 },
      total: 1_000_000,
      cash: 1_000_000,
      market_value: 0,
      total_pnl: 0,
      pnl_pct: 0,
      rounds: 0,
      win_rate: 0,
      profit_loss_ratio: null,
      avg_holding_days: 0,
      realized_pnl: 0,
      max_drawdown: null,
      nav: [],
      holdings_count: 0,
      last_nav_date: null,
      day_change_pct: null,
      auto_rules: [
        { name: '策略·趋势突破', match_kind: 'strategy', match_id: 'trend_breakout', side: 'auto', enabled: true },
      ],
      auto_enabled: 1,
      order_type: 'next_open',
      sync_state: {
        last_run_date: '2026-12-26',
        last_signal_count: 0,
        last_buy_count: 0,
        last_sell_count: 0,
      },
    },
  ],
  missing_strategies: [{ id: 'oversold_bounce', name: '超跌反弹' }],
}

vi.mock('@/lib/useSharedQueries', () => ({
  useQuoteStatus: () => ({ data: { is_trading_hours: false, mode: 'ok' } }),
  useVersion: () => ({ data: { version: '0.7.3' } }),
}))

vi.mock('@/lib/updateCheck', () => ({
  useUpdateCheck: () => ({ status: 'idle', info: null, check: vi.fn() }),
}))

vi.mock('./executionClient', () => ({
  executionListKey: ['paper-execution', 'list'],
  executionKey: (account: string) => ['custom', 'paper-execution', 'state', account],
  executionApi: {
    list: vi.fn(async () => ({ bindings: [] })),
    state: vi.fn(async () => ({ binding: null })),
  },
}))

async function flush() {
  await act(async () => {
    await new Promise(resolve => setTimeout(resolve, 0))
  })
}

function setNativeValue(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  setter?.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

describe('Paper page & About copyright', () => {
  let host: HTMLDivElement
  let root: Root
  let qc: QueryClient

  beforeEach(() => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    localStorage.clear()
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    qc = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    vi.spyOn(api, 'paperCompare').mockResolvedValue(mockCompareResponse)
    vi.spyOn(api, 'guardianOverview').mockResolvedValue({ items: [] } as never)
    vi.spyOn(api, 'paperSyncStrategies').mockResolvedValue({
      created: [{ account: 'strat_ccc333', strategy_id: 'oversold_bounce', name: '超跌反弹', rule_id: 'r1' }],
      missing_strategies: [],
    })
    vi.spyOn(api, 'paperRunStrategies').mockResolvedValue({
      trade_date: '2026-12-26',
      mode: 'close',
      evaluated: 2,
      buys: 2,
      sells: 0,
      pending: 0,
      accounts: [],
    })
  })

  afterEach(async () => {
    await act(async () => root.unmount())
    host.remove()
    qc.clear()
    vi.restoreAllMocks()
  })

  it('renders full-screen table layout without auto-sort arrows on rank column and shows clean strategy ids', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Paper />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })
    await flush()
    await flush()

    const rootEl = host.firstElementChild as HTMLElement
    expect(rootEl.className).toContain('h-full')

    const scrollWrap = host.querySelector('.table-scroll') as HTMLElement
    expect(scrollWrap).not.toBeNull()
    expect(scrollWrap.className).toContain('!max-h-none')
    expect(scrollWrap.className).toContain('flex-1')

    const rankTh = host.querySelector('thead th')
    expect(rankTh?.textContent?.trim()).toBe('#')
    expect(rankTh?.querySelector('svg')).toBeNull()

    const rows = [...host.querySelectorAll('tbody tr')]
    expect(rows.length).toBe(2)
    expect(rows[0].textContent).toContain('boll_breakout')
    expect(rows[0].textContent).toContain('跟单·当日')
    expect(rows[0].textContent).toContain('12-26 买2')
    expect(rows[0].textContent).not.toContain('策略·布林突破')
    expect(rows[1].textContent).toContain('trend_breakout')
    expect(rows[1].textContent).toContain('12-26 无信号')

    // 未成交回合账户胜率与已实现盈亏显示 — 而非误导性的 0.0% / +0
    const trendCells = [...rows[1].querySelectorAll('td')]
    expect(trendCells[5].textContent?.trim()).toBe('—')
    expect(trendCells[7].textContent?.trim()).toBe('—')
  })

  it('filters accounts via search and pills, and triggers sync strategies with defaults', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Paper />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })
    await flush()
    await flush()

    const buttons = [...host.querySelectorAll('button')]
    const heldBtn = buttons.find(b => b.textContent?.trim() === '有持仓')!
    await act(async () => heldBtn.click())
    expect(host.querySelectorAll('tbody tr').length).toBe(1)
    expect(host.querySelector('tbody tr')?.textContent).toContain('布林突破')

    const allBtn = [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === '全部')!
    await act(async () => allBtn.click())
    expect(host.querySelectorAll('tbody tr').length).toBe(2)

    const searchInput = host.querySelector('input[placeholder="搜索账户或策略…"]') as HTMLInputElement
    await act(async () => setNativeValue(searchInput, 'trend_breakout'))
    expect(host.querySelectorAll('tbody tr').length).toBe(1)
    expect(host.querySelector('tbody tr')?.textContent).toContain('趋势突破')

    const syncBtn = [...host.querySelectorAll('button')].find(b => b.textContent?.includes('同步策略账户 (+1)'))!
    await act(async () => syncBtn.click())
    await flush()
    expect(api.paperSyncStrategies).toHaveBeenCalledWith({
      initial_cash: 1_000_000,
      commission_pct: 0.00025,
      stamp_tax_pct: 0.001,
      slippage_bps: 5,
      max_positions: 5,
      entry_fill: 'open_t+1',
      exit_fill: 'open_t+1',
      position_sizing: 'equal',
      max_exposure_pct: 1,
    })
  })

  it('edits strategy account max_positions, entry_fill, and exit_fill in place', async () => {
    vi.spyOn(api, 'paperOverview').mockResolvedValue({
      initialized: true,
      account_id: 'strat_aaa111',
      status: 'active',
      cash: 850_000,
      market_value: 200_000,
      total: 1_050_000,
      total_pnl: 50_000,
      initial_cash: 1_000_000,
      holdings: [],
      fees: { commission_pct: 0.00025, stamp_tax_pct: 0.001, slippage_bps: 5 },
      sync_state: { last_run_date: '2026-12-26', last_signal_count: 3, last_buy_count: 2, last_sell_count: 0 },
    })
    vi.spyOn(api, 'paperOrders').mockResolvedValue({ orders: [] })
    vi.spyOn(api, 'paperTrades').mockResolvedValue({ fills: [] })
    vi.spyOn(api, 'paperNav').mockResolvedValue({ nav: [] })
    vi.spyOn(api, 'paperStats').mockResolvedValue({ rounds: 0, win_rate: 0, profit_loss_ratio: null, avg_holding_days: 0, realized_pnl: 0, max_drawdown: 0 })
    vi.spyOn(api, 'paperRounds').mockResolvedValue({ rounds: [] })
    vi.spyOn(api, 'paperAutoRules').mockResolvedValue({
      rules: [{
        id: 'arule_1',
        name: '策略·布林突破',
        match_kind: 'strategy',
        match_id: 'boll_breakout',
        side: 'auto',
        size_mode: 'pct_equity',
        size_value: 20,
        position_sizing: 'equal',
        max_exposure_pct: 1,
        order_type: 'next_open',
        entry_fill: 'open_t+1',
        exit_fill: 'open_t+1',
        cooldown_days: 5,
        max_positions: 5,
        match_regime_label: false,
        regime_filter: null,
        enabled: true,
        created_at: '2026-12-28T00:00:00+08:00',
      }],
    })
    const updateSpy = vi.spyOn(api, 'paperAutoRuleUpdate').mockResolvedValue({
      rule: {
        id: 'arule_1',
        name: '策略·布林突破',
        match_kind: 'strategy',
        match_id: 'boll_breakout',
        side: 'auto',
        size_mode: 'pct_equity',
        size_value: 20,
        position_sizing: 'equal',
        max_exposure_pct: 1,
        order_type: 'close',
        entry_fill: 'close_t',
        exit_fill: 'open_t+1',
        cooldown_days: 5,
        max_positions: 3,
        match_regime_label: false,
        regime_filter: null,
        enabled: true,
        created_at: '2026-12-28T00:00:00+08:00',
      },
    })

    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Paper />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })
    await flush()
    await flush()

    const firstRow = host.querySelector('tbody tr') as HTMLElement
    await act(async () => firstRow.click())
    await flush()
    await flush()

    const maxPosInput = host.querySelector('input[aria-label="最大持仓"]') as HTMLInputElement
    const entrySelect = host.querySelector('select[aria-label="买入成交"]') as HTMLSelectElement
    expect(maxPosInput.value).toBe('5')

    await act(async () => {
      setNativeValue(maxPosInput, '3')
      entrySelect.value = 'close_t'
      entrySelect.dispatchEvent(new Event('change', { bubbles: true }))
    })
    const saveBtn = [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === '保存配置')!
    await act(async () => saveBtn.click())
    await flush()

    expect(updateSpy).toHaveBeenCalledWith(
      'arule_1',
      expect.objectContaining({
        max_positions: 3,
        entry_fill: 'close_t',
        exit_fill: 'open_t+1',
      }),
      'strat_aaa111',
    )
  })

  it('runs strategy tracking and upgrades legacy next_open accounts', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Paper />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })
    await flush()
    await flush()

    const runBtn = [...host.querySelectorAll('button')].find(b => b.textContent?.includes('执行策略跟单'))!
    await act(async () => runBtn.click())
    await flush()
    expect(api.paperRunStrategies).toHaveBeenCalledWith({ force: true })
    expect(host.textContent).toContain('已完成 2026-12-26 策略跟踪：评估 2 户，买入 2 笔，卖出 0 笔')

    const upgradeBtn = [...host.querySelectorAll('button')].find(b => b.textContent?.includes('切换为当日成交并立即同步'))!
    await act(async () => upgradeBtn.click())
    await flush()
    expect(api.paperRunStrategies).toHaveBeenCalledWith({ switch_next_open_to_market: true, force: true })
  })

  it('renders updated copyright text in Settings About panel', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <SettingsAboutPanel />
          </MemoryRouter>
        </QueryClientProvider>,
      )
    })
    await flush()

    expect(host.textContent).toContain('© 2027 turbo-stock-panel contributors')
    expect(host.textContent).not.toContain('© 2026 tick-stock-panel contributors')
  })
})
