// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { DESKTOP_WATCH_EVENT } from '@/lib/desktopWatchBridge'
import { GARDEN_REACTIONS, GARDEN_REACTION_SLOTS } from '@/lib/desktopPetReactions'
import { QK } from '@/lib/queryKeys'
import { PetWorkshop } from './PetWorkshop'
import { CORE_ACTIONS, GARDEN_ROUTINE_ACTIONS, GARDEN_STOCK_ACTIONS, MEME_ACTIONS, type PetManifest } from './contracts'
import { GARDEN_IDLE_LABELS } from './gardenIdleActions'
import { characterActionLabel } from './memes'

it('browses and replays available actions, imports ZIPs, and applies a desktop pet separately', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const action = { sheet: 'sprite.png', start: 0, frames: 1, fps: 1, loop: true }
  const yak = { format: 'tick-desktop-pet', version: 1, render_mode: 'sticker_rig',
    sheets: { 'sprite.png': { rows: 1, cols: 1 } }, fallback: {},
    actions: Object.fromEntries(CORE_ACTIONS.map(slot => [slot, action])),
    builtin: true, id: 'tsp-bronze-yak', name: '青铜小牦牛' } satisfies PetManifest & { builtin: boolean }
  const yakWithMemes = { ...yak, actions: { ...yak.actions, opening_watch: action, broken_board: action,
    ...Object.fromEntries([...MEME_ACTIONS, ...GARDEN_ROUTINE_ACTIONS, ...GARDEN_STOCK_ACTIONS].map(slot => [slot, action])) } }
  const tiger = { ...yakWithMemes, id: 'tsp-zhenpan-tiger', name: '镇盘虎' }
  const bow = { ...yakWithMemes, id: 'tsp-bow-panda', name: '蝴蝶结熊猫' }
  const garden = { ...yak, id: 'tsp-garden-panda', name: '花园熊猫',
    actions: { ...yak.actions, ...Object.fromEntries([...MEME_ACTIONS, ...GARDEN_ROUTINE_ACTIONS, ...GARDEN_STOCK_ACTIONS, ...GARDEN_REACTION_SLOTS]
      .map(slot => [slot, action])) } }
  const originalSkins = [yakWithMemes, tiger, bow, garden]
  const imported = { ...yak, id: 'imported-pet', name: '新桌宠', builtin: false }
  let active = garden.id
  const switchSkin = vi.fn(async (id: string) => { active = id; return true }).mockResolvedValueOnce(false)
  vi.stubGlobal('pywebview', { api: {
    desktop_open_watch: async () => true,
    desktop_get_pet_skin: async () => active,
    desktop_set_pet_skin: switchSkin,
  } })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const client = new QueryClient()
  client.setQueryData(QK.desktopPets, { items: originalSkins })
  const button = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!
  const namedButton = (label: string) => [...host.querySelectorAll('button')].find(item => item.textContent?.trim() === label)!
  const stage = () => host.querySelector('.watch-pet [data-pose]')
  const fetchSkin = vi.fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ detail: 'ZIP 格式不正确' }, { status: 400 }))
    .mockResolvedValueOnce(Response.json(imported))
    .mockImplementation(async () => Response.json({ items: [...originalSkins, imported] }))
  vi.stubGlobal('fetch', fetchSkin)
  try {
    await act(async () => root.render(<QueryClientProvider client={client}><PetWorkshop /></QueryClientProvider>))
    expect(button('显示花园熊猫')).not.toBeNull()
    expect(host.textContent).not.toMatch(/动作素材|制作皮肤|模拟信号|信号与动作对照/)
    expect(host.querySelectorAll('input')).toHaveLength(1)
    const zip = host.querySelector<HTMLInputElement>('input[type="file"][accept=".zip"]')!
    expect(zip).not.toBeNull()
    act(() => button(`试穿${yak.name}`).click())
    expect(host.textContent).not.toContain('卸载')
    expect(stage()?.getAttribute('data-pose')).toBe('idle')
    expect(button(`试穿${yak.name}`).getAttribute('aria-pressed')).toBe('true')
    const bearish = namedButton('偏弱')
    act(() => bearish.click())
    const sprite = stage()
    expect(sprite?.getAttribute('data-pose')).toBe('bearish')
    expect(bearish.getAttribute('aria-pressed')).toBe('true')
    act(() => namedButton('重播').click())
    expect(stage()).not.toBe(sprite)
    expect(stage()?.getAttribute('data-pose')).toBe('bearish')

    act(() => button('试穿花园熊猫').click())
    expect(stage()?.getAttribute('data-pose')).toBe('idle')
    for (const [slot, label] of [['garden_tea', GARDEN_IDLE_LABELS.garden_tea], ['noodles', '关灯吃面']] as const) {
      act(() => namedButton(label).click())
      expect(stage()?.getAttribute('data-pose')).toBe(slot)
    }
    act(() => namedButton('全部').click())
    expect(host.querySelectorAll('ul[aria-label="桌宠动作"] button')).toHaveLength(Object.keys(garden.actions).length)
    act(() => namedButton('行情表情').click())
    for (const slot of GARDEN_REACTION_SLOTS) {
      act(() => namedButton(GARDEN_REACTIONS[slot].label).click())
      expect(stage()?.getAttribute('data-pose')).toBe(slot)
      expect(host.querySelector('.watch-pet-notice')?.textContent).toContain(GARDEN_REACTIONS[slot].line)
    }
    act(() => namedButton('盯盘百态').click())
    act(() => namedButton('拍断大腿').click())
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('卖飞了！Sold too early!')
    for (const [label, slots] of [['花园日常', GARDEN_ROUTINE_ACTIONS], ['2026 A 股梗', GARDEN_STOCK_ACTIONS]] as const) {
      act(() => namedButton(label).click())
      for (const slot of slots) {
        act(() => namedButton(GARDEN_IDLE_LABELS[slot]).click())
        expect(host.querySelector(`.watch-pet [data-pose="${slot}"]`)).not.toBeNull()
      }
    }
    for (const skin of [tiger, bow, yakWithMemes]) {
      act(() => button(`试穿${skin.name}`).click())
      expect(namedButton('行情表情')).toBeUndefined()
      act(() => namedButton('关灯吃面').click())
      expect(stage()?.getAttribute('data-pose')).toBe('noodles')
      expect(host.querySelector('.watch-pet-caption')?.textContent).toContain('收盘亏了……')
      for (const [label, slots] of [['日常待机', GARDEN_ROUTINE_ACTIONS], ['2026 A 股梗', GARDEN_STOCK_ACTIONS]] as const) {
        act(() => namedButton(label).click())
        for (const slot of slots) {
          act(() => namedButton(characterActionLabel(skin.id, slot) ?? GARDEN_IDLE_LABELS[slot]).click())
          expect(host.querySelector(`.watch-pet [data-pose="${slot}"]`)).not.toBeNull()
        }
      }
    }

    act(() => button(`试穿${yak.name}`).click())
    expect(namedButton('花园日常')).toBeUndefined()
    expect(host.textContent).toContain(`动作预览 · ${yak.name}`)
    expect(stage()?.getAttribute('data-pose')).toBe('idle')
    expect(switchSkin).not.toHaveBeenCalled()

    await act(async () => button(`应用到桌面：${yak.name}`).click())
    expect(host.querySelector('[role="alert"]')?.textContent).toContain('无法切换')
    expect(button('显示花园熊猫')).not.toBeNull()

    await act(async () => button(`应用到桌面：${yak.name}`).click())
    expect(switchSkin).toHaveBeenLastCalledWith(yak.id)
    expect(button(`显示${yak.name}`)).not.toBeNull()
    active = garden.id
    await act(async () => window.dispatchEvent(new Event(DESKTOP_WATCH_EVENT)))
    expect(button('显示花园熊猫')).not.toBeNull()

    const file = new File(['zip contents'], 'pet.zip', { type: 'application/zip' })
    Object.defineProperty(zip, 'files', { value: [file] })
    await act(async () => zip.dispatchEvent(new Event('change', { bubbles: true })))
    expect(host.querySelector('[role="alert"]')?.textContent).toBe('ZIP 格式不正确')
    await act(async () => zip.dispatchEvent(new Event('change', { bubbles: true })))
    expect(fetchSkin).toHaveBeenCalledWith('/api/custom/desktop-pets', expect.objectContaining({
      method: 'POST', body: expect.any(FormData),
    }))
    expect(host.textContent).toContain('动作预览 · 新桌宠')
    expect(namedButton('关灯吃面')).toBeUndefined()
    expect(stage()?.getAttribute('data-pose')).toBe('idle')
    expect(host.textContent).toContain('已安装 新桌宠')
    expect(button('显示花园熊猫')).not.toBeNull()
  } finally {
    act(() => root.unmount())
    client.clear()
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
