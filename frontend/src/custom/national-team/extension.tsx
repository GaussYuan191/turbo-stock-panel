import { lazy } from 'react'
import { Landmark } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const NationalTeam = lazy(() => import('./Page').then(module => ({ default: module.NationalTeam })))

export default {
  id: 'national-team',
  apiVersion: 1,
  routes: [{ id: 'national-team', path: '/national-team', component: NationalTeam }],
  navigation: [{ id: 'national-team', routeId: 'national-team', label: '国家队持仓', icon: Landmark }],
} satisfies FrontendExtension
