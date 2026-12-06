// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { DESKTOP_WATCH_EVENT } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { PetWorkshop } from './PetWorkshop'
import { CORE_ACTIONS, GARDEN_ROUTINE_ACTIONS, GARDEN_STOCK_ACTIONS, MEME_ACTIONS, type PetManifest } from './contracts'
import { GARDEN_IDLE_LABELS } from './gardenIdleActions'
import { characterActionLabel } from './memes'

it('previews the built-in yak and switches the desktop selection only on success', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const action = { sheet: 'sprite.png', start: 0, frames: 1, fps: 1, loop: true }
  const yak = { format: 'tick-desktop-pet', version: 1, render_mode: 'sticker_rig',
    sheets: { 'sprite.png': { rows: 1, cols: 1 } }, fallback: {},
    actions: Object.fromEntries(CORE_ACTIONS.map(slot => [slot, action])),
    builtin: true, id: 'tsp-bronze-yak', name: '青铜小牦牛「守线」' } satisfies PetManifest & { builtin: boolean }
  const yakWithMemes = { ...yak, actions: { ...yak.actions, opening_watch: action, broken_board: action,
    ...Object.fromEntries([...MEME_ACTIONS, ...GARDEN_ROUTINE_ACTIONS, ...GARDEN_STOCK_ACTIONS].map(slot => [slot, action])) } }
  const tiger = { ...yakWithMemes, id: 'tsp-zhenpan-tiger', name: '盯盘虎「镇盘」' }
  const bow = { ...yakWithMemes, id: 'tsp-bow-panda', name: '蝴蝶结熊猫' }
  const garden = { ...yak, id: 'tsp-garden-panda', name: '花园熊猫',
    actions: { ...yak.actions, ...Object.fromEntries([...MEME_ACTIONS, ...GARDEN_ROUTINE_ACTIONS, ...GARDEN_STOCK_ACTIONS]
      .map(slot => [slot, action])) } }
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
  client.setQueryData(QK.desktopPets, { items: [yakWithMemes, tiger, bow, garden] })
  const button = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!
  const namedButton = (label: string) => [...host.querySelectorAll('button')].find(item => item.textContent === label)!
  try {
    await act(async () => root.render(<QueryClientProvider client={client}><PetWorkshop /></QueryClientProvider>))
    expect(button('显示花园熊猫')).not.toBeNull()
    expect(host.textContent).not.toContain('盯盘猫头鹰')
    act(() => button(`试穿${yak.name}`).click())
    expect(host.textContent).not.toContain('卸载')
    const mood = namedButton('急跌裹被子')
    act(() => mood.click())
    const sprite = host.querySelector('[data-mood="drop"] .watch-pet-sprite')
    expect(sprite?.getAttribute('data-pose')).toBe('bearish')
    expect(mood.getAttribute('aria-pressed')).toBe('true')
    act(() => mood.click())
    expect(host.querySelector('[data-mood="drop"] .watch-pet-sprite')).not.toBe(sprite)

    act(() => button('试穿花园熊猫').click())
    act(() => namedButton('盯盘百态').click())
    act(() => namedButton('拍断大腿').click())
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('卖飞了！Sold too early!')
    act(() => namedButton('大涨庆祝').click())
    act(() => namedButton('试播收盘大涨').click())
    expect(host.querySelector('.watch-pet-notice')?.textContent).toContain('模拟收盘持仓 +4.00%')
    const signals = [...host.querySelectorAll('select')].find(select => [...select.options].some(option => option.value === 'garden.preview.held_down'))!
    act(() => {
      signals.value = 'garden.preview.held_down'
      signals.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(host.querySelector('.watch-pet [data-pose="icu"]')).not.toBeNull()
    for (const [label, slots] of [['花园日常', GARDEN_ROUTINE_ACTIONS], ['2026 A 股梗', GARDEN_STOCK_ACTIONS]] as const) {
      act(() => namedButton(label).click())
      for (const slot of slots) {
        act(() => namedButton(GARDEN_IDLE_LABELS[slot]).click())
        expect(host.querySelector(`.watch-pet [data-pose="${slot}"]`)).not.toBeNull()
      }
    }
    for (const skin of [tiger, bow, yakWithMemes]) {
      act(() => button(`试穿${skin.name}`).click())
      for (const [label, slots] of [['日常待机', GARDEN_ROUTINE_ACTIONS], ['2026 A 股梗', GARDEN_STOCK_ACTIONS]] as const) {
        act(() => namedButton(label).click())
        for (const slot of slots) {
          act(() => namedButton(characterActionLabel(skin.id, slot) ?? GARDEN_IDLE_LABELS[slot]).click())
          expect(host.querySelector(`.watch-pet [data-pose="${slot}"]`)).not.toBeNull()
        }
      }
      act(() => {
        signals.value = 'garden.preview.index_gap'
        signals.dispatchEvent(new Event('change', { bubbles: true }))
      })
      expect(host.querySelector('.watch-pet [data-pose="garden_index_gap"]')).not.toBeNull()
      expect(host.querySelector('.watch-pet-notice')?.textContent).toContain('上证 +0.50% · 持仓 -1.00%')
    }

    act(() => button(`试穿${yak.name}`).click())
    expect(namedButton('花园日常')).toBeUndefined()
    expect(host.textContent).toContain(`动作试穿 · ${yak.name}`)
    expect(mood.getAttribute('aria-pressed')).toBe('false')
    act(() => namedButton('经典梗').click())
    act(() => namedButton('试播收盘大跌').click())
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('收盘啃草')
    expect(host.querySelector('.watch-pet-notice')?.textContent).toContain('模拟收盘持仓 -4.00%')
    act(() => {
      signals.value = 'alert.broken_limit'
      signals.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('炸板急刹')
    act(() => {
      signals.value = 'session.pre_auction'
      signals.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(host.querySelector('.watch-pet-caption')?.textContent).toBe('踩蹄等开盘')
    expect(switchSkin).not.toHaveBeenCalled()

    await act(async () => button(`切换为${yak.name}`).click())
    expect(host.querySelector('[role="alert"]')?.textContent).toContain('无法切换')
    expect(button('显示花园熊猫')).not.toBeNull()

    await act(async () => button(`切换为${yak.name}`).click())
    expect(switchSkin).toHaveBeenLastCalledWith(yak.id)
    expect(button(`显示${yak.name}`)).not.toBeNull()
    active = garden.id
    await act(async () => window.dispatchEvent(new Event(DESKTOP_WATCH_EVENT)))
    expect(button('显示花园熊猫')).not.toBeNull()
  } finally {
    act(() => root.unmount())
    client.clear()
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
