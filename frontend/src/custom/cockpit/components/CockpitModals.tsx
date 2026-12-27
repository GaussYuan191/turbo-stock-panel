import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ShieldCheck, Wallet, X } from 'lucide-react'
import { api, type CockpitHoldingItem, type Lot } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPrice } from '@/lib/format'
import { toast } from '@/components/Toast'

function ModalShell({
  title,
  subtitle,
  onClose,
  children,
}: {
  title: string
  subtitle?: string
  onClose: () => void
  children: React.ReactNode
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/50 backdrop-blur-[1px]" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        className="relative w-full max-w-md rounded-dialog border border-border bg-surface shadow-2xl"
      >
        <div className="flex items-start justify-between gap-2 border-b border-border/60 px-4 py-3">
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-foreground">{title}</h3>
            {subtitle && <p className="mt-0.5 text-[11px] text-muted truncate">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded p-1 text-muted hover:bg-elevated hover:text-foreground cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="p-4">{children}</div>
      </div>
    </div>
  )
}

export function QuickStopModal({
  lot,
  onClose,
}: {
  lot: CockpitHoldingItem | null
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [stopPct, setStopPct] = useState('')
  const [trailingPct, setTrailingPct] = useState('')
  const [breakevenPct, setBreakevenPct] = useState('')
  const [targetPct, setTargetPct] = useState('')

  useEffect(() => {
    if (!lot) return
    setStopPct(lot.stop_pct > 0 ? String(lot.stop_pct) : '5')
    setTrailingPct((lot.trailing_stop_pct ?? 0) > 0 ? String(lot.trailing_stop_pct) : '')
    setBreakevenPct((lot.breakeven_trigger_pct ?? 0) > 0 ? String(lot.breakeven_trigger_pct) : '')
    setTargetPct((lot.target_pct ?? 0) > 0 ? String(lot.target_pct) : '')
  }, [lot])

  const save = useMutation({
    mutationFn: () => {
      if (!lot) throw new Error('未选中持仓批次')
      const num = (s: string) => {
        const v = Number(s.trim())
        return Number.isFinite(v) && v >= 0 ? v : 0
      }
      const payload: Lot = {
        id: lot.id,
        symbol: lot.symbol,
        account: lot.account || '默认账户',
        qty: lot.qty,
        cost_price: lot.cost_price,
        buy_date: lot.buy_date ?? null,
        stop_pct: num(stopPct),
        trailing_stop_pct: num(trailingPct),
        breakeven_trigger_pct: num(breakevenPct),
        target_pct: num(targetPct),
        peak_price: lot.peak_price ?? null,
        remind_date: lot.remind_date ?? null,
        lead_days: lot.lead_days ?? 1,
      }
      return api.lotSave(payload)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cockpit-snapshot'] })
      qc.invalidateQueries({ queryKey: QK.lots })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      toast('止损与监控规则已更新', 'success')
      onClose()
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  if (!lot) return null
  const displayName = lot.name && lot.name !== lot.symbol ? `${lot.name} (${lot.symbol})` : lot.symbol
  const sp = Number(stopPct)
  const previewStop = Number.isFinite(sp) && sp > 0 ? lot.cost_price * (1 - sp / 100) : null
  const previewLoss = previewStop != null && lot.qty > 0 ? (previewStop - lot.cost_price) * lot.qty : null

  return (
    <ModalShell
      title="快捷设止损 / 动态保护"
      subtitle={`${displayName} · 成本 ${fmtPrice(lot.cost_price)} · ${lot.qty}股`}
      onClose={onClose}
    >
      <div className="space-y-3 text-xs">
        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => { setStopPct('5'); setBreakevenPct(''); setTrailingPct('') }}
            className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
          >
            -5% 静态止损
          </button>
          <button
            type="button"
            onClick={() => { setStopPct('5'); setBreakevenPct('8'); setTrailingPct('6') }}
            className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
          >
            +8%保本 / 6%移动
          </button>
          <button
            type="button"
            onClick={() => { setStopPct('8'); setBreakevenPct('10'); setTrailingPct('') }}
            className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
          >
            -8% 宽止损
          </button>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="space-y-1">
            <span className="text-[11px] text-muted">静态止损 (%)</span>
            <input
              type="number"
              min="0"
              max="99"
              step="0.5"
              value={stopPct}
              onChange={e => setStopPct(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">移动止损回撤 (%)</span>
            <input
              type="number"
              min="0"
              max="99"
              step="0.5"
              placeholder="可选"
              value={trailingPct}
              onChange={e => setTrailingPct(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">保本触发浮盈 (%)</span>
            <input
              type="number"
              min="0"
              max="300"
              step="1"
              placeholder="可选"
              value={breakevenPct}
              onChange={e => setBreakevenPct(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">止盈目标 (%)</span>
            <input
              type="number"
              min="0"
              max="500"
              step="1"
              placeholder="可选"
              value={targetPct}
              onChange={e => setTargetPct(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
        </div>

        {previewStop != null && (
          <div className="rounded-lg border border-border/60 bg-base/60 px-2.5 py-2 text-[11px] text-secondary flex items-center justify-between">
            <span className="inline-flex items-center gap-1">
              <ShieldCheck className="h-3.5 w-3.5 text-accent" />
              静态止损价 <span className="font-mono text-foreground">{fmtPrice(previewStop)}</span>
            </span>
            {previewLoss != null && (
              <span className="font-mono text-bear">最大回撤 ¥{Math.abs(previewLoss).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            )}
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-secondary hover:text-foreground cursor-pointer"
          >
            取消
          </button>
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => save.mutate()}
            className="rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-60 cursor-pointer"
          >
            {save.isPending ? '保存中…' : '保存并同步监控'}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function QuickCloseModal({
  lot,
  defaultDate,
  onClose,
}: {
  lot: CockpitHoldingItem | null
  defaultDate: string
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [sellQty, setSellQty] = useState('')
  const [sellPrice, setSellPrice] = useState('')
  const [sellDate, setSellDate] = useState(defaultDate)
  const [fees, setFees] = useState('5')
  const [note, setNote] = useState('')

  useEffect(() => {
    if (!lot) return
    setSellQty(String(lot.qty))
    setSellPrice(lot.last_price != null ? String(lot.last_price) : String(lot.cost_price))
    setSellDate(defaultDate)
    setFees('5')
    setNote('')
  }, [lot, defaultDate])

  const close = useMutation({
    mutationFn: () => {
      if (!lot) throw new Error('未选中持仓批次')
      const q = Number(sellQty)
      const p = Number(sellPrice)
      const f = Number(fees || '0')
      if (!Number.isFinite(q) || q <= 0) throw new Error('卖出数量必须为正数')
      if (!Number.isFinite(p) || p <= 0) throw new Error('卖出价格必须为正数')
      return api.lotClose(lot.id, {
        sell_qty: q,
        sell_price: p,
        sell_date: sellDate || undefined,
        fees: Number.isFinite(f) && f >= 0 ? f : 0,
        note: note.trim(),
      })
    },
    onSuccess: res => {
      qc.invalidateQueries({ queryKey: ['cockpit-snapshot'] })
      qc.invalidateQueries({ queryKey: QK.lots })
      qc.invalidateQueries({ queryKey: QK.lotsClosed() })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      const pnl = res.closed_trade.realized_pnl
      toast(
        pnl != null ? `已记录平仓归档（实现盈亏 ¥${pnl.toLocaleString()}）` : '已记录平仓归档',
        'success',
      )
      onClose()
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  if (!lot) return null
  const displayName = lot.name && lot.name !== lot.symbol ? `${lot.name} (${lot.symbol})` : lot.symbol
  const estQty = Number(sellQty)
  const estPrice = Number(sellPrice)
  const estFees = Number(fees || '0')
  const estPnl =
    Number.isFinite(estQty) && estQty > 0 && Number.isFinite(estPrice) && estPrice > 0
      ? (estPrice - lot.cost_price) * estQty - (Number.isFinite(estFees) ? estFees : 0)
      : null

  const applyFraction = (ratio: number) => {
    const raw = lot.qty * ratio
    const rounded = ratio >= 1 ? lot.qty : Math.max(100, Math.floor(raw / 100) * 100)
    setSellQty(String(Math.min(lot.qty, rounded)))
  }

  return (
    <ModalShell
      title="快捷减仓 / 平仓归档"
      subtitle={`${displayName} · 持仓 ${lot.qty}股 · 成本 ${fmtPrice(lot.cost_price)}`}
      onClose={onClose}
    >
      <div className="space-y-3 text-xs">
        {lot.t1_locked === true && (
          <div className="flex items-center gap-1.5 rounded-lg border border-warning/40 bg-warning/10 px-2.5 py-1.5 text-[11px] text-warning">
            <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
            该批次买入日为今日，A 股股票实行 T+1，实际盘中须次一交易日方可卖出。
          </div>
        )}

        <div className="flex items-center gap-1.5">
          {[
            { label: '减 1/3', ratio: 1 / 3 },
            { label: '减半仓', ratio: 0.5 },
            { label: '全部平仓', ratio: 1 },
          ].map(opt => (
            <button
              key={opt.label}
              type="button"
              onClick={() => applyFraction(opt.ratio)}
              className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="space-y-1">
            <span className="text-[11px] text-muted">卖出股数</span>
            <input
              type="number"
              min="1"
              max={lot.qty}
              step="100"
              value={sellQty}
              onChange={e => setSellQty(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">成交价格 (原始价)</span>
            <input
              type="number"
              min="0.001"
              step="0.01"
              value={sellPrice}
              onChange={e => setSellPrice(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">卖出日期</span>
            <input
              type="date"
              value={sellDate}
              onChange={e => setSellDate(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
          <label className="space-y-1">
            <span className="text-[11px] text-muted">手续费+印花税 (¥)</span>
            <input
              type="number"
              min="0"
              step="1"
              value={fees}
              onChange={e => setFees(e.target.value)}
              className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
            />
          </label>
        </div>

        <label className="block space-y-1">
          <span className="text-[11px] text-muted">卖出备注（可选，如：触发止损 / 兑现阻力位）</span>
          <input
            type="text"
            value={note}
            onChange={e => setNote(e.target.value)}
            placeholder="纪律执行备注"
            className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
          />
        </label>

        {estPnl != null && (
          <div className="rounded-lg border border-border/60 bg-base/60 px-2.5 py-2 text-[11px] flex items-center justify-between">
            <span className="text-muted">预计净实现盈亏</span>
            <span className={cn('font-mono font-semibold', estPnl >= 0 ? 'text-bull' : 'text-bear')}>
              {estPnl >= 0 ? '+' : ''}¥{estPnl.toLocaleString(undefined, { maximumFractionDigits: 2 })}
            </span>
          </div>
        )}

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-secondary hover:text-foreground cursor-pointer"
          >
            取消
          </button>
          <button
            type="button"
            disabled={close.isPending}
            onClick={() => close.mutate()}
            className="rounded-btn bg-danger px-3 py-1.5 text-xs font-medium text-white hover:bg-danger/90 disabled:opacity-60 cursor-pointer"
          >
            {close.isPending ? '归档中…' : '确认减仓归档'}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}

export function AccountCashModal({
  open,
  accounts,
  initialCashMap,
  onClose,
}: {
  open: boolean
  accounts: string[]
  initialCashMap: Record<string, number>
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [account, setAccount] = useState('默认账户')
  const [cash, setCash] = useState('')

  useEffect(() => {
    if (!open) return
    const first = accounts[0] || '默认账户'
    setAccount(first)
    setCash(initialCashMap[first] != null ? String(initialCashMap[first]) : '')
  }, [open, accounts, initialCashMap])

  const save = useMutation({
    mutationFn: () => {
      const val = Number(cash.trim())
      if (!Number.isFinite(val) || val < 0) throw new Error('请输入非负现金金额')
      return api.riskAccountCashSave(account.trim() || '默认账户', val)
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['cockpit-snapshot'] })
      qc.invalidateQueries({ queryKey: QK.portfolioCash })
      toast('账户现金已更新，总仓位与集中度已重算', 'success')
      onClose()
    },
    onError: err => toast(String((err as Error)?.message ?? err), 'error'),
  })

  if (!open) return null
  const accountOptions = Array.from(new Set(['默认账户', ...accounts, ...Object.keys(initialCashMap)]))

  return (
    <ModalShell
      title="录入 / 调整账户可用现金"
      subtitle="录入后自动解锁真实总仓位 %、环境仓位预算与准确的集中度占比"
      onClose={onClose}
    >
      <div className="space-y-3 text-xs">
        <label className="block space-y-1">
          <span className="text-[11px] text-muted">账户名称</span>
          <select
            value={account}
            onChange={e => {
              const acc = e.target.value
              setAccount(acc)
              setCash(initialCashMap[acc] != null ? String(initialCashMap[acc]) : '')
            }}
            className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
          >
            {accountOptions.map(a => (
              <option key={a} value={a}>{a}</option>
            ))}
          </select>
        </label>

        <label className="block space-y-1">
          <span className="text-[11px] text-muted">可用现金余额 (¥)</span>
          <input
            type="number"
            min="0"
            step="1000"
            value={cash}
            onChange={e => setCash(e.target.value)}
            placeholder="例如：100000"
            className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
          />
        </label>

        <div className="flex flex-wrap items-center gap-1.5">
          {[50000, 100000, 200000, 500000].map(v => (
            <button
              key={v}
              type="button"
              onClick={() => setCash(String(v))}
              className="rounded-btn border border-border bg-base px-2 py-0.5 font-mono text-[10px] text-secondary hover:border-accent/40 hover:text-accent cursor-pointer"
            >
              ¥{(v / 10000).toFixed(0)}万
            </button>
          ))}
        </div>

        <div className="rounded-lg border border-border/60 bg-base/60 px-2.5 py-2 text-[11px] text-muted flex items-center gap-1.5">
          <Wallet className="h-3.5 w-3.5 text-accent shrink-0" />
          <span>仅保存在本地 `portfolio_cash.json`，不涉及券商真实账户连接。</span>
        </div>

        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-btn border border-border bg-base px-3 py-1.5 text-xs text-secondary hover:text-foreground cursor-pointer"
          >
            取消
          </button>
          <button
            type="button"
            disabled={save.isPending}
            onClick={() => save.mutate()}
            className="rounded-btn bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-60 cursor-pointer"
          >
            {save.isPending ? '保存中…' : '保存现金'}
          </button>
        </div>
      </div>
    </ModalShell>
  )
}
