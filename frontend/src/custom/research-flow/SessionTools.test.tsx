// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { SessionTools } from './SessionTools'

let host: HTMLDivElement
let root: Root

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
})

it('uses DatePicker to select a trading day and resets on 最新可用', async () => {
  const onDate = vi.fn()
  const onRefresh = vi.fn()
  await act(async () => root.render(
    <SessionTools
      date=""
      actual="2026-11-27"
      dates={['2026-11-25', '2026-11-26', '2026-11-27']}
      busy={false}
      onDate={onDate}
      onRefresh={onRefresh}
    />,
  ))

  const trigger = host.querySelector<HTMLButtonElement>('button[aria-label="交易日"]')!
  expect(trigger.textContent).toContain('2026-11-27')
  await act(async () => trigger.click())
  const day = document.querySelector<HTMLButtonElement>('[data-date-picker-popup="true"] button[data-date="2026-11-25"]')!
  await act(async () => day.click())
  expect(onDate).toHaveBeenCalledWith('2026-11-25')

  await act(async () => {
    const latestBtn = [...host.querySelectorAll('button')].find(b => b.textContent === '最新可用')!
    latestBtn.click()
  })
  expect(onDate).toHaveBeenLastCalledWith('')
})
