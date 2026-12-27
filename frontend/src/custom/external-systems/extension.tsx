import { lazy } from 'react'
import { Globe } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const ExternalSystemsPage = lazy(() =>
  import('./Page').then(m => ({ default: m.ExternalSystemsPage })),
)

const extension: FrontendExtension = {
  id: 'official.external-systems',
  apiVersion: 1,
  routes: [
    { id: 'external-systems', path: '/external-systems', component: ExternalSystemsPage },
  ],
  navigation: [
    { id: 'external-systems', routeId: 'external-systems', label: '外部系统', icon: Globe },
  ],
}

export default extension
