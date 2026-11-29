// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { api } from './api'
import { cancelAnalysis, startAnalysis, useDialogTask } from './stockAnalysisStore'

it('中止时取消正在读取的流，不保存未完成报告，并可重新分析', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const save = vi.spyOn(api, 'stockAnalysisReportSave')
  let aborted = false
  const stream = vi.spyOn(api, 'stockAnalyzeStream').mockImplementation(async function* (_symbol, _focus, signal) {
    yield { type: 'delta', content: '未完成内容' }
    await new Promise<void>(resolve => signal!.addEventListener('abort', () => { aborted = true; resolve() }, { once: true }))
  })
  let task: ReturnType<typeof useDialogTask>['task'] = null
  function Observer() { task = useDialogTask().task; return null }
  const element = document.createElement('div')
  const root = createRoot(element)
  await act(async () => { root.render(<Observer />) })
  let id = ''
  await act(async () => { id = (await startAnalysis('600000.SH', '测试')).id!; await Promise.resolve() })
  expect(task).toMatchObject({ phase: 'streaming', content: '未完成内容' })
  await act(async () => { cancelAnalysis(id); await Promise.resolve() })
  expect(aborted).toBe(true)
  expect(task).toMatchObject({ phase: 'cancelled' })
  expect(save).not.toHaveBeenCalled()
  await act(async () => { const next = await startAnalysis('600000.SH', '测试'); expect(next.id).not.toBe(id); cancelAnalysis(next.id!); await Promise.resolve() })
  act(() => root.unmount())
  stream.mockRestore()
  save.mockRestore()
})

it('流缺少完成事件时不会保存报告', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
  const save = vi.spyOn(api, 'stockAnalysisReportSave')
  const stream = vi.spyOn(api, 'stockAnalyzeStream').mockImplementation(async function* () {
    yield { type: 'delta', content: '截断的内容' }
  })
  let task: ReturnType<typeof useDialogTask>['task'] = null
  function Observer() { task = useDialogTask().task; return null }
  const root = createRoot(document.createElement('div'))
  await act(async () => { root.render(<Observer />) })
  await act(async () => { await startAnalysis('000002.SZ', '测试'); await new Promise(resolve => setTimeout(resolve, 0)) })
  expect(task).toMatchObject({ phase: 'error' })
  expect(save).not.toHaveBeenCalled()
  act(() => root.unmount())
  stream.mockRestore(); save.mockRestore()
})
