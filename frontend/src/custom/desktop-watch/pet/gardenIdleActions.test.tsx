// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { GARDEN_IDLE_ACTIONS, type PetManifest, type PetSignal } from './contracts'
import { gardenIdleChoices, useGardenIdleActions } from './gardenIdleActions'

it('does not choose a timed meme from the manual-only or market-data categories', () => {
  const quiet = gardenIdleChoices('continuous', 'idle')
  expect(quiet?.memes).toContain('garden_light')
  const candidates = [quiet, gardenIdleChoices('lunch', 'sleep'), gardenIdleChoices('closed', 'sleep')]
    .flatMap(group => [...(group?.routines ?? []), ...(group?.memes ?? [])])
  expect(GARDEN_IDLE_ACTIONS.filter(slot => !candidates.some(action => action === slot)))
    .toEqual(['garden_index_gap', 'garden_receipt', 'garden_fortune', 'garden_family'])
  expect(gardenIdleChoices('continuous', 'bearish')).toBeUndefined()
  expect(gardenIdleChoices('opening', 'idle')).toBeUndefined()
  expect(gardenIdleChoices('unknown', 'idle')).toBeUndefined()
})

it.each(['tsp-garden-panda', 'tsp-zhenpan-tiger', 'tsp-bow-panda', 'tsp-bronze-yak'])(
  'rotates two distinct rest poses and cancels the next playback when disabled for %s', id => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.useFakeTimers()
  vi.spyOn(Math, 'random').mockReturnValue(0)
  const root = createRoot(document.createElement('div'))
  const clip = { sheet: 'sprite.png', start: 0, frames: 4, fps: 2, loop: false }
  const manifest: PetManifest = {
    id, name: '测试桌宠', format: 'tick-desktop-pet', version: 1, render_mode: 'spritesheet',
    sheets: { 'sprite.png': { rows: 1, cols: 4 } }, fallback: {},
    actions: { garden_water: clip, garden_tea: clip },
  }
  const emit = vi.fn((_signal: PetSignal) => true)
  function Pet({ enabled }: { enabled: boolean }) {
    useGardenIdleActions(enabled, 'closed', 'sleep', manifest, emit)
    return null
  }
  try {
    act(() => root.render(<Pet enabled />))
    act(() => vi.advanceTimersByTime(44_999))
    expect(emit).not.toHaveBeenCalled()
    act(() => vi.advanceTimersByTime(45_001))
    expect(emit.mock.calls.map(([signal]) => signal.decision.sequence)).toEqual([['garden_water'], ['garden_tea']])
    act(() => root.render(<Pet enabled={false} />))
    act(() => vi.advanceTimersByTime(90_000))
    expect(emit).toHaveBeenCalledTimes(2)
  } finally {
    act(() => root.unmount())
    vi.useRealTimers()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
