// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DataRecoveryHint } from './DataRecoveryHint'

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
  vi.restoreAllMocks()
})

describe('DataRecoveryHint', () => {
  it('renders Link inside Router and triggers onClick action', async () => {
    const onRetry = vi.fn()
    await act(async () => {
      root.render(
        <MemoryRouter>
          <DataRecoveryHint
            message="该交易日没有已落盘的个股分钟线。"
            hint="可在数据同步页手动补拉。"
            actions={[
              { label: '前往同步分钟 K', to: '/data?open=minute', primary: true },
              { label: '刷新', onClick: onRetry },
            ]}
          />
        </MemoryRouter>,
      )
    })

    expect(host.textContent).toContain('该交易日没有已落盘的个股分钟线。')
    expect(host.textContent).toContain('可在数据同步页手动补拉。')
    const anchor = host.querySelector('a')
    expect(anchor?.getAttribute('href')).toBe('/data?open=minute')

    const button = host.querySelector('button')
    expect(button?.textContent).toBe('刷新')
    await act(async () => {
      button?.click()
    })
    expect(onRetry).toHaveBeenCalledTimes(1)
  })

  it('renders plain anchor safely when rendered outside Router in compact mode', async () => {
    await act(async () => {
      root.render(
        <DataRecoveryHint
          compact
          message="暂无明细数据"
          actions={[{ label: '前往数据页', to: '/data' }]}
        />,
      )
    })

    expect(host.textContent).toContain('暂无明细数据')
    const anchor = host.querySelector('a')
    expect(anchor?.getAttribute('href')).toBe('/data')
  })
})
