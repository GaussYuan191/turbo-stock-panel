import {
  Children,
  Fragment,
  cloneElement,
  isValidElement,
  useMemo,
  useState,
  type ComponentPropsWithoutRef,
  type ReactElement,
  type ReactNode,
} from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import {
  compareSortValues,
  extractReactText,
  parseTableSortValue,
  type SortDirection,
} from '@/lib/tableSortValue'

export interface TableSortState {
  column: number
  dir: SortDirection
}

export interface SortableTableProps extends ComponentPropsWithoutRef<'table'> {
  defaultSort?: TableSortState | null
  disableAutoSort?: boolean
}

const NON_SORTABLE_LABELS = /^(操作|展开|选择|详情|操作项|动作|快捷操作)$/

function hasInteractiveControl(node: ReactNode): boolean {
  if (!node) return false
  if (Array.isArray(node)) return node.some(hasInteractiveControl)
  if (!isValidElement(node)) return false
  if (node.type === 'button' || node.type === 'input' || node.type === 'select' || node.type === 'a') {
    return true
  }
  const props = node.props as { children?: ReactNode }
  return hasInteractiveControl(props?.children)
}

function flattenChildren(node: ReactNode): ReactNode[] {
  const out: ReactNode[] = []
  Children.forEach(node, child => {
    if (child == null || typeof child === 'boolean') return
    if (isValidElement(child) && child.type === Fragment) {
      out.push(...flattenChildren((child.props as { children?: ReactNode }).children))
    } else {
      out.push(child)
    }
  })
  return out
}

function isFlatRowList(rows: ReactNode[]): rows is ReactElement<Record<string, any>>[] {
  if (rows.length === 0) return false
  for (const row of rows) {
    if (!isValidElement(row) || row.type !== 'tr') return false
    const cells = flattenChildren((row.props as { children?: ReactNode }).children)
    for (const cell of cells) {
      if (!isValidElement(cell) || (cell.type !== 'td' && cell.type !== 'th')) return false
      const cp = cell.props as { colSpan?: number; rowSpan?: number }
      if ((cp.colSpan ?? 1) > 1 || (cp.rowSpan ?? 1) > 1) return false
    }
  }
  return true
}

/**
 * Pure React Virtual-DOM sortable <table> wrapper.
 * Automatically adds click-to-sort (desc -> asc -> none) on flat single-row <thead> tables
 * without mutating the real DOM or breaking React reconciliation.
 */
export function SortableTable({
  children,
  defaultSort = null,
  disableAutoSort = false,
  ...rest
}: SortableTableProps) {
  const [sort, setSort] = useState<TableSortState | null>(defaultSort)

  const handleToggle = (column: number) => {
    setSort(prev => {
      if (!prev || prev.column !== column) return { column, dir: 'desc' }
      if (prev.dir === 'desc') return { column, dir: 'asc' }
      return null
    })
  }

  const enhancedChildren = useMemo(() => {
    if (disableAutoSort) return children

    const topNodes = flattenChildren(children)
    let canSortBody = false

    // First pass: check if all tbody sections are flat sortable row lists
    const tbodies = topNodes.filter(n => isValidElement(n) && n.type === 'tbody') as ReactElement<Record<string, any>>[]
    if (tbodies.length === 1) {
      const bodyRows = flattenChildren(tbodies[0].props.children)
      canSortBody = isFlatRowList(bodyRows) && bodyRows.length > 1
    }

    if (!canSortBody) return children

    // Check single-row thead
    const theads = topNodes.filter(n => isValidElement(n) && n.type === 'thead') as ReactElement<Record<string, any>>[]
    if (theads.length !== 1) return children
    const headRows = flattenChildren(theads[0].props.children)
    if (headRows.length !== 1 || !isValidElement(headRows[0]) || headRows[0].type !== 'tr') {
      return children
    }

    return topNodes.map((node, nodeIdx) => {
      if (!isValidElement(node)) return node

      if (node.type === 'thead') {
        const theadEl = node as ReactElement<Record<string, any>>
        const headerRow = headRows[0] as ReactElement<Record<string, any>>
        const ths = flattenChildren(headerRow.props.children)
        const nextThs = ths.map((th, idx) => {
          const thKey = isValidElement(th) && th.key != null ? th.key : `st-th-${idx}`
          if (!isValidElement(th) || th.type !== 'th') return th
          const tp = th.props as Record<string, any>
          const text = extractReactText(tp.children).trim()
          const blocked =
            tp['data-sortable'] === 'false'
            || tp['data-sortable'] === false
            || (tp.colSpan ?? 1) > 1
            || (tp.rowSpan ?? 1) > 1
            || !text
            || NON_SORTABLE_LABELS.test(text)
            || hasInteractiveControl(tp.children)

          if (blocked) return cloneElement(th, { key: thKey })

          const active = sort?.column === idx
          const ariaSort = active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'
          const cls = String(tp.className ?? '')
          const isRight = /\btext-right\b/.test(cls)
          const isCenter = /\btext-center\b/.test(cls)
          const justify = isRight ? 'justify-end' : isCenter ? 'justify-center' : 'justify-start'
          const Icon = !active ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown

          return cloneElement(th, {
            ...tp,
            key: thKey,
            'aria-sort': ariaSort,
            className: `${cls} cursor-pointer select-none transition-colors hover:text-foreground`.trim(),
            onClick: (e: unknown) => {
              tp.onClick?.(e)
              handleToggle(idx)
            },
            title: tp.title ?? `点击按「${text}」排序`,
            children: (
              <span className={`inline-flex items-center gap-1 ${justify} ${active ? 'text-accent' : ''}`}>
                <span>{tp.children}</span>
                <Icon aria-hidden="true" className={`h-3 w-3 shrink-0 ${active ? 'opacity-100' : 'opacity-40'}`} />
              </span>
            ),
          })
        })

        return cloneElement(theadEl, {
          key: theadEl.key ?? `st-sec-${nodeIdx}`,
          children: cloneElement(headerRow, {
            key: headerRow.key ?? 'st-head-row',
            children: nextThs,
          }),
        })
      }

      if (node.type === 'tbody' && sort != null) {
        const tbodyEl = node as ReactElement<Record<string, any>>
        const bodyRows = flattenChildren(tbodyEl.props.children) as ReactElement<Record<string, any>>[]
        const indexed = bodyRows.map((row, origIdx) => {
          const cells = flattenChildren(row.props.children)
          const cell = cells[sort.column]
          let raw: unknown = ''
          if (isValidElement(cell)) {
            const cp = cell.props as Record<string, any>
            raw = cp['data-sort-value'] !== undefined ? cp['data-sort-value'] : extractReactText(cp.children)
          }
          return { row, origIdx, parsed: parseTableSortValue(raw) }
        })

        indexed.sort((a, b) => {
          const cmp = compareSortValues(a.parsed, b.parsed, sort.dir)
          return cmp !== 0 ? cmp : a.origIdx - b.origIdx
        })

        return cloneElement(tbodyEl, {
          key: tbodyEl.key ?? `st-sec-${nodeIdx}`,
          children: indexed.map(item =>
            item.row.key != null ? item.row : cloneElement(item.row, { key: `st-row-${item.origIdx}` }),
          ),
        })
      }

      return node.key != null ? node : cloneElement(node as ReactElement<Record<string, any>>, { key: `st-sec-${nodeIdx}` })
    })
  }, [children, sort, disableAutoSort])

  return <table {...rest}>{enhancedChildren}</table>
}
