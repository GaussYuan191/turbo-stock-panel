import { expect, it } from 'vitest'
import { reportAdvice } from './StockAdvice'
import { buildTechnicalAdvice } from '@/lib/stock-technical-advice'

it('按 PanWatch 的均线、MACD、RSI、KDJ、BOLL、量能和支撑压力规则评分', () => {
  const rows = Array.from({ length: 40 }, (_, i) => ({ date: `2026-01-${String(i + 1).padStart(2, '0')}`, open: 10 + i, high: 11 + i, low: 9 + i, close: 10 + i, volume: 100 }))
  const advice = buildTechnicalAdvice(rows)!
  expect(advice.action).toBe('买入')
  expect(advice.score).toBe(4)
  expect(advice.tags).toContain('RSI 超买 (100)')
  expect(advice.evidence.map(x => x.text)).toContain('价格接近压力位')
  expect(advice.support).toBe(29)
  expect(advice.resistance).toBe(50)
  expect(buildTechnicalAdvice(rows.slice(0, 20))).toBeNull()
  expect(buildTechnicalAdvice(rows.map(r => ({ ...r, volume: undefined })))?.score).toBeNull()
})

it('AI 建议取报告正文的结论，不把行情价位摘要当成 AI 输出', () => {
  expect(reportAdvice('## 技术面\n前文\n## 综合结论\n**关注风险**，等待确认。')).toBe('关注风险，等待确认。')
})
