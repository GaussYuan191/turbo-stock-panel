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
    shortTitle: 'K线语言、多K组合与盘口微观博弈',
    description: '从单K博弈、双K/三K经典组合（红三兵、多方炮、仙人指路、揉搓线、大底大顶）、量价法则，到涨跌停与竞价盘口拆解。',
  },
  {
    id: 'indicators',
    route: '/knowledge/indicators',
    label: '技术指标',
    shortTitle: '技术指标内核、进阶择强与正交组合',
    description: '覆盖MA/MACD/BOLL/KDJ/RSI/ATR、RPS相对强度、SAR追踪止盈、MFI资金流、BBI/顾比均线组及消除共线性的正交组合模板。',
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
    shortTitle: '策略谱系、低风险红利与组合风控',
    description: '涵盖趋势动量、海龟法则、低吸均值回归，以及红利进阶、可转债双低、ETF网格、股债金全天候、现金管理、核心卫星与ERP动态定投。',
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
    shortTitle: '国际大师、A股游资与实战交易心法',
    description: '收录国际传奇大师、A股知名游资（赵老哥、炒股养家、Asking、章盟主、作手新一、方新侠、陈小群、乌江望月等）实战心法及仓位风控与交易心理修炼。',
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
