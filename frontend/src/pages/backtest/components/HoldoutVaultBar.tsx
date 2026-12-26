import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lock, ShieldAlert, Unlock, X } from 'lucide-react'
import { api } from '@/lib/api'
import { toast } from '@/components/Toast'

const ACTION_LABEL: Record<string, string> = {
  lock: '开启/收紧锁定',
  unlock: '解锁/放宽',
  clamp: '自动截断拦截',
  evaluate: '盲测验收登记',
  update: '配置更新',
}

export function HoldoutVaultBar({ className = '' }: { className?: string }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [mode, setMode] = useState<'rolling_days' | 'fixed_date'>('rolling_days')
  const [holdoutDays, setHoldoutDays] = useState('180')
  const [holdoutStart, setHoldoutStart] = useState('')
  const [note, setNote] = useState('')
  const [reason, setReason] = useState('')

  const vaultQuery = useQuery({
    queryKey: ['holdout-vault'],
    queryFn: api.holdoutVaultStatus,
    staleTime: 30_000,
  })

  const updateMut = useMutation({
    mutationFn: api.holdoutVaultUpdate,
    onSuccess: (data) => {
      qc.setQueryData(['holdout-vault'], data)
      setReason('')
      toast(data.enabled ? `已锁定盲测仓（截止 ${data.cutoff_date ?? '—'}）` : '已关闭盲测仓锁定（已记入审计）', 'success')
    },
    onError: (err) => {
      toast(`更新盲测仓失败：${err instanceof Error ? err.message : '请重试'}`, 'error')
    },
  })

  const vault = vaultQuery.data
  if (!vault) return null

  const openPanel = () => {
    setMode(vault.mode)
    setHoldoutDays(String(vault.holdout_days || 180))
    setHoldoutStart(vault.holdout_start || vault.holdout_start_resolved || '')
    setNote(vault.note || '')
    setReason('')
    setOpen(true)
  }

  const handleQuickEnable = () => {
    updateMut.mutate({
      enabled: true,
      mode: 'rolling_days',
      holdout_days: 180,
      note: '研发默认锁定最近 180 天盲测期',
      reason: '一键启用 180 天锁定',
    })
  }

  const handleSave = (enabled: boolean) => {
    updateMut.mutate({
      enabled,
      mode,
      holdout_days: Math.max(14, Math.min(1095, Math.round(Number(holdoutDays) || 180))),
      holdout_start: mode === 'fixed_date' ? holdoutStart || null : null,
      note,
      reason,
    })
  }

  return (
    <div className={className}>
      {vault.enabled ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-btn border border-emerald-500/30 bg-emerald-500/5 px-3 py-1.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-foreground">
            <Lock className="h-3.5 w-3.5 shrink-0 text-emerald-600 dark:text-emerald-400" />
            <span className="font-medium text-emerald-700 dark:text-emerald-300">Holdout Vault 已锁定</span>
            <span className="text-secondary">
              截止日 <b className="font-mono text-foreground">{vault.cutoff_date ?? '—'}</b>（之后为盲测禁区，优化/挖掘/AI迭代自动截断）
            </span>
            <span className="rounded border border-border/70 bg-surface px-1.5 py-0.5 font-mono text-[10px] text-secondary">
              拦截 {vault.clamp_count} · 解锁 {vault.unlock_count} · 验收 {vault.evaluation_count}
            </span>
          </div>
          <button
            type="button"
            onClick={openPanel}
            className="inline-flex h-6 items-center rounded border border-border bg-surface px-2 text-[11px] font-medium text-secondary hover:border-accent/40 hover:text-accent"
          >
            配置与审计日志
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-btn border border-amber-500/30 bg-amber-500/5 px-3 py-1.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 text-secondary">
            <Unlock className="h-3.5 w-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
            <span className="font-medium text-amber-700 dark:text-amber-300">Holdout Vault 未启用</span>
            <span>建议锁定最近 180 天作为终极盲测期，防止稳健优化/挖掘/AI迭代反复窥探样本外。</span>
            {vault.unlock_count > 0 && (
              <span className="rounded border border-amber-500/30 bg-surface px-1.5 py-0.5 font-mono text-[10px] text-amber-700 dark:text-amber-300">
                历史解锁 {vault.unlock_count} 次
              </span>
            )}
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={updateMut.isPending}
              onClick={handleQuickEnable}
              className="inline-flex h-6 items-center rounded bg-accent px-2.5 text-[11px] font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              一键启用 180 天锁定
            </button>
            <button
              type="button"
              onClick={openPanel}
              className="inline-flex h-6 items-center rounded border border-border bg-surface px-2 text-[11px] text-secondary hover:border-accent/40 hover:text-accent"
            >
              自定义配置
            </button>
          </div>
        </div>
      )}

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-card border border-border bg-surface shadow-xl">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-accent" />
                <h3 className="text-sm font-semibold text-foreground">Holdout Vault（锁定盲测仓）与审计日志</h3>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded p-1 text-secondary hover:bg-elevated hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-4 overflow-y-auto p-4 text-xs">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-secondary">锁定模式</label>
                  <select
                    value={mode}
                    onChange={(e) => setMode(e.target.value as 'rolling_days' | 'fixed_date')}
                    className="h-8 w-full rounded-input border border-border bg-base px-2 text-xs text-foreground"
                  >
                    <option value="rolling_days">滚动锁定最近 N 天</option>
                    <option value="fixed_date">固定盲测起始日期</option>
                  </select>
                </div>
                {mode === 'rolling_days' ? (
                  <div>
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <label className="text-secondary">盲测窗口天数（14~1095）</label>
                      <div className="flex items-center gap-1">
                        {[
                          { label: '180天', days: '180' },
                          { label: '1年', days: '365' },
                          { label: '2年', days: '730' },
                        ].map((p) => (
                          <button
                            key={p.days}
                            type="button"
                            onClick={() => setHoldoutDays(p.days)}
                            className={`rounded border px-1.5 py-0 text-[10px] leading-4 ${
                              holdoutDays === p.days
                                ? 'border-accent/50 bg-accent/15 text-accent font-medium'
                                : 'border-border bg-base text-muted hover:text-foreground'
                            }`}
                          >
                            {p.label}
                          </button>
                        ))}
                      </div>
                    </div>
                    <input
                      type="number"
                      min={14}
                      max={1095}
                      value={holdoutDays}
                      onChange={(e) => setHoldoutDays(e.target.value)}
                      className="h-8 w-full rounded-input border border-border bg-base px-2 text-xs text-foreground"
                    />
                  </div>
                ) : (
                  <div>
                    <label className="mb-1 block text-secondary">盲测起始日（含该日起锁定）</label>
                    <input
                      type="date"
                      value={holdoutStart}
                      onChange={(e) => setHoldoutStart(e.target.value)}
                      className="h-8 w-full rounded-input border border-border bg-base px-2 text-xs text-foreground"
                    />
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-secondary">备注（可选）</label>
                  <input
                    type="text"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="如：2026Q3-Q4 终极盲测集"
                    className="h-8 w-full rounded-input border border-border bg-base px-2 text-xs text-foreground"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-secondary">本次变更/解锁原因（记入审计）</label>
                  <input
                    type="text"
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="如：季度复盘后滚动更新盲测期"
                    className="h-8 w-full rounded-input border border-border bg-base px-2 text-xs text-foreground"
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-3">
                <div className="text-[11px] text-muted">
                  注：关闭锁定或缩短盲测期会自动使「解锁次数」+1 并永久写入审计日志。
                </div>
                <div className="flex items-center gap-2">
                  {vault.enabled && (
                    <button
                      type="button"
                      disabled={updateMut.isPending}
                      onClick={() => handleSave(false)}
                      className="h-8 rounded-btn border border-amber-500/40 bg-amber-500/10 px-3 text-xs font-medium text-amber-700 hover:bg-amber-500/20 disabled:opacity-50 dark:text-amber-300"
                    >
                      关闭锁定（记解锁）
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={updateMut.isPending}
                    onClick={() => handleSave(true)}
                    className="h-8 rounded-btn bg-accent px-3 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
                  >
                    {vault.enabled ? '保存锁定配置' : '启用锁定'}
                  </button>
                </div>
              </div>

              <div>
                <div className="mb-1.5 text-xs font-medium text-secondary">最近审计记录（{vault.audit_log.length}）</div>
                {vault.audit_log.length === 0 ? (
                  <div className="rounded border border-border/60 bg-base/40 px-3 py-4 text-center text-[11px] text-muted">
                    暂无审计记录
                  </div>
                ) : (
                  <div className="max-h-56 overflow-auto rounded border border-border/60">
                    <table className="w-full text-left text-[11px]">
                      <thead className="sticky top-0 bg-elevated text-secondary">
                        <tr>
                          <th className="px-2 py-1.5">时间</th>
                          <th className="px-2 py-1.5">动作</th>
                          <th className="px-2 py-1.5">来源 / 策略</th>
                          <th className="px-2 py-1.5">截止日变化</th>
                          <th className="px-2 py-1.5">原因</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {vault.audit_log.map((item, idx) => (
                          <tr key={`${item.ts}-${idx}`}>
                            <td className="whitespace-nowrap px-2 py-1 font-mono text-muted">
                              {new Date(item.ts).toLocaleString('zh-CN', { hour12: false })}
                            </td>
                            <td className="whitespace-nowrap px-2 py-1">
                              <span
                                className={
                                  item.action === 'unlock'
                                    ? 'text-amber-600 dark:text-amber-400'
                                    : item.action === 'clamp'
                                      ? 'text-emerald-600 dark:text-emerald-400'
                                      : 'text-foreground'
                                }
                              >
                                {ACTION_LABEL[item.action] ?? item.action}
                              </span>
                            </td>
                            <td className="px-2 py-1 text-secondary">
                              {item.source}{item.strategy_id ? ` · ${item.strategy_id}` : ''}
                            </td>
                            <td className="whitespace-nowrap px-2 py-1 font-mono text-secondary">
                              {item.requested_end ? `${item.requested_end} → ${item.effective_end ?? '—'}` : (item.cutoff_date ?? '—')}
                            </td>
                            <td className="px-2 py-1 text-muted">{item.reason || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
