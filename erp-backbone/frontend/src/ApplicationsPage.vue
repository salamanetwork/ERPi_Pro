<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { accents, defaults, densities, palettes, type useAppearance } from './appearance'
import type { Workspace } from './api'
import { locale, t } from './i18n'
import { groups, screenVisible } from './navigation'

const props = defineProps<{ workspace: Workspace, reports?: string, studio: ReturnType<typeof useAppearance> }>()
const { favorites, recent, saved, preview, storageError, save, toggle } = props.studio
const route = useRoute()
const router = useRouter()
const dragging = ref('')
const drawer = ref<HTMLDialogElement>()
const filters = ['All apps', 'Favorites', 'Recent'] as const
const filter = ref<typeof filters[number]>('All apps')
const query = ref('')
const icons: Record<string, string> = {
  general: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  inventory: 'M12 2 2 7v10l10 5 10-5V7zM2 7l10 5 10-5M12 12v10M7 4.5l10 5',
  procurement: 'M2 3h3l3 13h11l3-10H6M8 10h12M11 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0M20 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
  maintenance: 'M21 5l-4 4-3-3 4-4a6 6 0 0 0-8 7L3 16a3 3 0 0 0 5 5l7-7a6 6 0 0 0 6-9Z',
  finance: 'M2 9 12 3l10 6H2ZM5 12v6m7-6v6m7-6v6M2 21h20',
  sales: 'M3 4v17h18M6 15l5-5 3 3 7-8m-6 0h6v6',
  hr: 'M15 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM3 21a8 7 0 0 1 16 0ZM18 4q6 4 0 7M19 14q4 2 3 6',
  admin: 'M12 2 3 6v6q1 7 9 10 8-3 9-10V6ZM8 12l3 3 5-6',
  projects: 'M2 19V5h8l3 3h9v11ZM2 11h20',
  helpdesk: 'M3 13v-2a9 9 0 0 1 18 0v7q0 4-9 4M3 12h4v7H3zM17 12h4v7h-4z',
  scheduling: 'M3 5h18v16H3ZM3 10h18M8 2v5M16 2v5M8 15h1M14 15h1',
}
const apps = computed(() => groups.flatMap((group, index) => group.screens
  .filter(s => s.id !== 'applications' && screenVisible(props.workspace, s) && (s.id !== 'reports' || props.reports))
  .map(s => ({
    id: s.id,
    title: locale.value === 'ar' && s.labelAr ? s.labelAr : t(s.label),
    path: s.id === 'reports' ? props.reports! : s.path,
    icon: icons[s.id] || icons[group.id] || icons.general,
    hue: (index * 59 + 161) % 360,
    keywords: [s.label, s.labelAr, t(group.label), s.id].join(' '),
  }))))
const cards = computed(() => {
  const order = filter.value === 'Recent' ? recent.value : favorites.value
  const list = filter.value === 'All apps' ? apps.value :
    order.flatMap(id => apps.value.filter(app => app.id === id))
  const term = query.value.trim().toLocaleLowerCase()
  return list.filter(app => (app.title + ' ' + app.keywords).toLocaleLowerCase().includes(term))
})
function open() {
  preview.value = { ...saved.value }
  drawer.value?.showModal()
}
function commit() {
  if (preview.value) save(preview.value)
  drawer.value?.close()
}
onMounted(() => {
  if (route.query.appearance !== '1') return
  open()
  const query = { ...route.query }
  delete query.appearance
  void router.replace({ path: route.path, query, hash: route.hash })
})
onBeforeUnmount(() => { preview.value = undefined })
</script>

<template>
  <section class="launch">
    <div class="launch-line">
      <h1>{{ t('Applications') }}</h1>
      <button class="secondary" @click="open">{{ t('Appearance') }}</button>
    </div>
    <div class="launch-line app-filters">
      <div>
        <button v-for="key in filters" :key="key" :aria-pressed="filter === key" @click="filter = key">{{ t(key) }}</button>
      </div>
      <input type="search" v-model="query" :placeholder="t('Search')" :aria-label="t('Search')">
    </div>
    <p role="alert" v-if="storageError">{{ t('Device storage unavailable') }}</p>
    <div class="app-grid">
      <article v-for="(app, index) in cards" :key="app.id" class="panel app-tile"
        @dragover.prevent @drop.prevent="studio.move(dragging, app.id)">
        <div class="app-order" v-if="filter === 'Favorites' && !query">
          <span draggable="true" :title="t('Drag')" @dragstart="dragging = app.id; $event.dataTransfer?.setData('text/plain', app.id)" @dragend="dragging = ''">⠿</span>
          <button :aria-label="t('Move up') + ' ' + app.title" :disabled="!index" @click="studio.move(app.id, cards[index - 1].id)">↑</button>
          <button :aria-label="t('Move down') + ' ' + app.title" :disabled="index === cards.length - 1" @click="studio.move(app.id, cards[index + 1].id)">↓</button>
        </div>
        <RouterLink :to="app.path">
          <svg viewBox="0 0 24 24" aria-hidden="true" :style="{ '--hue': app.hue }">
            <path :d="app.icon" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" fill="currentColor" fill-opacity=".12"/>
          </svg>
          {{ app.title }}
        </RouterLink>
        <button class="app-star" :aria-label="t('Favorites') + ' · ' + app.title"
          :aria-pressed="favorites.includes(app.id)" @click="toggle(app.id)">{{ favorites.includes(app.id) ? '★' : '☆' }}</button>
      </article>
    </div>
    <p v-if="!cards.length" role="status">{{ t('No matching applications') }}</p>
    <dialog ref="drawer" class="appearance-drawer" aria-labelledby="appearance-title" @close="preview = undefined">
      <template v-if="preview">
        <div class="launch-line">
          <h2 id="appearance-title">{{ t('Appearance') }}</h2>
          <button class="secondary" :aria-label="t('Close')" @click="drawer?.close()">×</button>
        </div>
        <fieldset><legend>{{ t('Theme') }}</legend>
          <div class="palette-grid">
            <button v-for="name in palettes" :key="name" :data-palette="name" :aria-pressed="preview.palette === name"
              @click="preview.palette = name"><span class="sample" aria-hidden="true"></span>{{ t(name) }}</button>
          </div>
        </fieldset>
        <fieldset><legend>{{ t('Accent color') }}</legend>
          <div class="accent-list">
            <button v-for="color in accents" :key="color" :data-accent="color" :title="t(color)" :aria-label="t(color)"
              :aria-pressed="preview.accent === color" @click="preview.accent = color">{{ preview.accent === color ? '✓' : '' }}</button>
          </div>
        </fieldset>
        <label>{{ t('Density') }}
          <select v-model="preview.density"><option v-for="item in densities" :key="item" :value="item">{{ t(item) }}</option></select>
        </label>
        <label>{{ t('Start page') }}
          <select v-model="preview.start">
            <option value="workspace">{{ t('Workspace') }}</option>
            <option value="applications">{{ t('Applications') }}</option>
          </select>
        </label>
        <div class="launch-line">
          <button class="secondary" @click="preview = { ...defaults }">{{ t('Restore defaults') }}</button>
          <button class="primary" @click="commit">{{ t('Save changes') }}</button>
        </div>
      </template>
    </dialog>
  </section>
</template>
