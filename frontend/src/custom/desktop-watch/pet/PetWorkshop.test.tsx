// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { expect, it, vi } from 'vitest'
import { DESKTOP_WATCH_EVENT } from '@/lib/desktopWatchBridge'
import { QK } from '@/lib/queryKeys'
import { OWL } from './PetRenderer'
import { PetWorkshop } from './PetWorkshop'

it('previews the built-in yak and switches the desktop selection only on success', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null)
  const yak = { ...OWL, builtin: true, id: 'tsp-bronze-yak', name: '青铜小牦牛「守线」' }
  let active = OWL.id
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
  client.setQueryData(QK.desktopPets, { items: [yak] })
  const button = (label: string) => host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!
  try {
    await act(async () => root.render(<QueryClientProvider client={client}><PetWorkshop /></QueryClientProvider>))
    expect(button('显示盯盘猫头鹰')).not.toBeNull()
    expect(host.textContent).not.toContain('卸载')
    act(() => button(`试穿${yak.name}`).click())
    expect(host.textContent).toContain(`动作试穿 · ${yak.name}`)
    expect(switchSkin).not.toHaveBeenCalled()

    await act(async () => button(`切换为${yak.name}`).click())
    expect(host.querySelector('[role="alert"]')?.textContent).toContain('无法切换')
    expect(button('显示盯盘猫头鹰')).not.toBeNull()

    await act(async () => button(`切换为${yak.name}`).click())
    expect(switchSkin).toHaveBeenLastCalledWith(yak.id)
    expect(button(`显示${yak.name}`)).not.toBeNull()
    active = OWL.id
    await act(async () => window.dispatchEvent(new Event(DESKTOP_WATCH_EVENT)))
    expect(button('显示盯盘猫头鹰')).not.toBeNull()
  } finally {
    act(() => root.unmount())
    client.clear()
    host.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
