import { lazy } from 'react'
import { NotebookPen } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

export const JournalPage = lazy(() => import('./Page').then(m => ({ default: m.JournalPage })))

const extension: FrontendExtension = {
  id: 'official.journal',
  apiVersion: 1,
  routes: [
    { id: 'journal', path: '/journal', component: JournalPage },
  ],
  navigation: [
    { id: 'journal', routeId: 'journal', label: '复盘总结', icon: NotebookPen },
  ],
}

export default extension
