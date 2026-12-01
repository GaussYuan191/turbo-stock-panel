import { useEffect, useRef } from 'react'
import owl from '../owl-sprite.png'
import { CORE_ACTIONS, type PetActionSlot, type PetManifest } from './contracts'
import { resolveAction } from './petStateMachine'

export const OWL: PetManifest = {
  format: 'tick-desktop-pet', version: 1, id: 'owl', name: '盯盘猫头鹰', render_mode: 'sticker_rig',
  sheets: { 'sprite.png': { rows: 2, cols: 3 } },
  actions: Object.fromEntries(CORE_ACTIONS.map((slot, start) =>
    [slot, { sheet: 'sprite.png', start, frames: 1, fps: 1, loop: true }])),
  fallback: {},
}

export function PetRenderer({ slot, active, manifest = OWL, asset }: {
  slot: PetActionSlot; active: boolean; manifest?: PetManifest; asset?: (name: string) => string
}) {
  const pose = resolveAction(slot, manifest)
  const action = manifest.actions[pose]
  const sheet = action && manifest.sheets[action.sheet]
  const url = action && (asset?.(action.sheet) ?? owl)
  const canvas = useRef<HTMLCanvasElement>(null)
  const canvasMode = manifest !== OWL

  useEffect(() => {
    const element = canvas.current
    if (!element || !action || !sheet || !url) return
    const context = element.getContext('2d')
    if (!context) return
    const bitmap = new Image()
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    let timer: number | undefined
    const draw = (frame: number) => {
      const width = bitmap.naturalWidth / sheet.cols
      const height = bitmap.naturalHeight / sheet.rows
      const index = action.start + frame
      context.clearRect(0, 0, element.width, element.height)
      const ratio = Math.min(element.width / width, element.height / height)
      const targetWidth = width * ratio
      const targetHeight = height * ratio
      context.drawImage(bitmap, (index % sheet.cols) * width, Math.floor(index / sheet.cols) * height,
        width, height, (element.width - targetWidth) / 2, element.height - targetHeight, targetWidth, targetHeight)
    }
    const start = () => {
      window.clearInterval(timer)
      if (!bitmap.complete || !bitmap.naturalWidth) return
      draw(0)
      if (!active || reduced.matches || pose === 'sleep' || action.frames <= 1 || manifest.render_mode !== 'spritesheet') return
      let frame = 0
      const fps = Math.min(action.fps, pose === 'idle' ? 6 : 14)
      timer = window.setInterval(() => {
        frame++
        if (frame === action.frames && !action.loop) { window.clearInterval(timer); return }
        draw(frame % action.frames)
      }, 1000 / fps)
    }
    bitmap.onload = start
    bitmap.src = url
    reduced.addEventListener('change', start)
    return () => { bitmap.onload = null; window.clearInterval(timer); reduced.removeEventListener('change', start) }
  }, [active, action, pose, sheet, url, manifest.render_mode])

  if (!action || !sheet) return null
  if (canvasMode) return <canvas ref={canvas} width={256} height={256} className="watch-pet-sprite" data-pose={pose} aria-hidden="true" />
  const position = (index: number, count: number) => count > 1 ? index * 100 / (count - 1) : 50
  return <span className="watch-pet-sprite" data-pose={pose} aria-hidden="true" style={{
    backgroundImage: `url("${url}")`,
    backgroundSize: `${sheet.cols * 100}% ${sheet.rows * 100}%`,
    backgroundPosition: `${position(action.start % sheet.cols, sheet.cols)}% ${position(Math.floor(action.start / sheet.cols), sheet.rows)}%`,
  }} />
}
