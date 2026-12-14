import { TrendingUp } from 'lucide-react'
import { expect, it, vi } from 'vitest'
import type { FrontendDashboardWidget } from './types'

const widget: FrontendDashboardWidget = {
  id: 'ext.demo.market.test', label: '测试行情', icon: TrendingUp,
  minW: 4, minH: 2, defW: 12, defH: 6, default: true, component: () => null,
}

it('registers a singleton dashboard card while rejecting conflicting and invalid extensions', async () => {
  vi.resetModules()
  const extensions = await import('./registry')
  await extensions.loadFrontendExtensions({
    a: async () => ({ default: { id: 'demo', apiVersion: 1, dashboardWidgets: [widget] } }),
    b: async () => ({ default: { id: 'demo.market', apiVersion: 1, dashboardWidgets: [widget] } }),
    c: async () => ({ default: { id: 'wrong', apiVersion: 1, dashboardWidgets: [{ ...widget, id: 'ext.wrong.markets', defW: 13 }] } }),
  })
  expect(extensions.getFrontendDashboardWidgets()).toEqual([])
  extensions.finalizeFrontendExtensions(new Set())
  expect(extensions.getFrontendDashboardWidgets().map(item => item.id)).toEqual([widget.id])
  expect(extensions.getFrontendExtensionLoadErrors().map(error => error.extensionId)).toEqual(['demo.market', 'wrong'])

  const registry = await import('@/components/dashboard/registry')
  const { normalizeDashboardLayout } = await import('@/components/dashboard/DashboardGrid')
  const defaults = registry.getDefaultDashboardLayout()
  expect(defaults.at(-1)).toMatchObject({ i: widget.id, t: widget.id, x: 0, w: 12, h: 6 })
  expect(normalizeDashboardLayout({ v: 1, items: registry.DEFAULT_LAYOUT })).toEqual(registry.DEFAULT_LAYOUT)
  expect(normalizeDashboardLayout({ v: 1, items: defaults }).at(-1)).toEqual(defaults.at(-1))
  expect(registry.listWidgetDefs().at(-1)?.label).toBe(widget.label)
})

it('uses the saved market dashboard geometry as the initial and reset layout', async () => {
  vi.resetModules()
  const extensions = await import('./registry')
  await extensions.loadFrontendExtensions({ market: () => import('@/custom/market-context/extension') })
  extensions.finalizeFrontendExtensions(new Set())
  const registry = await import('@/components/dashboard/registry')
  const { normalizeDashboardLayout } = await import('@/components/dashboard/DashboardGrid')
  const layout = normalizeDashboardLayout(null)
  expect(layout.map(({ i, x, y, w, h }) => [i, x, y, w, h])).toEqual([
    ['ext.market-context.indices', 0, 0, 12, 10],
    ['kpi', 0, 10, 12, 2],
    ['distribution', 0, 12, 3, 8],
    ['radar', 3, 12, 3, 8],
    ['trend', 6, 12, 3, 8],
    ['ladder', 9, 12, 3, 8],
    ['concept-rank', 0, 20, 4, 9],
    ['industry-rank', 4, 20, 4, 9],
    ['monitor', 8, 20, 4, 22],
    ['gainers', 0, 29, 2, 13],
    ['losers', 2, 29, 2, 13],
    ['turnover', 4, 29, 2, 13],
    ['activity', 6, 29, 2, 13],
    ['ext.market-context.trends', 0, 42, 12, 22],
    ['ext.market-context.technical', 0, 64, 12, 17],
    ['ext.market-context.flows', 0, 81, 12, 20],
  ])
  expect(layout).toEqual(registry.getDefaultDashboardLayout())
  expect(normalizeDashboardLayout({ v: 1, items: layout })).toEqual(layout)
  expect(registry.listWidgetDefs().map(def => def.label)).not.toContain('指数行情')
})

it('情绪周期组件可选且不改写已有布局', async () => {
  vi.resetModules()
  const registry = await import('./registry')
  await registry.loadFrontendExtensions({ phase: () => import('@/custom/market-regime/extension') })
  registry.finalizeFrontendExtensions(new Set())
  expect(registry.getFrontendExtensionLoadErrors()).toEqual([])
  const [widget] = registry.getFrontendDashboardWidgets()
  expect(widget.label).toBe('情绪周期')
  const dashboard = await import('@/components/dashboard/registry')
  expect(dashboard.widgetDef(widget.id)?.label).toBe('情绪周期')
  expect(dashboard.getDefaultDashboardLayout().some(item => item.t === widget.id)).toBe(false)
})
