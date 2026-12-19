import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type MonitorRule, type PersonalWatchTarget } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { Modal } from '@/components/Modal'
import { matchesIntradayScope } from './IntradayRuleDialog'

export function coversTarget(rule: MonitorRule, target: PersonalWatchTarget) {
  if (rule.type === 'intraday') return matchesIntradayScope(rule, target)
  if (rule.type === 'sector') return rule.sector_targets?.some(item => item.kind === 'index' && item.symbol === target.symbol) ?? false
  if (rule.type !== 'date' && (rule.asset_type ?? 'stock') !== target.asset_type) return false
  if (rule.type === 'date') return rule.symbols.length === 1 && rule.symbols[0] === target.symbol
  if (rule.scope === 'symbols') return rule.symbols.includes(target.symbol)
  if (rule.scope === 'watchlist_group') return Boolean(rule.group_id && target.group_ids.includes(rule.group_id))
  return rule.scope === 'all'
}

export function PersonalWatchPanel({ rules, rulesReady, snapshot }: {
  rules: MonitorRule[]
  rulesReady: boolean
  snapshot: ReturnType<typeof usePersonalWatchScope>
}) {
  const qc = useQueryClient()
  const [confirm, setConfirm] = useState(false)
  const watchlist = useQuery({ queryKey: QK.watchlist, queryFn: api.watchlistList, enabled: confirm })
  const targets = snapshot.data?.targets ?? []
  const allowed = new Set(targets.map(target => target.symbol))
  const enabled = snapshot.data?.enabled ?? false
  const activeRules = rules.filter(rule => rule.enabled)
  const changedRules = activeRules.filter(rule => {
    if (rule.type === 'intraday') return false
    if (rule.type === 'sector') return (rule.sector_targets ?? []).some(item => !item.symbol || !allowed.has(item.symbol))
    if (rule.type === 'date') return !targets.some(target => coversTarget(rule, target))
    if (rule.scope === 'symbols') return rule.symbols.some(symbol => !allowed.has(symbol))
    if (rule.scope === 'watchlist_group') return watchlist.data?.symbols.some(entry =>
      rule.group_id && entry.group_ids?.includes(rule.group_id) && !allowed.has(entry.symbol))
    return true
  })
  const save = useMutation({
    mutationFn: api.setPersonalWatchMode,
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: QK.personalWatch })
      setConfirm(false)
    },
  })
  return (
    <section aria-label="个人盯盘" className="mx-5 mb-2 rounded-card border border-border bg-surface px-3.5 py-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <h2 className="text-sm font-semibold text-foreground">个人盯盘</h2>
          <span className="text-xs text-secondary">
            {snapshot.isError ? '名单读取失败' : snapshot.data ? `${targets.length} 只 · ${enabled ? '已启用' : '未启用'}` : '正在读取…'}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Link to="/watchlist" className="text-xs text-secondary hover:text-accent">管理盯盘名单</Link>
          <button type="button" disabled={!snapshot.isSuccess || !rulesReady || save.isPending}
            onClick={() => enabled ? save.mutate(false) : setConfirm(true)}
            className="rounded-btn border border-accent/30 bg-accent/10 px-2.5 py-1.5 text-xs text-accent hover:bg-accent/20 disabled:opacity-50">
            {enabled ? '关闭个人模式' : '只盯持仓和关注'}
          </button>
        </div>
      </div>
      {targets.length > 0 && <details className="mt-1 text-xs text-secondary">
        <summary className="cursor-pointer">查看盯盘名单和规则状态</summary>
        <ul className="mt-1 max-h-32 divide-y divide-border overflow-auto">
          {targets.map(target => {
            const count = activeRules.filter(rule => coversTarget(rule, target)).length
            return <li key={target.symbol} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5">
              <span className="font-medium text-foreground">{target.name || target.symbol}</span>
              <span className="font-mono">{target.symbol}</span>
              <span>{target.qty > 0 ? target.focused ? '持仓 · 主动关注' : '持仓' : '主动关注'}</span>
              <span className="ml-auto text-muted">{!rulesReady ? '规则暂不可用' : count > 0 ? `${count} 条启用规则` : '未设置告警规则'}</span>
            </li>
          })}
        </ul>
      </details>}
      {snapshot.data && targets.length === 0 && <p className="mt-1 text-xs text-muted">登记持仓或在自选中勾选盯盘标的。{enabled && '名单为空，个人告警已暂停。'}</p>}
      {save.isError && <p role="alert" className="mt-1 text-xs text-danger">个人模式保存失败，请重试。</p>}
      {confirm && <Modal onClose={() => setConfirm(false)} ariaLabel="启用个人盯盘" panelClassName="w-[92vw] max-w-md rounded-card border border-border bg-surface p-4">
        <h3 className="text-sm font-semibold text-foreground">启用个人盯盘</h3>
        <p className="my-2 text-xs text-secondary">当前名单 {targets.length} 只。启用后，名单外的个人告警暂停。</p>
        <p className="max-h-20 overflow-auto break-words text-xs text-muted">
          {targets.map(target => target.name ? `${target.name} ${target.symbol}` : target.symbol).join('、') || '暂无标的'}
        </p>
        <div className="my-2 rounded border border-border px-2 py-1.5 text-xs text-secondary">
          {watchlist.isPending ? '正在核对现有规则…' : watchlist.isError ? '规则范围暂时无法核对' : changedRules.length === 0
            ? '没有受影响的已启用规则' : <>
              <p className="mb-1">受影响的规则（部分或全部提醒暂停）</p>
              <ul className="max-h-28 overflow-auto">
                {changedRules.map(rule => <li className="py-0.5" key={rule.id}>{rule.name}</li>)}
              </ul>
            </>}
        </div>
        {save.isError && <p role="alert" className="mb-1 text-xs text-danger">保存失败，请重试。</p>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setConfirm(false)} className="rounded-btn border border-border px-3 py-1.5 text-xs">取消</button>
          <button type="button" disabled={!watchlist.isSuccess || save.isPending} onClick={() => save.mutate(true)}
            className="rounded-btn bg-accent/15 px-3 py-1.5 text-xs text-accent disabled:opacity-50">启用个人盯盘</button>
        </div>
      </Modal>}
    </section>
  )
}

export function usePersonalWatchScope() {
  return useQuery({
    queryKey: QK.personalWatch,
    queryFn: () => api.personalWatch(),
    refetchInterval: 60_000,
    retry: false,
  })
}
