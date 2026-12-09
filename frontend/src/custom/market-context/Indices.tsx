import { TrendingUp } from 'lucide-react'
import { Link } from 'react-router-dom'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import type { DashboardWidgetContext } from '@/extensions/types'
import { cnToday } from '@/lib/kline'
import { useMarketReport } from './data'
import { Change, changeColor, Empty, Metric, num, Section, Widget } from './shared'

export function Indices({ asOf }: DashboardWidgetContext) {
  const query = useMarketReport('indices', asOf)
  const report = query.data
  const businessDate = report?.indices.map(row => row.date ?? '').sort().at(-1)
  const hasSnapshot = report?.indices.some(row => row.quote_time && row.date === businessDate)
  const latest = report?.latest ?? (!asOf || asOf === cnToday())
  const globalQuotes = report?.global.filter(row => row.value != null) ?? []
  const hint = businessDate ? `${hasSnapshot ? 'A 股行情' : 'A 股收盘'} · ${businessDate}` : asOf
  return <Widget title="主要指数与全球市场" icon={TrendingUp} hint={hint}
    busy={query.isFetching} refresh={query.refresh}>
    {!report ? <Empty>{query.isError ? '行情读取失败，请点刷新重试。' : '正在读取指数与全球行情…'}</Empty> : <>
      {query.isError && <p role="status" className="text-xs text-muted">行情更新失败，保留上次结果。</p>}
      <Section title="主要指数" hint={`北京时间 · 取数 ${report.fetched_at.slice(0, 19).replace('T', ' ')}`}>
        {asOf && businessDate && businessDate < asOf && (
          <DataRecoveryHint
            compact
            className="mb-2"
            message={`${asOf} 暂无指数行情，显示最近可用收盘数据。`}
            actions={[{ label: '前往数据同步', to: '/data?open=index' }]}
          />
        )}
        {!businessDate && (
          <DataRecoveryHint
            compact
            className="mb-2"
            message="所选日期暂无指数行情。"
            actions={[{ label: '前往数据同步', to: '/data?open=index' }]}
          />
        )}
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 2xl:grid-cols-8">
          {report.indices.map(row => <Link key={row.code} to={`/indices?symbol=${encodeURIComponent(row.code)}`} aria-label={`查看${row.name}日 K`} className="min-w-0 rounded-md hover:bg-elevated/60">
            <Metric title={row.name}
            value={<span className={changeColor(row.returns?.[1])}>{num(row.value)}</span>}
            note={<>
              <div><Change value={row.returns?.[1]} />{row.date && <span className="ml-1">
                {row.quote_time ? `${row.quote_time.slice(11, 16)} 快照` : row.date === businessDate ? '收盘' : `${row.date} 收盘`}
              </span>}</div>
              <div className="whitespace-nowrap">20日 <Change value={row.returns?.[20]} digits={1} /> · 60日 <Change value={row.returns?.[60]} digits={1} /></div>
            </>} /></Link>)}
        </div>
      </Section>
      <Section title="全球市场" hint={latest ? '最新行情快照' : undefined}>
        {!latest ? <Empty>全球市场提供最新快照。切回行情首页的最新日期可查看。</Empty> :
          globalQuotes.length ? <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 2xl:grid-cols-8">
            {globalQuotes.map(row => <Metric key={row.code} title={`${row.name} · ${row.market}`}
              value={<span className={changeColor(row.change)}>{num(row.value, row.code === 'hf_OIL' ? 3 : 2)}</span>}
              note={<><div><Change value={row.change} /></div><div>{row.source}{row.time && ` · ${row.time.slice(0, 16)}`}</div></>} />)}
          </div> : (
            <DataRecoveryHint
              compact
              message="全球行情暂不可用。"
              actions={[{ label: '数据源配置', to: '/settings?tab=data-sources' }]}
            />
          )}
      </Section>
      {report.errors.length > 0 && <p className="text-xs text-muted">部分公开行情暂不可用，请稍后刷新。</p>}
    </>}
  </Widget>
}
