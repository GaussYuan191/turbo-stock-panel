// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import type { ColumnConfig } from '@/lib/list-columns'
import { StockDataTable } from './StockDataTable'

it('uses the table scroll container to render and report virtual rows', () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: HTMLElement) {
    return this.tagName === 'TR' ? 56 : 280
  })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(640)
  const outer = document.createElement('div')
  outer.style.overflowY = 'auto'
  document.body.append(outer)
  const root = createRoot(outer)
  const rows = Array.from({ length: 200 }, (_, index) => ({ symbol: `stock-${index}` }))
  const columns: ColumnConfig[] = [
    { id: 'builtin:symbol', label: '证券', visible: true, source: { type: 'builtin', key: 'symbol' }, align: 'left' },
  ]
  const visible = vi.fn()
  try {
    act(() => root.render(<StockDataTable columns={columns} rows={rows}
      renderCell={row => <td>{row.symbol}</td>} onVisibleRowsChange={visible} />))
    const list = outer.querySelector<HTMLDivElement>('.table-scroll')!
    expect(list.querySelector('thead th')?.textContent).toBe('证券')
    expect(list.querySelector('tbody [data-index="0"]')).not.toBeNull()
    expect(list.querySelector('tbody [data-index="64"]')).toBeNull()

    act(() => {
      list.scrollTop = 56 * 64
      list.dispatchEvent(new Event('scroll'))
    })

    expect(list.querySelector('tbody [data-index="0"]')).toBeNull()
    expect(list.querySelector('tbody [data-index="64"]')?.textContent).toBe('stock-64')
    expect(visible.mock.lastCall?.[0]).toContain(rows[64])
    expect(outer.scrollTop).toBe(0)
  } finally {
    act(() => root.unmount())
    outer.remove()
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  }
})
