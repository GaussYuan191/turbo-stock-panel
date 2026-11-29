import { useEffect, useMemo } from 'react'
import type { KlineRow } from '@/lib/api'
import { loadHistory, openHistoryReport, startAnalysis, useHistoryReports } from '@/lib/stockAnalysisStore'
import { buildTechnicalAdvice } from '@/lib/stock-technical-advice'
import { toast } from '@/components/Toast'

/** 摘取 AI 正文中的结论；旧报告 summary 是行情价位摘要，不是 AI 建议。 */
export function reportAdvice(content: string): string {
  const text = content.trim()
  const heading = [...text.matchAll(/^#{1,6}\s*[^\n]*(?:结论|建议|总结)[^\n]*$/gm)].at(-1)
  const selected = heading ? text.slice((heading.index ?? 0) + heading[0].length).trim() : text
  return selected.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[#*`>]/g, '').replace(/\s+/g, ' ').trim()
}

export function StockAdvice({ symbol, name, rows, loading }: { symbol: string; name?: string; rows: KlineRow[]; loading: boolean }) {
  const { reports, loaded } = useHistoryReports()
  useEffect(() => { if (!loaded) void loadHistory() }, [loaded])
  const report = reports.find(r => r.symbol === symbol)
  const advice = useMemo(() => buildTechnicalAdvice(rows), [rows])
  const content = report ? reportAdvice(report.content) : ''
  return <div className="mb-3 space-y-2 text-xs text-secondary">
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
      <span className="font-medium text-foreground">技术指标建议</span>
      {advice ? <><span className="rounded bg-accent/15 px-2 py-1 text-accent">{advice.action}</span><span className="text-muted">{advice.score == null ? '量能不足，无法评分' : `评分 ${advice.score}`} · 日线 {advice.date} · 未持仓口径</span></> : <span className="text-muted">{loading ? '加载中…' : '日线数据不足，无法计算'}</span>}
      {advice?.evidence.map((item, i) => <span key={`${item.text}-${i}`} className="rounded bg-elevated px-2 py-1">{item.text}{item.delta ? ` ${item.delta > 0 ? '+' : ''}${item.delta}` : ''}</span>)}
      {advice?.tags.map(tag => <span key={tag} className="rounded bg-elevated/60 px-2 py-1 text-muted">{tag}</span>)}
      {advice?.support != null && <span className="text-bear">支撑 {advice.support.toFixed(2)}</span>}
      {advice?.resistance != null && <span className="text-danger">压力 {advice.resistance.toFixed(2)}</span>}
      <span className="text-muted">仅供参考</span>
    </div>
    <div className="flex min-w-0 items-start gap-2">
      <span className="shrink-0 font-medium text-foreground">AI 建议</span>
      {report && content ? <button type="button" className="min-w-0 flex-1 overflow-hidden text-left text-accent" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical' }} onClick={() => openHistoryReport(report.id)} title="查看完整分析">{content}</button> : <span className="min-w-0 flex-1 text-muted">{loaded ? '暂无分析' : '加载中…'}</span>}
      <button type="button" className="shrink-0 rounded bg-accent/15 px-2 py-1 text-accent" onClick={async () => {
        const result = await startAnalysis(symbol, name ?? '')
        if (result.error) toast(result.error)
      }}>分析</button>
    </div>
  </div>
}
