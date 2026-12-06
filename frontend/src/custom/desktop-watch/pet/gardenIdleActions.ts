import { useEffect, useRef } from 'react'
import { GARDEN_IDLE_ACTIONS, type GardenIdleAction, type PetActionSlot, type PetManifest, type PetSignal } from './contracts'
import { PET_PRIORITY, type gardenSession } from './marketSession'
import { IDLE } from './petStateMachine'

export const GARDEN_IDLE_LABELS: Record<GardenIdleAction, string> = {
  garden_light: '站在光里',
  garden_generator: 'AI 的尽头是电力',
  garden_hats: '老登股、小登股',
  garden_index_gap: '赚了指数不赚钱',
  garden_shorts: '一条裤子轮着穿',
  garden_receipt: '英伟达赚钱，A 股买单',
  garden_chip_pot: '万芯国际',
  garden_fortune: '玄学炒股',
  garden_family: '最对不起的是家人',
  garden_robot: '机器人上春晚',
  garden_flower: '扶一扶头花',
  garden_water: '给幼苗浇水',
  garden_tea: '喝杯竹叶茶',
  garden_leaf: '鼻尖接叶子',
  garden_clean: '擦一擦行情屏',
  garden_nap: '抱叶枕打盹',
}

export const GARDEN_IDLE_HINTS: Record<GardenIdleAction, string> = {
  garden_light: '盘中平静时偶尔自动播放',
  garden_generator: '盘中平静时偶尔自动播放',
  garden_hats: '盘中平静时偶尔自动播放',
  garden_index_gap: '自选组模式开启全市场异动时，盘中上证涨至少 0.3%、持仓当日收益率跌至少 0.3% 后播放',
  garden_shorts: '盘中平静时偶尔自动播放',
  garden_receipt: '手动播放',
  garden_chip_pot: '盘中平静时偶尔自动播放',
  garden_fortune: '手动播放',
  garden_family: '手动播放',
  garden_robot: '午休或休市时偶尔自动播放',
  garden_flower: '盘中平静或午休时自动轮播',
  garden_water: '午休或休市时自动轮播',
  garden_tea: '午休或休市时自动轮播',
  garden_leaf: '盘中平静或休市时自动轮播',
  garden_clean: '盘中平静时自动轮播',
  garden_nap: '午休或休市时自动轮播',
}

type Phase = ReturnType<typeof gardenSession>
const DAY_ROUTINES = ['garden_flower', 'garden_leaf', 'garden_clean'] as const
const DAY_MEMES = ['garden_light', 'garden_generator', 'garden_hats', 'garden_shorts', 'garden_chip_pot'] as const
const LUNCH_ROUTINES = ['garden_flower', 'garden_water', 'garden_tea', 'garden_nap'] as const
const REST_ROUTINES = ['garden_water', 'garden_tea', 'garden_leaf', 'garden_nap'] as const
const REST_MEMES = ['garden_robot'] as const

export function gardenIdleChoices(phase: Phase, baseline: PetActionSlot) {
  if (phase === 'continuous' && baseline === 'idle') return { routines: DAY_ROUTINES, memes: DAY_MEMES }
  if (phase === 'lunch') return { routines: LUNCH_ROUTINES, memes: REST_MEMES }
  if (phase === 'closed') return { routines: REST_ROUTINES, memes: REST_MEMES }
}

export function gardenIdleSignal(action: GardenIdleAction, now: number, manual = false): PetSignal {
  return {
    id: `garden.${manual ? 'manual' : 'idle'}:${action}`,
    category: manual ? 'ui' : 'session',
    priority: manual ? PET_PRIORITY.manual : PET_PRIORITY.ambient - 1,
    cooldownMs: 0,
    ts: now,
    decision: { ...IDLE, sequence: [action] },
  }
}

export function hasGardenIdleAction(manifest: PetManifest | undefined, slot: string): slot is GardenIdleAction {
  return GARDEN_IDLE_ACTIONS.some(action => action === slot && manifest?.actions[action])
}

export function useGardenIdleActions(enabled: boolean, phase: Phase, baseline: PetActionSlot,
  manifest: PetManifest | undefined, emit: (signal: PetSignal) => boolean) {
  const last = useRef<GardenIdleAction>()
  useEffect(() => {
    if (!enabled || !manifest) return
    const choices = gardenIdleChoices(phase, baseline)
    if (!choices) return
    const routines = choices.routines.filter(action => manifest.actions[action])
    const memes = choices.memes.filter(action => manifest.actions[action])
    if (!routines.length && !memes.length) return
    let timer: number
    const schedule = () => {
      const delay = phase === 'closed' ? 45_000 + Math.random() * 45_000 : 20_000 + Math.random() * 25_000
      timer = window.setTimeout(() => {
        const pool = !routines.length || (memes.length && Math.random() < 0.2) ? memes : routines
        const candidates = pool.filter(action => action !== last.current)
        const action = candidates[Math.floor(Math.random() * candidates.length)]
        if (action && emit(gardenIdleSignal(action, Date.now()))) last.current = action
        schedule()
      }, delay)
    }
    schedule()
    return () => window.clearTimeout(timer)
  }, [enabled, phase, baseline, manifest, emit])
}
