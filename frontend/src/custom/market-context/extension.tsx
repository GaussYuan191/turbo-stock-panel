import { lazy } from 'react'
import { Activity, CandlestickChart, Coins, TrendingUp } from 'lucide-react'
import { FRONTEND_EXTENSION_API_VERSION, type FrontendDashboardWidget, type FrontendExtension } from '@/extensions/types'

const Indices = lazy(() => import('./Indices').then(module => ({ default: module.Indices })))
const Trends = lazy(() => import('./Trends').then(module => ({ default: module.Trends })))
const Technical = lazy(() => import('./Technical').then(module => ({ default: module.Technical })))
const Flows = lazy(() => import('./Flows').then(module => ({ default: module.Flows })))

const defaults = { minW: 5, minH: 8, defW: 12, default: true } as const
const dashboardWidgets: FrontendDashboardWidget[] = [
  { ...defaults, id: 'ext.market-context.indices', label: '主要指数与全球市场', icon: TrendingUp, defH: 10, component: Indices },
  { ...defaults, id: 'ext.market-context.trends', label: '中长线', icon: Activity, defH: 22, component: Trends },
  { ...defaults, id: 'ext.market-context.technical', label: '技术指标 · K 线', icon: CandlestickChart, defH: 17, component: Technical },
  { ...defaults, id: 'ext.market-context.flows', label: '资金去了哪', icon: Coins, minW: 12, minH: 20, defH: 20, component: Flows },
]

export default {
  id: 'market-context',
  apiVersion: FRONTEND_EXTENSION_API_VERSION,
  dashboardWidgets,
} satisfies FrontendExtension
