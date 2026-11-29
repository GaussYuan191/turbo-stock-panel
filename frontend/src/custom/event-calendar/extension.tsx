import { lazy } from 'react'
import { CalendarDays } from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const EventCalendar = lazy(() => import('./Page').then(module => ({ default: module.EventCalendar })))

const extension: FrontendExtension = {
  id: 'official.event-calendar',
  apiVersion: 1,
  routes: [{ id: 'event-calendar', path: '/event-calendar', component: EventCalendar }],
  navigation: [{ id: 'event-calendar', routeId: 'event-calendar', label: '事件日历', icon: CalendarDays }],
}

export default extension
