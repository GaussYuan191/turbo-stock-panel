import { useEffect, useMemo, useRef, useState } from 'react'
import type { PetActionSlot, PetManifest } from './contracts'
import { actionCaption } from './memes'
import { resolveAction } from './petStateMachine'

export function PetRenderer({ slot, sequence, active, manifest, asset, hideCaption }: {
  slot: PetActionSlot; sequence?: readonly PetActionSlot[]; active: boolean; manifest?: PetManifest; asset?: (name: string) => string
  hideCaption?: boolean
}) {
  const clips = useMemo(() => sequence?.filter(clip => manifest?.actions[clip]), [manifest, sequence])
  const [progress, setProgress] = useState<{ clips: PetActionSlot[]; index: number }>()
  const clipIndex = progress && progress.clips === clips ? progress.index : 0
  const pose = clips?.[clipIndex] ?? (manifest ? resolveAction(slot, manifest) : slot)
  const action = manifest?.actions[pose]
  const sheet = action && manifest?.sheets[action.sheet]
  const url = action && asset?.(action.sheet)
  const canvas = useRef<HTMLCanvasElement>(null)
  const mode = manifest?.render_mode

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
      window.clearTimeout(timer)
      if (!bitmap.complete || !bitmap.naturalWidth) return
      draw(0)
      if (!active || reduced.matches) return
      const next = clips && clipIndex + 1 < clips.length
        ? () => setProgress({ clips, index: clipIndex + 1 }) : undefined
      if (pose === 'sleep' || action.frames <= 1 || mode !== 'spritesheet') {
        if (next) timer = window.setTimeout(next, 900)
        return
      }
      let frame = 0
      const fps = Math.min(action.fps, pose === 'idle' ? 6 : 14)
      const tick = () => {
        frame++
        if (frame === action.frames && (next || !action.loop)) {
          if (next) timer = window.setTimeout(next, 400)
          return
        }
        draw(frame % action.frames)
        timer = window.setTimeout(tick, 1000 / fps)
      }
      timer = window.setTimeout(tick, 1000 / fps)
    }
    bitmap.onload = start
    bitmap.src = url
    reduced.addEventListener('change', start)
    return () => { bitmap.onload = null; window.clearTimeout(timer); reduced.removeEventListener('change', start) }
  }, [active, action, pose, sheet, url, mode, clips, clipIndex])

  if (!action || !sheet) return null
  const caption = hideCaption ? undefined : actionCaption(manifest, pose)
  return <>
    <canvas ref={canvas} width={256} height={256} className="watch-pet-sprite" data-pose={pose} aria-hidden="true" />
    {caption && <span className="watch-pet-caption">
      <strong>{caption[0]}</strong>{caption[1] && <small lang="en">{caption[1]}</small>}
    </span>}
  </>
}
