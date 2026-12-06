// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { PortfolioPnlHistory } from '@/lib/api'
import { PortfolioPnlChart } from './PortfolioPnlChart'

vi.mock('echarts', () => ({
  init: (el: HTMLElement) => {
    // Simulate ECharts mutating the host container's children
    const child = document.createElement('div')
    child.setAttribute('_echarts_instance_', 'mock')
    el.appendChild(child)
    return {
      setOption: vi.fn(),
      resize: vi.fn(),
      dispose: () => {
        el.innerHTML = ''
      },
    }
  },
}))

let host: HTMLDivElement
let root: Root

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  globalThis.ResizeObserver = class {
    observe() {}
    disconnect() {}
    unobserve() {}
  } as unknown as typeof ResizeObserver
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
})

it('toggles cleanly between 图表 and 每日明细 without DOM reconciliation crash', async () => {
  const history: PortfolioPnlHistory = {
    as_of: '2026-12-04',
    days: 30,
    price_basis: 'raw_close',
    dates: ['2026-12-03', '2026-12-04'],
    total: [
      { date: '2026-12-03', market_value: 2000, cost_value: 1800, floating_pnl: 200, return_pct: 0.1111, daily_pnl_change: 50, active_lots: 1 },
      { date: '2026-12-04', market_value: 2100, cost_value: 1800, floating_pnl: 300, return_pct: 0.1667, daily_pnl_change: 100, active_lots: 1 },
    ],
    accounts: [
      {
        account: '默认账户',
        color: 'blue',
        note: '',
        lot_count: 1,
        symbol_count: 1,
        latest_pnl: 300,
        latest_daily_change: 100,
        latest_return_pct: 0.1667,
        latest_market_value: 2100,
        latest_cost_value: 1800,
        max_pnl: 300,
        min_pnl: 200,
        series: [
          { date: '2026-12-03', market_value: 2000, cost_value: 1800, floating_pnl: 200, return_pct: 0.1111, daily_pnl_change: 50, active_lots: 1 },
          { date: '2026-12-04', market_value: 2100, cost_value: 1800, floating_pnl: 300, return_pct: 0.1667, daily_pnl_change: 100, active_lots: 1 },
        ],
      },
    ],
  }

  await act(async () => {
    root.render(
      <PortfolioPnlChart
        history={history}
        selectedAccount="__ALL__"
        days={30}
        onDaysChange={() => {}}
        isFetching={false}
      />,
    )
  })

  expect(host.querySelector('[aria-label="分账户每日持仓浮盈变化图表"]')).not.toBeNull()

  const tableBtn = [...host.querySelectorAll('button')].find(b => b.textContent === '每日明细')!
  await act(async () => tableBtn.click())
  expect(host.querySelector('table')).not.toBeNull()
  expect(host.textContent).toContain('2026-12-04')
  expect(host.textContent).toContain('+300.00')

  const chartBtn = [...host.querySelectorAll('button')].find(b => b.textContent === '图表')!
  await act(async () => chartBtn.click())
  expect(host.querySelector('[aria-label="分账户每日持仓浮盈变化图表"]')).not.toBeNull()
})
