// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { ALL_ARTICLES, ARTICLES_BY_CATEGORY, CATEGORY_METAS } from './data'
import { KnowledgePage } from './KnowledgePage'
import { storage } from '@/lib/storage'

let container: HTMLDivElement
let root: Root

beforeEach(() => {
  ;(globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  localStorage.clear()
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => {
    root.unmount()
  })
  container.remove()
})

function renderKnowledge(initialEntry: string) {
  return act(async () => {
    root.render(
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path="/knowledge/kline" element={<KnowledgePage category="kline" />} />
          <Route path="/knowledge/indicators" element={<KnowledgePage category="indicators" />} />
          <Route path="/knowledge/methods" element={<KnowledgePage category="methods" />} />
          <Route path="/knowledge/strategies" element={<KnowledgePage category="strategies" />} />
          <Route path="/knowledge/macro" element={<KnowledgePage category="macro" />} />
          <Route path="/knowledge/finance" element={<KnowledgePage category="finance" />} />
          <Route path="/knowledge/masters" element={<KnowledgePage category="masters" />} />
        </Routes>
      </MemoryRouter>,
    )
  })
}

describe('knowledge base data & workspace', () => {
  it('contains complete, unique, and valid scholarly articles across all 7 categories', () => {
    expect(CATEGORY_METAS).toHaveLength(7)
    expect(ALL_ARTICLES.length).toBeGreaterThanOrEqual(120)
    expect(ARTICLES_BY_CATEGORY.kline).toHaveLength(18)
    expect(ARTICLES_BY_CATEGORY.indicators).toHaveLength(17)
    expect(ARTICLES_BY_CATEGORY.strategies).toHaveLength(18)
    expect(ARTICLES_BY_CATEGORY.masters).toHaveLength(36)

    const ids = new Set<string>()
    for (const meta of CATEGORY_METAS) {
      expect(ARTICLES_BY_CATEGORY[meta.id].length).toBeGreaterThanOrEqual(10)
    }
    for (const article of ALL_ARTICLES) {
      expect(ids.has(article.id)).toBe(false)
      ids.add(article.id)
      expect(article.summary.trim().length).toBeGreaterThan(20)
      expect(article.sections.length).toBeGreaterThan(0)
      expect(article.checklist.length).toBeGreaterThan(0)
      expect(article.asharePitfalls.length).toBeGreaterThan(0)
      for (const sec of article.sections) {
        const joined = [...(sec.paragraphs ?? []), ...(sec.bullets ?? [])].join(' ')
        expect(joined).not.toContain('file:///')
      }
      for (const link of article.terminalLinks ?? []) {
        expect(link.to.startsWith('/')).toBe(true)
      }
    }
  })

  it('renders Chan steps stepper, toggles read/bookmark persistence, and searches cross-category', async () => {
    await renderKnowledge('/knowledge/methods')

    expect(container.textContent).toContain('投研知识库 · 分析流派')
    expect(container.textContent).toContain('缠论精讲（上）')
    expect(container.textContent).toContain('1.原始K线')

    // Step through Chan diagram tabs up to step 5
    const step5Tab = Array.from(container.querySelectorAll('button')).find(btn => btn.textContent?.includes('5.中枢成型'))
    expect(step5Tab).toBeTruthy()
    await act(async () => {
      step5Tab!.click()
    })
    expect(container.textContent).toContain('中枢上沿 ZG=12.60')

    // Mark as read & bookmark
    const readBtn = container.querySelector<HTMLButtonElement>('button[aria-label="标记本文已读"]')
    const bmBtn = container.querySelector<HTMLButtonElement>('button[aria-label="收藏本文"]')
    expect(readBtn).toBeTruthy()
    expect(bmBtn).toBeTruthy()
    await act(async () => {
      readBtn!.click()
      bmBtn!.click()
    })
    expect(storage.knowledgeReadIds.get([])).toContain('chan-fractals-strokes')
    expect(storage.knowledgeBookmarks.get([])).toContain('chan-fractals-strokes')

    // Cross-category search for Livermore from methods page
    const searchInput = container.querySelector<HTMLInputElement>('input[aria-label="搜索知识库"]')!
    expect(searchInput).toBeTruthy()
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(searchInput, '利弗莫尔')
      searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('大师与心法')
    expect(container.textContent).toContain('杰西·利弗莫尔')
  })

  it('renders Kelly calculator on strategies article and updates metrics dynamically', async () => {
    await renderKnowledge('/knowledge/strategies?article=expectancy-kelly-sizing')

    expect(container.textContent).toContain('交互式策略期望值与凯利（Kelly）最佳仓位计算器')
    const expectancyEl = container.querySelector('[data-testid="kelly-expectancy"]')!
    expect(expectancyEl.textContent).toBe('+0.44R')

    const winRateSlider = container.querySelector<HTMLInputElement>('input[aria-label="交易胜率"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(winRateSlider, '60')
      winRateSlider.dispatchEvent(new Event('input', { bubbles: true }))
      winRateSlider.dispatchEvent(new Event('change', { bubbles: true }))
    })
    // p=0.60, b=2.2 -> E = 0.6*2.2 - 0.4 = +0.92R
    expect(container.querySelector('[data-testid="kelly-expectancy"]')!.textContent).toBe('+0.92R')
  })

  it('renders interactive Merrill Clock on macro page and cross-searches macro/finance terms', async () => {
    await renderKnowledge('/knowledge/macro')

    expect(container.textContent).toContain('投研知识库 · 宏观经济')
    expect(container.textContent).toContain('美林投资时钟')
    expect(container.textContent).toContain('复苏象限')

    const stagTab = Array.from(container.querySelectorAll('button')).find(btn => btn.textContent?.includes('滞胀象限'))
    expect(stagTab).toBeTruthy()
    await act(async () => {
      stagTab!.click()
    })
    expect(container.textContent).toContain('现金 ＞ 黄金/商品 ＞ 债券 ＞ 股票')

    const searchInput = container.querySelector<HTMLInputElement>('input[aria-label="搜索知识库"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(searchInput, '有效前沿')
      searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('现代金融学')
    expect(container.textContent).toContain('马科维茨')
  })

  it('renders interactive DCF and ERP calculators on modern finance page', async () => {
    await renderKnowledge('/knowledge/finance?article=tvm-dcf-valuation')
    const dcfEl = container.querySelector('[data-testid="dcf-total"]')!
    const initialVal = dcfEl.textContent
    expect(initialVal).toBeTruthy()

    const waccSlider = container.querySelector<HTMLInputElement>('input[aria-label="折现率WACC"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(waccSlider, '12.5')
      waccSlider.dispatchEvent(new Event('input', { bubbles: true }))
      waccSlider.dispatchEvent(new Event('change', { bubbles: true }))
    })
    expect(container.querySelector('[data-testid="dcf-total"]')!.textContent).not.toBe(initialVal)

    const erpBtn = Array.from(container.querySelectorAll('button')).find(btn => btn.textContent?.includes('股债性价比（ERP'))
    expect(erpBtn).toBeTruthy()
    await act(async () => {
      erpBtn!.click()
    })
    const erpEl = container.querySelector('[data-testid="erp-value"]')!
    // default PE=13.5 -> 7.41%, Rf=2.10% -> ERP=+5.31%
    expect(erpEl.textContent).toBe('+5.31%')

    const peSlider = container.querySelector<HTMLInputElement>('input[aria-label="市盈率PE"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(peSlider, '25')
      peSlider.dispatchEvent(new Event('input', { bubbles: true }))
      peSlider.dispatchEvent(new Event('change', { bubbles: true }))
    })
    // PE=25 -> 4.00%, Rf=2.10% -> ERP=+1.90%
    expect(container.querySelector('[data-testid="erp-value"]')!.textContent).toBe('+1.90%')
  })

  it('filters masters page by A-share youzi, global legends, and mindset topics', async () => {
    await renderKnowledge('/knowledge/masters')
    expect(container.textContent).toContain('投研知识库 · 大师与心法')

    const topicBar = container.querySelector('[aria-label="大师与心法专题筛选"]')!
    expect(topicBar).toBeTruthy()
    const clickTopic = async (name: string) => {
      const btn = Array.from(topicBar.querySelectorAll('button')).find(b => b.textContent?.includes(name))
      expect(btn).toBeTruthy()
      await act(async () => {
        btn!.click()
      })
    }

    await clickTopic('A股游资')
    expect(container.textContent).toContain('赵老哥')
    expect(container.textContent).toContain('炒股养家')
    expect(container.textContent).toContain('乌江望月')
    expect(container.textContent).toContain('作手新一')

    await clickTopic('交易心法')
    expect(container.textContent).toContain('仓位与止损铁律')
    expect(container.textContent).toContain('空仓的艺术')

    await clickTopic('国际大师')
    expect(container.textContent).toContain('马克·米勒维尼')
    expect(container.textContent).toContain('保罗·都铎·琼斯')

    const searchInput = container.querySelector<HTMLInputElement>('input[aria-label="搜索知识库"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(searchInput, 'VCP')
      searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('马克·米勒维尼')
  })

  it('filters kline multi-candle combos and low-risk dividend strategies and searches new topics', async () => {
    await renderKnowledge('/knowledge/kline')
    const klineBar = container.querySelector('[aria-label="K线与量价专题筛选"]')!
    expect(klineBar).toBeTruthy()
    const combosBtn = Array.from(klineBar.querySelectorAll('button')).find(b => b.textContent?.includes('多K组合'))!
    await act(async () => {
      combosBtn.click()
    })
    expect(container.textContent).toContain('红三兵')
    expect(container.textContent).toContain('仙人指路')

    const navBar = container.querySelector('[aria-label="知识库板块快速切换"]')!
    const stratTab = Array.from(navBar.querySelectorAll('button')).find(b => b.textContent?.includes('投资策略'))!
    await act(async () => {
      stratTab.click()
    })
    const stratBar = container.querySelector('[aria-label="投资策略专题筛选"]')!
    expect(stratBar).toBeTruthy()
    const divBtn = Array.from(stratBar.querySelectorAll('button')).find(b => b.textContent?.includes('低风险与红利'))!
    await act(async () => {
      divBtn.click()
    })
    expect(container.textContent).toContain('红利策略进阶')
    expect(container.textContent).toContain('可转债低风险策略')
    expect(container.textContent).toContain('网格交易')

    const searchInput = container.querySelector<HTMLInputElement>('input[aria-label="搜索知识库"]')!
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(searchInput, '可转债')
      searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('双低轮动')

    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      setter.call(searchInput, 'RPS')
      searchInput.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('RPS 相对强度指标')
  })
})
