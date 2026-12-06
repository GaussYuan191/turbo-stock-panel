import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { DEFAULT_PET_SETTINGS, DESKTOP_WATCH_EVENT, useDesktopBridge } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { WatchPet } from '../WatchPet'
import { CORE_ACTIONS, GARDEN_IDLE_ACTIONS, MEME_ACTIONS, PET_ACTIONS, SESSION_ACTIONS,
  type PetActionSlot, type PetDecision, type PetManifest, type PetMood } from './contracts'
import { GARDEN_IDLE_HINTS, GARDEN_IDLE_LABELS, hasGardenIdleAction } from './gardenIdleActions'
import { IDLE } from './petStateMachine'
import { characterActionLabel, GARDEN_ROUTINE_GROUP, MEME_GROUPS, MEME_LABELS, routineGroupLabel, usesMarketMemes } from './memes'
import { PetRenderer } from './PetRenderer'
import { installPet, petAsset, petSkinsQuery, uninstallPet, type PetSkin } from './petApi'
import { portfolioCloseSignal } from './portfolioSignals'
import { CLOSE_SETTLE_MS } from './marketSession'
import { alertSignals, quoteSignal } from './signalHub'
import { advanceDefense, gardenIndexDivergence, SHANGHAI_COMPOSITE, type GardenIndexPoint } from './gardenSignals'
import { makeAvatar, makePetZip, prepareImage } from './workshopFiles'
import { valueHoldings } from '@/custom/research-flow/portfolioValuation'

const BUTTON = 'rounded-btn border border-border bg-elevated px-3 py-1.5 text-sm hover:border-accent disabled:opacity-50'
const INPUT = 'rounded-btn border border-border bg-base px-2 py-1 text-sm'
const GRID = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#fff"/><rect x="31" y="31" width="194" height="194" fill="none" stroke="#5574bd" stroke-dasharray="5 4"/><path d="M0 128H256M128 0V256" stroke="#a7a9bc"/><path d="M0 235H256" stroke="#ca5263"/></svg>'
const PROMPT = '为同一个原创 Q 版角色制作连续动作帧。所有帧统一正面或微侧视角、比例、配色和描边。每帧 256×256，脚底对齐 y=235，四周留约 12% 安全边距，背景透明或纯绿。依次画平静、上涨开心、下跌沮丧、警觉、睡眠。只画角色，文字、数字、光环由程序叠加。'
const POSE_LABELS: Record<PetActionSlot, string> = {
  idle: '待机', bullish: '偏强', bearish: '偏弱', alert: '告警', sleep: '休市', rocket: '冲高', panic: '预警',
  busy: '忙碌', study: '研习', poke: '摸头', drag: '拖动', cheer: '庆祝', tea: '午休', think: '思考',
  opening_watch: '等待开盘', broken_board: '炸板反应',
  ...MEME_LABELS,
  ...GARDEN_IDLE_LABELS,
}
const ONE_SHOTS = new Set<PetActionSlot>([
  'alert', 'rocket', 'panic', 'cheer', 'poke', ...MEME_ACTIONS, ...SESSION_ACTIONS, ...GARDEN_IDLE_ACTIONS,
])
const MOODS: Record<PetMood, [label: string, line: string]> = {
  surge: ['大涨放花火', '红了红了！让我先蹦两下。'],
  drop: ['急跌裹被子', '有点冷，陪我裹一会儿被子。'],
  broken: ['炸板坐过山车', '刚到山顶，怎么又下来了！'],
  lunch: ['午休喝口茶', '屏幕先放一边，茶还热呢。'],
  review: ['收盘翻复盘本', '今天的故事，翻开本子慢慢看。'],
  comfort: ['摸头打打气', '今天的涨跌，给不了今天的你打分。'],
}
const SIGNALS: Record<string, [PetActionSlot, PetDecision['overlay']['halo'], PetDecision['overlay']['badge'], string, PetMood?]> = {
  'quote.limit_up': ['rocket', 'bull', 'flame', '自选标的大涨', 'surge'],
  'quote.surge': ['bullish', 'bull', 'none', '自选涨幅超过阈值'],
  'quote.flat': ['idle', 'none', 'none', '自选窄幅震荡'],
  'quote.plunge': ['bearish', 'bear', 'ice', '自选跌幅超过阈值'],
  'quote.limit_down': ['panic', 'warn', 'ice', '自选标的大跌', 'drop'],
  'quote.stale': ['think', 'calm', 'wifi_off', '行情延迟或断线'],
  'alert.strategy_entry': ['alert', 'gold', 'alert_dot', '策略新入选'],
  'alert.strategy_drop': ['bearish', 'warn', 'alert_dot', '策略移出'],
  'alert.price_hit': ['alert', 'warn', 'alert_dot', '到价提醒'],
  'alert.signal_hit': ['alert', 'bull', 'alert_dot', '信号触发'],
  'alert.market_limit': ['rocket', 'bull', 'flame', '封板异动', 'surge'],
  'alert.broken_limit': ['panic', 'warn', 'alert_dot', '炸板提醒', 'broken'],
  'abnormal.intraday_move': ['alert', 'gold', 'flame', '盘中异动'],
  'abnormal.deviation_edge': ['panic', 'warn', 'alert_dot', '偏离预警'],
  'regime.strong': ['bullish', 'bull', 'none', '环境转强'],
  'regime.weak': ['bearish', 'calm', 'none', '环境转弱'],
  'regime.mainline_shift': ['think', 'gold', 'book', '主线线索更新'],
  'paper.pnl_high': ['cheer', 'gold', 'flame', '模拟盘净值新高'],
  'paper.drawdown_warn': ['panic', 'warn', 'ice', '模拟盘回撤'],
  'calendar.upcoming_event': ['study', 'calm', 'clock', '近期自选日程'],
  'calendar.verdict_due': ['think', 'gold', 'clock', '判据待复核'],
  'review.generating': ['busy', 'calm', 'book', '正在生成复盘'],
  'review.done': ['cheer', 'gold', 'book', '复盘报告就绪', 'review'],
  'training.round_done': ['cheer', 'gold', 'none', '完成训练'],
  'research.journal_logged': ['study', 'calm', 'book', '记录研究台账'],
  'session.pre_auction': ['busy', 'calm', 'clock', '集合竞价'],
  'session.lunch_break': ['tea', 'calm', 'zzz', '午间休市', 'lunch'],
  'session.closed': ['sleep', 'none', 'zzz', '已休市'],
  'ui.drag': ['drag', 'none', 'none', '拖动桌宠'],
  'ui.poke': ['poke', 'gold', 'none', '双击摸头', 'comfort'],
}
const MOOD_SHORTCUTS = ['quote.limit_up', 'quote.limit_down', 'alert.broken_limit', 'session.lunch_break', 'review.done', 'ui.poke']
const INDEX_GAP_PREVIEW = 'garden.preview.index_gap'
const MARKET_PREVIEWS = {
  'garden.preview.held_up': '持仓股涨停',
  'garden.preview.held_down': '持仓股跌停',
  'garden.preview.watch_up': '未登记持仓的自选股涨停',
  'garden.preview.defense': '上证 3000 点反复拉锯',
}

function previewMarketSignal(id: string) {
  const now = Date.now()
  if (id === 'garden.preview.defense') {
    let points: GardenIndexPoint[] = []
    for (const [offset, price] of [[-40_000, 2998], [-20_000, 3004], [0, 2999]]) {
      const sample = advanceDefense(points, { symbol: SHANGHAI_COMPOSITE, close: price, timestamp: now + offset }, now + offset, 3000)
      points = sample.samples
      if (sample.signal) return sample.signal
    }
    return
  }
  const symbol = '600000.SH'
  if (id === INDEX_GAP_PREVIEW) {
    const date = '2026-12-04'
    const stamp = Date.parse(`${date}T10:05:00+08:00`)
    const rows = valueHoldings([{ symbol, qty: 1000, batches: 1, averageCost: 10 }], [{
      symbol, name: null, asset_type: 'stock', price: 9.9, change_pct: -0.01, change_amount: -0.1,
      quote_freshness: { state: 'live', data_date: date, quote_ts: stamp, checked_at: stamp, max_age_ms: 90_000, message: '' },
    }])
    return gardenIndexDivergence({ symbol: SHANGHAI_COMPOSITE, close: 3015, prev_close: 3000, timestamp: stamp }, rows, date, stamp)
  }
  const watched = new Set([symbol])
  const held = id === 'garden.preview.watch_up' ? new Set<string>() : watched
  const hit = id === 'garden.preview.held_down' ? 'signal_limit_down' : id === 'alert.broken_limit'
    ? 'signal_broken_limit_up' : 'signal_limit_up'
  return alertSignals(JSON.stringify({ alerts: [{ source: 'market', symbol, signals: [hit] }] }), watched, now,
    { phase: 'continuous', registered: held, held, watched })[0]
}

function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function PetWorkshop() {
  const qc = useQueryClient()
  const bridge = useDesktopBridge()
  const installed = useQuery(petSkinsQuery)
  const skins: PetSkin[] = installed.data?.items ?? []
  const defaultSkin = skins.find(skin => skin.id === DEFAULT_PET_SETTINGS.pet_id) ?? skins[0]
  const garden = defaultSkin?.id === 'tsp-garden-panda' && defaultSkin.actions.noodles ? defaultSkin : undefined
  const [activeSkin, setActiveSkin] = useState<string>()
  const skinRequest = useRef(0)
  const [previewSelection, setPreviewSelection] = useState<PetManifest>()
  const previewSkin = previewSelection ?? defaultSkin
  const marketPreview = usesMarketMemes(previewSkin)
  const previewLabel = (slot: PetActionSlot) => characterActionLabel(previewSkin?.id, slot) ?? POSE_LABELS[slot]
  const [decision, setDecision] = useState<PetDecision>(IDLE)
  const [signal, setSignal] = useState('')
  const [replay, setReplay] = useState(0)
  const [memeGroup, setMemeGroup] = useState(MEME_GROUPS[0].label)
  const [previewBackground, setPreviewBackground] = useState('wall')
  const [mode, setMode] = useState<PetManifest['render_mode']>('sticker_rig')
  const [id, setId] = useState('')
  const [name, setName] = useState('')
  const [stickers, setStickers] = useState<Partial<Record<PetActionSlot, File>>>({})
  const [atlas, setAtlas] = useState<File>()
  const [slots, setSlots] = useState<PetActionSlot[]>([...CORE_ACTIONS])
  const [rows, setRows] = useState(5)
  const [cols, setCols] = useState(1)
  const [frames, setFrames] = useState(1)
  const [background, setBackground] = useState<'keep' | 'white' | 'green'>('keep')
  const [offsetX, setOffsetX] = useState(0)
  const [offsetY, setOffsetY] = useState(0)
  const [artifact, setArtifact] = useState<{ manifest: PetManifest; images: Record<string, Blob> }>()
  const [urls, setUrls] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [remove, setRemove] = useState<PetManifest>()
  const availableGroups = MEME_GROUPS.map(({ label, slots }) => ({ label, slots: slots.filter(slot => previewSkin?.actions[slot]) }))
    .filter(group => group.slots.length > 0)
  const visibleGroup = availableGroups.find(group => group.label === memeGroup) ?? availableGroups[0]
  const previewAction = decision.sequence?.[0]
  const gardenActionHint = previewAction && hasGardenIdleAction(previewSkin, previewAction)
    ? GARDEN_IDLE_HINTS[previewAction] : undefined

  useEffect(() => {
    const read = bridge?.desktop_get_pet_skin
    if (!read) return
    const refresh = async () => {
      const current = ++skinRequest.current
      const selection = await read().catch(() => false)
      if (current === skinRequest.current && typeof selection === 'string') setActiveSkin(selection)
    }
    void refresh()
    window.addEventListener(DESKTOP_WATCH_EVENT, refresh)
    return () => { skinRequest.current++; window.removeEventListener(DESKTOP_WATCH_EVENT, refresh) }
  }, [bridge])

  useEffect(() => {
    if (!artifact) return
    const created = Object.fromEntries(Object.entries(artifact.images).map(([filename, image]) => [filename, URL.createObjectURL(image)]))
    setUrls(created)
    return () => { Object.values(created).forEach(URL.revokeObjectURL) }
  }, [artifact])

  async function work(task: () => Promise<void>) {
    setBusy(true); setError(''); setMessage('')
    try { await task() }
    catch (cause) { setError(cause instanceof Error ? cause.message : '操作失败') }
    finally { setBusy(false) }
  }

  async function prepare() {
    if (!/^[a-z][a-z0-9_-]{0,39}$/.test(id) || id === 'owl' || skins.some(skin => skin.id === id && skin.builtin) || !name.trim()) {
      throw new Error('请输入名称和独立的皮肤标识')
    }
    if (!Number.isInteger(rows) || !Number.isInteger(cols) || !Number.isInteger(frames)
      || rows < 1 || cols < 1 || frames < 1 || rows > 32 || cols > 32 || frames > 64) throw new Error('网格或帧数无效')
    const sheets: PetManifest['sheets'] = {}
    const actions: PetManifest['actions'] = {}
    const images: Record<string, Blob> = {}
    const process = (file: File, r: number, c: number) => prepareImage(file, r, c, background, offsetX, offsetY)
    if (mode === 'sticker_rig') {
      for (const slot of slots) {
        const file = stickers[slot]
        if (!file) throw new Error(`请选择「${POSE_LABELS[slot]}」的 PNG`)
        const sheet = `${slot}.png`
        images[sheet] = await process(file, 1, 1)
        sheets[sheet] = { rows: 1, cols: 1 }
        actions[slot] = { sheet, start: 0, frames: 1, fps: 1, loop: true }
      }
      images['avatar.png'] = await makeAvatar(images['idle.png'], 1, 1)
    } else {
      if (!atlas) throw new Error('请选择 Spritesheet PNG')
      if (slots.length * frames > rows * cols) throw new Error('网格容量不足以容纳所选动作')
      const sheet = 'sprite.png'
      images[sheet] = await process(atlas, rows, cols)
      sheets[sheet] = { rows, cols }
      slots.forEach((slot, index) => { actions[slot] = {
        sheet, start: index * frames, frames, fps: slot === 'idle' || slot === 'sleep' ? 6 : 12,
        loop: !ONE_SHOTS.has(slot),
      } })
      images['avatar.png'] = await makeAvatar(images[sheet], rows, cols)
    }
    const manifest: PetManifest = { format: 'tick-desktop-pet', version: 1, id, name: name.trim(), render_mode: mode, sheets, actions, fallback: {} }
    const draft = { manifest, images }
    setArtifact(draft); preview(manifest)
    return draft
  }

  async function activate(skin: PetManifest) {
    if (!bridge?.desktop_set_pet_skin || !await bridge.desktop_set_pet_skin(skin.id)) throw new Error('桌面窗口暂时无法切换皮肤')
    skinRequest.current++
    setActiveSkin(skin.id)
    preview(skin)
    setMessage(`已启用 ${skin.name}`)
  }

  async function install(file: File) {
    const skin = await installPet(file)
    await qc.invalidateQueries({ queryKey: QK.desktopPets })
    preview(skin)
    setMessage(`已安装 ${skin.name}`)
  }

  function preview(skin?: PetManifest) {
    setPreviewSelection(skin)
    setSignal('')
    setDecision(IDLE)
  }

  function simulate(id: string) {
    setSignal(id)
    setReplay(previous => previous + 1)
    if (!id) { setDecision(IDLE); return }
    if (id === INDEX_GAP_PREVIEW || Object.hasOwn(MARKET_PREVIEWS, id) || (id === 'alert.broken_limit' && previewSkin?.actions.broken_board)) {
      const sample = previewMarketSignal(id)?.decision
      setDecision(sample?.bubble ? { ...sample, bubble: { ...sample.bubble, title: `模拟${sample.bubble.title}` } } : IDLE)
      return
    }
    if (id === 'session.pre_auction' && previewSkin?.actions.opening_watch) {
      const time = Date.parse('2026-12-04T09:20:00+08:00')
      setDecision(quoteSignal([], DEFAULT_PET_SETTINGS, time, 'idle', true, true, {}).event?.decision ?? IDLE)
      return
    }
    const [slot, halo, badge, title, mood] = SIGNALS[id]
    setDecision({ slot, mood, overlay: { halo, badge },
      bubble: mood ? undefined : { title, body: '工坊试播', level: 'info', ttlMs: 7500 } })
  }

  function playMeme(slot: PetActionSlot) {
    setSignal('')
    setReplay(previous => previous + 1)
    setDecision({ ...IDLE, sequence: [slot] })
  }

  function simulateClose(direction: 1 | -1) {
    const date = '2026-12-04'
    const close = Date.parse(`${date}T15:00:00+08:00`)
    const settled = close + CLOSE_SETTLE_MS
    const change = direction * 0.4
    const rows = valueHoldings([{ symbol: '600000.SH', qty: 1000, batches: 1, averageCost: 11 }], [{
      symbol: '600000.SH', name: null, asset_type: 'stock', price: 10 + change, change_pct: change / 10, change_amount: change,
      quote_freshness: { state: 'historical', data_date: date, quote_ts: close, checked_at: close, max_age_ms: 90_000, message: '' },
    }])
    const sample = portfolioCloseSignal(rows, date, close, settled, { ...DEFAULT_PET_SETTINGS, pet_id: previewSkin?.id })
    const bubble = sample?.decision.bubble
    if (!sample || !bubble) return
    setSignal('')
    setReplay(previous => previous + 1)
    setDecision({ ...sample.decision, bubble: { ...bubble, title: `模拟${bubble.title}` } })
  }

  return <main className="mx-auto max-w-5xl space-y-5 p-4 text-foreground sm:p-6">
    <header><h1 className="text-xl font-semibold">桌宠工坊</h1><p className="mt-1 text-sm text-secondary">制作、试穿并安装盯盘桌宠皮肤。</p></header>
    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-labelledby="desktop-pet-selection">
      <h2 id="desktop-pet-selection" className="font-semibold">切换桌宠</h2>
      {!bridge?.desktop_set_pet_skin && <p className="text-sm text-secondary">可在这里试穿。在 Windows 或 macOS 客户端中可以切换桌面角色。</p>}
      {installed.isPending && <p className="text-sm text-secondary">正在加载桌宠…</p>}
      {installed.isError && <p className="text-sm text-danger">皮肤列表加载失败 <button className={BUTTON} onClick={() => void installed.refetch()}>重试</button></p>}
      <ul className="grid gap-2 sm:grid-cols-2">{skins.map(skin => {
        const builtin = skin.builtin
        const selected = activeSkin === skin.id
        return <li key={skin.id} className={`flex items-center gap-3 rounded-card border p-2 text-sm ${selected ? 'border-accent' : 'border-border'}`}>
          {builtin && <div className="relative h-16 w-16 shrink-0 rounded-btn bg-elevated">
            <PetRenderer slot="idle" active={false} manifest={skin} asset={filename => petAsset(skin.id, filename)} />
          </div>}
          <div className="min-w-0 space-y-2">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium">{skin.name}</span>
              {selected && <span className="text-xs text-accent">当前桌宠</span>}
              {builtin && <span className="text-xs text-secondary">内置</span>}
            </div>
            <div className="flex flex-wrap gap-2">
              <button className={BUTTON} aria-label={`试穿${skin.name}`} onClick={() => preview(skin)}>试穿</button>
              {bridge?.desktop_set_pet_skin && <button className={BUTTON} disabled={busy}
                aria-label={`${selected ? '显示' : '切换为'}${skin.name}`}
                onClick={() => void work(() => activate(skin))}>{selected ? '显示桌宠' : '切换'}</button>}
              {!builtin && <button className={BUTTON} disabled={busy} onClick={() => setRemove(skin)}>卸载</button>}
            </div>
          </div>
        </li>
      })}</ul>
      {remove && <div className="flex flex-wrap items-center gap-2 text-sm" role="alert">
        <span>卸载「{remove.name}」？</span>
        <button className={BUTTON} disabled={busy} onClick={() => void work(async () => {
          await uninstallPet(remove.id); setRemove(undefined)
          if (previewSkin?.id === remove.id) preview()
          if (activeSkin === remove.id) setActiveSkin(undefined)
          await qc.invalidateQueries({ queryKey: QK.desktopPets }); setMessage('皮肤已卸载')
        })}>确认卸载</button>
        <button className={BUTTON} disabled={busy} onClick={() => setRemove(undefined)}>取消</button>
      </div>}
      <label className="block text-sm">导入桌宠 ZIP <input type="file" accept=".zip" disabled={busy} onChange={e => {
        const file = e.target.files?.[0]; e.target.value = ''; if (file) void work(() => install(file))
      }} /></label>
      {message && <p role="status" className="text-sm text-secondary">{message}</p>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_300px]">
      <section className="space-y-3 rounded-card border border-border bg-surface p-4 md:col-start-2 md:row-start-1">
        <h2 className="font-semibold">动作试穿{previewSkin && ` · ${previewSkin.name}`}</h2>
        {previewSkin ? <>
        <label className="text-sm">背景 <select className={INPUT} value={previewBackground} onChange={e => setPreviewBackground(e.target.value)}>
          <option value="wall">桌面预览</option><option value="light">纯白</option><option value="dark">深灰</option>
        </select></label>
        <div className="flex h-60 items-center justify-center rounded-card"
          style={{ background: previewBackground === 'wall' ? 'linear-gradient(130deg, #172d35, #436d6b 52%, #e3a97a)' : previewBackground === 'light' ? '#fff' : '#303038' }}>
          <div className="h-full w-52 max-w-full"><WatchPet active composited decision={decision} manifest={previewSkin} previewReplay={replay}
            asset={previewSkin === artifact?.manifest ? filename => urls[filename] ?? '' : filename => petAsset(previewSkin.id, filename)}
            scale={DEFAULT_PET_SETTINGS.pet_scale} onExpand={() => simulate('')} onPoke={() => simulate('ui.poke')} onNotice={() => simulate('')} /></div>
        </div>
        <p role="status" className="min-h-10 text-sm text-secondary">{decision.sequence?.map(previewLabel).join(' → ') ||
          (decision.mood ? MOODS[decision.mood][1] : '选个心情试播，或双击桌宠摸摸头。')}
          {gardenActionHint && <small className="block">{gardenActionHint}</small>}
        </p>
        {visibleGroup ? <fieldset className="grid grid-cols-2 gap-2">
          <legend className="mb-2 text-sm font-medium">桌宠动作试播</legend>
          {availableGroups.length > 1 && <div className="col-span-2 grid grid-cols-3 gap-1" role="group" aria-label="梗动作分类">
            {availableGroups.map(group => <button type="button" key={group.label} aria-pressed={visibleGroup === group}
              className={`${BUTTON} px-1 text-xs aria-pressed:border-accent aria-pressed:text-accent`}
              onClick={() => setMemeGroup(group.label)}>
              {group.label === GARDEN_ROUTINE_GROUP ? routineGroupLabel(previewSkin.id) : group.label}
            </button>)}
          </div>}
          {visibleGroup.slots.map(slot => <button type="button" key={slot} className={`${BUTTON} px-1.5 aria-pressed:border-accent aria-pressed:text-accent`}
            aria-pressed={decision.sequence?.length === 1 && decision.sequence[0] === slot}
            onClick={() => playMeme(slot)}>{previewLabel(slot)}</button>)}
          {marketPreview && !visibleGroup.slots.some(slot => hasGardenIdleAction(previewSkin, slot)) && <>
            <button type="button" className={`${BUTTON} px-1.5 text-accent`} onClick={() => simulateClose(-1)}>试播收盘大跌</button>
            <button type="button" className={`${BUTTON} px-1.5 text-accent`} onClick={() => simulateClose(1)}>试播收盘大涨</button>
          </>}
        </fieldset> : garden && <button type="button" className={`${BUTTON} text-accent`}
          onClick={() => preview(garden)}>试试花园熊猫的股民梗</button>}
        <fieldset className="grid grid-cols-2 gap-2">
          <legend className="mb-2 text-sm font-medium">股民心情</legend>
          {MOOD_SHORTCUTS.map(id => {
            const mood = SIGNALS[id][4]!
            const selected = decision.mood === mood
            return <button type="button" className={`${BUTTON} px-1.5 ${selected ? 'border-accent text-accent' : ''}`}
              key={id} aria-pressed={selected} onClick={() => simulate(id)}>{MOODS[mood][0]}</button>
          })}
        </fieldset>
        <label className="block text-sm">模拟信号 <select className={`${INPUT} mt-1 block w-full`} value={signal}
          onChange={e => simulate(e.target.value)}>
          <option value="">待机</option>{Object.entries(SIGNALS).map(([key, [, , , label]]) => <option key={key} value={key}>{label}</option>)}
          {marketPreview && <optgroup label="股民梗触发规则">
            {Object.entries(MARKET_PREVIEWS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            {previewSkin.actions.garden_index_gap && <option value={INDEX_GAP_PREVIEW}>上证上涨，持仓走弱</option>}
          </optgroup>}
        </select></label>
        <details className="text-sm"><summary>信号与动作对照</summary>
          <ul className="mt-2 max-h-64 space-y-1 overflow-auto text-xs">{Object.entries(SIGNALS).map(([key, [slot, , , label]]) =>
            <li key={key} title={key}>{label} → {POSE_LABELS[slot]}</li>)}</ul>
        </details>
        </> : <p className="text-sm text-secondary">{installed.isPending ? '正在加载预览…' : '可导入皮肤或制作动作素材进行预览。'}</p>}
      </section>
      <section className="space-y-4 rounded-card border border-border bg-surface p-4 md:col-start-1 md:row-start-1">
        <div className="space-y-2">
          <h2 className="font-semibold">动作素材</h2>
          <div className="flex flex-wrap gap-2">
            <button className={BUTTON} onClick={() => download(new Blob([GRID], { type: 'image/svg+xml' }), 'pet-grid-256.svg')}>下载 256 px 网格</button>
            <button className={BUTTON} onClick={() => void work(async () => { await navigator.clipboard.writeText(PROMPT); setMessage('已复制提示词') })}>复制生图提示词</button>
          </div>
          <p className="text-xs text-secondary">使用透明 PNG，脚底对齐网格底线。角色图保留留白，文字和光环由工作台渲染。</p>
          <fieldset className="flex flex-wrap gap-2 text-xs"><legend>准备的动作</legend>
            {PET_ACTIONS.map((slot, index) => <label key={slot} className="whitespace-nowrap">
              <input type="checkbox" checked={slots.includes(slot)} disabled={index < CORE_ACTIONS.length}
                onChange={event => setSlots(current => PET_ACTIONS.filter(key => (key === slot ? event.target.checked : current.includes(key))))} /> {POSE_LABELS[slot]}
            </label>)}
          </fieldset>
        </div>
        <div className="grid gap-2 sm:grid-cols-2">
          <label>皮肤名称 <input className={INPUT} value={name} maxLength={40} onChange={e => setName(e.target.value)} /></label>
          <label>皮肤标识 <input className={INPUT} value={id} maxLength={40} placeholder="例如 my-panda" onChange={e => setId(e.target.value)} /></label>
          <label>渲染方式 <select className={INPUT} value={mode} onChange={e => setMode(e.target.value as PetManifest['render_mode'])}>
            <option value="sticker_rig">单帧贴图</option><option value="spritesheet">序列帧图集</option>
          </select></label>
        </div>
        {mode === 'sticker_rig' ? <div className="grid gap-2 sm:grid-cols-2">
          {slots.map(slot => <label key={slot} className="text-xs">{POSE_LABELS[slot]}
            <input type="file" accept="image/png" className="block max-w-full" onChange={e => setStickers(previous => ({ ...previous, [slot]: e.target.files?.[0] }))} />
          </label>)}
        </div> : <div className="space-y-2 text-sm">
          <label>图集 PNG <input type="file" accept="image/png" onChange={e => setAtlas(e.target.files?.[0])} /></label>
          <div className="flex flex-wrap gap-2">
            {([['行数', rows, setRows], ['列数', cols, setCols], ['每动作帧数', frames, setFrames]] as const).map(([label, value, change]) =>
              <label key={label}>{label} <input className={`${INPUT} w-16`} type="number" min={1} max={label === '每动作帧数' ? 64 : 32} value={value} onChange={e => change(Number(e.target.value))} /></label>)}
          </div>
          <p className="text-xs text-secondary">从左到右、从上到下排列。动作顺序为 {slots.map(slot => POSE_LABELS[slot]).join('、')}。</p>
        </div>}
        <div className="flex flex-wrap gap-2 text-sm">
          <label>去底 <select className={INPUT} value={background} onChange={e => setBackground(e.target.value as typeof background)}>
            <option value="keep">保留原图</option><option value="white">去近白底</option><option value="green">去纯绿底</option>
          </select></label>
          {([['水平偏移', offsetX, setOffsetX], ['垂直偏移', offsetY, setOffsetY]] as const).map(([label, value, change]) =>
            <label key={label}>{label} <input className={`${INPUT} w-16`} type="number" min={-128} max={128} value={value}
              onChange={e => change(Math.max(-128, Math.min(128, Number(e.target.value))))} /></label>)}
        </div>
        <div className="flex flex-wrap gap-2">
          <button className={BUTTON} disabled={busy} onClick={() => void work(async () => { await prepare(); setMessage('贴图及网格已通过校验') })}>试穿</button>
          <button className={BUTTON} disabled={busy} onClick={() => void work(async () => { const next = await prepare(); const zip = await makePetZip(next.manifest, next.images); download(zip, zip.name) })}>导出 ZIP</button>
          <button className={BUTTON} disabled={busy} onClick={() => void work(async () => { const next = await prepare(); await install(await makePetZip(next.manifest, next.images)) })}>安装到本机</button>
        </div>
      </section>
    </div>
  </main>
}
