import type { PetManifest } from './contracts'

const SIZE_LIMIT = 20 * 1024 * 1024
const encoder = new TextEncoder()
const table = Uint32Array.from({ length: 256 }, (_, value) => {
  for (let bit = 0; bit < 8; bit++) value = (value >>> 1) ^ (value & 1 ? 0xedb88320 : 0)
  return value
})

export async function makePetZip(manifest: PetManifest, images: Record<string, Blob>) {
  const files = await Promise.all(Object.entries({ 'pet.json': new Blob([JSON.stringify(manifest, null, 2)]), ...images })
    .map(async ([name, blob]) => ({ name: encoder.encode(name), bytes: new Uint8Array(await blob.arrayBuffer()) })))
  const size = files.reduce((sum, { name, bytes }) => sum + 76 + name.length * 2 + bytes.length, 22)
  if (size > SIZE_LIMIT) throw new Error('桌宠包超过 20 MiB')
  const buffer = new ArrayBuffer(size)
  const view = new DataView(buffer)
  const output = new Uint8Array(buffer)
  const short = (offset: number, value: number) => view.setUint16(offset, value, true)
  const word = (offset: number, value: number) => view.setUint32(offset, value, true)
  const central = size - 22 - files.reduce((sum, file) => sum + 46 + file.name.length, 0)
  let record = 0
  let index = central
  for (const { name, bytes } of files) {
    const crc = bytes.reduce((value, byte) => (value >>> 8) ^ table[(value ^ byte) & 0xff], 0xffffffff) ^ 0xffffffff
    word(record, 0x04034b50); short(record + 4, 20); short(record + 12, 33)
    word(record + 14, crc); word(record + 18, bytes.length); word(record + 22, bytes.length)
    short(record + 26, name.length)
    output.set(name, record + 30); output.set(bytes, record + 30 + name.length)
    word(index, 0x02014b50); short(index + 4, 20); short(index + 6, 20); short(index + 14, 33)
    word(index + 16, crc); word(index + 20, bytes.length); word(index + 24, bytes.length)
    short(index + 28, name.length); word(index + 42, record); output.set(name, index + 46)
    record += 30 + name.length + bytes.length
    index += 46 + name.length
  }
  word(index, 0x06054b50)
  short(index + 8, files.length); short(index + 10, files.length)
  word(index + 12, index - central); word(index + 16, central)
  return new File([buffer], `${manifest.id}.zip`, { type: 'application/zip' })
}

function png(canvas: HTMLCanvasElement) {
  return new Promise<Blob>((resolve, reject) => canvas.toBlob(blob => blob ? resolve(blob) : reject(new Error('无法生成 PNG')), 'image/png'))
}

export async function prepareImage(file: Blob, rows: number, cols: number,
  background: 'keep' | 'white' | 'green', x: number, y: number) {
  const bitmap = await createImageBitmap(file)
  try {
    if (Math.max(bitmap.width, bitmap.height) > 4096 || bitmap.width % cols || bitmap.height % rows) {
      throw new Error('图集不得超过 4096×4096，且宽高必须能被网格整除')
    }
    const canvas = document.createElement('canvas')
    canvas.width = bitmap.width
    canvas.height = bitmap.height
    const context = canvas.getContext('2d', { willReadFrequently: background !== 'keep' })
    if (!context) throw new Error('此浏览器无法处理图片')
    const width = bitmap.width / cols
    const height = bitmap.height / rows
    for (let row = 0; row < rows; row++) for (let col = 0; col < cols; col++) {
      const left = col * width
      const top = row * height
      context.save()
      context.beginPath()
      context.rect(left, top, width, height)
      context.clip()
      context.drawImage(bitmap, left, top, width, height, left + x, top + y, width, height)
      context.restore()
    }
    if (background !== 'keep') {
      const image = context.getImageData(0, 0, canvas.width, canvas.height)
      for (let pixel = 0; pixel < image.data.length; pixel += 4) {
        const [r, g, b] = [image.data[pixel], image.data[pixel + 1], image.data[pixel + 2]]
        if (background === 'white' ? r >= 240 && g >= 240 && b >= 240 : g >= 160 && g - r >= 70 && g - b >= 70) image.data[pixel + 3] = 0
      }
      context.putImageData(image, 0, 0)
    }
    return png(canvas)
  } finally { bitmap.close() }
}

export async function makeAvatar(sheet: Blob, rows: number, cols: number) {
  const bitmap = await createImageBitmap(sheet)
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 128
  const context = canvas.getContext('2d')
  try {
    if (!context) throw new Error('无法生成皮肤头像')
    const w = bitmap.width / cols
    const h = bitmap.height / rows
    const ratio = 128 / Math.max(w, h)
    context.drawImage(bitmap, 0, 0, w, h, (128 - w * ratio) / 2, 128 - h * ratio, w * ratio, h * ratio)
    return png(canvas)
  } finally { bitmap.close() }
}
