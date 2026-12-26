import { lazy } from 'react'
import { Radar } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const QuantWatchPage = lazy(() => import('./Page').then((m) => ({ default: m.QuantWatchPage })))

const extension: FrontendExtension = {
  id: 'official.quant-watch',
  apiVersion: 1,
  routes: [
    { id: 'quant-watch', path: '/quant-watch', component: QuantWatchPage },
  ],
  navigation: [
    { id: 'quant-watch', routeId: 'quant-watch', label: '量化盯盘', icon: Radar, order: 18 },
  ],
}

export default extension
