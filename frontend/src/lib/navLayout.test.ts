import { describe, expect, it } from 'vitest'
import {
  KNOWLEDGE_GROUP_SPEC,
  RECOMMENDED_NAV_GROUPS,
  buildRecommendedNavLayout,
  dissolveNavGroup,
  moveNavPage,
  navPageIds,
  resolveNavLayout,
  visibleNavLayout,
  type NavLayout,
} from './navLayout'

const entries = ['/', '/watchlist', '/screener', '/analysis/auction'].map(id => ({ id, visible: true }))
const layout: NavLayout = { v: 1, items: [
  { type: 'page', id: '/' },
  { type: 'group', id: 'group:research', label: '研究分析', children: [
    { type: 'page', id: '/analysis/auction' }, { type: 'page', id: '/company/offline' },
  ] },
  { type: 'page', id: '/watchlist' }, { type: 'page', id: '/screener' },
] }

describe('nav layout', () => {
  it('normalizes legacy analysis IDs, deduplicates, and pins home', () => {
    const result = resolveNavLayout(null, entries, ['auction', '/watchlist', 'auction', '/', '/settings'])
    expect(result.items.map(x => x.id)).toEqual(['/', '/analysis/auction', '/watchlist', '/screener'])
  })
  it.each([false, true])('omits fixed settings from saved layouts (nested: %s) while retaining other pages', nested => {
    const settings = { type: 'page' as const, id: '/settings' }
    const saved: NavLayout = { v: 1, items: [
      { type: 'page', id: '/' },
      { type: 'group', id: 'group:tools', label: '工具', children: [
        { type: 'page', id: '/offline' }, ...(nested ? [settings] : []),
      ] },
      ...(nested ? [] : [settings]),
      { type: 'page', id: '/watchlist' },
    ] }
    const result = resolveNavLayout(saved, [...entries, { id: '/settings', visible: true }])
    expect(result.items.flatMap(navPageIds)).not.toContain('/settings')
    expect(result.items[1]).toEqual({ type: 'group', id: 'group:tools', label: '工具', children: [{ type: 'page', id: '/offline' }] })
    expect(result.items[2]).toEqual({ type: 'page', id: '/watchlist' })
  })
  it('keeps unavailable references in storage and appends new plugins at root', () => {
    const result = resolveNavLayout(layout, [...entries, { id: '/new', visible: true }])
    expect(result.items.at(-1)?.id).toBe('/new')
    expect(result.items[1]).toEqual(layout.items[1])
    expect(visibleNavLayout(result, entries, []).items[1]).toEqual({
      type: 'group', id: 'group:research', label: '研究分析', children: [{ type: 'page', id: '/analysis/auction' }],
    })
  })
  it('retains unavailable paths while upgrading a legacy flat order', () => {
    expect(resolveNavLayout(null, entries, ['/offline', '/watchlist']).items).toContainEqual({ type: 'page', id: '/offline' })
  })
  it('adds backtest history after backtest in recommended, flat, and saved grouped layouts', () => {
    const backtest = { type: 'page' as const, id: '/backtest' }
    const history = { type: 'page' as const, id: '/backtest-history' }
    const routes = [...entries, backtest, history]

    const recommended = buildRecommendedNavLayout(routes)
    const btGroup = recommended.items.find(item => item.type === 'group' && item.id === 'group:backtest-training')
    expect(btGroup && btGroup.type === 'group' ? btGroup.children.map(c => c.id) : [])
      .toEqual(['/backtest', '/backtest-history'])

    const rootResult = resolveNavLayout(null, routes)
    const btIdx = rootResult.items.findIndex(x => x.id === '/backtest')
    expect(rootResult.items[btIdx + 1]).toEqual(history)

    const savedGroup = { type: 'group' as const, id: 'group:bt', label: '回测', children: [backtest] }
    const groupResult = resolveNavLayout({ v: 1, items: [savedGroup] }, routes)
    expect(groupResult.items[1]).toEqual({ ...savedGroup, children: [backtest, history] })
  })
  it('adds the calendar after stock analysis in the saved group and respects explicit ordering', () => {
    const analysis = { type: 'page' as const, id: '/stock-analysis' }
    const calendar = { type: 'page' as const, id: '/event-calendar' }
    const group = { type: 'group' as const, id: 'group:research', label: '研究', children: [analysis] }
    const routes = [...entries, analysis, calendar]
    const automatic = resolveNavLayout({ v: 1, items: [group] }, routes)
    expect(automatic.items[1]).toEqual({ ...group, children: [analysis, calendar] })
    const saved = resolveNavLayout({ v: 1, items: [calendar, group] }, routes)
    expect(saved.items[1]).toEqual(calendar)
    expect(saved.items[2]).toEqual(group)
  })
  it('adds kline training after engine research at root or in group and respects saved ordering', () => {
    const engines = { type: 'page' as const, id: '/research/engines' }
    const training = { type: 'page' as const, id: '/kline-training' }
    const routes = [...entries, engines, training]
    const rootResult = resolveNavLayout(null, routes)
    const engIdx = rootResult.items.findIndex(x => x.id === '/research/engines')
    expect(rootResult.items[engIdx + 1]).toEqual(training)

    const group = { type: 'group' as const, id: 'group:lab', label: '量化研究', children: [engines] }
    const groupResult = resolveNavLayout({ v: 1, items: [group] }, routes)
    expect(groupResult.items[1]).toEqual({ ...group, children: [engines, training] })

    const saved = resolveNavLayout({ v: 1, items: [training, group] }, routes)
    expect(saved.items[1]).toEqual(training)
    expect(saved.items[2]).toEqual(group)
  })
  it('adds national team holdings after market regime in the default and saved layouts', () => {
    const regime = { type: 'page' as const, id: '/regime' }
    const nationalTeam = { type: 'page' as const, id: '/national-team' }
    const routes = [...entries, nationalTeam, { id: '/abnormal' }, regime]
    const root = resolveNavLayout(null, routes).items.map(item => item.id)
    expect(root.slice(root.indexOf('/regime'), root.indexOf('/regime') + 3))
      .toEqual(['/regime', '/national-team', '/abnormal'])

    const group = { type: 'group' as const, id: 'group:market', label: '市场', children: [regime] }
    expect(resolveNavLayout({ v: 1, items: [group] }, routes).items[1])
      .toEqual({ ...group, children: [regime, nationalTeam] })
    expect(resolveNavLayout({ v: 1, items: [nationalTeam, group] }, routes).items.slice(1, 3))
      .toEqual([nationalTeam, group])
  })
  it('hides groups whose pages are hidden/unavailable, respects legacy hidden IDs, and keeps home visible', () => {
    expect(visibleNavLayout(layout, entries, ['auction', '/']).items.map(x => x.id))
      .toEqual(['/', '/watchlist', '/screener'])
  })
  it('keeps a newly created empty category visible in its saved position', () => {
    const empty: NavLayout = { v: 1, items: [{ type: 'page', id: '/' },
      { type: 'group', id: 'group:new', label: '新分类', children: [] }, { type: 'page', id: '/watchlist' }] }
    expect(visibleNavLayout(empty, entries, []).items).toEqual(empty.items)
  })
  it('moves pages between groups/root without duplicates, preserving other entries', () => {
    const moved = moveNavPage(layout, '/watchlist', 'group:research')
    expect(moved.items.some(x => x.id === '/watchlist')).toBe(false)
    expect(moved.items[1]).toMatchObject({ children: [
      { type: 'page', id: '/analysis/auction' }, { type: 'page', id: '/company/offline' }, { type: 'page', id: '/watchlist' },
    ] })
    expect(moveNavPage(moved, '/watchlist', null).items.at(-1)?.id).toBe('/watchlist')
    expect(moveNavPage(layout, '/', 'group:research')).toEqual(layout)
    expect(moveNavPage(layout, '/watchlist', 'missing')).toEqual(layout)
  })
  it('dissolves a group at its original position without deleting its children', () => {
    expect(dissolveNavGroup(layout, 'group:research').items.map(x => x.id))
      .toEqual(['/', '/analysis/auction', '/company/offline', '/watchlist', '/screener'])
  })
  it('builds recommended workflow groups, omits empty groups, excludes settings, and preserves offline refs', () => {
    const sampleEntries = [
      '/', '/watchlist', '/indices', '/screener', '/backtest', '/data',
      '/analysis/custom', '/settings',
    ].map(id => ({ id, visible: true }))
    const existing: NavLayout = {
      v: 1,
      items: [
        { type: 'page', id: '/' },
        { type: 'group', id: 'group:old', label: '旧组', children: [{ type: 'page', id: '/company/offline' }] },
      ],
    }
    const built = buildRecommendedNavLayout(sampleEntries, existing)
    expect(built.items[0]).toEqual({ type: 'page', id: '/' })
    expect(built.items[1]).toEqual({ type: 'page', id: '/watchlist' })
    expect(built.items.flatMap(navPageIds)).not.toContain('/settings')
    const groupIds = built.items.filter(x => x.type === 'group').map(x => x.id)
    expect(groupIds).toEqual([
      'group:market-pulse',
      'group:research-picking',
      'group:backtest-training',
      'group:system-tools',
    ])
    expect(groupIds).not.toContain('group:trend-tactics')
    expect(built.items.slice(-2)).toEqual([
      { type: 'page', id: '/analysis/custom' },
      { type: 'page', id: '/company/offline' },
    ])
    expect(RECOMMENDED_NAV_GROUPS.length).toBe(8)
  })
  it('includes group:knowledge in recommended layout when knowledge routes exist and injects it before system-tools on saved grouped layouts', () => {
    const knowledgePages = [...KNOWLEDGE_GROUP_SPEC.pages]
    const allEntries = ['/', '/watchlist', ...knowledgePages, '/data'].map(id => ({ id, visible: true }))
    const built = buildRecommendedNavLayout(allEntries)
    const groupIds = built.items.filter(x => x.type === 'group').map(x => x.id)
    expect(groupIds).toEqual(['group:knowledge', 'group:system-tools'])

    const savedGrouped: NavLayout = {
      v: 1,
      items: [
        { type: 'page', id: '/' },
        { type: 'group', id: 'group:custom', label: '自定义', children: [{ type: 'page', id: '/watchlist' }] },
        { type: 'group', id: 'group:system-tools', label: '系统与工具', children: [{ type: 'page', id: '/data' }] },
      ],
    }
    const resolved = resolveNavLayout(savedGrouped, allEntries)
    const resolvedGroups = resolved.items.filter(x => x.type === 'group').map(x => x.id)
    expect(resolvedGroups).toEqual(['group:custom', 'group:knowledge', 'group:system-tools'])

    const withDissolved: NavLayout = {
      v: 1,
      items: [
        { type: 'page', id: '/' },
        { type: 'group', id: 'group:custom', label: '自定义', children: [{ type: 'page', id: '/watchlist' }] },
        { type: 'page', id: '/knowledge/kline' },
      ],
    }
    const keptDissolved = resolveNavLayout(withDissolved, allEntries)
    expect(keptDissolved.items.some(x => x.type === 'group' && x.id === 'group:knowledge')).toBe(false)

    const savedFlat: NavLayout = { v: 1, items: [{ type: 'page', id: '/' }, { type: 'page', id: '/watchlist' }] }
    const keptFlat = resolveNavLayout(savedFlat, allEntries)
    expect(keptFlat.items.some(x => x.type === 'group' && x.id === 'group:knowledge')).toBe(false)

    // Existing saved group:knowledge with original 5 pages automatically absorbs /knowledge/macro and /knowledge/finance before /knowledge/masters
    const oldKnowledgeSaved: NavLayout = {
      v: 1,
      items: [
        { type: 'page', id: '/' },
        {
          type: 'group',
          id: 'group:knowledge',
          label: '投研知识库',
          children: [
            { type: 'page', id: '/knowledge/kline' },
            { type: 'page', id: '/knowledge/indicators' },
            { type: 'page', id: '/knowledge/methods' },
            { type: 'page', id: '/knowledge/strategies' },
            { type: 'page', id: '/knowledge/masters' },
          ],
        },
      ],
    }
    const upgraded = resolveNavLayout(oldKnowledgeSaved, allEntries)
    const upgradedKnowledge = upgraded.items.find(x => x.type === 'group' && x.id === 'group:knowledge')
    expect(upgradedKnowledge && upgradedKnowledge.type === 'group' ? upgradedKnowledge.children.map(c => c.id) : []).toEqual([
      '/knowledge/kline',
      '/knowledge/indicators',
      '/knowledge/methods',
      '/knowledge/strategies',
      '/knowledge/macro',
      '/knowledge/finance',
      '/knowledge/masters',
    ])
  })
  it('applies defaultGrouped only when both saved nav_layout and legacy nav_order are empty', () => {
    const sampleEntries = ['/', '/watchlist', '/screener', '/data'].map(id => ({ id, visible: true }))
    const grouped = resolveNavLayout(null, sampleEntries, [], { defaultGrouped: true })
    expect(grouped.items.some(x => x.type === 'group' && x.id === 'group:research-picking')).toBe(true)

    const withLegacy = resolveNavLayout(null, sampleEntries, ['/watchlist', '/screener'], { defaultGrouped: true })
    expect(withLegacy.items.some(x => x.type === 'group')).toBe(false)

    const withSavedFlat: NavLayout = { v: 1, items: [{ type: 'page', id: '/' }, { type: 'page', id: '/screener' }] }
    const keptFlat = resolveNavLayout(withSavedFlat, sampleEntries, [], { defaultGrouped: true })
    expect(keptFlat.items.some(x => x.type === 'group')).toBe(false)
  })
  it('places /journal right after /review in monitor-portfolio group and saved layouts', () => {
    const routes = ['/', '/monitor', '/review', '/journal', '/data'].map(id => ({ id, visible: true }))
    const built = buildRecommendedNavLayout(routes)
    const monitorGroup = built.items.find(x => x.type === 'group' && x.id === 'group:monitor-portfolio')
    expect(monitorGroup && monitorGroup.type === 'group' ? monitorGroup.children.map(c => c.id) : []).toEqual([
      '/monitor', '/review', '/journal',
    ])

    const savedGroup: NavLayout = {
      v: 1,
      items: [
        { type: 'page', id: '/' },
        { type: 'group', id: 'group:monitor-portfolio', label: '监控与持仓', children: [{ type: 'page', id: '/review' }] },
      ],
    }
    const upgraded = resolveNavLayout(savedGroup, routes)
    const g = upgraded.items.find(x => x.type === 'group' && x.id === 'group:monitor-portfolio')
    expect(g && g.type === 'group' ? g.children.map(c => c.id) : []).toEqual(['/review', '/journal'])
  })
  it('orders trend-tactics immediately before research-picking in the recommended workflow layout', () => {
    const routes = [
      '/', '/indices', '/limit-ladder', '/research/observation', '/screener', '/backtest', '/data',
    ].map(id => ({ id, visible: true }))
    const built = buildRecommendedNavLayout(routes)
    const groupIds = built.items.filter(x => x.type === 'group').map(x => x.id)
    expect(groupIds).toEqual([
      'group:market-pulse',
      'group:sectors-themes',
      'group:trend-tactics',
      'group:research-picking',
      'group:backtest-training',
      'group:system-tools',
    ])
  })
})
