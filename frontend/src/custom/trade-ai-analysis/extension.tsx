import { lazy } from 'react'
import { Sparkles } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

export const TradeAIAnalysisPage = lazy(() => import('./Page').then(m => ({ default: m.TradeAIAnalysisPage })))

const extension: FrontendExtension = {
  id: 'official.trade-ai-analysis',
  apiVersion: 1,
  routes: [
    { id: 'trade-ai-analysis', path: '/trade-ai-analysis', component: TradeAIAnalysisPage },
  ],
  navigation: [
    {
      id: 'trade-ai-analysis',
      routeId: 'trade-ai-analysis',
      label: 'AI 策略分析',
      icon: Sparkles,
      order: 215,
    },
  ],
}

export default extension
