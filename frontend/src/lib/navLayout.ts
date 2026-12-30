import { compareByDefaultNav, defaultNavIndex } from './navOrder'

export type NavPage = { type: 'page'; id: string }
export type NavGroup = { type: 'group'; id: string; label: string; children: NavPage[] }
export type NavNode = NavPage | NavGroup
export type NavLayout = { v: 1; items: NavNode[] }
export type RecommendedNavGroupSpec = { id: string; label: string; pages: readonly string[] }
export type ResolveNavLayoutOptions = { defaultGrouped?: boolean }

export const RECOMMENDED_NAV_TOP_PAGES: readonly string[] = ['/', '/cockpit', '/watchlist']

export const KNOWLEDGE_GROUP_SPEC: RecommendedNavGroupSpec = {
  id: 'group:knowledge',
  label: '投研知识库',
  pages: [
    '/knowledge/kline',
    '/knowledge/indicators',
    '/knowledge/methods',
    '/knowledge/strategies',
    '/knowledge/macro',
    '/knowledge/finance',
    '/knowledge/masters',
  ],
}

export const RECOMMENDED_NAV_GROUPS: readonly RecommendedNavGroupSpec[] = [
  {
    id: 'group:market-pulse',
    label: '盘面与情绪',
    pages: ['/indices', '/regime', '/research/market-resonance', '/research/morning-auction', '/research/closing-behavior', '/abnormal'],
  },
  {
    id: 'group:sectors-themes',
    label: '板块与题材',
    pages: ['/limit-ladder', '/research/board-leaders', '/research/limit-board-monitor', '/concept-analysis', '/industry-analysis', '/research/industry-heatmap', '/research/sector-flow'],
  },
  {
    id: 'group:trend-tactics',
    label: '趋势战法',
    pages: ['/research/observation', '/research/trend-radar', '/research/trend-events', '/research/first-yin', '/research/dip-buy'],
  },
  {
    id: 'group:research-picking',
    label: '选股与研究',
    pages: ['/screener', '/trade-ai-analysis', '/factors', '/signals', '/stock-analysis', '/financials', '/event-calendar', '/national-team'],
  },
  {
    id: 'group:backtest-training',
    label: '回测与训练',
    pages: ['/backtest', '/backtest-history', '/overfit-lab', '/research/engines', '/kline-training', '/paper'],
  },
  {
    id: 'group:monitor-portfolio',
    label: '监控与持仓',
    pages: ['/monitor', '/research/portfolio', '/lots', '/review', '/journal'],
  },
  KNOWLEDGE_GROUP_SPEC,
  {
    id: 'group:system-tools',
    label: '系统与工具',
    pages: ['/data', '/desktop-pet-workshop'],
  },
]

export const canonicalNavId = (id: string) => id.startsWith('/') ? id : `/analysis/${id}`
export const navPageIds = (node: NavNode) => node.type === 'group' ? node.children.map(x => x.id) : [node.id]

const ANCHORED_AFTER: Record<string, string> = {
  '/trade-ai-analysis': '/screener',
  '/backtest-history': '/backtest',
  '/overfit-lab': '/backtest-history',
  '/event-calendar': '/stock-analysis',
  '/kline-training': '/research/engines',
  '/national-team': '/regime',
  '/journal': '/review',
}

/** 根据当前可用页面生成按交易工作流分组的推荐布局，同时保留已有布局中的离线引用。 */
export function buildRecommendedNavLayout(
  entries: readonly { id: string }[],
  existingLayout?: NavLayout | null,
): NavLayout {
  const available = new Set(entries.map(x => x.id).filter(id => id !== '/' && id !== '/settings'))
  const seen = new Set<string>(['/', '/settings'])
  const items: NavNode[] = [{ type: 'page', id: '/' }]

  for (const id of RECOMMENDED_NAV_TOP_PAGES) {
    if (available.has(id) && !seen.has(id)) {
      seen.add(id)
      items.push({ type: 'page', id })
    }
  }

  for (const spec of RECOMMENDED_NAV_GROUPS) {
    const children: NavPage[] = []
    for (const id of spec.pages) {
      if (available.has(id) && !seen.has(id)) {
        seen.add(id)
        children.push({ type: 'page', id })
      }
    }
    if (children.length > 0) {
      items.push({ type: 'group', id: spec.id, label: spec.label, children })
    }
  }

  const remaining = entries.filter(x => !seen.has(x.id)).sort((a, b) => compareByDefaultNav(a.id, b.id))
  for (const entry of remaining) {
    if (seen.has(entry.id)) continue
    seen.add(entry.id)
    items.push({ type: 'page', id: entry.id })
  }

  if (existingLayout?.v === 1 && Array.isArray(existingLayout.items)) {
    for (const id of existingLayout.items.flatMap(navPageIds)) {
      if (seen.has(id)) continue
      seen.add(id)
      items.push({ type: 'page', id })
    }
  }

  return { v: 1, items }
}

/** 保留离线插件引用，运行时显隐另行过滤；新页面补在顶层。 */
export function resolveNavLayout(
  layout: NavLayout | null | undefined,
  entries: readonly { id: string }[],
  legacyOrder: readonly string[] = [],
  options?: ResolveNavLayoutOptions,
): NavLayout {
  if (!layout && legacyOrder.length === 0 && options?.defaultGrouped) {
    return buildRecommendedNavLayout(entries)
  }
  // 设置由侧栏底部固定入口承载，兼容忽略旧布局里的可移动引用。
  const seen = new Set<string>(['/', '/settings'])
  const items: NavNode[] = []
  if (layout?.v === 1 && Array.isArray(layout.items)) {
    for (const node of layout.items) {
      if (node.type === 'group') {
        const children = node.children.filter(x => {
          if (seen.has(x.id)) return false
          seen.add(x.id)
          return true
        }).map(x => ({ ...x }))
        items.push({ ...node, children })
      } else if (!seen.has(node.id)) {
        seen.add(node.id)
        items.push({ ...node })
      }
    }
  } else {
    for (const raw of legacyOrder) {
      const id = canonicalNavId(raw)
      if (seen.has(id)) continue
      seen.add(id)
      items.push({ type: 'page', id })
    }
  }
  if (items.some(x => x.type === 'group')) {
    const availableIds = new Set(entries.map(x => x.id))
    const existingKnowledge = items.find(
      (x): x is NavGroup => x.type === 'group' && x.id === KNOWLEDGE_GROUP_SPEC.id,
    )
    if (existingKnowledge) {
      const missingKnowledge = KNOWLEDGE_GROUP_SPEC.pages.filter(
        id => availableIds.has(id) && !seen.has(id),
      )
      if (missingKnowledge.length > 0) {
        const mastersIdx = existingKnowledge.children.findIndex(c => c.id === '/knowledge/masters')
        const toInsert = missingKnowledge.map(id => ({ type: 'page' as const, id }))
        if (mastersIdx >= 0) {
          existingKnowledge.children.splice(mastersIdx, 0, ...toInsert)
        } else {
          existingKnowledge.children.push(...toInsert)
        }
        for (const id of missingKnowledge) seen.add(id)
      }
    } else if (KNOWLEDGE_GROUP_SPEC.pages.every(id => !seen.has(id))) {
      const knowledgeChildren = KNOWLEDGE_GROUP_SPEC.pages
        .filter(id => availableIds.has(id))
        .map(id => ({ type: 'page' as const, id }))
      if (knowledgeChildren.length > 0) {
        const knowledgeGroup: NavGroup = {
          type: 'group',
          id: KNOWLEDGE_GROUP_SPEC.id,
          label: KNOWLEDGE_GROUP_SPEC.label,
          children: knowledgeChildren,
        }
        const sysIdx = items.findIndex(x => x.type === 'group' && x.id === 'group:system-tools')
        if (sysIdx >= 0) items.splice(sysIdx, 0, knowledgeGroup)
        else items.push(knowledgeGroup)
        for (const child of knowledgeChildren) seen.add(child.id)
      }
    }
  }
  const missing = entries.filter(x => !seen.has(x.id)).sort((a, b) => compareByDefaultNav(a.id, b.id))
  for (const entry of missing) {
    if (seen.has(entry.id)) continue
    const node: NavPage = { type: 'page', id: entry.id }
    const anchorPath = ANCHORED_AFTER[entry.id]
    if (anchorPath) {
      const index = items.findIndex(item => navPageIds(item).includes(anchorPath))
      const anchor = items[index]
      if (anchor) {
        if (anchor.type === 'group') {
          const sibling = anchor.children.findIndex(child => child.id === anchorPath)
          anchor.children.splice(sibling + 1, 0, node)
        } else {
          items.splice(index + 1, 0, node)
        }
        seen.add(entry.id)
        continue
      }
    }
    // 已分组时只在顶层追加；旧平铺配置沿用默认位置补齐规则。
    const di = defaultNavIndex(entry.id)
    let anchor = -1
    if (!layout && Number.isFinite(di)) {
      for (let i = di - 1; i >= 0 && anchor < 0; i--) {
        anchor = items.findIndex(x => x.type === 'page' && defaultNavIndex(x.id) === i)
      }
    }
    if (anchor >= 0) items.splice(anchor + 1, 0, node)
    else items.push(node)
    seen.add(entry.id)
  }
  return { v: 1, items: [{ type: 'page', id: '/' }, ...items] }
}

export function visibleNavLayout(
  layout: NavLayout, entries: readonly { id: string; visible?: boolean }[], hidden: readonly string[],
): NavLayout {
  const hiddenIds = new Set(hidden.map(canonicalNavId))
  hiddenIds.delete('/')
  const visibleIds = new Set(entries.filter(x => x.visible !== false && !hiddenIds.has(x.id)).map(x => x.id))
  const items: NavNode[] = []
  for (const node of layout.items) {
    if (node.type === 'page') {
      if (visibleIds.has(node.id)) items.push(node)
    } else {
      const children = node.children.filter(x => visibleIds.has(x.id))
      if (children.length || node.children.length === 0) items.push({ ...node, children })
    }
  }
  return { v: 1, items }
}

export function moveNavPage(layout: NavLayout, id: string, groupId: string | null, beforeId?: string): NavLayout {
  if (id === '/' || !layout.items.some(x => navPageIds(x).includes(id))) return layout
  if (groupId !== null && !layout.items.some(x => x.type === 'group' && x.id === groupId)) return layout
  const items = layout.items.flatMap<NavNode>(node => node.type === 'group'
    ? [{ ...node, children: node.children.filter(x => x.id !== id) }]
    : node.id === id ? [] : [node])
  const page: NavPage = { type: 'page', id }
  if (groupId === null) {
    const index = beforeId ? items.findIndex(x => x.id === beforeId) : -1
    items.splice(index > 0 ? index : items.length, 0, page)
  } else {
    const group = items.find(x => x.type === 'group' && x.id === groupId) as NavGroup
    const index = beforeId ? group.children.findIndex(x => x.id === beforeId) : -1
    group.children.splice(index >= 0 ? index : group.children.length, 0, page)
  }
  return { v: 1, items }
}

export function dissolveNavGroup(layout: NavLayout, id: string): NavLayout {
  return { v: 1, items: layout.items.flatMap<NavNode>(node =>
    node.type === 'group' && node.id === id ? node.children : [node]) }
}
