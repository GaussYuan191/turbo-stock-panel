import { useRef, useState } from 'react'
import {
  AlertTriangle,
  Database,
  FileSpreadsheet,
  Plus,
  Save,
  ShieldCheck,
  Trash2,
  Upload,
} from 'lucide-react'
import {
  api,
  type TradeAIManualInput,
  type TradeAIParseResponse,
  type TradeAIStatus,
  type TradingProfile,
} from '@/lib/api'
import { cn } from '@/lib/cn'
import { toast } from '@/components/Toast'

const BOARDS = ['沪主板', '深主板', '创业板', '科创板', '北交所']
const ENTRY_TAGS = ['均线回踩', '放量突破前高', '缩量回调企稳', '涨停后首阴', '强势连板接力', 'MACD/KDJ金叉', '超跌乖离反抽', '均线多头排列']
const EXIT_TAGS = ['跌破均线', '放量滞涨', '冲高回落', '趋势破位', '次日不强', '死叉离场']
const FORBIDDEN_PRESETS = ['不追当日涨幅>6%', '不买一字涨停', '不买高位连板', '单日换手率>20%剔除']

interface Props {
  status: TradeAIStatus | undefined
  parseResult: TradeAIParseResponse | null
  parseError: string | null
  parsing: boolean
  profile: TradingProfile
  profiles: TradingProfile[]
  privacyMode: 'strict' | 'standard'
  onPrivacyChange: (mode: 'strict' | 'standard') => void
  onProfileChange: (next: TradingProfile) => void
  onSaveProfile: (p: TradingProfile) => void
  onDeleteProfile: (id: string) => void
  onParseCsv: (payload: { content_text?: string; content_base64?: string; pair_mode: 'round_trip' | 'swing_merge' }) => void
  onParseClosed: (payload: { account?: string; start_date?: string; end_date?: string; pair_mode: 'round_trip' | 'swing_merge' }) => void
  onParseManual: (rows: TradeAIManualInput[], pair_mode: 'round_trip' | 'swing_merge') => void
  onStartDiagnose: () => void
  diagnosing: boolean
}

function toggleItem(list: string[], item: string): string[] {
  return list.includes(item) ? list.filter(x => x !== item) : [...list, item]
}

export function TradeInputStep({
  status,
  parseResult,
  parseError,
  parsing,
  profile,
  profiles,
  privacyMode,
  onPrivacyChange,
  onProfileChange,
  onSaveProfile,
  onDeleteProfile,
  onParseCsv,
  onParseClosed,
  onParseManual,
  onStartDiagnose,
  diagnosing,
}: Props) {
  const [importTab, setImportTab] = useState<'csv' | 'closed' | 'manual'>('csv')
  const [pairMode, setPairMode] = useState<'round_trip' | 'swing_merge'>('round_trip')
  const [csvText, setCsvText] = useState('')
  const [closedAccount, setClosedAccount] = useState('')
  const [closedStart, setClosedStart] = useState('')
  const [closedEnd, setClosedEnd] = useState('')
  const [manualRows, setManualRows] = useState<TradeAIManualInput[]>([
    { date: '2026-10-10', symbol: '600519.SH', side: 'buy', qty: 100, price: 1500, fees: 5 },
    { date: '2026-10-18', symbol: '600519.SH', side: 'sell', qty: 100, price: 1580, fees: 15 },
  ])
  const [globalSaved, setGlobalSaved] = useState(false)
  const [globalSaving, setGlobalSaving] = useState(false)

  const handleSetGlobalProfile = async () => {
    setGlobalSaving(true)
    try {
      await api.tradeAiSetGlobalProfile(profile)
      setGlobalSaved(true)
      window.setTimeout(() => setGlobalSaved(false), 2500)
    } catch (e) {
      toast(`同步全局画像失败：${(e as Error).message}`, 'error')
    } finally {
      setGlobalSaving(false)
    }
  }
  const [showSkipped, setShowSkipped] = useState(false)
  const [previewTab, setPreviewTab] = useState<'paired' | 'open' | 'unmatched'>('paired')
  const fileRef = useRef<HTMLInputElement | null>(null)

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const result = String(reader.result || '')
      const base64 = result.includes(',') ? result.split(',')[1] : result
      onParseCsv({ content_base64: base64, pair_mode: pairMode })
    }
    reader.readAsDataURL(file)
    e.target.value = ''
  }

  const updateProfile = <K extends keyof TradingProfile>(key: K, value: TradingProfile[K]) => {
    onProfileChange({ ...profile, [key]: value })
  }

  const handleSavePreset = () => {
    const name = profile.name.trim()
    if (!name) {
      toast('请先填写交易画像名称', 'error')
      return
    }
    const id = profile.id && profile.id !== 'pf_default' ? profile.id : `pf_${Date.now().toString(36)}`
    onSaveProfile({ ...profile, id, name })
  }

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Left: Trade Import & Preview */}
      <div className="xl:col-span-6 space-y-4">
        <div className="rounded-card border border-border bg-surface p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-foreground">1. 导入交割单（沙盒模式）</h2>
              <p className="text-[11px] text-muted">仅用于本次 AI 分析，不会修改您的实盘持仓批次和监控规则。</p>
            </div>
            <div className="flex items-center gap-1 rounded-btn border border-border bg-base p-0.5 text-[11px]">
              <button
                type="button"
                onClick={() => setPairMode('round_trip')}
                className={cn('rounded px-2 py-1', pairMode === 'round_trip' ? 'bg-surface font-medium text-foreground shadow-sm' : 'text-muted')}
              >
                独立回合
              </button>
              <button
                type="button"
                onClick={() => setPairMode('swing_merge')}
                className={cn('rounded px-2 py-1', pairMode === 'swing_merge' ? 'bg-surface font-medium text-foreground shadow-sm' : 'text-muted')}
              >
                波段归并
              </button>
            </div>
          </div>

          {/* Source tabs */}
          <div className="flex gap-1 border-b border-border pb-2 text-xs">
            <button
              type="button"
              onClick={() => setImportTab('csv')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn px-3 py-1.5 font-medium transition-colors',
                importTab === 'csv' ? 'bg-accent/10 text-accent' : 'text-secondary hover:bg-elevated',
              )}
            >
              <FileSpreadsheet className="h-3.5 w-3.5" /> 券商 CSV / 文本
            </button>
            <button
              type="button"
              onClick={() => setImportTab('closed')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn px-3 py-1.5 font-medium transition-colors',
                importTab === 'closed' ? 'bg-accent/10 text-accent' : 'text-secondary hover:bg-elevated',
              )}
            >
              <Database className="h-3.5 w-3.5" /> 系统平仓台账 ({status?.closed_trades_count ?? 0})
            </button>
            <button
              type="button"
              onClick={() => setImportTab('manual')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-btn px-3 py-1.5 font-medium transition-colors',
                importTab === 'manual' ? 'bg-accent/10 text-accent' : 'text-secondary hover:bg-elevated',
              )}
            >
              <Plus className="h-3.5 w-3.5" /> 手动录入
            </button>
          </div>

          {/* Tab content */}
          {importTab === 'csv' && (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <input ref={fileRef} type="file" accept=".csv,.tsv,.txt,.xlsx" className="hidden" onChange={handleFileChange} />
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={parsing}
                  className="inline-flex items-center gap-1.5 rounded-btn border border-accent/40 bg-accent/10 px-3 py-1.5 text-xs font-medium text-accent hover:bg-accent/20 disabled:opacity-50"
                >
                  <Upload className="h-3.5 w-3.5" /> 上传 CSV / TSV / XLSX 文件
                </button>
                <span className="text-[11px] text-muted">支持同花顺 THS、东财、通达信（自动识别 UTF-8 / GBK / XLSX）</span>
              </div>
              <textarea
                value={csvText}
                onChange={e => setCsvText(e.target.value)}
                rows={5}
                placeholder="也可以直接粘贴交割单文本（含表头：成交日期,证券代码,证券名称,操作,成交数量,成交均价,手续费）…"
                className="w-full rounded-btn border border-border bg-base p-2.5 font-mono text-[11px] text-foreground placeholder:text-muted focus:border-accent focus:outline-none"
              />
              <button
                type="button"
                disabled={parsing || !csvText.trim()}
                onClick={() => onParseCsv({ content_text: csvText, pair_mode: pairMode })}
                className="rounded-btn bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                {parsing ? '解析中…' : '解析粘贴内容'}
              </button>
            </div>
          )}

          {importTab === 'closed' && (
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-[11px] text-muted">账户筛选</label>
                  <select
                    value={closedAccount}
                    onChange={e => setClosedAccount(e.target.value)}
                    className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground"
                  >
                    <option value="">全部账户</option>
                    {(status?.accounts ?? []).map(a => <option key={a} value={a}>{a}</option>)}
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-muted">开始日期</label>
                  <input
                    type="date"
                    value={closedStart}
                    onChange={e => setClosedStart(e.target.value)}
                    className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-muted">结束日期</label>
                  <input
                    type="date"
                    value={closedEnd}
                    onChange={e => setClosedEnd(e.target.value)}
                    className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground"
                  />
                </div>
              </div>
              <button
                type="button"
                disabled={parsing}
                onClick={() => onParseClosed({
                  account: closedAccount || undefined,
                  start_date: closedStart || undefined,
                  end_date: closedEnd || undefined,
                  pair_mode: pairMode,
                })}
                className="rounded-btn bg-accent px-3.5 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                {parsing ? '读取中…' : '一键导入系统已平仓台账'}
              </button>
            </div>
          )}

          {importTab === 'manual' && (
            <div className="space-y-2 text-xs">
              <div className="max-h-56 overflow-y-auto space-y-1.5">
                {manualRows.map((r, idx) => (
                  <div key={idx} className="grid grid-cols-12 gap-1.5 items-center">
                    <input
                      type="date"
                      value={r.date}
                      onChange={e => setManualRows(rows => rows.map((x, i) => i === idx ? { ...x, date: e.target.value } : x))}
                      className="col-span-3 rounded border border-border bg-base px-1.5 py-1 text-[11px]"
                    />
                    <input
                      type="text"
                      value={r.symbol}
                      placeholder="600519.SH"
                      onChange={e => setManualRows(rows => rows.map((x, i) => i === idx ? { ...x, symbol: e.target.value } : x))}
                      className="col-span-3 rounded border border-border bg-base px-1.5 py-1 font-mono text-[11px]"
                    />
                    <select
                      value={r.side}
                      onChange={e => setManualRows(rows => rows.map((x, i) => i === idx ? { ...x, side: e.target.value as 'buy' | 'sell' } : x))}
                      className="col-span-2 rounded border border-border bg-base px-1 py-1 text-[11px]"
                    >
                      <option value="buy">买</option>
                      <option value="sell">卖</option>
                    </select>
                    <input
                      type="number"
                      value={r.price}
                      placeholder="价格"
                      onChange={e => setManualRows(rows => rows.map((x, i) => i === idx ? { ...x, price: Number(e.target.value) } : x))}
                      className="col-span-2 rounded border border-border bg-base px-1.5 py-1 font-mono text-[11px]"
                    />
                    <input
                      type="number"
                      value={r.qty}
                      placeholder="数量"
                      onChange={e => setManualRows(rows => rows.map((x, i) => i === idx ? { ...x, qty: Number(e.target.value) } : x))}
                      className="col-span-1 rounded border border-border bg-base px-1 py-1 font-mono text-[11px]"
                    />
                    <button
                      type="button"
                      onClick={() => setManualRows(rows => rows.filter((_, i) => i !== idx))}
                      className="col-span-1 flex justify-center text-muted hover:text-bull"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setManualRows(rows => [...rows, { date: new Date().toISOString().slice(0, 10), symbol: '', side: 'buy', qty: 100, price: 10, fees: 5 }])}
                  className="inline-flex items-center gap-1 rounded-btn border border-border px-2.5 py-1 text-xs text-secondary hover:bg-elevated"
                >
                  <Plus className="h-3 w-3" /> 添加一行
                </button>
                <button
                  type="button"
                  disabled={parsing || manualRows.length === 0}
                  onClick={() => onParseManual(manualRows, pairMode)}
                  className="rounded-btn bg-accent px-3.5 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
                >
                  配对预览
                </button>
              </div>
            </div>
          )}

          {parseError && (
            <div className="flex items-start gap-1.5 rounded border border-red-500/30 bg-red-500/10 p-2.5 text-xs text-red-600 dark:text-red-400">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>解析失败：{parseError}</span>
            </div>
          )}

          {/* Privacy toggle */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border/80 bg-base/50 px-3 py-2 text-xs">
            <div className="flex items-center gap-1.5 text-secondary">
              <ShieldCheck className="h-4 w-4 text-bear" />
              <span>LLM 隐私脱敏（发送前保护账户信息）</span>
            </div>
            <label className="inline-flex cursor-pointer items-center gap-2 text-[11px]">
              <input
                type="checkbox"
                checked={privacyMode === 'strict'}
                onChange={e => onPrivacyChange(e.target.checked ? 'strict' : 'standard')}
                className="accent-accent"
              />
              <span className="text-foreground font-medium">高度脱敏（匿名代码 + 隐藏绝对金额）</span>
            </label>
          </div>
        </div>

        {/* Parsed Preview */}
        {parseResult && (
          <div className="rounded-card border border-border bg-surface p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="font-semibold text-foreground">
                配对预览 · {parseResult.broker_hint}
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                <span>已配对 <strong className="text-foreground">{parseResult.paired_trades.length}</strong></span>
                <span>未平仓 <strong className="text-foreground">{parseResult.open_lots.length}</strong></span>
                <span>孤立卖出 <strong className="text-amber-500">{parseResult.unmatched_sells.length}</strong></span>
                {parseResult.skipped_count > 0 && (
                  <button type="button" onClick={() => setShowSkipped(v => !v)} className="text-accent hover:underline">
                    已跳过 {parseResult.skipped_count} 条
                  </button>
                )}
              </div>
            </div>

            {parseResult.corporate_action_warnings && parseResult.corporate_action_warnings.length > 0 && (
              <div className="space-y-0.5 rounded border border-warning/35 bg-warning/10 p-2 text-[11px] text-warning">
                {parseResult.corporate_action_warnings.map((w, i) => (
                  <div key={`ca-${i}`} className="flex items-start gap-1">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            {parseResult.t0_trades && parseResult.t0_trades.length > 0 && (
              <div className="rounded border border-accent/30 bg-accent/5 p-2 text-[11px] text-foreground">
                <span className="font-medium text-accent">同日做 T 识别（{parseResult.t0_trades.length} 笔）：</span>
                {parseResult.t0_trades.slice(0, 4).map((t, i) => (
                  <span key={`t0-${i}`} className="ml-2 inline-block font-mono text-[10px]">
                    {t.date} {t.symbol}({t.t0_type === 'forward_t' ? '正T' : '反T'}) {t.t0_pnl >= 0 ? '+' : ''}{t.t0_pnl.toFixed(2)}
                  </span>
                ))}
              </div>
            )}

            {parseResult.warnings.length > 0 && (
              <div className="rounded border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-800 dark:text-amber-300 space-y-0.5">
                {parseResult.warnings.map((w, i) => (
                  <div key={i} className="flex items-start gap-1">
                    <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            {showSkipped && parseResult.skipped.length > 0 && (
              <div className="max-h-32 overflow-y-auto rounded border border-border bg-base/40 p-2 text-[11px] text-muted space-y-0.5">
                {parseResult.skipped.map((sk, i) => (
                  <div key={i}>第 {sk.row} 行 · {sk.symbol || '—'} · {sk.reason}</div>
                ))}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-1 border-b border-border/60 pb-2 text-[11px]">
              <button
                type="button"
                onClick={() => setPreviewTab('paired')}
                className={cn(
                  'rounded-btn px-2.5 py-1 font-medium transition-colors',
                  previewTab === 'paired' ? 'bg-accent/10 text-accent' : 'text-secondary hover:bg-elevated',
                )}
              >
                已配对回合 ({parseResult.paired_trades.length})
              </button>
              <button
                type="button"
                onClick={() => setPreviewTab('open')}
                className={cn(
                  'rounded-btn px-2.5 py-1 font-medium transition-colors',
                  previewTab === 'open' ? 'bg-accent/10 text-accent' : 'text-secondary hover:bg-elevated',
                )}
              >
                未平仓持仓 ({parseResult.open_lots.length})
              </button>
              <button
                type="button"
                onClick={() => setPreviewTab('unmatched')}
                className={cn(
                  'rounded-btn px-2.5 py-1 font-medium transition-colors',
                  previewTab === 'unmatched' ? 'bg-amber-500/15 text-amber-600 dark:text-amber-400' : 'text-secondary hover:bg-elevated',
                )}
              >
                孤立卖出 ({parseResult.unmatched_sells.length})
              </button>
            </div>

            {previewTab === 'paired' && (
              <div className="max-h-60 overflow-auto">
                <table className="w-full text-[11px]">
                  <thead className="sticky top-0 bg-base text-muted">
                    <tr>
                      <th className="px-2 py-1.5 text-left font-medium">标的</th>
                      <th className="px-2 py-1.5 text-left font-medium">买入→卖出</th>
                      <th className="px-2 py-1.5 text-right font-medium">数量</th>
                      <th className="px-2 py-1.5 text-right font-medium">买/卖价</th>
                      <th className="px-2 py-1.5 text-right font-medium">收益率</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {parseResult.paired_trades.length === 0 && (
                      <tr><td colSpan={5} className="px-2 py-4 text-center text-muted">暂无已配对回合，可查看「未平仓持仓」标签</td></tr>
                    )}
                    {parseResult.paired_trades.slice(0, 40).map(t => (
                      <tr key={t.id}>
                        <td className="px-2 py-1.5 font-mono text-foreground whitespace-nowrap">{t.name && t.name !== t.symbol ? t.name : t.symbol}</td>
                        <td className="px-2 py-1.5 font-mono text-secondary whitespace-nowrap">{t.buy_date} → {t.sell_date}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary">{t.qty}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary whitespace-nowrap">{t.buy_price} / {t.sell_price}</td>
                        <td className={cn('px-2 py-1.5 text-right font-mono font-medium', (t.realized_pnl_pct ?? 0) > 0 ? 'text-bull' : (t.realized_pnl_pct ?? 0) < 0 ? 'text-bear' : 'text-foreground')}>
                          {t.realized_pnl_pct != null ? `${t.realized_pnl_pct > 0 ? '+' : ''}${t.realized_pnl_pct.toFixed(2)}%` : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {previewTab === 'open' && (
              <div className="max-h-60 overflow-auto">
                <table className="w-full text-[11px]">
                  <thead className="sticky top-0 bg-base text-muted">
                    <tr>
                      <th className="px-2 py-1.5 text-left font-medium">标的</th>
                      <th className="px-2 py-1.5 text-left font-medium">买入日期</th>
                      <th className="px-2 py-1.5 text-right font-medium">持仓数量</th>
                      <th className="px-2 py-1.5 text-right font-medium">成本价</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {parseResult.open_lots.length === 0 && (
                      <tr><td colSpan={4} className="px-2 py-4 text-center text-muted">暂无未平仓持仓</td></tr>
                    )}
                    {parseResult.open_lots.slice(0, 40).map(lot => (
                      <tr key={lot.id}>
                        <td className="px-2 py-1.5 font-mono text-foreground whitespace-nowrap">{lot.name && lot.name !== lot.symbol ? lot.name : lot.symbol}</td>
                        <td className="px-2 py-1.5 font-mono text-secondary whitespace-nowrap">{lot.buy_date || '—'}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary">{lot.qty}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary">{lot.cost_price}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {previewTab === 'unmatched' && (
              <div className="max-h-60 overflow-auto">
                <table className="w-full text-[11px]">
                  <thead className="sticky top-0 bg-base text-muted">
                    <tr>
                      <th className="px-2 py-1.5 text-left font-medium">标的</th>
                      <th className="px-2 py-1.5 text-left font-medium">卖出日期</th>
                      <th className="px-2 py-1.5 text-right font-medium">数量</th>
                      <th className="px-2 py-1.5 text-right font-medium">卖出价</th>
                      <th className="px-2 py-1.5 text-left font-medium">说明</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {parseResult.unmatched_sells.length === 0 && (
                      <tr><td colSpan={5} className="px-2 py-4 text-center text-muted">暂无未匹配卖出记录</td></tr>
                    )}
                    {parseResult.unmatched_sells.slice(0, 40).map(u => (
                      <tr key={u.id}>
                        <td className="px-2 py-1.5 font-mono text-foreground whitespace-nowrap">{u.name && u.name !== u.symbol ? u.name : u.symbol}</td>
                        <td className="px-2 py-1.5 font-mono text-secondary whitespace-nowrap">{u.sell_date || '—'}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary">{u.qty}</td>
                        <td className="px-2 py-1.5 text-right font-mono text-secondary">{u.sell_price}</td>
                        <td className="px-2 py-1.5 text-muted">{u.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Right: Trading Profile / Habits */}
      <div className="xl:col-span-6 space-y-4">
        <div className="rounded-card border border-border bg-surface p-4 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-foreground">2. 交易习惯、买点、卖点与要求</h2>
              <p className="text-[11px] text-muted">结构化输入将直接映射为策略过滤条件、风控常量和回测默认值。</p>
            </div>
            <div className="flex items-center gap-1.5">
              <select
                value={profile.id}
                onChange={e => {
                  const found = profiles.find(p => p.id === e.target.value)
                  if (found) onProfileChange({ ...found })
                }}
                className="rounded-btn border border-border bg-base px-2 py-1 text-[11px] text-foreground"
              >
                {profiles.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select>
              <button
                type="button"
                onClick={handleSavePreset}
                className="inline-flex items-center gap-1 rounded-btn border border-border px-2 py-1 text-[11px] text-secondary hover:bg-elevated hover:text-foreground"
                title="保存为交易画像预设"
              >
                <Save className="h-3 w-3" /> 保存预设
              </button>
              <button
                type="button"
                disabled={globalSaving}
                onClick={handleSetGlobalProfile}
                className={cn(
                  'inline-flex items-center gap-1 rounded-btn border px-2 py-1 text-[11px] transition-colors disabled:opacity-50',
                  globalSaved
                    ? 'border-success/40 bg-success/10 text-success'
                    : 'border-accent/40 bg-accent/10 text-accent hover:bg-accent/20',
                )}
                title="同步到今日作战室预案体检、个股分析与 AI 助手纪律清单"
              >
                {globalSaved ? '已设为全局画像' : globalSaving ? '同步中…' : '设为全局画像'}
              </button>
              {profile.id && !['pf_short_pullback', 'pf_trend_breakout', 'pf_ultra_short_first_yin'].includes(profile.id) && (
                <button
                  type="button"
                  onClick={() => onDeleteProfile(profile.id)}
                  className="rounded-btn p-1 text-muted hover:text-bull"
                  title="删除当前预设"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-muted">画像名称</label>
              <input
                value={profile.name}
                onChange={e => updateProfile('name', e.target.value)}
                className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-muted">持仓周期风格</label>
              <select
                value={profile.holding_style}
                onChange={e => updateProfile('holding_style', e.target.value as TradingProfile['holding_style'])}
                className="w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-xs text-foreground"
              >
                <option value="ultra_short">超短（1–3 交易日）</option>
                <option value="short_swing">短线波段（3–10 交易日）</option>
                <option value="mid_trend">中线趋势（10–40 交易日）</option>
                <option value="long_term">中长线（&gt;40 交易日）</option>
              </select>
            </div>
          </div>

          {/* Boards & Liquidity */}
          <div className="space-y-2 border-t border-border/60 pt-3">
            <div className="font-medium text-foreground">标的池偏好</div>
            <div className="flex flex-wrap gap-1.5">
              {BOARDS.map(b => (
                <button
                  key={b}
                  type="button"
                  onClick={() => updateProfile('boards', toggleItem(profile.boards, b))}
                  className={cn(
                    'rounded-btn border px-2 py-1 text-[11px]',
                    profile.boards.includes(b) ? 'border-accent bg-accent/10 text-accent font-medium' : 'border-border text-secondary',
                  )}
                >
                  {b}
                </button>
              ))}
              <label className="ml-2 inline-flex items-center gap-1 text-[11px] text-secondary">
                <input
                  type="checkbox"
                  checked={profile.exclude_st}
                  onChange={e => updateProfile('exclude_st', e.target.checked)}
                  className="accent-accent"
                />
                排除 ST
              </label>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="mb-1 block text-[10px] text-muted">最低价(元)</label>
                <input
                  type="number"
                  value={profile.price_min ?? ''}
                  onChange={e => updateProfile('price_min', e.target.value ? Number(e.target.value) : null)}
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[10px] text-muted">最高价(元)</label>
                <input
                  type="number"
                  value={profile.price_max ?? ''}
                  onChange={e => updateProfile('price_max', e.target.value ? Number(e.target.value) : null)}
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-1 block text-[10px] text-muted">最小成交额(万)</label>
                <input
                  type="number"
                  value={profile.amount_min != null ? Math.round(profile.amount_min / 10000) : ''}
                  onChange={e => updateProfile('amount_min', e.target.value ? Number(e.target.value) * 10000 : null)}
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
            </div>
          </div>

          {/* Entry habits */}
          <div className="space-y-2 border-t border-border/60 pt-3">
            <div className="flex items-center justify-between">
              <span className="font-medium text-foreground">买点习惯</span>
              <select
                value={profile.entry_fill}
                onChange={e => updateProfile('entry_fill', e.target.value as 'close_t' | 'open_t+1')}
                className="rounded border border-border bg-base px-2 py-0.5 text-[11px]"
              >
                <option value="close_t">尾盘确认买入 (close_t)</option>
                <option value="open_t+1">次日开盘买入 (open_t+1)</option>
              </select>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {ENTRY_TAGS.map(t => (
                <button
                  key={t}
                  type="button"
                  onClick={() => updateProfile('entry_tags', toggleItem(profile.entry_tags, t))}
                  className={cn(
                    'rounded border px-2 py-0.5 text-[11px]',
                    profile.entry_tags.includes(t) ? 'border-red-500/50 bg-red-500/10 text-bull font-medium' : 'border-border text-secondary',
                  )}
                >
                  {t}
                </button>
              ))}
            </div>
            <input
              value={profile.entry_notes}
              onChange={e => updateProfile('entry_notes', e.target.value)}
              placeholder="补充你的典型买点逻辑…"
              className="w-full rounded border border-border bg-base px-2.5 py-1.5 text-[11px]"
            />
          </div>

          {/* Exit & Risk */}
          <div className="space-y-2 border-t border-border/60 pt-3">
            <div className="flex items-center justify-between">
              <span className="font-medium text-foreground">卖点与风控纪律</span>
              <select
                value={profile.exit_fill}
                onChange={e => updateProfile('exit_fill', e.target.value as 'close_t' | 'open_t+1')}
                className="rounded border border-border bg-base px-2 py-0.5 text-[11px]"
              >
                <option value="close_t">收盘判定卖出 (close_t)</option>
                <option value="open_t+1">次日开盘卖出 (open_t+1)</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">固定止损(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={profile.stop_loss_pct ?? ''}
                  onChange={e => {
                    const v = e.target.value ? Number(e.target.value) : null
                    updateProfile('stop_loss_pct', v != null ? -Math.abs(v) : null)
                  }}
                  placeholder="-6"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">固定止盈(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={profile.take_profit_pct ?? ''}
                  onChange={e => updateProfile('take_profit_pct', e.target.value ? Math.abs(Number(e.target.value)) : null)}
                  placeholder="18"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">移动止损(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={profile.trailing_stop_pct ?? ''}
                  onChange={e => updateProfile('trailing_stop_pct', e.target.value ? Math.abs(Number(e.target.value)) : null)}
                  placeholder="8"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">移盈激活(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={profile.trailing_tp_activate_pct ?? ''}
                  onChange={e => updateProfile('trailing_tp_activate_pct', e.target.value ? Math.abs(Number(e.target.value)) : null)}
                  placeholder="12"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">移盈回撤(%)</label>
                <input
                  type="number"
                  step="0.5"
                  value={profile.trailing_tp_drawdown_pct ?? ''}
                  onChange={e => updateProfile('trailing_tp_drawdown_pct', e.target.value ? Math.abs(Number(e.target.value)) : null)}
                  placeholder="5"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">最长持有(日)</label>
                <input
                  type="number"
                  value={profile.max_hold_days ?? ''}
                  onChange={e => updateProfile('max_hold_days', e.target.value ? Math.max(1, Math.round(Number(e.target.value))) : null)}
                  placeholder="10"
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {EXIT_TAGS.map(t => (
                <button
                  key={t}
                  type="button"
                  onClick={() => updateProfile('exit_tags', toggleItem(profile.exit_tags, t))}
                  className={cn(
                    'rounded border px-2 py-0.5 text-[11px]',
                    profile.exit_tags.includes(t) ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-medium' : 'border-border text-secondary',
                  )}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>

          {/* Constraints */}
          <div className="space-y-2 border-t border-border/60 pt-3">
            <div className="font-medium text-foreground">仓位、目标与禁止项</div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">最大持股数</label>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={profile.max_positions}
                  onChange={e => updateProfile('max_positions', Math.max(1, Number(e.target.value) || 1))}
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">回测资金(元)</label>
                <input
                  type="number"
                  value={profile.initial_capital}
                  onChange={e => updateProfile('initial_capital', Math.max(10000, Number(e.target.value) || 200000))}
                  className="w-full rounded border border-border bg-base px-2 py-1 font-mono text-[11px]"
                />
              </div>
              <div>
                <label className="mb-0.5 block text-[10px] text-muted">优化目标</label>
                <select
                  value={profile.optimization_goal}
                  onChange={e => updateProfile('optimization_goal', e.target.value as TradingProfile['optimization_goal'])}
                  className="w-full rounded border border-border bg-base px-1.5 py-1 text-[11px]"
                >
                  <option value="sharpe_balanced">夏普均衡</option>
                  <option value="win_rate">胜率优先</option>
                  <option value="payoff_ratio">盈亏比优先</option>
                  <option value="drawdown">回撤控制优先</option>
                </select>
              </div>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {FORBIDDEN_PRESETS.map(r => (
                <button
                  key={r}
                  type="button"
                  onClick={() => updateProfile('forbidden_rules', toggleItem(profile.forbidden_rules, r))}
                  className={cn(
                    'rounded border px-2 py-0.5 text-[11px]',
                    profile.forbidden_rules.includes(r) ? 'border-amber-500/50 bg-amber-500/10 text-amber-700 dark:text-amber-300 font-medium' : 'border-border text-secondary',
                  )}
                >
                  {r}
                </button>
              ))}
            </div>
            <textarea
              value={profile.notes}
              onChange={e => updateProfile('notes', e.target.value)}
              rows={2}
              placeholder="自由补充：你的交易心得、最近遇到的问题、希望 AI 特别关注的点…"
              className="w-full rounded border border-border bg-base p-2 text-[11px] text-foreground placeholder:text-muted"
            />
          </div>

          <div className="flex justify-end pt-1">
            <button
              type="button"
              disabled={!parseResult || parseResult.paired_trades.length === 0 || diagnosing}
              onClick={onStartDiagnose}
              className="rounded-btn bg-accent px-5 py-2 text-xs font-medium text-white shadow-sm hover:opacity-90 disabled:opacity-50"
            >
              {diagnosing ? '正在对齐行情并计算…' : '下一步：运行交割单诊断看板 →'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
