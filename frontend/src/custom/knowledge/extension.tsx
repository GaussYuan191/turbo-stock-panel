import { lazy } from 'react'
import {
  BookOpen,
  CandlestickChart,
  Compass,
  GraduationCap,
  Landmark,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react'
import type { FrontendExtension } from '@/extensions/types'

const KnowledgePage = lazy(() =>
  import('./KnowledgePage').then(module => ({ default: module.KnowledgePage })),
)

function KlineKnowledgePage() {
  return <KnowledgePage category="kline" />
}

function IndicatorsKnowledgePage() {
  return <KnowledgePage category="indicators" />
}

function MethodsKnowledgePage() {
  return <KnowledgePage category="methods" />
}

function StrategiesKnowledgePage() {
  return <KnowledgePage category="strategies" />
}

function MacroKnowledgePage() {
  return <KnowledgePage category="macro" />
}

function FinanceKnowledgePage() {
  return <KnowledgePage category="finance" />
}

function MastersKnowledgePage() {
  return <KnowledgePage category="masters" />
}

const extension: FrontendExtension = {
  id: 'official.knowledge',
  apiVersion: 1,
  routes: [
    { id: 'knowledge-kline', path: '/knowledge/kline', component: KlineKnowledgePage },
    { id: 'knowledge-indicators', path: '/knowledge/indicators', component: IndicatorsKnowledgePage },
    { id: 'knowledge-methods', path: '/knowledge/methods', component: MethodsKnowledgePage },
    { id: 'knowledge-strategies', path: '/knowledge/strategies', component: StrategiesKnowledgePage },
    { id: 'knowledge-macro', path: '/knowledge/macro', component: MacroKnowledgePage },
    { id: 'knowledge-finance', path: '/knowledge/finance', component: FinanceKnowledgePage },
    { id: 'knowledge-masters', path: '/knowledge/masters', component: MastersKnowledgePage },
  ],
  navigation: [
    { id: 'knowledge-kline', routeId: 'knowledge-kline', label: 'K线与量价', icon: CandlestickChart, order: 180 },
    { id: 'knowledge-indicators', routeId: 'knowledge-indicators', label: '技术指标', icon: SlidersHorizontal, order: 181 },
    { id: 'knowledge-methods', routeId: 'knowledge-methods', label: '分析流派', icon: Compass, order: 182 },
    { id: 'knowledge-strategies', routeId: 'knowledge-strategies', label: '投资策略', icon: ShieldCheck, order: 183 },
    { id: 'knowledge-macro', routeId: 'knowledge-macro', label: '宏观经济', icon: Landmark, order: 184 },
    { id: 'knowledge-finance', routeId: 'knowledge-finance', label: '现代金融学', icon: GraduationCap, order: 185 },
    { id: 'knowledge-masters', routeId: 'knowledge-masters', label: '大师与心法', icon: BookOpen, order: 186 },
  ],
}

export default extension
