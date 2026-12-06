import type { CategoryMeta, KnowledgeArticle, KnowledgeCategory } from '../types'
import { KLINE_ARTICLES } from './kline'
import { INDICATOR_ARTICLES } from './indicators'
import { METHODS_ARTICLES } from './methods'
import { STRATEGIES_ARTICLES } from './strategies'
import { MACRO_ARTICLES } from './macro'
import { FINANCE_ARTICLES } from './finance'
import { MASTERS_ARTICLES } from './masters'

export const CATEGORY_METAS: readonly CategoryMeta[] = [
  {
    id: 'kline',
    route: '/knowledge/kline',
    label: 'K线与量价',
    shortTitle: 'K线语言与盘口微观博弈',
    description: '从单K博弈、形态结构、量价法则、A股涨跌停与竞价盘口，到分时语言、五档拆解与尾盘流动性猎杀。',
  },
  {
    id: 'indicators',
    route: '/knowledge/indicators',
    label: '技术指标',
    shortTitle: '技术指标内核、参数实验与正交筛选',
    description: '覆盖MA/MACD/BOLL/KDJ/RSI/ATR、ADX趋向、一目均衡表、VWAP成本锚与市场宽度指标，彻底消除盲区与共线性。',
  },
  {
    id: 'methods',
    route: '/knowledge/methods',
    label: '分析流派',
    shortTitle: '主流分析方法与本土化实战体系',
    description: '系统吃透缠论（含同级别分解）、威科夫、三重滤网、道氏波浪、龙头战法、产业护城河、财报排雷与A股情绪周期。',
  },
  {
    id: 'strategies',
    route: '/knowledge/strategies',
    label: '投资策略',
    shortTitle: '策略谱系、数学仓位与组合回撤管理',
    description: '涵盖趋势动量、海龟法则、低吸均值回归、ETF轮动、统计套利、红利低波、凯利公式、组合再平衡与回测防坑。',
  },
  {
    id: 'macro',
    route: '/knowledge/macro',
    label: '宏观经济',
    shortTitle: '货币信用、通胀周期与全球资产传导',
    description: '建立美林投资时钟、降准降息、M1-M2剪刀差、财政脉冲、CPI-PPI、美债汇率传导、商品语言及A股“三底节律”宏观框架。',
  },
  {
    id: 'finance',
    route: '/knowledge/finance',
    label: '现代金融学',
    shortTitle: '估值定价圣杯、多因子、债券与期权',
    description: '深入DCF折现、CAPM、马科维茨有效前沿、EMH与异象、Fama-French五因子、ERP股债性价比、久期曲线、期权Greeks与微观流动性。',
  },
  {
    id: 'masters',
    route: '/knowledge/masters',
    label: '大师与心法',
    shortTitle: '大师思想演进、经典战例与行为金融',
    description: '完整收录格雷厄姆、利弗莫尔、巴菲特与芒格、林奇、索罗斯、马克斯、达里奥、西蒙斯、索普、欧奈尔、塔勒布及行为金融镜鉴。',
  },
]

export const CATEGORY_BY_ID: Record<KnowledgeCategory, CategoryMeta> = {
  kline: CATEGORY_METAS[0],
  indicators: CATEGORY_METAS[1],
  methods: CATEGORY_METAS[2],
  strategies: CATEGORY_METAS[3],
  macro: CATEGORY_METAS[4],
  finance: CATEGORY_METAS[5],
  masters: CATEGORY_METAS[6],
}

export const ARTICLES_BY_CATEGORY: Record<KnowledgeCategory, KnowledgeArticle[]> = {
  kline: KLINE_ARTICLES,
  indicators: INDICATOR_ARTICLES,
  methods: METHODS_ARTICLES,
  strategies: STRATEGIES_ARTICLES,
  macro: MACRO_ARTICLES,
  finance: FINANCE_ARTICLES,
  masters: MASTERS_ARTICLES,
}

export const ALL_ARTICLES: KnowledgeArticle[] = [
  ...KLINE_ARTICLES,
  ...INDICATOR_ARTICLES,
  ...METHODS_ARTICLES,
  ...STRATEGIES_ARTICLES,
  ...MACRO_ARTICLES,
  ...FINANCE_ARTICLES,
  ...MASTERS_ARTICLES,
]

export function searchKnowledgeArticles(query: string): KnowledgeArticle[] {
  const q = query.trim().toLowerCase()
  if (!q) return []
  return ALL_ARTICLES.filter((item) => {
    const haystack = [
      item.title,
      item.subtitle,
      item.summary,
      ...item.tags,
      ...item.sections.flatMap(s => [s.heading, ...(s.paragraphs ?? []), ...(s.bullets ?? [])]),
      ...item.checklist,
      ...item.asharePitfalls,
      item.masterProfile?.signatureQuote ?? '',
      item.masterProfile?.iconicTrade ?? '',
      item.caseStudy?.title ?? '',
    ].join(' ').toLowerCase()
    return haystack.includes(q)
  })
}
