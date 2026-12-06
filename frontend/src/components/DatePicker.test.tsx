// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { DatePicker } from './DatePicker'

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

it('opens portal calendar on click, selects a date, and closes', async () => {
  const onChange = vi.fn()
  await act(async () => root.render(
    <DatePicker value="2026-11-26" onChange={onChange} ariaLabel="交易日" />,
  ))
  const trigger = host.querySelector<HTMLButtonElement>('button[aria-label="交易日"]')!
  await act(async () => trigger.click())
  const popup = document.querySelector('[data-date-picker-popup="true"]')
  expect(popup).not.toBeNull()

  const dayBtn = popup!.querySelector<HTMLButtonElement>('button[data-date="2026-11-20"]')!
  expect(dayBtn).not.toBeNull()
  await act(async () => dayBtn.click())
  expect(onChange).toHaveBeenCalledWith('2026-11-20')
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
})

it('disables out-of-range dates, marks availableDates, and supports clearable & Escape', async () => {
  const onChange = vi.fn()
  await act(async () => root.render(
    <DatePicker
      value="2026-11-26"
      min="2026-11-20"
      max="2026-11-27"
      availableDates={['2026-11-25', '2026-11-26']}
      clearable
      onChange={onChange}
      ariaLabel="交易日"
    />,
  ))
  const trigger = host.querySelector<HTMLButtonElement>('button[aria-label="交易日"]')!
  await act(async () => trigger.click())
  const popup = document.querySelector('[data-date-picker-popup="true"]')!
  expect(popup.querySelector<HTMLButtonElement>('button[data-date="2026-11-19"]')?.disabled).toBe(true)
  expect(popup.querySelector<HTMLButtonElement>('button[data-date="2026-11-28"]')?.disabled).toBe(true)
  expect(popup.querySelector<HTMLButtonElement>('button[data-date="2026-11-25"]')?.querySelector('span[aria-hidden="true"]')).not.toBeNull()

  await act(async () => {
    const clearBtn = [...popup.querySelectorAll('button')].find(b => b.textContent === '清除')!
    clearBtn.click()
  })
  expect(onChange).toHaveBeenCalledWith('')
  expect(trigger.getAttribute('aria-expanded')).toBe('false')

  await act(async () => trigger.click())
  expect(trigger.getAttribute('aria-expanded')).toBe('true')
  await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  expect(trigger.getAttribute('aria-expanded')).toBe('false')
})

it('supports editable text input and calendar icon selection together', async () => {
  const onChange = vi.fn()
  await act(async () => root.render(
    <DatePicker editable value="2026-11-26" name="start_date" ariaLabel="开始日期" onChange={onChange} />,
  ))
  const input = host.querySelector<HTMLInputElement>('input[name="start_date"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '2026-11-24')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  expect(onChange).toHaveBeenCalledWith('2026-11-24')

  await act(async () => host.querySelector<HTMLButtonElement>('button[aria-label="选择开始日期"]')!.click())
  const dayBtn = document.querySelector<HTMLButtonElement>('[data-date-picker-popup="true"] button[data-date="2026-11-18"]')!
  await act(async () => dayBtn.click())
  expect(onChange).toHaveBeenCalledWith('2026-11-18')
})
