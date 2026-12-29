import type { FrontendExtensionModule } from './types'
import { loadFrontendExtensions, type LoadFrontendExtensionsOptions } from './registry'

const modules = import.meta.glob<FrontendExtensionModule>(
  '../custom/*/extension.tsx',
)

export async function initializeFrontendExtensions(options?: LoadFrontendExtensionsOptions) {
  await loadFrontendExtensions(modules, options)
}
