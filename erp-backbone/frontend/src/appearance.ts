import { computed, ref, watch, type Ref } from 'vue'
import type { Workspace } from './api'
import { activeScreen, visibleScreen } from './navigation'

export const palettes = ['Default', 'System', 'Midnight', 'Snow', 'Graphite', 'Ocean', 'Emerald', 'Executive'] as const
export const densities = ['Compact', 'Comfortable', 'Spacious'] as const
export const accents = ['Default', 'Blue', 'Teal', 'Mint', 'Purple', 'Rose', 'Amber'] as const
export type Appearance = {
  palette: typeof palettes[number]
  density: typeof densities[number]
  accent: typeof accents[number]
  start: 'workspace' | 'applications'
}
export const defaults: Appearance = { palette: 'Default', density: 'Comfortable', accent: 'Default', start: 'workspace' }

function ids(items: unknown): string[] {
  return Array.isArray(items) ? [...new Set(items.filter(x => typeof x === 'string'))] : []
}

export function useAppearance(workspace: Ref<Workspace | undefined>, dark: Ref<boolean>) {
  const saved = ref({ ...defaults })
  const preview = ref<Appearance>()
  const favorites = ref<string[]>([])
  const recent = ref<string[]>([])
  const storageError = ref(false)
  const key = computed(() => 'erpi:applications:v1:' + workspace.value?.username)

  watch(key, () => {
    preview.value = undefined
    storageError.value = false
    saved.value = { ...defaults }
    favorites.value = []
    recent.value = []
    if (!workspace.value) return
    try {
      const data = JSON.parse(localStorage.getItem(key.value) || '{}')
      const options = data.appearance || {}
      if (palettes.includes(options.palette)) saved.value.palette = options.palette
      if (densities.includes(options.density)) saved.value.density = options.density
      if (accents.includes(options.accent)) saved.value.accent = options.accent
      if (options.start === 'applications') saved.value.start = options.start
      favorites.value = ids(data.favorites)
      recent.value = ids(data.recent).slice(0, 12)
    } catch { storageError.value = true }
  }, { immediate: true, flush: 'sync' })

  const current = computed(() => preview.value ?? saved.value)
  watch([current, dark, () => workspace.value?.theme, () => workspace.value?.username], ([options, systemDark, theme, username]) => {
    const html = document.documentElement
    const root = html.dataset
    if (!username) {
      const fallback = systemDark ? 'dark' : 'light'
      root.theme = fallback
      root.palette = 'Default'
      root.density = 'Comfortable'
      root.accent = 'Default'
      html.style.colorScheme = fallback
      return
    }
    const mode = options.palette === 'Default' ? theme : options.palette.toLowerCase()
    const resolvedTheme = !mode || mode === 'system' ? (systemDark ? 'dark' : 'light')
      : ['snow', 'light'].includes(mode) ? 'light' : 'dark'
    root.theme = resolvedTheme
    root.palette = options.palette
    root.density = options.density
    root.accent = options.accent
    html.style.colorScheme = resolvedTheme
  }, { immediate: true, deep: true })

  function persist() {
    if (!workspace.value) return
    try {
      localStorage.setItem(key.value, JSON.stringify({
        appearance: saved.value, favorites: favorites.value, recent: recent.value,
      }))
      storageError.value = false
    } catch { storageError.value = true }
  }
  function save(value: Appearance) {
    saved.value = { ...value }
    preview.value = undefined
    persist()
  }
  function toggle(id: string) {
    favorites.value = favorites.value.includes(id)
      ? favorites.value.filter(x => x !== id) : [id, ...favorites.value]
    persist()
  }
  function move(id: string, target: string) {
    const items = [...favorites.value]
    const from = items.indexOf(id)
    const to = items.indexOf(target)
    if (from < 0 || to < 0 || from === to) return
    items.splice(from, 1)
    items.splice(to, 0, id)
    favorites.value = items
    persist()
  }
  function visited(path: string, plans: boolean) {
    const id = activeScreen(path, plans)
    if (!workspace.value || !id || id === 'applications' || !visibleScreen(workspace.value, id)) return
    recent.value = [id, ...recent.value.filter(x => x !== id)].slice(0, 12)
    persist()
  }
  return { saved, preview, favorites, recent, storageError, save, toggle, move, visited }
}
