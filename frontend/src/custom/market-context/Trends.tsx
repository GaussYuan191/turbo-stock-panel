import { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { Activity } from 'lucide-react'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import type { DashboardWidgetContext } from '@/extensions/types'
import { useChartTheme } from '@/lib/theme'
import { type DatedValue, type IndexReading, useMarketReport } from './data'
import { Change, changeColor, Empty, Metric, num, Section, Widget, yuan } from './shared'
import { SortableTable } from '@/components/SortableTable'

const WINDOWS = [1, 5, 20, 60, 250] as const

function TrendTable({ rows }: { rows: IndexReading[] }) {
  return <div className="table-scroll">
    <SortableTable className="w-full whitespace-nowrap text-right text-xs">
      <thead className="text-muted">
        <tr>{['指数', '收盘', '当日', '5 日', '20 日', '60 日', '250 日', '年初至今', '距 250 日高点', '20 / 60 / 250 日线']
          .map((label, index) => <th key={label} className={`px-2 py-1.5 font-medium ${index === 0 ? 'text-left' : ''}`}>{label}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map(row => <tr key={row.code} className="border-t border-border/70">
          <th scope="row" className="px-2 py-1.5 text-left font-medium text-foreground" title={row.date}>{row.name}</th>
          <td className="px-2 py-1.5 font-mono tabular-nums">{num(row.value)}</td>
          {WINDOWS.map(n => <td className="px-2 py-1.5" key={n}><Change value={row.returns?.[n]} /></td>)}
          <td className="px-2 py-1.5"><Change value={row.ytd} /></td>
          <td className="px-2 py-1.5"><Change value={row.from_high} /></td>
          <td className="px-2 py-1.5">
            {([20, 60, 250] as const).map(n => {
              const value = row.ma?.[n]
              return <span key={n} className={`ml-2 ${changeColor(value)}`}>{value == null ? '—' : value > 0 ? '上' : value < 0 ? '下' : '平'}</span>
            })}
          </td>
        </tr>)}
      </tbody>
    </SortableTable>
  </div>
}

function HistoryPlot({ rows, title, bars, ma20, ma60 }: {
  rows: DatedValue[]; title: string; bars?: boolean; ma20?: number | null; ma60?: number | null
}) {
  const element = useRef<HTMLDivElement>(null)
  const theme = useChartTheme()
  useEffect(() => {
    const target = element.current
    if (!target) return
    const chart = echarts.init(target)
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(target)
    chart.setOption({
      animation: false,
      grid: { left: 57, right: 13, top: 13, bottom: 26 },
      tooltip: { trigger: 'axis', confine: true, backgroundColor: theme.tooltipBg, borderColor: theme.tooltipBorder,
        textStyle: { color: theme.tooltipText }, valueFormatter: (value: unknown) => `${num(Number(value))} 亿` },
      xAxis: { type: 'category', data: rows.map(row => row.date), boundaryGap: !!bars,
        axisLabel: { formatter: (day: string) => day.slice(5), color: theme.text }, axisTick: { show: false } },
      yAxis: { type: 'value', scale: !bars, axisLabel: { color: theme.text },
        splitLine: { lineStyle: { color: theme.grid } } },
      series: [{
        name: title, type: bars ? 'bar' : 'line', showSymbol: false,
        data: rows.map(row => row.value / 1e8), itemStyle: { color: bars ? '#3B82F6' : '#8B5CF6' },
        markLine: bars ? { silent: true, symbol: 'none', label: { show: false },
          lineStyle: { color: theme.text, type: 'dashed' },
          data: [ma20, ma60].filter((n): n is number => n != null).map(n => ({ yAxis: n / 1e8 })) } : undefined,
      }],
    })
    return () => { resize.disconnect(); chart.dispose() }
  }, [rows, title, bars, ma20, ma60, theme])
  return <div role="img" aria-label={title} className="h-44 w-full" ref={element} />
}

export function Trends({ asOf }: DashboardWidgetContext) {
  const query = useMarketReport('trends', asOf)
  const report = query.data
  const latest = report?.indices.map(row => row.date ?? '').sort().at(-1)
  const valuation = report?.valuation
  const turnover = report?.turnover
  const margin = report?.margin
  return <Widget title="中长线" icon={Activity} hint={latest ? `A 股收盘 · ${latest}` : asOf} busy={query.isFetching} refresh={() => { void query.refetch() }}>
    {!report ? <Empty>{query.isError ? '市场数据读取失败，请点刷新重试。' : '正在读取中长线数据…'}</Empty> : <>
      <Section title="主要指数的中长期位置" hint="涨跌以 N 个交易日前收盘价为基准 · 年内涨跌以上年末收盘价为基准">
        <TrendTable rows={report.indices} />
      </Section>
      <div className="grid gap-3 xl:grid-cols-2">
        <Section title="沪深两市成交额" hint={turnover?.rows.at(-1)?.date}>
          {turnover?.rows.length ? <>
            <HistoryPlot rows={turnover.rows} title="沪深两市成交额（亿元）" bars ma20={turnover.ma20} ma60={turnover.ma60} />
            <p className="text-[11px] text-muted">最新 {yuan(turnover.rows.at(-1)?.value)} · 20 日均 {yuan(turnover.ma20)} · 60 日均 {yuan(turnover.ma60)}</p>
            <p className="text-[11px] text-muted">上证指数 + 深证综指成交额 · 虚线为 20 / 60 日均值</p>
          </> : (
            <DataRecoveryHint
              compact
              message="两市成交额暂不可用。"
              actions={[{ label: '前往数据同步', to: '/data?open=index' }]}
            />
          )}
        </Section>
        <Section title="两融余额" hint={margin?.rows.length ? `数据日 ${margin.rows.at(-1)?.date} · T+1 发布` : '东方财富 · T+1 发布'}>
          {margin?.rows.length ? <>
            <HistoryPlot rows={margin.rows} title="两融余额（亿元）" />
            <div className="grid grid-cols-3 gap-2">
              <Metric title="比 5 日前" value={<Change value={margin.change5 == null ? null : margin.change5 / 1e8} unit=" 亿" />} />
              <Metric title="比 20 日前" value={<Change value={margin.change20 == null ? null : margin.change20 / 1e8} unit=" 亿" />} />
              <Metric title="近 5 日融资净买入" value={<Change value={margin.buy5 == null ? null : margin.buy5 / 1e8} unit=" 亿" />}
                note={margin.ratio == null ? undefined : `融资余额占流通市值 ${num(margin.ratio)}%`} />
            </div>
          </> : (
            <DataRecoveryHint
              compact
              message="两融余额暂不可用。"
              actions={[{ label: '数据源配置', to: '/settings?tab=data-sources' }]}
            />
          )}
        </Section>
      </div>
      <Section title="沪深 300 估值与国债收益率" hint="中证指数 · 中债国债收益率曲线">
        {!valuation?.date && !valuation?.bond_date ? (
          <DataRecoveryHint
            compact
            message="估值与国债收益率暂不可用。"
            actions={[{ label: '数据源配置', to: '/settings?tab=data-sources' }]}
          />
        ) : (
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            <Metric title="市盈率（总股本）" value={valuation.pe == null ? '—' : `${num(valuation.pe)} 倍`}
              note={valuation.pe_float == null ? undefined : `计算用股本 ${num(valuation.pe_float)} 倍 · ${valuation.date}`} />
            <Metric title="股息率（总股本）" value={valuation.dividend == null ? '—' : `${num(valuation.dividend)}%`}
              note={valuation.dividend_float == null ? undefined : `计算用股本 ${num(valuation.dividend_float)}% · ${valuation.date}`} />
            <Metric title="10 年国债收益率" value={valuation.bond == null ? '—' : `${num(valuation.bond, 4)}%`} note={valuation.bond_date} />
            <Metric title="股息率 − 国债收益率" value={<Change value={valuation.dividend_spread} unit=" 个百分点" />}
              note={valuation.spread_date ? `盈利收益率差 ${num(valuation.earnings_spread)} 个百分点 · ${valuation.spread_date}` : '等待同日数据'} />
          </div>
        )}
      </Section>
      {report.errors.length > 0 && <p className="text-xs text-muted">部分公开指标暂不可用，请稍后刷新。</p>}
    </>}
  </Widget>
}
