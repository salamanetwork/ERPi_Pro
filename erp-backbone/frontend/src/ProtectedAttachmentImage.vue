<template>
  <img
    v-if="blobUrl"
    :src="blobUrl"
    :alt="alt"
    :class="imgClass"
    @click="$emit('click')"
  />
  <span v-else-if="failed" class="att-locked-badge">🔒 {{ alt }}</span>
  <span v-else class="att-loading-badge">⏳ {{ alt }}</span>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{
  src: string
  alt?: string
  imgClass?: string
}>()

defineEmits<{ (e: 'click'): void }>()

const blobUrl = ref<string | null>(null)
const failed = ref(false)

function revokeCurrent() {
  if (blobUrl.value) {
    URL.revokeObjectURL(blobUrl.value)
    blobUrl.value = null
  }
}

async function loadProtectedImage(url: string) {
  revokeCurrent()
  failed.value = false
  if (!url) return
  try {
    const path = url.startsWith('/api/') ? url : '/api' + url
    const res = await fetch(path, { method: 'GET', credentials: 'same-origin' })
    if (!res.ok) {
      failed.value = true
      return
    }
    const b = await res.blob()
    blobUrl.value = URL.createObjectURL(b)
  } catch {
    failed.value = true
  }
}


watch(() => props.src, (val) => {
  loadProtectedImage(val)
}, { immediate: true })

onMounted(() => {
  if (!blobUrl.value && !failed.value && props.src) {
    loadProtectedImage(props.src)
  }
})

onBeforeUnmount(() => {
  revokeCurrent()
})
</script>

<style scoped>
.att-locked-badge,
.att-loading-badge {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.78rem;
  color: var(--muted, #94a3b8);
}
</style>
