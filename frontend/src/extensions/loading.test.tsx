// @vitest-environment jsdom
import { act, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import type { FrontendExtensionModule } from './types'

const loads = vi.hoisted(() => ({ paper: vi.fn(), abnormal: vi.fn() }))
vi.mock('../custom/paper/Page', () => {
  loads.paper()
  return { Paper: () => <div>模拟盘页面</div> }
})
vi.mock('../custom/abnormal/Page', () => {
  loads.abnormal()
  return { AbnormalMoves: () => <div>异动页面</div> }
})

afterEach(() => { vi.resetModules() })

it('注册菜单不加载页面；直接访问扩展路由只加载该页面', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const registry = await import('./registry')
  await registry.loadFrontendExtensions({
    paper: () => import('../custom/paper/extension'),
    abnormal: () => import('../custom/abnormal/extension'),
  })
  registry.finalizeFrontendExtensions(new Set(['/']))
  expect(loads.paper).not.toHaveBeenCalled()
  expect(loads.abnormal).not.toHaveBeenCalled()
  expect(registry.getFrontendExtensionNavigation().map(n => n.label).sort()).toEqual(['异动监控', '模拟盘'].sort())
  const container = document.createElement('div')
  const root = createRoot(container)
  try {
    await act(async () => root.render(
      <MemoryRouter initialEntries={['/paper']}>
        <Suspense fallback={<span>加载中</span>}>
          <Routes>{registry.getFrontendExtensionRoutes().map(route => {
            const Page = route.component
            return <Route key={route.id} path={route.path} element={<Page />} />
          })}</Routes>
        </Suspense>
      </MemoryRouter>,
    ))
    expect(container.textContent).toBe('模拟盘页面')
    expect(loads.paper).toHaveBeenCalledTimes(1)
    expect(loads.abnormal).not.toHaveBeenCalled()
  } finally {
    act(() => root.unmount())
  }
})

it('并发加载仍按源顺序处理重复 ID，隔离同步抛错的模块', async () => {
  const registry = await import('./registry')
  let finish!: (m: FrontendExtensionModule) => void
  const first = new Promise<FrontendExtensionModule>(resolve => { finish = resolve })
  const second = vi.fn(async () => ({ default: { id: 'test.same', apiVersion: 1 as const } }))
  const loading = registry.loadFrontendExtensions({
    z: second,
    a: () => first,
    broken: () => { throw new Error('bad module') },
  })
  await Promise.resolve()
  expect(second).toHaveBeenCalledTimes(1)
  finish({ default: {
    id: 'test.same', apiVersion: 1,
    routes: [{ id: 'first', path: '/first', component: () => null }],
  } })
  await loading
  registry.finalizeFrontendExtensions(new Set())
  expect(registry.getFrontendExtensionRoutes().map(r => r.path)).toEqual(['/first'])
  expect(registry.getFrontendExtensionLoadErrors().map(e => e.source)).toEqual(['broken', 'z'])
})

it('市场环境以官方扩展注册并使用原有路径', async () => {
  const registry = await import('./registry')
  await registry.loadFrontendExtensions({ regime: () => import('../custom/market-regime/extension') })
  registry.finalizeFrontendExtensions(new Set(['/']))
  const { getNavigationEntries } = await import('@/lib/navigation')
  expect(getNavigationEntries().filter(entry => entry.id === '/regime')).toMatchObject([{
    label: '市场环境', type: 'extension', arch: 'ext', extensionId: 'official.market-regime',
  }])
  expect(registry.getFrontendExtensionRoutes().map(route => route.path)).toEqual(['/regime'])
})

it('国家队持仓注册为独立页面，并使用页面路径作为菜单 ID', async () => {
  const registry = await import('./registry')
  await registry.loadFrontendExtensions({ nationalTeam: () => import('../custom/national-team/extension') })
  registry.finalizeFrontendExtensions(new Set(['/']))
  const { getNavigationEntries } = await import('@/lib/navigation')
  expect(getNavigationEntries().find(entry => entry.id === '/national-team')).toMatchObject({
    label: '国家队持仓', type: 'extension', to: '/national-team',
  })
})

it('个股详情标签标题为空或 ID 冲突时只拒绝对应扩展', async () => {
  const registry = await import('./registry')
  const tab = { name: 'stock-preview.tabs' as const, id: 'research', label: '研究', component: () => null }
  await registry.loadFrontendExtensions({
    a: async () => ({ default: { id: 'empty', apiVersion: 1, slots: [{ ...tab, label: '  ' }] } }),
    b: async () => ({ default: { id: 'valid', apiVersion: 1, slots: [tab] } }),
    c: async () => ({ default: { id: 'duplicate', apiVersion: 1, slots: [tab] } }),
  })
  registry.finalizeFrontendExtensions(new Set())
  expect(registry.getFrontendSlotRegistrations('stock-preview.tabs').map(tab => tab.extensionId)).toEqual(['valid'])
  expect(registry.getFrontendExtensionLoadErrors().map(e => [e.extensionId, e.error])).toEqual([
    ['empty', expect.stringContaining('label')],
    ['duplicate', expect.stringContaining('ID 重复')],
  ])
})

it('源码扩展挂起超时时只隔离故障模块，健康扩展正常挂载', async () => {
  const registry = await import('./registry')
  await Promise.race([
    registry.loadFrontendExtensions(
      {
        a_healthy: async () => ({
          default: {
            id: 'test.healthy',
            apiVersion: 1,
            routes: [{ id: 'healthy', path: '/healthy', component: () => null }],
          },
        }),
        b_hung: () => new Promise<FrontendExtensionModule>(() => {}),
      },
      { timeoutMs: 20 },
    ),
    new Promise((_, reject) => setTimeout(() => reject(new Error('启动被挂起的源码扩展阻塞')), 300)),
  ])
  registry.finalizeFrontendExtensions(new Set(['/']))
  expect(registry.getFrontendExtensionRoutes().map(r => r.path)).toEqual(['/healthy'])
  expect(registry.getFrontendExtensionLoadErrors()).toEqual([
    expect.objectContaining({
      source: 'b_hung',
      error: expect.stringContaining('超时'),
    }),
  ])
})

it('超时后迟到 resolve 或 reject 的模块不能改写已冻结的注册表', async () => {
  const registry = await import('./registry')
  let resolveLate!: (m: FrontendExtensionModule) => void
  let rejectLate!: (err: Error) => void
  const lateOk = new Promise<FrontendExtensionModule>(resolve => { resolveLate = resolve })
  const lateFail = new Promise<FrontendExtensionModule>((_, reject) => { rejectLate = reject })

  await registry.loadFrontendExtensions(
    {
      a_ok: async () => ({
        default: {
          id: 'test.ok',
          apiVersion: 1,
          routes: [{ id: 'ok', path: '/ok', component: () => null }],
        },
      }),
      b_late_ok: () => lateOk,
      c_late_fail: () => lateFail,
    },
    { timeoutMs: 20 },
  )
  registry.finalizeFrontendExtensions(new Set(['/']))

  resolveLate({
    default: {
      id: 'test.late',
      apiVersion: 1,
      routes: [{ id: 'late', path: '/late', component: () => null }],
    },
  })
  rejectLate(new Error('late boom'))
  await Promise.allSettled([lateOk, lateFail])
  await Promise.resolve()

  expect(registry.getFrontendExtensionRoutes().map(r => r.path)).toEqual(['/ok'])
  expect(registry.getFrontendExtensionLoadErrors().map(e => [e.source, e.error])).toEqual([
    ['b_late_ok', expect.stringContaining('超时')],
    ['c_late_fail', expect.stringContaining('超时')],
  ])
})

it('混合批次同时包含重复 ID、同步抛错、异步失败与超时时均按源顺序隔离', async () => {
  const registry = await import('./registry')
  await registry.loadFrontendExtensions(
    {
      a_winner: async () => ({
        default: {
          id: 'test.dup',
          apiVersion: 1,
          routes: [{ id: 'winner', path: '/winner', component: () => null }],
        },
      }),
      b_sync_throw: () => { throw new Error('sync boom') },
      c_async_reject: async () => { throw new Error('async boom') },
      d_timeout: () => new Promise<FrontendExtensionModule>(() => {}),
      e_loser: async () => ({
        default: {
          id: 'test.dup',
          apiVersion: 1,
          routes: [{ id: 'loser', path: '/loser', component: () => null }],
        },
      }),
    },
    { timeoutMs: 20 },
  )
  registry.finalizeFrontendExtensions(new Set(['/']))
  expect(registry.getFrontendExtensionRoutes().map(r => r.path)).toEqual(['/winner'])
  expect(registry.getFrontendExtensionLoadErrors().map(e => e.source)).toEqual([
    'b_sync_throw',
    'c_async_reject',
    'd_timeout',
    'e_loser',
  ])
})
