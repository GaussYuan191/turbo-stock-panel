import { TrendingUp } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { DashboardWidgetContext } from '@/extensions/types'
import { useMarketReport } from './data'
import { Change, changeColor, Empty, Metric, num, Section, Widget } from './shared'

export function Indices({ asOf }: DashboardWidgetContext) {
  const query = useMarketReport('indices', asOf)
  const report = query.data
  const businessDate = report?.indices.map(row => row.date ?? '').sort().at(-1)
  return <Widget title="主要指数与全球市场" icon={TrendingUp} hint={businessDate ? `A 股收盘 · ${businessDate}` : asOf}
    busy={query.isFetching} refresh={() => { void query.refetch() }}>
    {!report ? <Empty>{query.isError ? '行情读取失败，请点刷新重试。' : '正在读取指数与全球行情…'}</Empty> : <>
      <Section title="主要指数" hint="东方财富公开日线 · 收盘价">
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 2xl:grid-cols-8">
          {report.indices.map(row => <Link key={row.code} to={`/indices?symbol=${encodeURIComponent(row.code)}`} aria-label={`查看${row.name}日 K`} className="min-w-0 rounded-md hover:bg-elevated/60">
            <Metric title={row.name}
            value={<span className={changeColor(row.returns?.[1])}>{num(row.value)}</span>}
            note={<>
              <div><Change value={row.returns?.[1]} />{row.date && row.date !== businessDate && <span className="ml-1">{row.date}</span>}</div>
              <div className="whitespace-nowrap">20日 <Change value={row.returns?.[20]} digits={1} /> · 60日 <Change value={row.returns?.[60]} digits={1} /></div>
            </>} /></Link>)}
        </div>
      </Section>
      <Section title="全球市场" hint={asOf ? undefined : `腾讯与新浪行情快照 · 取数 ${report.fetched_at.slice(0, 16).replace('T', ' ')} 北京时间`}>
        {asOf ? <Empty>全球市场提供最新快照。切回行情首页的最新日期可查看。</Empty> :
          report.global.length ? <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 2xl:grid-cols-8">
            {report.global.map(row => <Metric key={row.code} title={`${row.name} · ${row.market}`}
              value={<span className={changeColor(row.change)}>{num(row.value, row.code === 'hf_OIL' ? 3 : 2)}</span>}
              note={<><div><Change value={row.change} /></div><div>{row.source}{row.time && ` · ${row.time.slice(0, 16)}`}</div></>} />)}
          </div> : <Empty>全球行情暂不可用。</Empty>}
      </Section>
      {report.errors.length > 0 && <p className="text-xs text-muted">部分公开行情暂不可用，请稍后刷新。</p>}
    </>}
  </Widget>
}
