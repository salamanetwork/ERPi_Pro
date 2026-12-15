<script setup lang="ts">
import { computed } from 'vue'
import { t } from './i18n'

const p = defineProps<{
  page: number
  size: number
  count: number
  query?: string
  pageSizes?: number[]
}>()

const emit = defineEmits<{
  page: [number]
  size: [number]
  search: [string]
}>()

const sizes = computed(() => p.pageSizes ?? [10, 20, 30, 40, 50])
const last = computed(() => Math.max(1, Math.ceil(p.count / Math.max(1, p.size))))
const pageNumbers = computed(() => {
  const total = last.value
  const cur = Math.min(Math.max(1, p.page), total)
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages = new Set<number>([1, total, cur, cur - 1, cur + 1])
  return Array.from(pages).filter(n => n >= 1 && n <= total).sort((a, b) => a - b)
})
</script>

<template>
  <nav class="erp-toolbar" :aria-label="t('Table controls')">
    <label v-if="query !== undefined" class="erp-toolbar-search">
      <span>{{ t('Search') }}</span>
      <input
        type="search"
        :value="query"
        :placeholder="t('Fuzzy search...')"
        @input="emit('search', ($event.target as HTMLInputElement).value)"
      />
    </label>
    <slot />
    <label class="erp-toolbar-size">
      <span>{{ t('Rows per page') }}</span>
      <select
        :value="size"
        @change="emit('size', Number(($event.target as HTMLSelectElement).value))"
      >
        <option v-for="n in sizes" :key="n" :value="n">{{ n }}</option>
      </select>
    </label>
    <span class="erp-toolbar-count">{{ t('Total records') }} · {{ count }}</span>
    <div class="erp-toolbar-pager" role="group" :aria-label="t('Pagination')">
      <button type="button" :disabled="page <= 1" @click="emit('page', 1)">{{ t('First') }}</button>
      <button type="button" :disabled="page <= 1" @click="emit('page', page - 1)">{{ t('Previous') }}</button>
      <template v-for="(n, idx) in pageNumbers" :key="n">
        <span v-if="idx > 0 && n - pageNumbers[idx - 1]! > 1" aria-hidden="true">…</span>
        <button
          type="button"
          :aria-current="n === page ? 'page' : undefined"
          :class="{ active: n === page }"
          @click="emit('page', n)"
        >{{ n }}</button>
      </template>
      <button type="button" :disabled="page >= last" @click="emit('page', page + 1)">{{ t('Next') }}</button>
      <button type="button" :disabled="page >= last" @click="emit('page', last)">{{ t('Last') }}</button>
    </div>
  </nav>
</template>
