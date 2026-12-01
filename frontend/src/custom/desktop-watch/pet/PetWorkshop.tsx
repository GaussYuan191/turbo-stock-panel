import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { DEFAULT_PET_SETTINGS, DESKTOP_WATCH_EVENT, useDesktopBridge } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { WatchPet } from '../WatchPet'
import { CORE_ACTIONS, PET_ACTIONS, type PetActionSlot, type PetDecision, type PetManifest } from './contracts'
import { IDLE } from './petStateMachine'
import { OWL, PetRenderer } from './PetRenderer'
import { installPet, petAsset, petSkinsQuery, uninstallPet, type PetSkin } from './petApi'
import { makeAvatar, makePetZip, prepareImage } from './workshopFiles'

const BUTTON = 'rounded-btn border border-border bg-elevated px-3 py-1.5 text-sm hover:border-accent disabled:opacity-50'
const INPUT = 'rounded-btn border border-border bg-base px-2 py-1 text-sm'
const GRID = '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256"><rect width="256" height="256" fill="#fff"/><rect x="31" y="31" width="194" height="194" fill="none" stroke="#5574bd" stroke-dasharray="5 4"/><path d="M0 128H256M128 0V256" stroke="#a7a9bc"/><path d="M0 235H256" stroke="#ca5263"/></svg>'
const PROMPT = '为同一个原创 Q 版角色制作连续动作帧。所有帧统一正面或微侧视角、比例、配色和描边。每帧 256×256，脚底对齐 y=235，四周留约 12% 安全边距，背景透明或纯绿。依次画平静、上涨开心、下跌沮丧、警觉、睡眠。只画角色，文字、数字、光环由程序叠加。'
const POSE_LABELS: Record<PetActionSlot, string> = {
  idle: '待机', bullish: '偏强', bearish: '偏弱', alert: '告警', sleep: '休市', rocket: '冲高', panic: '预警',
  busy: '忙碌', study: '研习', poke: '摸头', drag: '拖动', cheer: '庆祝', tea: '午休', think: '思考',
}
const SIGNALS: Record<string, [PetActionSlot, PetDecision['overlay']['halo'], PetDecision['overlay']['badge'], string]> = {
  'quote.limit_up': ['rocket', 'bull', 'flame', '自选标的大涨'],
  'quote.surge': ['bullish', 'bull', 'none', '自选涨幅超过阈值'],
  'quote.flat': ['idle', 'none', 'none', '自选窄幅震荡'],
  'quote.plunge': ['bearish', 'bear', 'ice', '自选跌幅超过阈值'],
  'quote.limit_down': ['panic', 'warn', 'ice', '自选标的大跌'],
  'quote.stale': ['think', 'calm', 'wifi_off', '行情延迟或断线'],
  'alert.strategy_entry': ['alert', 'gold', 'alert_dot', '策略新入选'],
  'alert.strategy_drop': ['bearish', 'warn', 'alert_dot', '策略移出'],
  'alert.price_hit': ['alert', 'warn', 'alert_dot', '到价提醒'],
  'alert.signal_hit': ['alert', 'bull', 'alert_dot', '信号触发'],
  'alert.market_limit': ['rocket', 'bull', 'flame', '封板异动'],
  'alert.broken_limit': ['panic', 'warn', 'alert_dot', '炸板提醒'],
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
  'review.done': ['cheer', 'gold', 'book', '复盘报告就绪'],
  'training.round_done': ['cheer', 'gold', 'none', '完成训练'],
  'research.journal_logged': ['study', 'calm', 'book', '记录研究台账'],
  'session.pre_auction': ['busy', 'calm', 'clock', '集合竞价'],
  'session.lunch_break': ['tea', 'calm', 'zzz', '午间休市'],
  'session.closed': ['sleep', 'none', 'zzz', '已休市'],
  'ui.drag': ['drag', 'none', 'none', '拖动桌宠'],
  'ui.poke': ['poke', 'gold', 'none', '双击摸头'],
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
  const skins: PetSkin[] = [OWL, ...(installed.data?.items ?? [])]
  const [activeSkin, setActiveSkin] = useState<string>()
  const skinRequest = useRef(0)
  const [previewSkin, setPreviewSkin] = useState<PetManifest>(OWL)
  const [decision, setDecision] = useState<PetDecision>(IDLE)
  const [signal, setSignal] = useState('')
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
    if (!/^[a-z][a-z0-9_-]{0,39}$/.test(id) || skins.some(skin => skin.id === id && (skin === OWL || skin.builtin)) || !name.trim()) {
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
        loop: !['alert', 'rocket', 'panic', 'cheer', 'poke'].includes(slot),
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

  function preview(skin: PetManifest) {
    setPreviewSkin(skin)
    setSignal('')
    setDecision(IDLE)
  }

  function simulate(id: string) {
    setSignal(id)
    if (!id) { setDecision(IDLE); return }
    const [slot, halo, badge, title] = SIGNALS[id]
    setDecision({ slot, overlay: { halo, badge }, bubble: { title, body: '工坊试播', level: 'info', ttlMs: 7500 } })
  }

  return <main className="mx-auto max-w-5xl space-y-5 p-4 text-foreground sm:p-6">
    <header><h1 className="text-xl font-semibold">桌宠工坊</h1><p className="mt-1 text-sm text-secondary">制作、试穿并安装 Windows 盯盘桌宠皮肤。</p></header>
    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-labelledby="desktop-pet-selection">
      <h2 id="desktop-pet-selection" className="font-semibold">切换桌宠</h2>
      {!bridge?.desktop_set_pet_skin && <p className="text-sm text-secondary">可在这里试穿。在 Windows 客户端中可以切换桌面角色。</p>}
      {installed.isPending && <p className="text-sm text-secondary">正在加载桌宠…</p>}
      {installed.isError && <p className="text-sm text-danger">皮肤列表加载失败 <button className={BUTTON} onClick={() => void installed.refetch()}>重试</button></p>}
      <ul className="grid gap-2 sm:grid-cols-2">{skins.map(skin => {
        const builtin = skin === OWL || skin.builtin
        const selected = activeSkin === skin.id
        return <li key={skin.id} className={`flex items-center gap-3 rounded-card border p-2 text-sm ${selected ? 'border-accent' : 'border-border'}`}>
          {builtin && <div className="relative h-16 w-16 shrink-0 rounded-btn bg-elevated">
            <PetRenderer slot="idle" active={false} manifest={skin} asset={skin === OWL ? undefined : filename => petAsset(skin.id, filename)} />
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
          await uninstallPet(remove.id); setRemove(undefined); preview(OWL)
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
      <section className="space-y-4 rounded-card border border-border bg-surface p-4">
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
          <label>皮肤标识 <input className={INPUT} value={id} maxLength={40} placeholder="例如 my-owl" onChange={e => setId(e.target.value)} /></label>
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
      <section className="space-y-3 rounded-card border border-border bg-surface p-4">
        <h2 className="font-semibold">动作试穿 · {previewSkin.name}</h2>
        <label className="text-sm">背景 <select className={INPUT} value={previewBackground} onChange={e => setPreviewBackground(e.target.value)}>
          <option value="wall">桌面预览</option><option value="light">纯白</option><option value="dark">深灰</option>
        </select></label>
        <div className="flex h-56 items-center justify-center rounded-card"
          style={{ background: previewBackground === 'wall' ? 'linear-gradient(130deg, #172d35, #436d6b 52%, #e3a97a)' : previewBackground === 'light' ? '#fff' : '#303038' }}>
          <div className="h-48 w-44"><WatchPet active composited decision={decision} manifest={previewSkin}
            asset={previewSkin === artifact?.manifest ? filename => urls[filename] ?? '' : previewSkin.id !== OWL.id ? filename => petAsset(previewSkin.id, filename) : undefined}
            scale={DEFAULT_PET_SETTINGS.pet_scale} onExpand={() => simulate('')} onNotice={() => simulate('')} /></div>
        </div>
        <label className="block text-sm">模拟信号 <select className={`${INPUT} mt-1 block w-full`} value={signal}
          onChange={e => simulate(e.target.value)}>
          <option value="">待机</option>{Object.entries(SIGNALS).map(([key, [, , , label]]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <details className="text-sm"><summary>信号与动作对照</summary>
          <ul className="mt-2 max-h-64 space-y-1 overflow-auto text-xs">{Object.entries(SIGNALS).map(([key, [slot, , , label]]) =>
            <li key={key} title={key}>{label} → {POSE_LABELS[slot]}</li>)}</ul>
        </details>
      </section>
    </div>
  </main>
}
