import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload, CheckCircle2, AlertTriangle } from 'lucide-react'
import { api, type Lot, type LotsImportCsvResult } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { cn } from '@/lib/cn'
import { fmtPrice, priceColorClass } from '@/lib/format'
import { Modal } from '@/components/Modal'
import { toast } from '@/components/Toast'

export function CloseLotDialog({
  lot,
  latestPrice,
  onClose,
}: {
  lot: Lot
  latestPrice?: number
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [sellQty, setSellQty] = useState(String(lot.qty))
  const [sellPrice, setSellPrice] = useState(latestPrice != null ? String(latestPrice) : String(lot.cost_price))
  const [sellDate, setSellDate] = useState(new Date().toISOString().slice(0, 10))
  const [fees, setFees] = useState('0')
  const [strategyTag, setStrategyTag] = useState('')
  const [behaviorTags, setBehaviorTags] = useState<string[]>([])
  const [note, setNote] = useState('')
  const BEHAVIOR_PRESETS = ['严守止损', '逻辑兑现止盈', '知行合一', '追高FOMO', '扛单未止损', '卖飞主升', '盘中临时改计划']
  const [error, setError] = useState('')

  const qtyNum = parseFloat(sellQty) || 0
  const priceNum = parseFloat(sellPrice) || 0
  const feeNum = Math.max(0, parseFloat(fees) || 0)
  const estPnl = qtyNum > 0 && priceNum > 0 && lot.cost_price > 0
    ? (priceNum - lot.cost_price) * qtyNum - feeNum
    : null
  const estPct = priceNum > 0 && lot.cost_price > 0
    ? ((priceNum - lot.cost_price) / lot.cost_price) * 100
    : null

  const closeMut = useMutation({
    mutationFn: () =>
      api.lotClose(lot.id, {
        sell_qty: qtyNum,
        sell_price: priceNum,
        sell_date: sellDate || undefined,
        fees: feeNum,
        strategy_tag: strategyTag.trim(),
        behavior_tags: behaviorTags,
        note: note.trim(),
      }),
    onSuccess: res => {
      qc.invalidateQueries({ queryKey: QK.lots })
      qc.invalidateQueries({ queryKey: QK.lotsClosed() })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      qc.invalidateQueries({ queryKey: QK.personalWatch })
      qc.invalidateQueries({ queryKey: QK.portfolioAccounts })
      toast(
        res.remaining_lot
          ? `已减仓 ${qtyNum} 股，剩余 ${res.remaining_lot.qty} 股`
          : `已全部平仓并归档到已平仓台账`,
        'success',
      )
      onClose()
    },
    onError: err => setError(String((err as Error)?.message ?? err)),
  })

  const submit = () => {
    setError('')
    if (!(qtyNum > 0 && qtyNum <= lot.qty)) {
      setError(`卖出数量需在 (0, ${lot.qty}] 之间`)
      return
    }
    if (!(priceNum > 0)) {
      setError('卖出价格必须大于 0')
      return
    }
    closeMut.mutate()
  }

  return (
    <Modal
      labelledBy="close-lot-title"
      panelClassName="w-[92vw] max-w-md bg-surface border border-border rounded-card shadow-xl overflow-hidden"
      onClose={() => { if (!closeMut.isPending) onClose() }}
    >
      <div className="w-full min-w-0">
        <div className="border-b border-border/60 px-4 py-3">
          <h2 id="close-lot-title" className="text-sm font-semibold text-foreground">
            平仓 / 减仓 · {lot.symbol}
          </h2>
          <p className="mt-0.5 text-[11px] text-muted">
            当前持有 {lot.qty} 股 · 成本 {fmtPrice(lot.cost_price)}
            {lot.stop_pct > 0 && ` · 初始止损 ${lot.stop_pct}%`}
          </p>
        </div>
        <div className="space-y-3 p-4 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-[11px] text-muted">卖出股数</span>
              <input type="number" min={0} max={lot.qty} step="any" value={sellQty} onChange={e => setSellQty(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 font-mono text-foreground" />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted">卖出成交价 (原始价)</span>
              <input type="number" min={0} step="any" value={sellPrice} onChange={e => setSellPrice(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 font-mono text-foreground" />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="text-[11px] text-muted">卖出日期</span>
              <input type="date" value={sellDate} onChange={e => setSellDate(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 text-foreground" />
            </label>
            <label className="space-y-1">
              <span className="text-[11px] text-muted">估算总费用 (元)</span>
              <input type="number" min={0} step="any" value={fees} onChange={e => setFees(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 font-mono text-foreground" />
            </label>
          </div>
          <label className="space-y-1 block">
            <span className="text-[11px] text-muted">策略/理由标签 (可选)</span>
            <input type="text" placeholder="如：止损出局 / 兑现止盈 / 盘中破位" value={strategyTag} onChange={e => setStrategyTag(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 text-foreground" />
          </label>
          <div className="space-y-1">
            <span className="text-[11px] text-muted">行为/错题标签（用于复盘盈亏金额化归因）</span>
            <div className="flex flex-wrap gap-1.5">
              {BEHAVIOR_PRESETS.map(tag => {
                const active = behaviorTags.includes(tag)
                return (
                  <button
                    key={tag}
                    type="button"
                    onClick={() => setBehaviorTags(prev => active ? prev.filter(t => t !== tag) : [...prev, tag])}
                    className={cn(
                      'rounded-full border px-2 py-0.5 text-[10px] cursor-pointer transition-colors',
                      active ? 'border-accent bg-accent/15 text-accent font-medium' : 'border-border text-secondary hover:text-foreground',
                    )}
                  >
                    {tag}
                  </button>
                )
              })}
            </div>
          </div>
          <label className="space-y-1 block">
            <span className="text-[11px] text-muted">复盘备注 (可选)</span>
            <input type="text" placeholder="记录本次卖出执行情况" value={note} onChange={e => setNote(e.target.value)} className="h-9 w-full rounded-btn border border-border bg-base px-3 text-foreground" />
          </label>

          {estPnl != null && (
            <div className="flex items-center justify-between rounded-lg border border-border bg-elevated/40 px-3 py-2 font-mono">
              <span className="text-[11px] text-muted">预计已实现盈亏</span>
              <span className={cn('font-semibold', priceColorClass(estPnl))}>
                {estPnl >= 0 ? '+' : ''}¥{estPnl.toFixed(2)}
                {estPct != null && ` (${estPct >= 0 ? '+' : ''}${estPct.toFixed(2)}%)`}
              </span>
            </div>
          )}
          {error && <div className="rounded border border-danger/30 bg-danger/10 px-3 py-2 text-[11px] text-danger">{error}</div>}
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-border/60 px-4 py-3">
          <button type="button" onClick={onClose} className="h-9 rounded-btn border border-border px-3 text-xs text-secondary hover:bg-elevated cursor-pointer">取消</button>
          <button type="button" disabled={closeMut.isPending} onClick={submit} className="h-9 rounded-btn bg-accent px-4 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50 cursor-pointer">
            {closeMut.isPending ? '归档中…' : qtyNum >= lot.qty ? '全部平仓并归档' : '确认减仓'}
          </button>
        </div>
      </div>
    </Modal>
  )
}

export function ImportThsCsvDialog({
  accountOptions,
  defaultAccount,
  onClose,
}: {
  accountOptions: string[]
  defaultAccount: string
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [account, setAccount] = useState(defaultAccount)
  const [attachStop, setAttachStop] = useState(true)
  const [stopPct, setStopPct] = useState('5')
  const [b64, setB64] = useState<string | null>(null)
  const [textInput, setTextInput] = useState('')
  const [fileName, setFileName] = useState('')
  const [preview, setPreview] = useState<LotsImportCsvResult | null>(null)
  const [error, setError] = useState('')

  const previewMut = useMutation({
    mutationFn: (payload: { content_base64?: string; content_text?: string }) =>
      api.lotsImportCsv({
        ...payload,
        account,
        default_stop_pct: parseFloat(stopPct) || 5.0,
        attach_default_stop: attachStop,
        dry_run: true,
      }),
    onSuccess: res => {
      setPreview(res)
      setError('')
    },
    onError: err => {
      setPreview(null)
      setError(String((err as Error)?.message ?? err))
    },
  })

  const applyMut = useMutation({
    mutationFn: () =>
      api.lotsImportCsv({
        ...(b64 ? { content_base64: b64 } : { content_text: textInput }),
        account,
        default_stop_pct: parseFloat(stopPct) || 5.0,
        attach_default_stop: attachStop,
        dry_run: false,
      }),
    onSuccess: res => {
      qc.invalidateQueries({ queryKey: QK.lots })
      qc.invalidateQueries({ queryKey: QK.lotsClosed() })
      qc.invalidateQueries({ queryKey: QK.monitorRules })
      qc.invalidateQueries({ queryKey: QK.personalWatch })
      qc.invalidateQueries({ queryKey: QK.portfolioAccounts })
      toast(
        `导入完成：新增 ${res.created_lots ?? 0} 批持仓，配对平仓 ${res.closed_count ?? 0} 笔（忽略重复 ${res.duplicate_count}）`,
        'success',
      )
      onClose()
    },
    onError: err => setError(String((err as Error)?.message ?? err)),
  })

  const handleFile = (file: File | null) => {
    if (!file) return
    setFileName(file.name)
    setError('')
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      const commaIdx = result.indexOf(',')
      const encoded = commaIdx >= 0 ? result.slice(commaIdx + 1) : result
      setB64(encoded)
      setTextInput('')
      previewMut.mutate({ content_base64: encoded })
    }
    reader.readAsDataURL(file)
  }

  return (
    <Modal
      labelledBy="import-ths-title"
      panelClassName="w-[94vw] max-w-3xl bg-surface border border-border rounded-card shadow-xl overflow-hidden"
      onClose={() => { if (!applyMut.isPending) onClose() }}
    >
      <div className="w-full min-w-0">
        <div className="border-b border-border/60 px-4 py-3">
          <h2 id="import-ths-title" className="text-sm font-semibold text-foreground">
            导入同花顺交割单（兼容东财 / 通达信 CSV / 制表符文本）
          </h2>
          <p className="mt-0.5 text-[11px] text-muted">
            自动识别 GBK / UTF-8 编码、剔除非买卖资金流水（银证转账/利息/红利），按成交指纹幂等去重，卖出自动 FIFO 配对平仓。
          </p>
        </div>

        <div className="space-y-3 p-4 text-xs max-h-[70vh] overflow-auto">
          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-btn border border-accent/40 bg-accent/10 px-3 font-medium text-accent hover:bg-accent/15">
              <Upload className="h-3.5 w-3.5" />
              {fileName || '选择交割单文件 (.csv/.txt/.tsv/.xls)'}
              <input type="file" accept=".csv,.txt,.tsv,.xls" className="hidden" onChange={e => handleFile(e.target.files?.[0] ?? null)} />
            </label>
            <select value={account} onChange={e => setAccount(e.target.value)} className="h-9 rounded-btn border border-border bg-base px-2.5 text-foreground">
              {accountOptions.map(acc => <option key={acc} value={acc}>{acc}</option>)}
            </select>
            <label className="inline-flex items-center gap-1.5 text-[11px] text-secondary cursor-pointer">
              <input type="checkbox" checked={attachStop} onChange={e => setAttachStop(e.target.checked)} className="accent-accent" />
              买入自动附带
              <input type="number" min={0.5} max={50} step={0.5} value={stopPct} onChange={e => setStopPct(e.target.value)} className="w-12 rounded border border-border bg-base px-1 py-0.5 text-center font-mono text-foreground" />
              % 止损
            </label>
          </div>

          {!b64 && (
            <div className="space-y-1.5">
              <textarea
                rows={4}
                placeholder="或者直接粘贴同花顺导出的交割单文本（含表头：成交日期 证券代码 操作 成交数量 成交均价 手续费 印花税 过户费 …）"
                value={textInput}
                onChange={e => setTextInput(e.target.value)}
                className="w-full rounded-btn border border-border bg-base p-2 font-mono text-[11px] text-foreground"
              />
              {textInput.trim() && (
                <button
                  type="button"
                  onClick={() => previewMut.mutate({ content_text: textInput })}
                  className="rounded-btn border border-border bg-elevated px-3 py-1 text-[11px] text-foreground hover:border-accent/40 cursor-pointer"
                >
                  解析预览
                </button>
              )}
            </div>
          )}

          {previewMut.isPending && <div className="py-4 text-center text-muted">正在解析交割单…</div>}
          {error && <div className="rounded border border-danger/30 bg-danger/10 px-3 py-2 text-[11px] text-danger">{error}</div>}

          {preview && (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 border border-emerald-500/25 px-2.5 py-0.5 text-emerald-600 dark:text-emerald-400">
                  <CheckCircle2 className="h-3 w-3" />{preview.broker_hint} · {preview.encoding}
                </span>
                <span className="rounded-full bg-bull/10 px-2.5 py-0.5 text-bull">买入 {preview.buy_count ?? 0}</span>
                <span className="rounded-full bg-bear/10 px-2.5 py-0.5 text-bear">卖出 {preview.sell_count ?? 0}</span>
                <span className="rounded-full bg-elevated px-2.5 py-0.5 text-muted">跳过非买卖 {preview.skipped_count}</span>
                <span className="rounded-full bg-warning/10 px-2.5 py-0.5 text-warning">重复忽略 {preview.duplicate_count}</span>
              </div>
              {preview.warnings.length > 0 && (
                <div className="rounded border border-warning/30 bg-warning/5 px-2.5 py-1.5 text-[11px] text-warning flex items-start gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  <div>{preview.warnings.join(' ')}</div>
                </div>
              )}
              {(preview.rows?.length ?? 0) > 0 && (
                <div className="max-h-56 overflow-auto overflow-x-auto rounded border border-border">
                  <table className="w-full text-left text-[11px]">
                    <thead className="sticky top-0 bg-elevated text-muted">
                      <tr>
                        <th className="px-2 py-1.5">日期</th>
                        <th className="px-2 py-1.5">代码</th>
                        <th className="px-2 py-1.5">方向</th>
                        <th className="px-2 py-1.5 text-right">数量</th>
                        <th className="px-2 py-1.5 text-right">成交价</th>
                        <th className="px-2 py-1.5 text-right">税费</th>
                        <th className="px-2 py-1.5">状态</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/40 font-mono">
                      {preview.rows!.slice(0, 50).map(r => (
                        <tr key={r.fingerprint + r.row} className={r.duplicate ? 'opacity-50' : ''}>
                          <td className="px-2 py-1">{r.date || '—'}</td>
                          <td className="px-2 py-1">{r.symbol} <span className="font-sans text-muted">{r.name !== r.symbol ? r.name : ''}</span></td>
                          <td className={cn('px-2 py-1 font-sans', r.side === 'buy' ? 'text-bull' : 'text-bear')}>{r.side === 'buy' ? '买入' : '卖出'}</td>
                          <td className="px-2 py-1 text-right">{r.qty}</td>
                          <td className="px-2 py-1 text-right">{r.price.toFixed(2)}</td>
                          <td className="px-2 py-1 text-right">{r.fees.toFixed(2)}</td>
                          <td className="px-2 py-1 font-sans">{r.duplicate ? '重复' : '待导入'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-border/60 px-4 py-3">
          <button type="button" onClick={onClose} className="h-9 rounded-btn border border-border px-3 text-xs text-secondary hover:bg-elevated cursor-pointer">取消</button>
          <button
            type="button"
            disabled={!preview || ((preview.buy_count ?? 0) === 0 && (preview.sell_count ?? 0) === 0) || applyMut.isPending}
            onClick={() => applyMut.mutate()}
            className="h-9 rounded-btn bg-accent px-4 text-xs font-medium text-white hover:bg-accent/90 disabled:opacity-50 cursor-pointer"
          >
            {applyMut.isPending ? '导入中…' : '确认导入'}
          </button>
        </div>
      </div>
    </Modal>
  )
}
