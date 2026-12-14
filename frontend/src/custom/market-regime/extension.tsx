import { lazy } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Activity } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'
import { IconRegime } from '@/components/BrandIcons'

const Regime = lazy(() => import('./Page').then(module => ({ default: module.Regime })))

const PhaseWidget = lazy(() => import('./PhaseWidget'))

function RegimeRoute() {
  const [params] = useSearchParams()
  const date = params.get('phaseDate') ?? ''
  const phaseDate = /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : ''
  return <Regime key={phaseDate} phaseDate={phaseDate} />
}

const extension: FrontendExtension = {
  id: 'official.market-regime',
  apiVersion: 1,
  routes: [{ id: 'regime', path: '/regime', component: RegimeRoute }],
  dashboardWidgets: [{
    id: 'ext.official.market-regime.phase', label: '情绪周期', icon: Activity,
    minW: 4, minH: 6, defW: 6, defH: 8, component: PhaseWidget,
  }],
  navigation: [{ id: 'regime', routeId: 'regime', label: '市场环境', icon: IconRegime }],
}

export default extension
