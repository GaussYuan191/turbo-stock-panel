import { queryOptions } from '@tanstack/react-query'
import { request } from '@/lib/api'
import { QK } from '@/lib/queryKeys'
import type { PetManifest } from './contracts'

export type PetSkin = PetManifest & { builtin?: boolean }

const BASE = '/api/custom/desktop-pets'
export const petAsset = (id: string, name: string) => `${BASE}/${encodeURIComponent(id)}/${encodeURIComponent(name)}`
export const petSkinsQuery = queryOptions({
  queryKey: QK.desktopPets,
  queryFn: () => request<{ items: PetSkin[] }>(BASE, { quiet: true }),
  staleTime: 60_000,
  retry: false,
})

export function installPet(file: File) {
  const body = new FormData()
  body.append('file', file)
  return request<PetManifest>(BASE, { method: 'POST', body, quiet: true })
}

export const uninstallPet = (id: string) =>
  request<{ ok: boolean }>(`${BASE}/${encodeURIComponent(id)}`, { method: 'DELETE', quiet: true })
