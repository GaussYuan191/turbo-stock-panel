import { useMemo, useState } from 'react'
import type { ExtraKlinePeriod } from '@/lib/api'
import type { DailyChartProps } from '@/lib/chart-types'
import { chanDrawings } from '@/lib/chan-indicator'
import { candleTime } from '@/lib/lightweight-model'
import { calendarBucket, isMinutePeriod, klinePeriodLabel, usePeriodicKline } from '@/lib/kline-periods'
import { CustomDaily } from './CustomChart'
import { LightweightDaily } from './LightweightDaily'
import { DataPreparationProgress } from '@/components/data/DataPreparationProgress'

interface Props extends Pick<DailyChartProps, 'height' | 'visibleBars' | 'markers' | 'ranges' | 'priceLines' | 'addedDate' | 'onPriceDoubleClick'> {
  symbol: string
  period: ExtraKlinePeriod
  start?: string
  end?: string
  customIndicators?: boolean
  allowChan?: boolean
}

export function PeriodicKlineChart({
  symbol, period, start, end, customIndicators, allowChan, markers, ranges, priceLines, ...props
}: Props) {
  const { query, refresh, refreshing, refreshFailed } = usePeriodicKline(symbol, period, end, start)
  const [showChan, setShowChan] = useState(false)
  const minute = isMinutePeriod(period)
  const data = useMemo(() => (query.data?.rows ?? []).map(row => minute
    ? { ...row, datetime: row.date, date: row.date.slice(0, 16).replace('T', ' ') }
    : row), [query.data?.rows, minute])
  const drawings = useMemo(() => allowChan && showChan ? chanDrawings(data).map(drawing => ({
    ...drawing, points: drawing.points.map(point => ({ ...point, time: candleTime(point.time) })),
  })) : undefined, [allowChan, data, showChan])
  const annotations = useMemo(() => {
    if (isMinutePeriod(period)) return {
      ranges: ranges?.map(range => ({ ...range, end: `${range.end} 23:59` })),
      priceLines: priceLines?.map(line => ({ ...line, end: line.end ? `${line.end} 23:59` : undefined })),
    }
    if (!markers?.length && !ranges?.length && !priceLines?.length) return {}
    const dates = new Map(data.map(row => [calendarBucket(row.date, period), row.date]))
    const align = (date: string) => dates.get(calendarBucket(date, period))
    return {
      markers: markers?.flatMap(marker => {
        const date = align(marker.date)
        return date ? [{ ...marker, date }] : []
      }),
      ranges: ranges?.map(range => ({ ...range, start: align(range.start) ?? range.start, end: align(range.end) ?? range.end })),
      priceLines: priceLines?.map(line => ({
        ...line, start: line.start ? align(line.start) ?? line.start : undefined,
        end: line.end ? align(line.end) ?? line.end : undefined,
      })),
    }
  }, [period, data, markers, ranges, priceLines])
  const label = klinePeriodLabel(period)
  const Chart = customIndicators ? CustomDaily : LightweightDaily

  return <div className="min-w-0">
    <div className="flex min-h-9 flex-wrap items-center gap-2 border-b border-border/50 px-3 py-1.5 text-xs">
      <span className="font-semibold text-foreground">{label}</span>
      {!!data.length && <span className="text-muted">{data.length} 根 · {data[0].date} 至 {data.at(-1)?.date}</span>}
      {allowChan && <button type="button" aria-pressed={showChan} onClick={() => setShowChan(value => !value)}
        className={`rounded px-2 py-1 ${showChan ? 'bg-accent/15 text-accent' : 'bg-elevated text-secondary'}`}>缠论</button>}
      <button type="button" onClick={refresh} disabled={query.isFetching || refreshing}
        className="ml-auto rounded bg-elevated px-2 py-1 text-accent disabled:opacity-50">{refreshing ? '获取中…' : '重新获取'}</button>
    </div>
    {!data.length ? <div role="status" className="px-3 py-12 text-center text-sm text-muted">
      {query.isFetching || refreshing ? `正在加载${label}…` : query.isError || refreshFailed
        ? `${label}加载失败，请重新获取。` : `所选区间暂无${label}数据。`}
    </div> : <>
      {(query.data?.preparation === 'loading' || query.data?.preparation === 'retrying') ? (
        <div className="px-3 py-1">
          <DataPreparationProgress
            compact
            status={query.data.preparation}
            label={`正在后台准备${label}行情`}
            retryingLabel={`部分${label}行情待补齐，后台会自动重试`}
            progress={query.data.preparation_progress}
          />
        </div>
      ) : (query.data?.partial || refreshFailed) && (
        <div role="status" className="px-3 py-1 text-xs text-muted">数据源暂不可用，显示已取得的行情。</div>
      )}
      <Chart {...props} {...annotations} data={data} symbol={symbol} assetType={query.data?.asset_type}
        candlePeriod={period} overlayDrawings={drawings} activeIndicators={['vol', 'macd']}
        visibleBars={props.visibleBars ?? (period === 'year' ? 'all' : 100)}
        indicatorRows={data} indicatorRevision={query.dataUpdatedAt} defaultMacd={allowChan} />
    </>}
  </div>
}
