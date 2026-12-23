import { useState } from 'react'
import type { SignalFollowup } from '@/lib/api'
import { SortableTable } from '@/components/SortableTable'

const pct = (n?: number | null) => n == null ? '—' : (n * 100).toFixed(2) + '%'

export function SignalFollowupPanel({ report }: { report: SignalFollowup }) {
  const [selected, select] = useState<NonNullable<SignalFollowup['groups']>[number]>()
  if (report.error) return <p role="alert">{report.error}</p>
  return <details className="rounded-card border border-border bg-surface p-3 text-xs text-secondary">
    <summary className="cursor-pointer font-semibold text-foreground">候选与模拟成交 · {report.count} 个信号 · {report.filled} 笔已匹配成交</summary>
    <p className="my-2">信号日收盘起算，前复权。各期限依次显示收益 / 相对上证指数超额 / 最大不利波动。成交净收益沿用撮合结果。</p>
    <p>1、3、5 日完整样本 {report.coverage.join(' / ')}，总样本 {report.count}。— 表示缺数据。{report.archive && '仅预览前 500 条，完整明细见 backtest_runs/' + report.archive}</p>
    {report.rows.some(r => r.review) && <p>14:30 正式确认，15:00 独立复核。后续首根指有成交量且最低价低于涨停价的分钟，不能证明可成交。模拟仍按触发分钟收盘撮合。</p>}
    {report.groups && <details className="mt-2">
      <summary className="cursor-pointer">第 5 日归因 · 点击分组筛选下方预览</summary>
      <p>采用前一交易日阶段、面板行业和成交额（元），版本取定义摘要。各项中位数独立排除缺失值，不排名。</p>
      <button type="button" onClick={() => select(undefined)} className="mt-1.5 inline-flex items-center rounded-btn border border-border bg-elevated px-2 py-0.5 text-[11px] font-medium text-secondary hover:border-accent/40 hover:text-foreground">全部明细</button>
      {report.groups.map(g => <button type="button" className="block w-full rounded px-1.5 py-1 text-left transition-colors hover:bg-elevated/50 hover:text-accent aria-[pressed=true]:bg-accent/10 aria-[pressed=true]:text-accent" key={g.dimension + g.label}
        onClick={() => select(g)} aria-pressed={selected === g}>
        {({phase:'阶段',industry:'行业',liquidity:'成交额',version:'版本'})[g.dimension]} · {g.label} · 成交 {g.filled}/{g.count} ({pct(g.filled/g.count)}) · 收益 {pct(g.gain)} ({g.gain_n}) · 超额 {pct(g.excess)} ({g.excess_n}) · 不利波动 {pct(g.mae)}
      </button>)}
    </details>}
    {selected && <button type="button" onClick={() => select(undefined)} className="mt-2 inline-flex items-center gap-1 rounded-btn border border-accent/30 bg-accent/10 px-2 py-0.5 text-[11px] font-medium text-accent hover:bg-accent/20">已筛选 {selected.label} ×</button>}
    <div className="table-scroll mt-2 max-h-80 overflow-auto rounded-card border border-border/60">
      <SortableTable className="w-full whitespace-nowrap text-right tabular-nums">
        <thead className="sticky top-0 bg-elevated text-secondary"><tr>
          {['信号日与时间','标的','次日缺口','第 1 日','第 3 日','第 5 日','模拟入场 / 状态','净收益'].map(t => <th key={t} className="p-2">{t}</th>)}
        </tr></thead>
        <tbody>{report.rows.filter(r => !selected || r[selected.dimension] === selected.label).map(r => <tr className="border-t border-border/60 transition-colors hover:bg-elevated/40" key={r.date + r.symbol}>
          <td className="p-2">{r.date} {r.time}{r.review && <div>后续首根 {r.next_trade ?? '—'} · 复核{r.review}</div>}</td><td>{r.symbol}</td><td>{pct(r.gap)}</td>
          {r.periods.map((p, i) => <td key={i} className="px-2">{p.state === '完整' ? [pct(p.gain), pct(p.excess), pct(p.mae)].join(' / ') : p.state}</td>)}
          <td>{r.fill}</td><td>{pct(r.net)}</td>
        </tr>)}</tbody>
      </SortableTable>
    </div>
  </details>
}
