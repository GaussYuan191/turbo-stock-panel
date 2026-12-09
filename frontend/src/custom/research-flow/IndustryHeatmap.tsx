import { useCallback, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { DataRecoveryHint } from '@/components/DataRecoveryHint'
import { PageHeader } from '@/components/PageHeader'
import { openStockPreview } from '@/extensions/stockPreview'
import { api } from '@/lib/api'
import { fmtPct, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { rollingReturn } from './marketMetrics'
import { inputClass, ResearchChart, SessionTools, tableClass } from './SessionTools'

function tileColor(change: number | null) {
  if (change == null) return '#3b4555'
  if (change === 0) return '#525866'
  const intensity = Math.min(Math.abs(change) / 0.04, 1)
  return change > 0 ? `hsl(4 62% ${27 + intensity * 20}%)` : `hsl(151 56% ${22 + intensity * 20}%)`
}

export default function IndustryHeatmap() {
  const [date, setDate] = useState('')
  const [time, setTime] = useState('latest')
  const [window, setWindow] = useState(0)
  const [branch, setBranch] = useState('')
  const [industry, setIndustry] = useState('')
  const session = useQuery({
    queryKey: QK.researchMarketSession(date || undefined),
    queryFn: () => api.researchMarketSession(date || undefined),
    staleTime: 30_000,
  })
  const data = session.data
  const minuteBasis = data?.basis === 'first_close' ? '相对首根分钟' :
    data?.basis === 'mixed' ? '相对昨收 / 首根分钟' : '相对昨收'
  const actual = data?.date ?? ''
  const times = data?.times ?? []
  const at = time === 'latest' ? times.at(-1) ?? '15:00' : time
  const industries = data?.industries ?? []
  const branches = [...new Set(industries.filter(row => row.name.includes('-')).map(row => row.name.split('-')[0]))]
  const rows = industries.filter(row => !branch || row.name.startsWith(`${branch}-`)).map(row => {
    const minute = rollingReturn(times, row.curve, at, window)
    const daily = minute == null && at === '15:00' && !window ? row.daily?.change ?? null : null
    return { ...row, change: minute ?? daily, via: minute != null ? '分钟' : daily != null ? '收盘日线' : '缺少行情' }
  }).sort((a, b) => (b.change ?? -Infinity) - (a.change ?? -Infinity) || a.name.localeCompare(b.name, 'zh'))
  const selected = rows.find(row => row.name === industry)
  const pick = useCallback((name: string) => setIndustry(name), [])
  const drill = useQuery({
    queryKey: QK.researchIndustryMembers(industry, actual),
    queryFn: () => api.researchIndustryMembers(industry, actual),
    enabled: !!selected && !!actual,
    staleTime: 30_000,
  })
  const option: EChartsOption = {
    tooltip: { renderMode: 'richText', formatter: value => {
      const name = 'name' in value ? value.name : ''
      const row = rows.find(item => item.name === name)
      return row ? `${row.name}  ${fmtPct(row.change)}\n映射 ${row.members} 只 · 分钟覆盖 ${row.minute_members} 只` : ''
    } },
    series: [{
      type: 'treemap', left: 0, right: 0, top: 0, bottom: 0,
      nodeClick: false, roam: false, breadcrumb: { show: false },
      label: { show: true, color: '#fff', formatter: item => {
        const row = rows.find(value => value.name === item.name)
        return `${item.name}\n${fmtPct(row?.change)}`
      } },
      itemStyle: { borderWidth: 2, borderColor: '#181b22', gapWidth: 2 },
      data: rows.map(row => ({ name: row.name, value: row.members, itemStyle: { color: tileColor(row.change) } })),
    }],
  }

  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="行业云图" subtitle="按交易日回看行业表现与成分股" />
    <SessionTools date={date} onDate={setDate} actual={actual} dates={data?.minute_dates} busy={session.isFetching}
      onRefresh={() => { void session.refetch(); if (selected) void drill.refetch() }}>
      <select aria-label="回放时点" className={inputClass} value={time} onChange={event => setTime(event.target.value)}>
        <option value="latest">最新时点</option><option value="11:30">午盘 11:30</option><option value="15:00">收盘 15:00</option>
        {times.filter(stamp => stamp !== '11:30' && stamp !== '15:00').map(stamp => <option key={stamp}>{stamp}</option>)}
        {!['latest', '11:30', '15:00', ...times].includes(time) && <option value={time}>{time}（缺数据）</option>}
      </select>
      <select aria-label="涨幅窗口" className={inputClass} value={window} onChange={event => setWindow(Number(event.target.value))}>
        <option value={0}>{minuteBasis}</option>
        {[1, 3, 5, 10].map(size => <option key={size} value={size}>近 {size} 分钟</option>)}
      </select>
      {branches.length > 0 && <select aria-label="行业层级" className={inputClass} value={branch} onChange={event => setBranch(event.target.value)}>
        <option value="">全部行业</option>{branches.map(name => <option key={name}>{name}</option>)}
      </select>}
    </SessionTools>
    <div className="min-h-0 flex-1 overflow-auto p-5">
      {session.isPending && <p role="status" className="text-sm text-secondary">正在读取行业云图…</p>}
      {session.isError && <p role="alert" className="text-sm text-danger">行业云图读取失败，可刷新重试。</p>}
      {data && <>
        <p className="mb-3 text-sm text-secondary">
          {actual} {at} · {rows.filter(row => row.change != null).length}/{rows.length} 个行业有涨幅 · 面积按映射成分数 · 行业归属取当前分类快照
        </p>
        {!data.times.includes(at) && (
          <DataRecoveryHint
            compact
            className="mb-3"
            message="该时点缺少行业分钟数据，收盘视图可显示同日的日线值。"
            actions={[
              { label: '前往同步分钟 K', to: '/data?open=minute' },
              { label: '盘中全量分钟设置', to: '/settings?tab=monitoring&highlight=minute-refresh' },
            ]}
          />
        )}
        {rows.length ? <ResearchChart option={option} label="行业涨跌分布" onItem={pick} />
          : (
            <DataRecoveryHint
              message="当前没有可用的行业分类或成分映射。"
              actions={[
                { label: '前往行业板块获取成分', to: '/industry-analysis', primary: true },
                { label: '前往数据同步', to: '/data' },
              ]}
            />
          )}
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          {!!rows.length && <div className="max-h-80 rounded-card border border-border bg-surface table-scroll">
            <table className={tableClass}>
              <thead><tr><th>行业</th><th>涨跌幅</th><th>分钟覆盖</th><th>取值</th></tr></thead>
              <tbody>{rows.map(row => <tr key={row.name}>
                <td><button type="button" aria-pressed={row.name === industry} className="text-accent hover:underline" onClick={() => pick(row.name)}>{row.name}</button></td>
                <td className={priceColorClass(row.change)}>{fmtPct(row.change)}</td>
                <td>{row.minute_members}/{row.members}</td><td>{row.via}</td>
              </tr>)}</tbody>
            </table>
          </div>}
          {selected && <div className="max-h-80 rounded-card border border-border bg-surface table-scroll">
            <h2 className="px-3 py-2 text-sm font-semibold">{selected.name} · 同日收盘成分</h2>
            {drill.isPending && <p className="px-3 py-2 text-sm text-secondary">正在读取成分行情…</p>}
            {drill.isError && <p role="alert" className="px-3 py-2 text-sm text-danger">成分行情读取失败。</p>}
            {drill.data && !drill.data.items.length && (
              <DataRecoveryHint
                compact
                className="px-3 py-2"
                message="该日没有可用的成分收盘数据。"
                actions={[{ label: '前往同步日 K', to: '/data?open=daily' }]}
              />
            )}
            {!!drill.data?.items.length && <table className={tableClass}>
              <thead><tr><th>证券</th><th>收盘涨跌幅</th></tr></thead>
              <tbody>{drill.data.items.map(({ symbol, name, change }) => <tr key={symbol}>
                <td><button type="button" className="text-accent hover:underline" onClick={() => openStockPreview({ symbol, name: name ?? undefined })}>
                  {name || symbol} <span className="text-xs text-muted">{name ? symbol : ''}</span>
                </button></td><td className={priceColorClass(change)}>{fmtPct(change)}</td>
              </tr>)}</tbody>
            </table>}
          </div>}
        </div>
      </>}
    </div>
  </section>
}
