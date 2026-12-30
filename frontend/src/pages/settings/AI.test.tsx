// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { SettingsState } from '@/lib/api'
import { SettingsAIPanel } from './AI'

const mocks = vi.hoisted(() => ({ settings: { data: {} as Partial<SettingsState> } }))
vi.mock('@/lib/useSharedQueries', () => ({ useSettings: () => mocks.settings }))

let root: Root
let client: QueryClient
let host: HTMLDivElement

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  mocks.settings.data = {
    ai_provider: 'codex_cli', ai_configured: true, ai_codex_command: 'codex',
    ai_codex_model: '', ai_codex_reasoning_effort: '',
  }
})

afterEach(() => {
  act(() => root?.unmount())
  client?.clear()
  host?.remove()
  vi.unstubAllGlobals()
})

async function setup() {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  await act(async () => root.render(
    <QueryClientProvider client={client}><MemoryRouter><SettingsAIPanel /></MemoryRouter></QueryClientProvider>,
  ))
}

async function click(label: string) {
  const button = [...host.querySelectorAll('button')].find(el => el.textContent?.trim() === label)
  expect(button).toBeTruthy()
  await act(async () => button!.click())
}

it('both test buttons show the complete routing error and clear it after a successful retry', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Method Not Allowed' }), { status: 405 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, model: 'codex_cli', response: 'OK' })))
  vi.stubGlobal('fetch', fetcher)
  await setup()
  await click('测试连接')
  expect(host.querySelector('[role=alert]')?.textContent).toContain('前后端版本一致')
  expect(host.querySelector('[role=alert]')?.textContent).toContain('POST /api/settings/ai/test')
  expect(host.querySelector('[role=status]')?.textContent).toContain('测试失败')
  await click('测试')
  expect(host.querySelector('[role=alert]')).toBeNull()
  expect(host.querySelector('[role=status]')?.textContent).toContain('连通成功')
  expect(fetcher).toHaveBeenCalledTimes(2)
  for (const [url, init] of fetcher.mock.calls) {
    expect(url).toBe('/api/settings/ai/test')
    expect(JSON.parse(init.body)).toEqual({ provider: 'codex_cli', model: '' })
  }
})

it('shows the full CLI login guidance without replacing it with a deployment error', async () => {
  const error = 'Codex CLI 调用失败: 401 Unauthorized\n请执行 codex login'
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: false, error }))))
  await setup()
  await click('测试')
  expect(host.querySelector('[role=alert]')?.textContent).toBe(error)
})

it('edits a saved OpenAI configuration under Custom without an OpenAI preset card', async () => {
  mocks.settings.data = {
    ai_provider: 'openai',
    ai_protocol: 'responses',
    ai_base_url: 'https://api.openai.com/v1',
    ai_model: 'saved-openai-model',
    ai_reasoning_effort: 'xhigh',
    has_ai_key: true,
    ai_configured: true,
  }
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true })))
  vi.stubGlobal('fetch', fetcher)
  await setup()

  const cards = [...host.querySelectorAll<HTMLButtonElement>('button[aria-pressed]')]
  expect(cards.some(card => card.textContent?.startsWith('OpenAI'))).toBe(false)
  const [custom, deepseek] = cards
  expect(custom.textContent).toContain('自定义')
  expect(custom.getAttribute('aria-pressed')).toBe('true')
  await act(async () => deepseek.click())
  await act(async () => custom.click())

  await click('保存配置')
  expect(fetcher).toHaveBeenCalledTimes(1)
  const [url, init] = fetcher.mock.calls[0]
  expect(url).toBe('/api/settings/ai')
  expect(JSON.parse(init.body)).toMatchObject({
    provider: 'openai', protocol: 'responses', base_url: 'https://api.openai.com/v1',
    model: 'saved-openai-model', reasoning_effort: 'xhigh',
  })
  expect(JSON.parse(init.body)).not.toHaveProperty('api_key')
})

it('excludes Modelflare and RunningHub sponsor presets and tests DeepSeek preset', async () => {
  mocks.settings.data = {
    ai_provider: 'openai_compat',
    ai_protocol: 'chat_completions',
    ai_base_url: 'https://api.deepseek.com',
    ai_model: 'deepseek-v4-pro',
    has_ai_key: false,
    ai_configured: false,
  }
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true, model: 'deepseek-v4-pro' })))
  vi.stubGlobal('fetch', fetcher)
  await setup()

  const text = host.textContent ?? ''
  expect(text).not.toContain('Modelflare')
  expect(text).not.toContain('RunningHub')
  expect(text).not.toContain('优惠')

  const cards = [...host.querySelectorAll<HTMLButtonElement>('button[aria-pressed]')]
  const deepseek = cards.find(c => c.textContent?.includes('DeepSeek'))!
  expect(deepseek).toBeTruthy()
  await act(async () => deepseek.click())

  expect(host.querySelector<HTMLInputElement>('input[placeholder^="https://"]')?.value).toBe('https://api.deepseek.com')
  expect(host.querySelector<HTMLInputElement>('input[placeholder="deepseek-chat"]')?.value).toBe('deepseek-v4-pro')

  const keyInput = host.querySelector<HTMLInputElement>('input[type="password"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(keyInput, 'test-deepseek-key')
    keyInput.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await click('测试连接')

  expect(fetcher).toHaveBeenCalledTimes(1)
  const [url, init] = fetcher.mock.calls[0]
  expect(url).toBe('/api/settings/ai/test')
  expect(JSON.parse(init.body)).toEqual({
    provider: 'openai_compat', protocol: 'chat_completions', base_url: 'https://api.deepseek.com',
    model: 'deepseek-v4-pro', api_key: 'test-deepseek-key',
  })
  expect(host.querySelector('[role=status]')?.textContent).toContain('连通成功')
})

it('selects, tests, and saves Claude Code CLI and Gemini CLI presets', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, model: 'claude-sonnet-4-6', response: 'OK' })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, ai_provider: 'claude_cli', ai_claude_model: 'claude-sonnet-4-6', ai_claude_command: 'claude', ai_configured: true })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, model: 'gemini-2.5-pro', response: 'OK' })))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ok: true, ai_provider: 'gemini_cli', ai_gemini_model: 'gemini-2.5-pro', ai_gemini_command: 'gemini', ai_configured: true })))
  vi.stubGlobal('fetch', fetcher)
  await setup()

  const cards = [...host.querySelectorAll<HTMLButtonElement>('button[aria-pressed]')]
  const claudeCard = cards.find(c => c.textContent?.includes('Claude Code CLI'))!
  const geminiCard = cards.find(c => c.textContent?.includes('Gemini CLI'))!
  expect(claudeCard).toBeTruthy()
  expect(geminiCard).toBeTruthy()

  await act(async () => claudeCard.click())
  const claudeChip = [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === 'claude-sonnet-4-6')!
  await act(async () => claudeChip.click())
  await click('测试连接')
  await click('保存配置')

  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual({
    provider: 'claude_cli', model: 'claude-sonnet-4-6',
  })
  expect(JSON.parse(fetcher.mock.calls[1][1].body)).toMatchObject({
    provider: 'claude_cli', model: 'claude-sonnet-4-6', claude_command: 'claude',
  })

  await act(async () => geminiCard.click())
  const geminiChip = [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === 'gemini-2.5-pro')!
  await act(async () => geminiChip.click())
  await click('测试连接')
  const saveBtn = [...host.querySelectorAll('button')].find(el => {
    const t = el.textContent?.trim()
    return t === '保存配置' || t === '已保存'
  })
  expect(saveBtn).toBeTruthy()
  await act(async () => saveBtn!.click())

  expect(JSON.parse(fetcher.mock.calls[2][1].body)).toEqual({
    provider: 'gemini_cli', model: 'gemini-2.5-pro',
  })
  expect(JSON.parse(fetcher.mock.calls[3][1].body)).toMatchObject({
    provider: 'gemini_cli', model: 'gemini-2.5-pro', gemini_command: 'gemini',
  })
})
