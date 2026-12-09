import { Coins } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import type { DashboardWidgetContext } from '@/extensions/types'
import { type FlowRow, useMarketReport } from './data'
import { Change, Empty, Section, Widget, yuan } from './shared'

function FlowList({ rows, outgoing, openStock }: {
  rows: FlowRow[]; outgoing?: boolean; openStock?: DashboardWidgetContext['openStock']
}) {
  return <div className="min-w-0">
    <h4 className={`mb-1 text-[11px] font-semibold ${outgoing ? 'text-bear' : 'text-bull'}`}>{outgoing ? '净流出居前' : '净流入居前'}</h4>
    {rows.length ? <ul className="divide-y divide-border/60 text-xs">
      {rows.map(row => <li key={row.code} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-2 py-1.5">
        <span className="min-w-0 truncate" title={row.reason ? `${row.name} · ${row.reason}` : row.name}>
          {openStock ? <button type="button" className="max-w-full truncate text-left hover:text-accent hover:underline"
            onClick={() => openStock(row.code, row.name)}>{row.name}</button> : row.name}
        </span>
        <Change value={row.change} />
        <Change value={row.net / 1e8} unit=" 亿" />
      </li>)}
    </ul> : <Empty>暂无上榜记录。</Empty>}
  </div>
}

export function Flows({ asOf, turnover, openStock }: DashboardWidgetContext) {
  const query = useMarketReport('flows', asOf)
  const report = query.data
  const industry = useMarketReport('industry', undefined, undefined, undefined, !asOf)
  const sectors = industry.data
  const industryDate = [...(sectors?.industry_in ?? []), ...(sectors?.industry_out ?? [])]
    .map(row => row.date ?? '').sort().at(-1)
  const industryHint = !asOf && sectors?.industry_source === 'sina'
    ? '新浪行业净流入 · 最新快照'
    : `东方财富主力净额${!asOf && industryDate ? ` · ${industryDate}` : ''}`
  const turnoverDate = turnover[0]?.snapshot_date
  return <Widget title="资金去了哪" icon={Coins} hint="行业资金 · 成交额榜 · 龙虎榜" scroll={false}
    busy={query.isFetching || industry.isFetching} refresh={() => {
      void query.refetch()
      if (!asOf) void industry.refetch()
    }}>
    <Section title="行业资金" hint={industryHint}>
      {asOf ? <Empty>行业资金提供最新快照。切回看板的最新日期可查看。</Empty> :
        sectors?.industry_in || sectors?.industry_out ? <div className="grid grid-cols-2 gap-3">
          {sectors.industry_in ? <FlowList rows={sectors.industry_in} /> : <Empty>行业净流入暂不可用。</Empty>}
          {sectors.industry_out ? <FlowList rows={sectors.industry_out} outgoing /> : <Empty>行业净流出暂不可用。</Empty>}
        </div> : <Empty>{industry.isPending ? '正在读取行业资金…' : '行业资金暂不可用。'}</Empty>}
    </Section>
    <div className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
    <Section title="A 股成交额居前" hint={turnoverDate ? `新浪行情 · ${turnoverDate} · 亿元` : '看板行情 · 亿元'}>
      {turnover.length ? <ul className="divide-y divide-border/60 text-xs">
        {turnover.map(row => <li key={row.symbol} className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-2 py-1.5">
          <button type="button" className="truncate text-left hover:text-accent hover:underline"
            onClick={() => openStock(row.symbol, row.name ?? undefined)}>{row.name ?? row.symbol}</button>
          <Change value={row.change_pct == null ? null : row.change_pct * 100} />
          <span className="font-mono tabular-nums">{yuan(row.amount)}</span>
        </li>)}
      </ul> : (
        <DataRecoveryHint
          compact
          message="当前日期暂无成交额排行。"
          actions={[{ label: '前往数据同步', to: '/data' }]}
        />
      )}
    </Section>
    <Section title="龙虎榜" hint={report?.date ? `东方财富 · ${report.date} · 按单条上榜记录净额排序` : '东方财富 · 交易公开信息'}>
      {report?.dragon_in || report?.dragon_out ? <div className="grid grid-cols-2 gap-3">
        {report.dragon_in ? <FlowList rows={report.dragon_in} openStock={openStock} /> : <Empty>龙虎榜净流入暂不可用。</Empty>}
        {report.dragon_out ? <FlowList rows={report.dragon_out} outgoing openStock={openStock} /> : <Empty>龙虎榜净流出暂不可用。</Empty>}
      </div> : query.isPending ? (
        <Empty>正在读取龙虎榜…</Empty>
      ) : (
        <DataRecoveryHint
          compact
          message="当前交易日的龙虎榜暂不可用。"
          actions={[{ label: '数据源配置', to: '/settings?tab=data-sources' }]}
        />
      )}
    </Section>
    </div>
  </Widget>
}
