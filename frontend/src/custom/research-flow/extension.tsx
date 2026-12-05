import { lazy } from 'react'
import { Activity, ChartNoAxesCombined, Clock, Grid2X2, History, Layers, Radar, Sunrise, TrendingDown, TrendingUp, Wallet } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const ObservationPool = lazy(() => import('./ObservationPool'))
const PortfolioOverview = lazy(() => import('./PortfolioOverview'))
const TrendRadar = lazy(() => import('./TrendRadar'))
const TrendEvents = lazy(() => import('./TrendEvents'))
const BoardLeaders = lazy(() => import('./BoardLeaders'))
const IndustryHeatmap = lazy(() => import('./IndustryHeatmap'))
const MarketResonance = lazy(() => import('./MarketResonance'))
const ClosingBehavior = lazy(() => import('./ClosingBehavior'))
const FirstYin = lazy(() => import('./FirstYin'))
const SectorDirection = lazy(() => import('./SectorDirection'))
const MorningAuction = lazy(() => import('./MorningAuction'))
const LimitBoardMonitor = lazy(() => import('./LimitBoardMonitor'))
const DipBuy = lazy(() => import('./DipBuy'))

const extension: FrontendExtension = {
  id: 'research-flow',
  apiVersion: 1,
  routes: [
    { id: 'research-observation', path: '/research/observation', component: ObservationPool },
    { id: 'research-portfolio', path: '/research/portfolio', component: PortfolioOverview },
    { id: 'research-radar', path: '/research/trend-radar', component: TrendRadar },
    { id: 'research-trend-events', path: '/research/trend-events', component: TrendEvents },
    { id: 'research-board-leaders', path: '/research/board-leaders', component: BoardLeaders },
    { id: 'research-industry-heatmap', path: '/research/industry-heatmap', component: IndustryHeatmap },
    { id: 'research-market-resonance', path: '/research/market-resonance', component: MarketResonance },
    { id: 'research-closing-behavior', path: '/research/closing-behavior', component: ClosingBehavior },
    { id: 'research-first-yin', path: '/research/first-yin', component: FirstYin },
    { id: 'research-sector-direction', path: '/research/sector-flow', component: SectorDirection },
    { id: 'research-morning-auction', path: '/research/morning-auction', component: MorningAuction },
    { id: 'research-limit-board-monitor', path: '/research/limit-board-monitor', component: LimitBoardMonitor },
    { id: 'research-dip-buy', path: '/research/dip-buy', component: DipBuy },
  ],
  navigation: [
    { id: 'research-observation', routeId: 'research-observation', label: '趋势观察池', icon: ChartNoAxesCombined },
    { id: 'research-portfolio', routeId: 'research-portfolio', label: '持仓总览', icon: Wallet },
    { id: 'research-radar', routeId: 'research-radar', label: '趋势雷达', icon: Radar },
    { id: 'research-trend-events', routeId: 'research-trend-events', label: '趋势事件', icon: History },
    { id: 'research-board-leaders', routeId: 'research-board-leaders', label: '连板龙头', icon: Layers },
    { id: 'research-industry-heatmap', routeId: 'research-industry-heatmap', label: '行业云图', icon: Grid2X2 },
    { id: 'research-market-resonance', routeId: 'research-market-resonance', label: '市场共振', icon: Activity },
    { id: 'research-closing-behavior', routeId: 'research-closing-behavior', label: '尾盘行为', icon: Clock },
    { id: 'research-first-yin', routeId: 'research-first-yin', label: '首阴回踩', icon: TrendingDown },
    { id: 'research-sector-direction', routeId: 'research-sector-direction', label: '板块资金流向', icon: Activity },
    { id: 'research-morning-auction', routeId: 'research-morning-auction', label: '早盘集合竞价', icon: Sunrise },
    { id: 'research-limit-board-monitor', routeId: 'research-limit-board-monitor', label: '涨停板监控', icon: TrendingUp },
    { id: 'research-dip-buy', routeId: 'research-dip-buy', label: '低吸雷达', icon: Radar },
  ],
}

export default extension
