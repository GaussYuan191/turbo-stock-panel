export type KnowledgeCategory = 'kline' | 'indicators' | 'methods' | 'strategies' | 'macro' | 'finance' | 'masters'

export type KnowledgeDifficulty = '入门' | '进阶' | '深度'

export type DiagramId =
  | 'candle-patterns'
  | 'reversal-patterns'
  | 'volume-price'
  | 'limit-boards'
  | 'auction-timeline'
  | 'gaps-support'
  | 'ma-interactive'
  | 'macd-divergence'
  | 'boll-interactive'
  | 'oscillator-dull'
  | 'chip-distribution'
  | 'atr-stop'
  | 'chan-steps'
  | 'chan-buysell'
  | 'wyckoff-cycle'
  | 'elliott-wave'
  | 'valuation-matrix'
  | 'emotion-cycle'
  | 'trend-vs-mean'
  | 'dip-reversion'
  | 'kelly-calculator'
  | 'multi-timeframe'
  | 'ichimoku-cloud'
  | 'merrill-clock'
  | 'm1-m2-scissors'
  | 'liquidity-transmission'
  | 'three-bottoms'
  | 'dcf-calculator'
  | 'erp-calculator'
  | 'efficient-frontier'
  | 'yield-curve'
  | 'option-payoff'

export interface KnowledgeSection {
  heading: string
  paragraphs?: string[]
  bullets?: string[]
}

export interface KnowledgeFormula {
  name: string
  expr: string
  note: string
}

export interface TerminalLink {
  label: string
  to: string
  description: string
}

export interface MasterProfile {
  era: string
  school: string
  signatureQuote: string
  iconicTrade: string
  hardLesson: string
}

export interface KnowledgeArticle {
  id: string
  category: KnowledgeCategory
  title: string
  subtitle: string
  difficulty: KnowledgeDifficulty
  readMinutes: number
  tags: string[]
  summary: string
  diagram?: {
    id: DiagramId
    title: string
    caption: string
  }
  masterProfile?: MasterProfile
  formulas?: KnowledgeFormula[]
  sections: KnowledgeSection[]
  checklist: string[]
  asharePitfalls: string[]
  caseStudy?: {
    title: string
    content: string
  }
  terminalLinks?: TerminalLink[]
}

export interface CategoryMeta {
  id: KnowledgeCategory
  route: string
  label: string
  shortTitle: string
  description: string
}
