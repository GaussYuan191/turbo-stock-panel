import { lazy } from 'react'
import { CandlestickChart } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const KlineTrainingPage = lazy(() =>
  import('./Page').then((module) => ({ default: module.KlineTrainingPage })),
)

const extension: FrontendExtension = {
  id: 'official.kline-training',
  apiVersion: 1,
  routes: [{ id: 'kline-training', path: '/kline-training', component: KlineTrainingPage }],
  navigation: [
    {
      id: 'kline-training',
      routeId: 'kline-training',
      label: 'K线训练',
      icon: CandlestickChart,
      order: 110,
    },
  ],
}

export default extension
