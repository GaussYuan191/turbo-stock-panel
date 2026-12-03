import { lazy } from 'react'
import { ChartNoAxesCombined, History, Layers, Radar, Wallet } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const ObservationPool = lazy(() => import('./ObservationPool'))
const PortfolioOverview = lazy(() => import('./PortfolioOverview'))
const TrendRadar = lazy(() => import('./TrendRadar'))
const TrendEvents = lazy(() => import('./TrendEvents'))
const BoardLeaders = lazy(() => import('./BoardLeaders'))

const extension: FrontendExtension = {
  id: 'research-flow',
  apiVersion: 1,
  routes: [
    { id: 'research-observation', path: '/research/observation', component: ObservationPool },
    { id: 'research-portfolio', path: '/research/portfolio', component: PortfolioOverview },
    { id: 'research-radar', path: '/research/trend-radar', component: TrendRadar },
    { id: 'research-trend-events', path: '/research/trend-events', component: TrendEvents },
    { id: 'research-board-leaders', path: '/research/board-leaders', component: BoardLeaders },
  ],
  navigation: [
    { id: 'research-observation', routeId: 'research-observation', label: '趋势观察池', icon: ChartNoAxesCombined },
    { id: 'research-portfolio', routeId: 'research-portfolio', label: '持仓总览', icon: Wallet },
    { id: 'research-radar', routeId: 'research-radar', label: '趋势雷达', icon: Radar },
    { id: 'research-trend-events', routeId: 'research-trend-events', label: '趋势事件', icon: History },
    { id: 'research-board-leaders', routeId: 'research-board-leaders', label: '连板龙头', icon: Layers },
  ],
}

export default extension
