import { useEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, RotateCcw, Upload } from 'lucide-react'
import { DEFAULT_PET_SETTINGS, DESKTOP_WATCH_EVENT, useDesktopBridge } from '@/lib/desktopWatchBridge'
import { GARDEN_REACTIONS, GARDEN_REACTION_SLOTS, isGardenReaction, type GardenReaction } from '@/lib/desktopPetReactions'
import { QK } from '@/lib/queryKeys'
import { WatchPet } from '../WatchPet'
import { CORE_ACTIONS, GARDEN_IDLE_ACTIONS, MEME_ACTIONS, PET_ACTIONS, type PetActionSlot, type PetManifest } from './contracts'
import { GARDEN_IDLE_LABELS } from './gardenIdleActions'
import { gardenReaction } from './gardenReactions'
import { GARDEN_ROUTINE_GROUP, MEME_GROUPS, MEME_LABELS, characterActionLabel, routineGroupLabel } from './memes'
import { PetRenderer } from './PetRenderer'
import { installPet, petAsset, petSkinsQuery, uninstallPet } from './petApi'
import { IDLE } from './petStateMachine'
import { updateWebPetState, useWebPetState } from './webPetStore'

const BUTTON = 'inline-flex items-center justify-center gap-1.5 rounded-btn border border-border bg-elevated px-3 py-1.5 text-sm hover:border-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50'
const INPUT = 'rounded-btn border border-border bg-base px-2 py-1.5 text-sm'
const POSE_LABELS: Record<Exclude<PetActionSlot, GardenReaction>, string> = {
  idle: '待机', bullish: '偏强', bearish: '偏弱', alert: '告警', sleep: '休市', rocket: '冲高', panic: '预警',
  busy: '忙碌', study: '研习', poke: '摸头', drag: '拖动', cheer: '庆祝', tea: '午休', think: '思考',
  opening_watch: '等待开盘', broken_board: '炸板反应',
  ...MEME_LABELS,
  ...GARDEN_IDLE_LABELS,
}
const FEATURED = '常用'
const THEMED_ACTIONS = new Set<PetActionSlot>([...MEME_ACTIONS, ...GARDEN_IDLE_ACTIONS, ...GARDEN_REACTION_SLOTS])
const ACTION_GROUPS: readonly { label: string; slots: readonly PetActionSlot[] }[] = [
  { label: FEATURED, slots: ['idle', 'garden_tea', 'noodles', ...CORE_ACTIONS.slice(1), 'poke'] },
  { label: '全部', slots: PET_ACTIONS },
  { label: '行情表情', slots: GARDEN_REACTION_SLOTS },
  { label: '基础动作', slots: PET_ACTIONS.filter(slot => !THEMED_ACTIONS.has(slot)) },
  ...MEME_GROUPS,
]
const PREVIEW_BACKGROUNDS = {
  wall: 'radial-gradient(ellipse at 50% 85%, #507d76 0%, #294653 52%, #182b35 100%)',
  light: '#f5f5f2',
  dark: '#25252d',
}

export function PetWorkshop() {
  const qc = useQueryClient()
  const bridge = useDesktopBridge()
  const installed = useQuery(petSkinsQuery)
  const webPet = useWebPetState()
  const skins = installed.data?.items ?? []
  const defaultSkin = skins.find(skin => skin.id === DEFAULT_PET_SETTINGS.pet_id) ?? skins[0]
  const [activeSkin, setActiveSkin] = useState<string>()
  const skinRequest = useRef(0)
  const [previewSelection, setPreviewSelection] = useState<PetManifest>()
  const previewSkin = previewSelection ?? skins.find(skin => skin.id === activeSkin) ?? defaultSkin
  const [selectedAction, setSelectedAction] = useState<PetActionSlot>('idle')
  const [replay, setReplay] = useState(0)
  const [actionGroup, setActionGroup] = useState(FEATURED)
  const [previewBackground, setPreviewBackground] = useState<keyof typeof PREVIEW_BACKGROUNDS>('wall')
  const [enlarged, setEnlarged] = useState(true)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [remove, setRemove] = useState<PetManifest>()

  const playing = previewSkin?.actions[selectedAction] ? selectedAction : 'idle'
  const previewLabel = (slot: PetActionSlot) => isGardenReaction(slot) ? GARDEN_REACTIONS[slot].label
    : characterActionLabel(previewSkin?.id, slot) ?? POSE_LABELS[slot]
  const reaction = gardenReaction(previewSkin, playing)
  const hasReactions = GARDEN_REACTION_SLOTS.some(slot => gardenReaction(previewSkin, slot))
  const availableGroups = ACTION_GROUPS.map(({ label, slots }) => ({
    label, slots: slots.filter(slot => previewSkin?.actions[slot]),
  })).filter(({ slots }) => slots.length > 0)
  const visibleGroup = availableGroups.find(({ label }) => label === actionGroup) ?? availableGroups[0]
  const previewAsset = (filename: string) => previewSkin ? petAsset(previewSkin.id, filename) : ''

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

  async function work(task: () => Promise<void>) {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      await task()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '操作失败')
    } finally {
      setBusy(false)
    }
  }

  function playAction(slot: PetActionSlot) {
    setSelectedAction(slot)
    setReplay(previous => previous + 1)
  }

  function preview(skin?: PetManifest) {
    setPreviewSelection(skin)
    setActionGroup(FEATURED)
    playAction('idle')
  }

  async function activate(skin: PetManifest) {
    if (!bridge?.desktop_set_pet_skin || !await bridge.desktop_set_pet_skin(skin.id)) {
      throw new Error('桌面窗口暂时无法切换皮肤')
    }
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

  return <main className="mx-auto w-full max-w-6xl space-y-4 p-4 text-foreground sm:p-6">
    <h1 className="border-b border-border/60 pb-3 text-xl font-semibold tracking-tight text-foreground">桌宠工坊</h1>

    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-labelledby="desktop-pet-selection">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="desktop-pet-selection" className="font-semibold">切换桌宠</h2>
        <label className={`${BUTTON} relative cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-accent ${busy ? 'cursor-wait opacity-50' : ''}`}>
          <Upload size={15} aria-hidden="true" /> 导入桌宠 ZIP
          <input className="sr-only" type="file" accept=".zip" disabled={busy} onChange={event => {
            const file = event.currentTarget.files?.[0]
            event.currentTarget.value = ''
            if (file) void work(() => install(file))
          }} />
        </label>
      </div>
      {!bridge?.desktop_set_pet_skin && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-secondary">
          <span>在网页试穿并可直接设为网页右下角量化桌宠（在 Windows / macOS 客户端可同步应用到桌面）。</span>
          <button
            type="button"
            className={BUTTON}
            onClick={() => updateWebPetState({ enabled: true, globalResident: !webPet.globalResident })}
          >
            {webPet.globalResident ? '关闭全站网页桌宠' : '开启全站网页桌宠'}
          </button>
        </div>
      )}
      {installed.isPending && <p role="status" className="text-sm text-secondary">正在加载桌宠…</p>}
      {installed.isError && <p role="alert" className="flex flex-wrap items-center gap-2 text-sm text-danger">
        皮肤列表加载失败 <button type="button" className={BUTTON} onClick={() => void installed.refetch()}>重试</button>
      </p>}
      {installed.isSuccess && skins.length === 0 && <p className="text-sm text-secondary">请导入桌宠 ZIP 以开始预览。</p>}
      {skins.length > 0 && <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">{skins.map(skin => {
        const isActive = activeSkin === skin.id
        const isPreviewed = previewSkin?.id === skin.id
        return <li key={skin.id} className={`min-w-0 rounded-card border p-2.5 ${isPreviewed ? 'border-accent bg-accent/5' : 'border-border'}`}>
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="relative h-14 w-14 shrink-0 rounded-btn bg-elevated">
              <PetRenderer slot="idle" active={false} manifest={skin} asset={filename => petAsset(skin.id, filename)} hideCaption />
            </div>
            <div className="min-w-0">
              <div className="break-words text-sm font-medium">{skin.name}</div>
              <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-secondary">
                {skin.builtin && <span>内置</span>}
                {isPreviewed && <span className="text-accent">预览中</span>}
                {isActive && <span className="text-foreground">使用中</span>}
              </div>
            </div>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            <button type="button" className={BUTTON} aria-label={`试穿${skin.name}`} aria-pressed={isPreviewed} onClick={() => preview(skin)}>试穿</button>
            {bridge?.desktop_set_pet_skin ? (
              <button type="button" className={BUTTON} disabled={busy}
                aria-label={`${isActive ? '显示' : '应用到桌面：'}${skin.name}`}
                onClick={() => void work(() => activate(skin))}>{isActive ? '显示桌宠' : '应用到桌面'}</button>
            ) : (
              <button
                type="button"
                className={BUTTON}
                disabled={busy}
                onClick={() => {
                  updateWebPetState({ skinId: skin.id, enabled: true })
                  preview(skin)
                  setMessage(`已设为网页桌宠：${skin.name}`)
                }}
              >
                {webPet.skinId === skin.id ? '网页使用中' : '设为网页桌宠'}
              </button>
            )}
            {!skin.builtin && <button type="button" className={BUTTON} disabled={busy} onClick={() => setRemove(skin)}>卸载</button>}
          </div>
        </li>
      })}</ul>}
      {remove && <div className="flex flex-wrap items-center gap-2 text-sm" role="alert">
        <span>卸载「{remove.name}」？</span>
        <button type="button" className={BUTTON} disabled={busy} onClick={() => void work(async () => {
          await uninstallPet(remove.id)
          setRemove(undefined)
          if (previewSkin?.id === remove.id) preview()
          if (activeSkin === remove.id) setActiveSkin(undefined)
          await qc.invalidateQueries({ queryKey: QK.desktopPets })
          setMessage('皮肤已卸载')
        })}>确认卸载</button>
        <button type="button" className={BUTTON} disabled={busy} onClick={() => setRemove(undefined)}>取消</button>
      </div>}
      {busy && <p role="status" className="text-sm text-secondary">正在处理…</p>}
      {message && <p role="status" className="text-sm text-secondary">{message}</p>}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </section>

    <section className="space-y-3 rounded-card border border-border bg-surface p-4" aria-labelledby="desktop-pet-preview">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="desktop-pet-preview" className="font-semibold">动作预览{previewSkin && ` · ${previewSkin.name}`}</h2>
        {previewSkin && <div className="flex flex-wrap items-center gap-2">
          <select aria-label="预览背景" className={INPUT} value={previewBackground}
            onChange={event => setPreviewBackground(event.target.value as keyof typeof PREVIEW_BACKGROUNDS)}>
            <option value="wall">桌面背景</option><option value="light">浅色背景</option><option value="dark">深色背景</option>
          </select>
          <select aria-label="预览大小" className={INPUT} value={enlarged ? 'large' : 'actual'}
            onChange={event => setEnlarged(event.target.value === 'large')}>
            <option value="large">放大查看</option><option value="actual">桌面默认大小</option>
          </select>
        </div>}
      </div>
      {previewSkin ? <>
        <div className={`flex items-end justify-center overflow-hidden rounded-card border border-border pb-2 ${hasReactions ? 'h-64' : 'h-56 sm:h-64'}`}
          style={{ background: PREVIEW_BACKGROUNDS[previewBackground] }}>
          <div className="h-full w-72 max-w-full">
            <WatchPet active composited decision={{ ...IDLE, slot: playing, bubble: reaction
              ? { title: reaction.line, body: '', level: 'info', ttlMs: 4500 } : undefined }} manifest={previewSkin}
              previewReplay={replay} asset={previewAsset}
              scale={DEFAULT_PET_SETTINGS.pet_scale * (enlarged ? 1.4 : 1)}
              onExpand={() => playAction('idle')}
              onPoke={() => previewSkin.actions.poke && playAction('poke')}
              onNotice={() => playAction('idle')} />
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-sm text-secondary">当前动作 <strong className="ml-1 font-medium text-foreground">{previewLabel(playing)}</strong></p>
          <button type="button" className={BUTTON} onClick={() => playAction(playing)}><RotateCcw size={14} aria-hidden="true" /> 重播</button>
        </div>
        {visibleGroup && <>
          <div className="flex flex-wrap gap-1.5 border-t border-border pt-3" role="group" aria-label="动作分类">
            {availableGroups.map(({ label }) => <button key={label} type="button"
              className={`${BUTTON} aria-pressed:border-accent aria-pressed:text-accent`}
              aria-pressed={label === visibleGroup.label} onClick={() => setActionGroup(label)}>
              {label === GARDEN_ROUTINE_GROUP ? routineGroupLabel(previewSkin.id) : label}
            </button>)}
          </div>
          <ul className="grid grid-cols-2 gap-2 sm:grid-cols-4 md:grid-cols-5 xl:grid-cols-8" aria-label="桌宠动作">
            {visibleGroup.slots.map(slot => <li key={slot} className="min-w-0">
              <button type="button" aria-pressed={playing === slot}
                className="relative flex h-full w-full flex-col items-center gap-1 rounded-btn border border-border bg-elevated px-2 pb-2 pt-1.5 text-center text-xs hover:border-accent focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent aria-pressed:border-accent aria-pressed:text-accent"
                onClick={() => playAction(slot)}>
                <Play size={13} aria-hidden="true" className="absolute right-1.5 top-1.5" />
                <span className="relative block h-14 w-14">
                  <PetRenderer slot={slot} active={false} manifest={previewSkin} asset={previewAsset} hideCaption />
                </span>
                <span className="break-words">{previewLabel(slot)}</span>
              </button>
            </li>)}
          </ul>
        </>}
      </> : <p className="text-sm text-secondary">{installed.isPending ? '正在加载预览…' : '选择或导入桌宠后可预览动作。'}</p>}
    </section>
  </main>
}
