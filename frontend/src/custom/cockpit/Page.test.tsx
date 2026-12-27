// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CockpitPage } from './Page'
import { api, type CockpitSnapshot } from '@/lib/api'

vi.mock('@/custom/auction-scan/AuctionScanCard', () => ({
  AuctionScanCard: () => <div data-testid="auction-scan-mock" />,
}))

vi.mock('@/components/StockPreviewDialog', () => ({
  StockPreviewDialog: ({ symbol, initialView }: { symbol: string | null; initialView?: string }) =>
    symbol ? <div data-testid="stock-preview">{symbol}:{initialView ?? 'daily'}</div> : null,
}))

vi.mock('@/custom/quant-watch/api', () => ({
  quantWatchApi: {
    snapshot: vi.fn().mockResolvedValue({
      scope: 'personal',
      selected_strategies: [],
      strategy_catalog: [],
      summary: { total: 0, holdings_count: 0, focused_count: 0, buy_count: 0, watch_count: 0, risk_count: 0, avg_score: null },
      items: [],
      signals: [],
      minute_capable: false,
      minute_note: '',
      as_of: '2026-12-27 09:00',
      is_trading_hours: false,
    }),
  },
}))

function makeSnapshot(overrides: Partial<CockpitSnapshot> = {}): CockpitSnapshot {
  return {
    session: 'pre_open',
    auto_session: 'pre_open',
    session_label: '盘前定调',
    beijing_time: '2026-12-27 09:00',
    trade_date: '2026-12-27',
    is_trading_day: true,
    today_journal_written: false,
    core_indices: [
      { symbol: '000001.SH', name: '上证指数', price: 3400.5, change_pct: 1.25, data_date: '2026-12-25', is_live: false },
    ],
    action_items: [
      {
        id: 'unprotected_lots',
        severity: 'warn',
        title: '1 笔持仓未设止损线',
        detail: '裸奔风险：兴森科技 (002436.SZ)',
        cta_label: '立即设止损',
        action_kind: 'edit_stop',
        target_lot_id: 'lot_1',
        target_symbol: '002436.SZ',
      },
    ],
    market_regime: {
      ready: true,
      state: 'weak',
      label: '弱势',
      as_of: '2026-12-25',
      suggested_cap_pct: 30,
      breadth_up_pct: 32.5,
      score: 28,
      phase: 'ebb',
      phase_label: '退潮',
      up_count: 1600,
      down_count: 3320,
      limit_up: 35,
      limit_down: 18,
      max_consecutive: 4,
      seal_rate_pct: 62.0,
    },
    holdings: {
      count: 1,
      symbol_count: 1,
      total_market_value: 24730,
      total_cash: 100000,
      cash_configured: true,
      account_cash: { 默认账户: 100000 },
      total_equity: 124730,
      position_pct: 19.8,
      weight_basis: 'total_equity',
      over_regime_cap: false,
      available_budget_yuan: 12689,
      est_pnl_pct: 12.41,
      total_unrealized_pnl_yuan: 2730,
      today_pnl_yuan: -980,
      total_risk_to_stop_yuan: 0,
      unprotected_count: 1,
      breached_stop_count: 0,
      near_stop_count: 0,
      sellable_count: 1,
      items: [
        {
          id: 'lot_1',
          symbol: '002436.SZ',
          name: '兴森科技',
          account: '默认账户',
          asset_type: 'stock',
          buy_date: '2026-12-20',
          t1_locked: false,
          qty: 1000,
          cost_price: 22.0,
          last_price: 24.73,
          change_pct: -3.81,
          pnl_pct: 12.41,
          unrealized_pnl_yuan: 2730,
          today_pnl_yuan: -980,
          stop_pct: 0,
          target_pct: 0,
          trailing_stop_pct: 0,
          breakeven_trigger_pct: 0,
          peak_price: null,
          remind_date: null,
          lead_days: 1,
          stop_price: null,
          stop_type: null,
          stop_type_label: null,
          dist_to_stop_pct: null,
          market_value: 24730,
          weight_pct: 19.8,
        },
      ],
      concentration_warnings: [],
    },
    active_plans: { plan_date: null, count: 0, items: [] },
    upcoming_events: { cache_ready: true, holding_event_count: 0, macro_event_count: 0, items: [] },
    recent_alerts: [],
    closed_today: {
      count: 0,
      summary: {
        count: 0,
        matched_count: 0,
        unmatched_count: 0,
        win_count: 0,
        loss_count: 0,
        win_rate_pct: null,
        total_realized_pnl: null,
        avg_win: null,
        avg_loss: null,
        profit_factor: null,
        avg_r_multiple: null,
      },
      items: [],
    },
    guardian_warnings: [],
    ...overrides,
  }
}

let container: HTMLDivElement | null = null
let root: Root | null = null

async function flush() {
  for (let i = 0; i < 6; i++) {
    await act(async () => {
      await new Promise(resolve => setTimeout(resolve, 0))
    })
  }
}

async function mountPage() {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  await act(async () => {
    root!.render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <CockpitPage />
        </MemoryRouter>
      </QueryClientProvider>,
    )
  })
  await flush()
  return container
}

function findButton(rootEl: HTMLElement, text: string): HTMLButtonElement | undefined {
  return Array.from(rootEl.querySelectorAll('button')).find(b => b.textContent?.includes(text))
}

function setInputValue(el: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set
  setter?.call(el, value)
  el.dispatchEvent(new Event('input', { bubbles: true }))
  el.dispatchEvent(new Event('change', { bubbles: true }))
}

afterEach(() => {
  if (root) {
    act(() => root!.unmount())
    root = null
  }
  if (container) {
    container.remove()
    container = null
  }
  vi.restoreAllMocks()
})

describe('CockpitPage', () => {
  it('renders market pulse, action queue, position discipline, and saves quick stop preserving buy_date', async () => {
    vi.spyOn(api, 'cockpitSnapshot').mockResolvedValue(makeSnapshot())
    vi.spyOn(api, 'regimePhases').mockResolvedValue({ segments: [] } as never)
    const lotSaveSpy = vi.spyOn(api, 'lotSave').mockResolvedValue({ ok: true, lot: {} as never })

    const el = await mountPage()
    expect(el.textContent).toContain('上证指数')
    expect(el.textContent).toContain('3400.50')
    expect(el.textContent).toContain('19.8%')
    expect(el.textContent).toContain('1 笔持仓未设止损线')
    expect(el.textContent).toContain('可卖')

    const editBtn = findButton(el, '立即设止损')
    expect(editBtn).toBeTruthy()
    await act(async () => { editBtn!.click() })
    await flush()
    expect(el.textContent).toContain('快捷设止损 / 动态保护')

    const saveBtn = findButton(el, '保存并同步监控')
    expect(saveBtn).toBeTruthy()
    await act(async () => { saveBtn!.click() })
    await flush()

    expect(lotSaveSpy).toHaveBeenCalledTimes(1)
    expect(lotSaveSpy).toHaveBeenCalledWith(expect.objectContaining({
      id: 'lot_1',
      symbol: '002436.SZ',
      buy_date: '2026-12-20',
      stop_pct: 5,
    }))
  })

  it('submits inline quick-plan from cockpit plans card', async () => {
    vi.spyOn(api, 'cockpitSnapshot').mockResolvedValue(makeSnapshot())
    vi.spyOn(api, 'regimePhases').mockResolvedValue({ segments: [] } as never)
    const quickPlanSpy = vi.spyOn(api, 'cockpitQuickPlan').mockResolvedValue({
      ok: true,
      trade_date: '2026-12-27',
      plan: { id: 'p_new' } as never,
      rule: { id: 'r_new' } as never,
      entry: {} as never,
    })

    const el = await mountPage()
    const addBtn = findButton(el, '记预案')
    expect(addBtn).toBeTruthy()
    await act(async () => { addBtn!.click() })
    await flush()

    const symInput = el.querySelector('input[placeholder="代码如 600519.SH"]') as HTMLInputElement
    const triggerInput = el.querySelector('input[placeholder="触发价 ¥"]') as HTMLInputElement
    const actionInput = el.querySelector('input[placeholder="动作如 试仓1R / 止盈半仓"]') as HTMLInputElement
    await act(async () => {
      setInputValue(symInput, '600519.SH')
      setInputValue(triggerInput, '1550')
      setInputValue(actionInput, '试仓1R')
    })

    const saveBtn = findButton(el, '保存预案')
    expect(saveBtn).toBeTruthy()
    await act(async () => { saveBtn!.click() })
    await flush()

    expect(quickPlanSpy).toHaveBeenCalledWith(expect.objectContaining({
      symbol: '600519.SH',
      condition_type: 'price_above',
      trigger_value: 1550,
      action: '试仓1R',
      create_monitor: true,
    }))
  })

  it('aggregates cross-strategy resonance in tail session', async () => {
    vi.spyOn(api, 'cockpitSnapshot').mockResolvedValue(makeSnapshot({ session: 'tail', auto_session: 'tail' }))
    vi.spyOn(api, 'screenerStrategies').mockResolvedValue({
      presets: [
        { id: 's1', name: '策略甲', regime_label: '稳健策略', library: { archived: false } },
        { id: 's2', name: '策略乙', regime_label: '牛市进攻', library: { archived: false } },
      ],
    } as never)
    vi.spyOn(api, 'screenerCached').mockResolvedValue({
      results: {
        s1: { total: 2, rows: [{ symbol: '600519.SH', name: '贵州茅台' }, { symbol: '000858.SZ', name: '五粮液' }] },
        s2: { total: 1, rows: [{ symbol: '600519.SH', name: '贵州茅台' }] },
      },
    } as never)
    vi.spyOn(api, 'researchClosingSession').mockResolvedValue({ items: [] } as never)

    const el = await mountPage()
    expect(el.textContent).toContain('2策略共振')
    expect(el.textContent).toContain('贵州茅台')
  })
})
