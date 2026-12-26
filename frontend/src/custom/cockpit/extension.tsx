import { lazy } from 'react'
import { Compass } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const CockpitPage = lazy(() => import('./Page').then(m => ({ default: m.CockpitPage })))

const extension: FrontendExtension = {
  id: 'official.cockpit',
  apiVersion: 1,
  routes: [
    { id: 'cockpit', path: '/cockpit', component: CockpitPage },
  ],
  navigation: [
    { id: 'cockpit', routeId: 'cockpit', label: '今日作战室', icon: Compass, order: 5 },
  ],
}

export default extension
