import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { FolderCog, Plus, Trash2 } from 'lucide-react'
import { Modal } from '@/components/Modal'
import { PageHeader } from '@/components/PageHeader'
import { toast } from '@/components/Toast'
import { openStockPreview } from '@/extensions/stockPreview'
import { api, type Lot, type PortfolioAccount } from '@/lib/api'
import { fmtAssetPrice, fmtPct, fmtPrice, priceColorClass } from '@/lib/format'
import { QK } from '@/lib/queryKeys'
import { ACCOUNT_COLOR_MAP, PortfolioPnlChart, resolveAccountColor } from './PortfolioPnlChart'
import {
  DEFAULT_ACCOUNT,
  aggregateLotsByAccount,
  holdingReturns,
  normalizeAccount,
  portfolioAmount as amount,
  summarizeAccountRows,
  summarizePortfolio,
  usePortfolioValuation,
  valueHoldings,
  type ValuedAccountHolding,
  type ValuedHolding,
} from './portfolioValuation'
import { isTrendRisk, scoreDelta, TrendBadge, TrendNavigation, useTrendWorkbench } from './trendWorkbench'
import { SortableTable } from '@/components/SortableTable'

const COLOR_KEYS = Object.keys(ACCOUNT_COLOR_MAP)

function AccountManagerModal({
  accounts,
  onClose,
}: {
  accounts: PortfolioAccount[]
  onClose: () => void
}) {
  const queries = useQueryClient()
  const [name, setName] = useState('')
  const [note, setNote] = useState('')
  const [color, setColor] = useState('emerald')
  const [editingName, setEditingName] = useState<string | null>(null)
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null)
  const [error, setError] = useState('')

  function invalidateAll() {
    void queries.invalidateQueries({ queryKey: QK.portfolioAccounts })
    void queries.invalidateQueries({ queryKey: QK.lots })
    void queries.invalidateQueries({ queryKey: ['research-portfolio-pnl-history'] })
  }

  const save = useMutation({
    mutationFn: () => api.saveResearchPortfolioAccount({ name: name.trim(), note: note.trim(), color }),
    onSuccess: () => {
      invalidateAll()
      toast(`已保存账户「${name.trim()}」`, 'success')
      setName('')
      setNote('')
      setColor('emerald')
      setEditingName(null)
      setError('')
    },
    onError: err => setError(err instanceof Error ? err.message : '账户保存失败'),
  })

  const remove = useMutation({
    mutationFn: (accName: string) => api.deleteResearchPortfolioAccount(accName, DEFAULT_ACCOUNT),
    onSuccess: (_data, accName) => {
      invalidateAll()
      toast(`已删除账户「${accName}」，名下批次已并入${DEFAULT_ACCOUNT}`, 'success')
      setConfirmDelete(null)
    },
    onError: err => setError(err instanceof Error ? err.message : '删除失败'),
  })

  function startEdit(acc: PortfolioAccount) {
    setEditingName(acc.name)
    setName(acc.name)
    setNote(acc.note)
    setColor(acc.color || 'blue')
    setError('')
  }

  return (
    <Modal labelledBy="portfolio-account-manager-title" onClose={() => { if (!save.isPending && !remove.isPending) onClose() }}>
      <div className="w-[92vw] max-w-lg space-y-4 p-5">
        <div className="flex items-center justify-between border-b border-border/70 pb-3">
          <div>
            <h2 id="portfolio-account-manager-title" className="text-[15px] font-semibold text-foreground">
              多账户管理
            </h2>
            <p className="mt-0.5 text-xs text-muted">为不同券商/策略实盘建立独立持仓账户并追踪每日浮盈</p>
          </div>
          <button type="button" onClick={onClose} className="rounded-btn border border-border px-2.5 py-1 text-xs text-secondary hover:text-foreground">
            关闭
          </button>
        </div>

        <div className="max-h-56 space-y-2 overflow-auto">
          {accounts.map(acc => {
            const c = resolveAccountColor(acc.color)
            return (
              <div key={acc.name} className="flex items-center justify-between gap-2 rounded-lg border border-border/70 bg-base px-3 py-2 text-xs">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className={`h-2.5 w-2.5 rounded-full ${c.dot}`} />
                    <span className="font-medium text-foreground">{acc.name}</span>
                    {acc.is_default && <span className="rounded bg-elevated px-1.5 py-0.5 text-[10px] text-muted">系统默认</span>}
                    <span className="font-mono text-muted">{acc.lot_count ?? 0} 批 / {acc.symbol_count ?? 0} 只</span>
                  </div>
                  {acc.note && <div className="mt-0.5 truncate text-muted">{acc.note}</div>}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => startEdit(acc)}
                    className="rounded border border-border px-2 py-1 text-secondary hover:border-accent hover:text-accent"
                  >
                    编辑
                  </button>
                  {!acc.is_default && (
                    confirmDelete === acc.name ? (
                      <button
                        type="button"
                        disabled={remove.isPending}
                        onClick={() => remove.mutate(acc.name)}
                        className="rounded border border-danger/40 bg-danger/15 px-2 py-1 text-danger"
                      >
                        确认迁出并删除
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDelete(acc.name)}
                        title="删除后该账户名下批次将自动转入默认账户"
                        className="rounded border border-border p-1 text-secondary hover:border-danger/40 hover:text-danger"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      </button>
                    )
                  )}
                </div>
              </div>
            )
          })}
        </div>

        <form
          className="space-y-3 rounded-lg border border-border/80 bg-elevated/30 p-3.5"
          onSubmit={event => {
            event.preventDefault()
            if (!name.trim()) {
              setError('请输入账户名称')
              return
            }
            save.mutate()
          }}
        >
          <div className="flex items-center justify-between text-xs font-medium text-foreground">
            <span>{editingName ? `编辑账户 · ${editingName}` : '新增账户'}</span>
            {editingName && (
              <button
                type="button"
                onClick={() => { setEditingName(null); setName(''); setNote(''); setColor('emerald') }}
                className="text-accent hover:underline"
              >
                切回新增
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <label className="block space-y-1 text-xs">
              <span className="text-secondary">账户名称</span>
              <input
                value={name}
                maxLength={40}
                disabled={Boolean(editingName)}
                onChange={event => setName(event.target.value)}
                placeholder="如：华泰主账户 / 东财短线"
                className="block h-8 w-full rounded-input border border-border bg-base px-2.5 text-foreground disabled:opacity-60"
              />
            </label>
            <label className="block space-y-1 text-xs">
              <span className="text-secondary">账户备注（可选）</span>
              <input
                value={note}
                maxLength={120}
                onChange={event => setNote(event.target.value)}
                placeholder="如：中线底仓 / 打板小仓位"
                className="block h-8 w-full rounded-input border border-border bg-base px-2.5 text-foreground"
              />
            </label>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs">
              <span className="text-secondary">账户色标</span>
              {COLOR_KEYS.map(key => {
                const c = resolveAccountColor(key)
                return (
                  <button
                    key={key}
                    type="button"
                    aria-label={`颜色 ${key}`}
                    aria-pressed={color === key}
                    onClick={() => setColor(key)}
                    className={`h-5 w-5 rounded-full ${c.dot} ${color === key ? 'ring-2 ring-foreground ring-offset-2 ring-offset-surface' : 'opacity-65 hover:opacity-100'}`}
                  />
                )
              })}
            </div>
            <button
              type="submit"
              disabled={save.isPending}
              className="inline-flex h-8 items-center gap-1 rounded-btn bg-accent px-3 text-xs font-medium text-white disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              {save.isPending ? '保存中…' : editingName ? '更新账户' : '添加账户'}
            </button>
          </div>
          {error && <p role="alert" className="text-xs text-danger">{error}</p>}
        </form>
      </div>
    </Modal>
  )
}

export default function PortfolioOverview() {
  const queries = useQueryClient()
  const { lots, quotes, rows: mergedValues } = usePortfolioValuation()
  const workbench = useTrendWorkbench()
  const [selectedAccount, setSelectedAccount] = useState<string>('__ALL__')
  const [viewScope, setViewScope] = useState<'split' | 'merged'>('split')
  const [days, setDays] = useState(30)
  const [managerOpen, setManagerOpen] = useState(false)

  const accountsQuery = useQuery({
    queryKey: QK.portfolioAccounts,
    queryFn: api.researchPortfolioAccounts,
    staleTime: 60_000,
  })
  const pnlHistory = useQuery({
    queryKey: QK.portfolioPnlHistory(days),
    queryFn: () => api.researchPortfolioPnlHistory(days),
    staleTime: 30_000,
  })

  const rawLots = lots.data?.lots ?? []
  const quoteList = quotes.data?.quotes ?? []
  const accountList = accountsQuery.data?.accounts ?? []

  const accountSummaries = useMemo(
    () => summarizeAccountRows(rawLots, quoteList, accountList),
    [rawLots, quoteList, accountList],
  )
  const accountColorByName = useMemo(
    () => new Map(accountSummaries.map(item => [item.account, item.color])),
    [accountSummaries],
  )

  const activeAccount =
    selectedAccount === '__ALL__' || accountSummaries.some(a => a.account === selectedAccount)
      ? selectedAccount
      : '__ALL__'

  const accountHoldings = useMemo(() => aggregateLotsByAccount(rawLots), [rawLots])
  const accountValued = useMemo(() => valueHoldings(accountHoldings, quoteList), [accountHoldings, quoteList])

  const trends = useMemo(() => new Map(workbench.data?.items.map(item => [item.symbol, item])), [workbench.data?.items])
  const signals = useMemo(
    () =>
      new Set(
        workbench.data?.events
          .filter(event => event.state === 'active' && event.rule !== 'above_high20')
          .map(event => event.symbol),
      ),
    [workbench.data?.events],
  )

  const displayRows = useMemo(() => {
    const sourceRows: Array<(ValuedHolding | ValuedAccountHolding) & { accountName?: string; lotIds?: string[] }> =
      activeAccount === '__ALL__' && viewScope === 'merged'
        ? mergedValues.map(r => ({ ...r, accountName: undefined, lotIds: undefined }))
        : accountValued
            .filter(r => activeAccount === '__ALL__' || r.holding.account === activeAccount)
            .map(r => ({ ...r, accountName: r.holding.account, lotIds: r.holding.lotIds }))

    return sourceRows
      .map(row => {
        const trend = trends.get(row.holding.symbol)
        const risk = isTrendRisk(trend?.state) || signals.has(row.holding.symbol)
        return { ...row, trend, risk }
      })
      .sort(
        (left, right) =>
          Number(right.risk) - Number(left.risk)
          || left.holding.symbol.localeCompare(right.holding.symbol)
          || (left.accountName ?? '').localeCompare(right.accountName ?? ''),
      )
  }, [activeAccount, viewScope, mergedValues, accountValued, trends, signals])

  const summary = useMemo(() => {
    const base =
      activeAccount === '__ALL__'
        ? mergedValues
        : accountValued.filter(r => r.holding.account === activeAccount)
    return summarizePortfolio(base)
  }, [activeAccount, mergedValues, accountValued])

  const riskCount = useMemo(
    () => new Set(displayRows.filter(r => r.risk).map(r => r.holding.symbol)).size,
    [displayRows],
  )

  const navList = displayRows.map(({ holding, quote }) => ({ symbol: holding.symbol, name: quote?.name }))

  const reassignAccount = useMutation({
    mutationFn: async ({ lotIds, targetAccount }: { lotIds: string[]; targetAccount: string }) => {
      const lotMap = new Map<string, Lot>(rawLots.map(l => [l.id, l]))
      for (const id of lotIds) {
        const original = lotMap.get(id)
        if (original && normalizeAccount(original.account) !== targetAccount) {
          await api.lotSave({ ...original, account: targetAccount })
        }
      }
    },
    onSuccess: (_data, vars) => {
      void queries.invalidateQueries({ queryKey: QK.lots })
      void queries.invalidateQueries({ queryKey: QK.portfolioAccounts })
      void queries.invalidateQueries({ queryKey: ['research-portfolio-pnl-history'] })
      toast(`已将持仓批次调至「${vars.targetAccount}」`, 'success')
    },
    onError: err => toast(err instanceof Error ? err.message : '调整账户失败', 'error'),
  })

  // Guard holdingReturns import check in case future edits reference it
  void holdingReturns

  return (
    <section className="flex h-full min-h-0 flex-col bg-base">
      <PageHeader
        title="持仓总览"
        subtitle="支持多账户隔离核算、逐日浮盈变化追踪与趋势风险联动预警"
        right={
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setManagerOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-btn border border-border px-3 py-2 text-sm text-foreground hover:border-accent hover:text-accent"
            >
              <FolderCog className="h-4 w-4" aria-hidden="true" />
              管理账户
            </button>
            <Link
              to="/lots"
              className="rounded-btn border border-border px-3 py-2 text-sm text-accent hover:bg-elevated"
            >
              管理持仓批次
            </Link>
          </div>
        }
      />
      <TrendNavigation />

      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3 text-sm">
        <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="持仓账户切换">
          <button
            type="button"
            role="tab"
            aria-selected={activeAccount === '__ALL__'}
            onClick={() => setSelectedAccount('__ALL__')}
            className={`inline-flex items-center gap-1.5 rounded-btn border px-3 py-1.5 text-xs transition-colors ${
              activeAccount === '__ALL__'
                ? 'border-accent bg-accent/10 text-accent'
                : 'border-border text-secondary hover:text-foreground'
            }`}
          >
            <span>全部账户</span>
            <span className="font-mono text-muted">
              {mergedValues.length}只 / {rawLots.length}批
            </span>
          </button>

          {accountSummaries.map(acc => {
            const c = resolveAccountColor(acc.color)
            const selected = activeAccount === acc.account
            return (
              <button
                key={acc.account}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setSelectedAccount(acc.account)}
                className={`inline-flex items-center gap-1.5 rounded-btn border px-3 py-1.5 text-xs transition-colors ${
                  selected
                    ? 'border-accent bg-accent/10 text-accent'
                    : 'border-border text-secondary hover:text-foreground'
                }`}
              >
                <span className={`h-2 w-2 rounded-full ${c.dot}`} />
                <span>{acc.account}</span>
                <span className="font-mono text-muted">{acc.symbolCount}只</span>
                {acc.dailyChange != null && (
                  <span className={`font-mono ${priceColorClass(acc.dailyChange)}`}>
                    {amount(acc.dailyChange)}
                  </span>
                )}
              </button>
            )
          })}
        </div>

        {activeAccount === '__ALL__' && accountSummaries.length > 1 && (
          <div className="inline-flex rounded-btn border border-border bg-surface p-0.5 text-xs">
            <button
              type="button"
              aria-pressed={viewScope === 'split'}
              onClick={() => setViewScope('split')}
              className={`rounded px-2.5 py-1 ${viewScope === 'split' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              按账户拆分
            </button>
            <button
              type="button"
              aria-pressed={viewScope === 'merged'}
              onClick={() => setViewScope('merged')}
              className={`rounded px-2.5 py-1 ${viewScope === 'merged' ? 'bg-accent text-white' : 'text-secondary hover:text-foreground'}`}
            >
              合并同标的
            </button>
          </div>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col overflow-auto px-5 py-4">
        {lots.isPending && <p role="status" className="text-sm text-secondary">正在读取持仓批次…</p>}
        {lots.isError && (
          <p role="alert" className="mb-3 text-sm text-danger">
            持仓批次读取失败。{' '}
            <button type="button" onClick={() => void lots.refetch()} className="underline">
              重试
            </button>
          </p>
        )}
        {quotes.isError && (
          <p role="alert" className="mb-3 text-sm text-danger">
            报价更新失败。{' '}
            <button type="button" onClick={() => void quotes.refetch()} className="underline">
              重试
            </button>
          </p>
        )}
        {workbench.isError && (
          <p role="alert" className="mb-3 text-sm text-danger">
            趋势研判读取失败。{' '}
            <button type="button" onClick={() => void workbench.refetch()} className="underline">
              重试
            </button>
          </p>
        )}

        <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-xs text-secondary">持仓估算市值（元）</div>
            <div className="mt-1 font-mono text-lg font-semibold tabular-nums text-foreground">
              {summary.marketValue > 0 ? amount(summary.marketValue).replace(/^\+/, '') : '—'}
            </div>
            <div className="text-xs text-muted">
              {activeAccount === '__ALL__' ? '全账户合计' : activeAccount} · {summary.date || '暂无报价日'}
            </div>
          </div>

          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-xs text-secondary">同日浮动盈亏合计（元）</div>
            <div className={`mt-1 font-mono text-lg font-semibold tabular-nums ${priceColorClass(summary.profit)}`}>
              {amount(summary.profit)}
            </div>
            <div className="text-xs text-muted">
              收益率{' '}
              <span className={`font-mono ${priceColorClass(summary.returnRatio)}`}>
                {fmtPct(summary.returnRatio)}
              </span>{' '}
              · 覆盖 {summary.profitCount}/{displayRows.length}
            </div>
          </div>

          <div className="rounded-card border border-border bg-surface p-3">
            <div className="text-xs text-secondary">同日市值变动合计（元）</div>
            <div className={`mt-1 font-mono text-lg font-semibold tabular-nums ${priceColorClass(summary.dailyChange)}`}>
              {amount(summary.dailyChange)}
            </div>
            <div className="text-xs text-muted">
              {summary.date || '暂无报价日期'} · 覆盖 {summary.changeCount} 行
            </div>
          </div>

          <Link
            to="/research/trend-events"
            className="rounded-card border border-border bg-surface p-3 transition-colors hover:border-accent/50 hover:bg-elevated/40"
          >
            <div className="text-xs text-secondary">趋势风险持仓数</div>
            <div className={`mt-1 font-mono text-lg font-semibold tabular-nums ${riskCount > 0 ? 'text-warning' : 'text-foreground'}`}>
              {riskCount} 只
            </div>
            <div className="text-xs text-muted">走弱 / 破位 / 活跃风险事件（点击核查）</div>
          </Link>
        </div>

        <Concentration key={activeAccount} account={activeAccount} data={quotes.data?.weights?.[activeAccount]} />
        {activeAccount === '__ALL__' && accountSummaries.length >= 2 && (
          <div className="mb-4">
            <div className="mb-2 text-xs font-medium text-secondary">多账户横向对比（点击卡片切入单账户明细）</div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {accountSummaries.map(acc => {
                const c = resolveAccountColor(acc.color)
                return (
                  <button
                    key={acc.account}
                    type="button"
                    onClick={() => setSelectedAccount(acc.account)}
                    className="rounded-card border border-border bg-surface p-3.5 text-left transition-colors hover:border-accent/50 hover:bg-elevated/35"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 font-medium text-foreground">
                        <span className={`h-2.5 w-2.5 rounded-full ${c.dot}`} />
                        <span>{acc.account}</span>
                      </div>
                      <span className="font-mono text-xs text-muted">
                        {acc.symbolCount}只 · {acc.lotCount}批
                      </span>
                    </div>
                    {acc.note && <div className="mt-1 truncate text-xs text-muted">{acc.note}</div>}
                    <div className="mt-3 grid grid-cols-3 gap-2 font-mono text-xs tabular-nums">
                      <div>
                        <div className="text-[11px] text-muted">浮盈</div>
                        <div className={priceColorClass(acc.profit)}>{amount(acc.profit)}</div>
                      </div>
                      <div>
                        <div className="text-[11px] text-muted">收益率</div>
                        <div className={priceColorClass(acc.returnRatio)}>{fmtPct(acc.returnRatio)}</div>
                      </div>
                      <div>
                        <div className="text-[11px] text-muted">当日变动</div>
                        <div className={priceColorClass(acc.dailyChange)}>{amount(acc.dailyChange)}</div>
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        <PortfolioPnlChart
          history={pnlHistory.data}
          selectedAccount={activeAccount}
          days={days}
          onDaysChange={setDays}
          isFetching={pnlHistory.isFetching}
        />

        {lots.isSuccess && rawLots.length === 0 ? (
          <p className="text-sm text-secondary">
            暂无登记的持仓批次，可在{' '}
            <Link to="/lots" className="text-accent hover:underline">持仓提醒</Link>{' '}
            登记个股或 ETF 批次并选择所属账户。
          </p>
        ) : displayRows.length === 0 ? (
          <p className="text-sm text-secondary">
            账户「{activeAccount}」名下暂无登记批次，可在 <Link to="/lots" className="text-accent hover:underline">持仓提醒</Link> 添加或将已有批次调拨至此账户。
          </p>
        ) : (
          <div className="flex min-h-[24rem] flex-1 flex-col overflow-hidden rounded-card border border-border bg-surface">
            <div className="table-scroll min-h-0 flex-1 !max-h-none">
            <SortableTable className="w-full min-w-[1080px] text-xs">
              <thead className="border-b border-border bg-elevated text-secondary">
                <tr>
                  {(activeAccount === '__ALL__' && viewScope === 'split'
                    ? ['证券', '所属账户', '趋势研判', '批次数', '登记数量', '加权成本', '最新报价', '浮动盈亏（元）', '浮动收益率', '单日涨跌幅', '单日市值变动（元）', '行情日期']
                    : ['证券', '趋势研判', '批次数', '登记数量', '加权成本', '最新报价', '浮动盈亏（元）', '浮动收益率', '单日涨跌幅', '单日市值变动（元）', '行情日期']
                  ).map(label => (
                    <th key={label} scope="col" className="whitespace-nowrap px-3.5 py-2.5 text-left font-medium">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {displayRows.map(({ holding, quote, trend, risk, returns, date, accountName, lotIds }) => {
                  const { symbol, qty, batches, averageCost } = holding
                  const name = quote?.name ?? trend?.name
                  const rowKey = accountName ? `${accountName}:${symbol}` : symbol
                  const accColor = accountName ? resolveAccountColor(accountColorByName.get(accountName)) : null
                  return (
                    <tr key={rowKey} className="hover:bg-elevated/30">
                      <td className="px-3.5 py-2.5">
                        <button
                          type="button"
                          className="text-accent hover:underline"
                          onClick={() => openStockPreview({ symbol, name, navList })}
                        >
                          {name || symbol}
                        </button>
                        {name && <span className="ml-2 font-mono text-xs text-muted">{symbol}</span>}
                      </td>
                      {activeAccount === '__ALL__' && viewScope === 'split' && (
                        <td className="whitespace-nowrap px-3.5 py-2.5">
                          <div className="flex items-center gap-1.5">
                            <span className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs ${accColor?.badge ?? ''}`}>
                              <span className={`h-1.5 w-1.5 rounded-full ${accColor?.dot ?? 'bg-accent'}`} />
                              {accountName}
                            </span>
                            {lotIds && lotIds.length > 0 && accountSummaries.length > 1 && (
                              <select
                                aria-label={`调整 ${name || symbol} 所属账户`}
                                value={accountName}
                                disabled={reassignAccount.isPending}
                                onChange={event =>
                                  reassignAccount.mutate({ lotIds, targetAccount: event.target.value })
                                }
                                className="h-6 rounded border border-border bg-base px-1 text-[11px] text-secondary hover:border-accent"
                              >
                                {accountSummaries.map(acc => (
                                  <option key={acc.account} value={acc.account}>
                                    → {acc.account}
                                  </option>
                                ))}
                              </select>
                            )}
                          </div>
                        </td>
                      )}
                      <td className="whitespace-nowrap px-3.5 py-2.5">
                        {trend ? <TrendBadge state={trend.state} /> : '—'}
                        {risk && (
                          <Link to="/research/trend-events" className="ml-2 text-xs text-warning hover:underline">
                            待复核
                          </Link>
                        )}
                        {trend?.score != null && (
                          <div className="mt-1 text-xs text-muted" title={trend.score_date ?? undefined}>
                            评分 {trend.score} · 5 日 {scoreDelta(trend.delta_5d)}
                          </div>
                        )}
                      </td>
                      <td className="px-3.5 py-2.5 font-mono tabular-nums">{batches}</td>
                      <td className="px-3.5 py-2.5 font-mono tabular-nums">{qty > 0 ? qty.toLocaleString('zh-CN') : '—'}</td>
                      <td className="px-3.5 py-2.5 font-mono tabular-nums">
                        {averageCost == null ? <span className="text-xs text-secondary">数量或成本缺失</span> : fmtPrice(averageCost, 3)}
                      </td>
                      <td className="px-3.5 py-2.5 font-mono tabular-nums">{fmtAssetPrice(quote?.price, quote?.asset_type)}</td>
                      <td className={`px-3.5 py-2.5 font-mono tabular-nums ${priceColorClass(returns.profit)}`}>
                        {amount(returns.profit)}
                      </td>
                      <td className={`px-3.5 py-2.5 font-mono tabular-nums ${priceColorClass(returns.returnRatio)}`}>
                        {fmtPct(returns.returnRatio)}
                      </td>
                      <td className={`px-3.5 py-2.5 font-mono tabular-nums ${priceColorClass(quote?.change_pct)}`}>
                        {fmtPct(quote?.change_pct)}
                      </td>
                      <td className={`px-3.5 py-2.5 font-mono tabular-nums ${priceColorClass(returns.dailyChange)}`}>
                        {amount(returns.dailyChange)}
                      </td>
                      <td className="whitespace-nowrap px-3.5 py-2.5 text-secondary" title={quote?.quote_freshness.message}>
                        {date ?? '—'}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </SortableTable>
            </div>
          </div>
        )}
      </div>

      {managerOpen && (
        <AccountManagerModal
          accounts={
            accountsQuery.data?.accounts
            ?? accountSummaries.map(s => ({ name: s.account, note: s.note, color: s.color, lot_count: s.lotCount, symbol_count: s.symbolCount, is_default: s.isDefault }))
          }
          onClose={() => setManagerOpen(false)}
        />
      )}
    </section>
  )
}

function Concentration({ account, data }: { account: string; data?: import('@/lib/api').PortfolioWeights }) {
  const client = useQueryClient()
  const limits = useQuery({ queryKey: QK.portfolioLimits, queryFn: api.portfolioLimits })
  const cashQuery = useQuery({ queryKey: QK.portfolioCash, queryFn: api.riskAccountCashList })
  const corrQuery = useQuery({
    queryKey: QK.portfolioCorrelation(account === '__ALL__' ? '' : account),
    queryFn: () => api.riskPortfolioCorrelation({ account: account === '__ALL__' ? undefined : account, days: 20 }),
    staleTime: 60_000,
  })
  const [input, setInput] = useState('')
  const [cashInput, setCashInput] = useState('')
  const save = useMutation({ mutationFn: api.setPortfolioLimit, onSuccess: v => client.setQueryData(QK.portfolioLimits, v) })
  const saveCash = useMutation({
    mutationFn: (cash: number) => api.riskAccountCashSave(account === '__ALL__' ? DEFAULT_ACCOUNT : account, cash),
    onSuccess: v => {
      client.setQueryData(QK.portfolioCash, { accounts: v.accounts })
      setCashInput('')
      toast('已保存账户现金', 'success')
    },
  })
  if (!data) return null
  const pct = (v: number) => (100 * v).toFixed(1) + '%'
  const stocks = Object.entries(data.stocks).sort((a,b) => b[1] - a[1])
  const top = stocks.slice(0, 5)
  const rule = limits.data?.rules[account]
  const cashKey = account === '__ALL__' ? DEFAULT_ACCOUNT : account
  const savedCash = cashQuery.data?.accounts?.[cashKey]
  const corrData = corrQuery.data
  return <section className="mb-4 space-y-2 rounded-card border border-border bg-surface p-3 text-xs text-secondary">
    <strong>持仓集中度 · 估值覆盖 {stocks.length}/{stocks.length + data.missing.length} 只 · 可估值市值，不含现金</strong>
    {top.length > 0 && <>
      <p>最大单股 {top[0][0]} {pct(top[0][1])} · 前五合计 {pct(top.reduce((s, [,v]) => s + v, 0))}</p>
      <details><summary className="cursor-pointer">单股及行业明细（当前分类）</summary>
        {[stocks, Object.entries(data.industries)].map((group,i) => <p key={i}>{group.map(([k,v]) => k + ' ' + pct(v)).join(' · ')}</p>)}
      </details>
    </>}
    {!!data.missing.length && <p className="text-warning">缺价未计入，占比仅供参考 · {data.missing.join('、')}</p>}
    {!!data.carried.length && <p>沿用非实时价 · {data.carried.join('、')}</p>}
    <div className="flex flex-wrap items-center gap-2">
      单股上限 {rule ? rule.limit + '%' : '关闭'} · 仅实时全覆盖时提醒，≤ 上限恢复
      <input aria-label="单股上限百分比" type="number" min="0" max="100" className="h-7 w-20 rounded-input border border-border bg-base px-2 text-xs text-foreground" value={input} onChange={e => setInput(e.target.value)} />%
      <button type="button" className="inline-flex h-7 items-center rounded-btn border border-border bg-elevated px-2.5 text-xs font-medium text-foreground transition-colors hover:border-accent/50 disabled:cursor-not-allowed disabled:opacity-45" disabled={save.isPending || !(+input > 0 && +input <= 100)} onClick={() => save.mutate({account, limit: +input})}>保存上限</button>
      {rule && <button type="button" className="inline-flex h-7 items-center rounded-btn border border-border bg-surface px-2.5 text-xs text-secondary transition-colors hover:border-danger/50 hover:text-danger disabled:opacity-45" disabled={save.isPending} onClick={() => save.mutate({account, limit: null})}>关闭提醒</button>}
      <Link to="/monitor" className="text-accent">监控记录</Link>
      {(save.isError || limits.isError) && <span role="alert">提醒设置读写失败</span>}
    </div>
    {/* T06: 账户现金与真实总仓位 % */}
    <div className="flex flex-wrap items-center gap-2 border-t border-border/50 pt-2">
      <span>账户现金（{cashKey}）：{savedCash != null ? `¥${savedCash.toLocaleString()}` : '未录入'}</span>
      <input
        aria-label="账户可用现金"
        type="number"
        min="0"
        step="1000"
        placeholder="输入现金金额"
        className="h-7 w-28 rounded-input border border-border bg-base px-2 text-xs font-mono text-foreground"
        value={cashInput}
        onChange={e => setCashInput(e.target.value)}
      />
      <button
        type="button"
        disabled={saveCash.isPending || cashInput === '' || !(Number(cashInput) >= 0)}
        onClick={() => saveCash.mutate(Number(cashInput))}
        className="inline-flex h-7 items-center rounded-btn border border-border bg-elevated px-2.5 text-xs font-medium text-foreground hover:border-accent/50 disabled:opacity-45 cursor-pointer"
      >
        保存现金
      </button>
    </div>
    {/* T06: 20日持仓收益相关性预警 */}
    {corrData && corrData.symbols.length >= 2 && (
      <div className="border-t border-border/50 pt-2 space-y-1">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-medium text-foreground">近 {corrData.window_days} 日持仓收益相关性</span>
          <span className="text-[11px] text-muted">{corrData.symbols.length} 只标的 · 高相关阈值 ≥ 0.75</span>
        </div>
        {corrData.high_corr_pairs.length === 0 ? (
          <p className="text-[11px] text-muted">当前持仓未检测到高相关组合对（分散度良好）。</p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {corrData.high_corr_pairs.slice(0, 6).map(p => (
              <span key={`${p.a}-${p.b}`} className="rounded border border-warning/35 bg-warning/10 px-2 py-0.5 text-[11px] text-warning">
                {p.a_name} ↔ {p.b_name}：r = {p.corr.toFixed(2)}（{p.samples}日）
              </span>
            ))}
          </div>
        )}
      </div>
    )}
  </section>
}
