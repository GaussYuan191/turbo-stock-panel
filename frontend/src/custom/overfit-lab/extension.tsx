import { lazy } from 'react'
import { ShieldCheck } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const OverfitLabPage = lazy(() => import('./Page').then((m) => ({ default: m.OverfitLabPage })))

const extension: FrontendExtension = {
  id: 'official.overfit-lab',
  apiVersion: 1,
  routes: [
    { id: 'overfit-lab', path: '/overfit-lab', component: OverfitLabPage },
  ],
  navigation: [
    { id: 'overfit-lab', routeId: 'overfit-lab', label: '防过拟合验证', icon: ShieldCheck, order: 24 },
  ],
}

export default extension
