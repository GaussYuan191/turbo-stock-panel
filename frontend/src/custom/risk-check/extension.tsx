import { lazy } from 'react'
import type { FrontendExtension } from '@/extensions/types'

const extension: FrontendExtension = {
  id: 'official.risk-check',
  apiVersion: 1,
  slots: [
    {
      name: 'stock-preview.tabs',
      id: 'pre-trade-risk',
      label: '仓位体检',
      order: 20,
      component: lazy(() => import('./PreTradeRiskTab').then(m => ({ default: m.PreTradeRiskTab }))),
    },
  ],
}

export default extension
