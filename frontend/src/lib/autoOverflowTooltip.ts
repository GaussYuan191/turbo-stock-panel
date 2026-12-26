/**
 * 全局轻量事件委托：为原生 <select> / <option> 及任意横向截断文本
 * （如自定义下拉菜单中的 truncate 项）自动补全悬浮 title 提示，零 React 重渲染。
 *
 * 规则：
 * - 若元素已有人工设置的非自动 title（无 data-auto-title="1"），绝不覆盖。
 * - 原生 <select>：悬停时同步当前选中项全文到 title，并为未设置 title 的 <option> 补齐全文。
 * - 截断元素（scrollWidth > clientWidth + 1 且 overflow-x 非 visible）：动态写入全文 title；不再溢出时清除。
 */

let installed = false

function setAutoTitle(el: HTMLElement, text: string) {
  const existing = el.getAttribute('title')
  const isAuto = el.dataset.autoTitle === '1'
  if (existing && !isAuto) return
  if (text) {
    el.setAttribute('title', text)
    el.dataset.autoTitle = '1'
  } else if (isAuto) {
    el.removeAttribute('title')
    delete el.dataset.autoTitle
  }
}

function clearAutoTitle(el: HTMLElement) {
  if (el.dataset.autoTitle === '1') {
    el.removeAttribute('title')
    delete el.dataset.autoTitle
  }
}

function handleMouseOver(event: MouseEvent) {
  const target = event.target
  if (!(target instanceof HTMLElement)) return

  if (target instanceof HTMLSelectElement) {
    const selected = target.options[target.selectedIndex]
    const text = selected?.text?.trim() ?? ''
    setAutoTitle(target, text)
    for (let i = 0; i < target.options.length; i += 1) {
      const opt = target.options[i]
      if (!opt.getAttribute('title') && opt.text) {
        opt.setAttribute('title', opt.text.trim())
        opt.dataset.autoTitle = '1'
      }
    }
    return
  }

  // 向上检查最多 3 层，覆盖按钮内嵌 span.truncate 等常见下拉项结构
  let cur: HTMLElement | null = target
  for (let depth = 0; depth < 3 && cur; depth += 1) {
    if (cur === document.body || cur === document.documentElement) break
    const isAuto = cur.dataset.autoTitle === '1'
    const hasManualTitle = Boolean(cur.getAttribute('title')) && !isAuto
    if (!hasManualTitle) {
      const style = window.getComputedStyle(cur)
      const clipsX = style.overflowX === 'hidden' || style.overflowX === 'clip' || style.textOverflow === 'ellipsis'
      if (clipsX && cur.clientWidth > 0 && cur.scrollWidth > cur.clientWidth + 1) {
        const text = (cur.textContent || '').replace(/\s+/g, ' ').trim()
        if (text) {
          setAutoTitle(cur, text)
          break
        }
      } else if (isAuto) {
        clearAutoTitle(cur)
      }
    }
    cur = cur.parentElement
  }
}

export function installAutoOverflowTooltips(): void {
  if (installed || typeof document === 'undefined') return
  installed = true
  document.addEventListener('mouseover', handleMouseOver, { passive: true })
}
