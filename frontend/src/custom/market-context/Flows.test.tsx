// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { Flows } from './Flows'
import extension from './extension'

vi.mock('./data', () => ({
  useMarketReport: () => ({ isFetching: false, refetch: vi.fn(), data: {
    industry_in: Array.from({ length: 8 }, (_, i) => ({ code: `in${i}`, name: `流入${i}`, net: 100000000, change: 1 })),
    industry_out: Array.from({ length: 8 }, (_, i) => ({ code: `out${i}`, name: `流出${i}`, net: -100000000, change: -1 })),
    dragon_in: Array.from({ length: 8 }, (_, i) => ({ code: `60000${i}.SH`, name: `龙虎样本${i}`, net: 100000000, change: 1 })),
    dragon_out: Array.from({ length: 8 }, (_, i) => ({ code: `00000${i}.SZ`, name: `龙虎流出${i}`, net: -100000000, change: -1 })),
  } }),
}))

it('资金卡片同时展示全部分类和记录，没有滚动或分页', () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const host = document.createElement('div')
  const root = createRoot(host)
  const openStock = vi.fn()
  const turnover = Array.from({ length: 8 }, (_, i) => ({ symbol: `30000${i}.SZ`, name: `成交样本${i}`, amount: 100000000, change_pct: 0.01 })) as Parameters<typeof Flows>[0]['turnover']
  act(() => root.render(<Flows turnover={turnover} openStock={openStock} />))
  const card = host.querySelector('[aria-label="资金去了哪"]')!
  expect(card.querySelector('.overflow-auto')).toBeNull()
  expect(host.textContent).toContain('流入0')
  expect(host.textContent).toContain('流入4')
  expect(host.textContent).toContain('流入7')
  expect(host.textContent).toContain('流出7')
  expect(host.textContent).toContain('成交样本7')
  expect(host.textContent).toContain('行业资金')
  expect(host.textContent).toContain('A 股成交额居前')
  expect(host.textContent).toContain('龙虎榜')
  expect(host.textContent).toContain('龙虎样本7')
  expect(host.textContent).toContain('龙虎流出7')
  expect(host.textContent).not.toContain('下一页')
  const click = (text: string) => act(() => [...host.querySelectorAll('button')].find(b => b.textContent === text)!.click())
  click('龙虎样本0')
  expect(openStock).toHaveBeenCalledWith('600000.SH', '龙虎样本0')
  act(() => root.unmount())
})

it('资金卡片使用足够的网格尺寸容纳完整榜单', () => {
  const flow = extension.dashboardWidgets?.find(widget => widget.id === 'ext.market-context.flows')
  expect(flow).toMatchObject({ minW: 12, minH: 20, defW: 12, defH: 20 })
})
