import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Modal } from '@/components/Modal'
import { StockIntradayChart } from '@/components/StockIntradayChart'
import {
  api, genRuleId, type IntradayMonitorConfig, type IntradayMonitorMetric,
  type IntradayMonitorSignal, type MonitorRule, type PersonalWatchTarget,
} from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import { GARDEN_REACTIONS, GARDEN_REACTION_SLOTS, isGardenReaction } from '@/lib/desktopPetReactions'

export const INTRADAY_METRICS = {
  rapid_rise: { label: '分时快速拉升', window: 5, threshold: 0.018 },
  rapid_fall: { label: '分时快速下跌', window: 5, threshold: 0.018 },
  pullback: { label: '冲高回落', window: 10, threshold: 0.02 },
  rebound: { label: '探底回升', window: 10, threshold: 0.02 },
  vwap_cross: { label: '分时均价穿越', window: 3, threshold: 0 },
  volume_ratio: { label: '窗口放量', window: 3, threshold: 2 },
} satisfies Record<IntradayMonitorMetric, { label: string; window: number; threshold: number }>

const SCOPE_LABELS: Record<IntradayMonitorConfig['scope'], string> = {
  personal: '整个个人盯盘', holdings: '仅持仓', focused: '仅主动关注', selected: '从个人名单选标的',
}
const CHANNELS = { feishu: '飞书', wecom: '企业微信', custom: '自定义 Webhook', email: '邮件' }
const inputClass = 'block w-full rounded-btn border border-border bg-base px-2.5 py-1.5 text-sm text-foreground focus:border-accent focus:outline-none'
const buttonClass = 'rounded-btn border border-border bg-surface px-3 py-1.5 text-xs hover:bg-elevated disabled:opacity-40'

export function matchesIntradayScope(rule: MonitorRule, target: PersonalWatchTarget) {
  const scope = rule.intraday?.scope
  return target.asset_type === 'stock' && (
    scope === 'personal' ||
    (scope === 'holdings' && target.qty > 0) ||
    (scope === 'focused' && target.focused) ||
    (scope === 'selected' && rule.symbols.includes(target.symbol))
  )
}

export function intradaySummary(config: IntradayMonitorConfig) {
  const { label } = INTRADAY_METRICS[config.metric]
  const threshold = config.metric === 'volume_ratio' ? `${config.threshold.toFixed(2)} 倍` : `${(config.threshold * 100).toFixed(2)}%`
  const condition = config.metric === 'vwap_cross'
    ? `${config.direction === 'up' ? '上穿' : '下穿'}分时均价${config.threshold ? `且偏离 ≥ ${threshold}` : ''}`
    : `${config.window_minutes} 分钟 ${label} ≥ ${threshold}`
  return `${SCOPE_LABELS[config.scope]} · ${condition}${config.confirm_minutes > 1 ? ` · 连续 ${config.confirm_minutes} 根` : ''}`
}

const clock = (iso: string) => iso.slice(11, 16)

export function IntradayEvidence({ signal, symbol }: { signal: IntradayMonitorSignal; symbol?: string }) {
  const [chart, setChart] = useState(false)
  const dates = signal.signal_time.slice(0, 10)
  const show = (n: number) => signal.unit === 'multiple' ? `${n.toFixed(2)} 倍` : `${(n * 100).toFixed(2)}%`
  return <div className="space-y-1 rounded-md bg-elevated/40 px-2.5 py-2 text-[11px] text-secondary">
    <div>{signal.label} · 实测 <strong className="text-foreground">{show(signal.value)}</strong> · 阈值 {show(signal.threshold)}</div>
    <div>{dates} · {clock(signal.window_start)}–{clock(signal.signal_time)} · 触发价 {signal.price.toFixed(2)} 元</div>
    {signal.anchor_price != null && <div>{signal.metric === 'vwap_cross' ? '分时均价' : '基准价'} {signal.anchor_price.toFixed(2)} 元 · {clock(signal.anchor_time)}</div>}
    {signal.baseline_amount != null && <div>此前 {signal.parameters.baseline_minutes} 分钟平均成交额 {(signal.baseline_amount / 10_000).toFixed(2)} 万元</div>}
    {signal.amount != null && <div>窗口成交额 {(signal.amount / 10_000).toLocaleString('zh-CN', { maximumFractionDigits: 2 })} 万元</div>}
    {isGardenReaction(signal.parameters.pet_reaction) && <div>花园熊猫表情 · {GARDEN_REACTIONS[signal.parameters.pet_reaction].label}</div>}
    {symbol && <button type="button" className="text-accent hover:underline" onClick={() => setChart(!chart)}>{chart ? '收起分时图' : '查看当日分时'}</button>}
    {symbol && chart && <StockIntradayChart symbol={symbol} date={dates} height={300} />}
  </div>
}

function defaultRule(): MonitorRule {
  return {
    id: genRuleId(), type: 'intraday', scope: 'personal', asset_type: 'stock',
    name: INTRADAY_METRICS.rapid_rise.label, enabled: true, symbols: [], conditions: [],
    cooldown_seconds: 600, severity: 'info', logic: 'and', direction: 'both', message: '',
    intraday: {
      metric: 'rapid_rise', scope: 'personal', window_minutes: 5, baseline_minutes: 20, confirm_minutes: 1,
      threshold: 0.018, min_amount: null, direction: 'up', desktop_pet: true, system_notify: false,
    },
  }
}

export function IntradayRuleDialog({ existing, targets, onClose }: {
  existing: MonitorRule | null
  targets: PersonalWatchTarget[]
  onClose: () => void
}) {
  const qc = useQueryClient()
  const [rule, setRule] = useState(() => existing ?? defaultRule())
  const [previewSymbol, setPreviewSymbol] = useState('')
  const [previewDate, setPreviewDate] = useState('')
  const config = rule.intraday!
  const isVolume = config.metric === 'volume_ratio'
  const isCross = config.metric === 'vwap_cross'
  const available = targets.filter(target => matchesIntradayScope(rule, target))
  const symbol = available.some(target => target.symbol === previewSymbol) ? previewSymbol : available[0]?.symbol ?? ''
  const save = useMutation({
    mutationFn: () => api.monitorRuleSave(rule),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: QK.monitorRules })
      onClose()
    },
  })
  const preview = useMutation({ mutationFn: () => api.monitorIntradayPreview(rule, symbol, previewDate || undefined) })
  const change = (fields: Partial<MonitorRule>) => {
    setRule(previous => ({ ...previous, ...fields }))
    preview.reset()
  }
  const configure = (fields: Partial<IntradayMonitorConfig>) => change({ intraday: { ...config, ...fields } })
  const pickMetric = (metric: IntradayMonitorMetric) => {
    const defaults = INTRADAY_METRICS[metric]
    change({
      name: rule.name === INTRADAY_METRICS[config.metric].label ? defaults.label : rule.name,
      intraday: { ...config, metric, window_minutes: defaults.window, threshold: defaults.threshold },
    })
  }
  const toggle = (items: string[], value: string, checked: boolean) =>
    checked ? [...new Set([...items, value])] : items.filter(item => item !== value)

  return (
    <Modal onClose={save.isPending ? () => {} : onClose} labelledBy="intraday-rule-title"
      panelClassName="max-h-[92vh] w-[94vw] max-w-2xl overflow-auto rounded-card border border-border bg-surface shadow-xl">
      <form className="space-y-4 p-5" onSubmit={event => { event.preventDefault(); save.mutate() }}>
        <h2 id="intraday-rule-title" className="text-[15px] font-semibold text-foreground">{existing ? '编辑分时预警' : '新建分时预警'}</h2>
        <fieldset disabled={save.isPending || preview.isPending} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-xs">监控指标
              <select className={inputClass} value={config.metric} onChange={e => pickMetric(e.target.value as IntradayMonitorMetric)}>
                {Object.entries(INTRADAY_METRICS).map(([value, item]) => <option key={value} value={value}>{item.label}</option>)}
              </select>
            </label>
            <label className="text-xs">规则名称
              <input className={inputClass} required value={rule.name} onChange={e => change({ name: e.target.value })} />
            </label>
            <label className="text-xs">范围
              <select className={inputClass} value={config.scope} onChange={e => configure({ scope: e.target.value as IntradayMonitorConfig['scope'] })}>
                {Object.entries(SCOPE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label className="text-xs">{isCross ? '成交额过滤窗口（分钟）' : '窗口（分钟）'}
              <input className={inputClass} type="number" min={1} max={30} required value={config.window_minutes}
                onChange={e => configure({ window_minutes: e.target.valueAsNumber })} />
            </label>
            <label className="text-xs">{isVolume ? '阈值（倍）' : isCross ? '穿越后偏离（%）' : '阈值（%）'}
              <input className={inputClass} type="number" min={isCross ? 0 : 0.001} step="any" required
                value={(isVolume ? config.threshold : Number((config.threshold * 100).toPrecision(12))) || (isCross ? 0 : '')}
                onChange={e => configure({ threshold: e.target.valueAsNumber / (isVolume ? 1 : 100) })} />
            </label>
            {isCross && <label className="text-xs">穿越方向
              <select className={inputClass} value={config.direction} onChange={e => configure({ direction: e.target.value as 'up' | 'down' })}>
                <option value="up">上穿</option><option value="down">下穿</option>
              </select>
            </label>}
            {isVolume && <label className="text-xs">成交额基准（分钟）
              <input className={inputClass} type="number" min={5} max={60} required value={config.baseline_minutes}
                onChange={e => configure({ baseline_minutes: e.target.valueAsNumber })} />
            </label>}
            <label className="text-xs">最低窗口成交额（万元）
              <input className={inputClass} type="number" min={0} step="any" placeholder="不限" value={config.min_amount == null ? '' : config.min_amount / 10_000}
                onChange={e => configure({ min_amount: e.target.value === '' ? null : e.target.valueAsNumber * 10_000 })} />
            </label>
            <label className="text-xs">连续确认（根）
              <input className={inputClass} type="number" min={1} max={5} required value={config.confirm_minutes}
                onChange={e => configure({ confirm_minutes: e.target.valueAsNumber })} />
            </label>
            <label className="text-xs">冷却（分钟）
              <input className={inputClass} type="number" min={0} max={1440} step="any" required value={rule.cooldown_seconds / 60}
                onChange={e => change({ cooldown_seconds: Math.round(e.target.valueAsNumber * 60) })} />
            </label>
          </div>
          {config.scope === 'selected' && <div className="flex max-h-24 flex-wrap gap-3 overflow-auto">
            {targets.filter(target => target.asset_type === 'stock').map(target =>
              <label key={target.symbol} className="flex items-center gap-1.5 text-xs">
                <input type="checkbox" checked={rule.symbols.includes(target.symbol)}
                  onChange={e => change({ symbols: toggle(rule.symbols, target.symbol, e.target.checked) })} />
                {target.name || target.symbol}
              </label>)}
          </div>}
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
            <label><input type="checkbox" checked={rule.enabled} onChange={e => change({ enabled: e.target.checked })} /> 保存后启用</label>
            <label><input type="checkbox" checked={config.desktop_pet} onChange={e => configure({ desktop_pet: e.target.checked })} /> 桌宠</label>
            <label><input type="checkbox" checked={config.system_notify} onChange={e => configure({ system_notify: e.target.checked })} /> 系统通知</label>
            {Object.entries(CHANNELS).map(([id, label]) => <label key={id}>
              <input type="checkbox" checked={rule.webhook_channels?.includes(id) ?? false}
                onChange={e => change({ webhook_channels: toggle(rule.webhook_channels ?? [], id, e.target.checked) })} /> {label}
            </label>)}
          </div>
          {config.desktop_pet && <label className="block max-w-xs text-xs">
            花园熊猫表情
            <select className={inputClass} value={config.pet_reaction ?? ''} onChange={e => {
              const value = e.target.value
              configure({ pet_reaction: isGardenReaction(value) ? value : null })
            }}>
              <option value="">按指标自动选择</option>
              {GARDEN_REACTION_SLOTS.map(slot => <option key={slot} value={slot}>{GARDEN_REACTIONS[slot].label}</option>)}
            </select>
          </label>}
        </fieldset>
        <div className="rounded-md border border-border bg-elevated/30 p-3 text-xs">
          <p className="mb-2 text-secondary">{intradaySummary(config)} · 适用 {available.length} 只</p>
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="预览标的" className={`${inputClass} !w-auto min-w-28`} value={symbol} onChange={e => { setPreviewSymbol(e.target.value); preview.reset() }}>
              {!symbol && <option value="">无可预览标的</option>}
              {available.map(target => <option key={target.symbol} value={target.symbol}>{target.name || target.symbol}</option>)}
            </select>
            <input aria-label="预览交易日" className={`${inputClass} !w-auto`} title="留空使用最近有本地数据的完整交易日"
              type="date" value={previewDate} onChange={e => { setPreviewDate(e.target.value); preview.reset() }} />
            <button type="button" className={buttonClass} disabled={!symbol || preview.isPending || save.isPending} onClick={() => preview.mutate()}>
              {preview.isPending ? '计算中…' : '历史预览'}
            </button>
          </div>
          {preview.data && <div className="mt-2 space-y-1.5">
            <p>{preview.data.date} · 行情 {preview.data.minutes}/{preview.data.expected_minutes} 分钟 · 可评估 {preview.data.evaluated} 分钟 · 命中 {preview.data.hits} 次</p>
            {preview.data.samples.slice(0, 3).map(signal => <IntradayEvidence key={signal.event_id} signal={signal} />)}
          </div>}
          {preview.error && <p role="alert" className="mt-2 text-warning">{preview.error.message}</p>}
        </div>
        {save.error && <p role="alert" className="text-xs text-danger">{save.error.message}</p>}
        <div className="flex justify-end gap-2">
          <button type="button" className={buttonClass} disabled={save.isPending} onClick={onClose}>取消</button>
          <button type="submit" className={`${buttonClass} border-accent/40 bg-accent/15 text-accent`}
            disabled={save.isPending || preview.isPending || (config.scope === 'selected' && available.length === 0)}>
            {save.isPending ? '正在保存…' : '保存规则'}
          </button>
        </div>
      </form>
    </Modal>
  )
}
