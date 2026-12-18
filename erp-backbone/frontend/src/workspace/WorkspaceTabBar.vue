<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { isRtl, t } from '../i18n'
import type { WorkspaceTabsController } from './useWorkspaceTabs'
import type { WorkspaceTabView } from './types'

const props = defineProps<{
  controller: WorkspaceTabsController
}>()

const emit = defineEmits<{
  (e: 'activate', tab: WorkspaceTabView): void
  (e: 'closed', keys: string[], nextActiveKey: string | null): void
}>()

const tabElements = ref<Map<string, HTMLButtonElement>>(new Map())
const listEl = ref<HTMLElement>()
const continueButtonEl = ref<HTMLButtonElement>()

function setTabRef(key: string, el: unknown) {
  if (el instanceof HTMLButtonElement) {
    tabElements.value.set(key, el)
  } else {
    tabElements.value.delete(key)
  }
}

const pending = computed(() => props.controller.pendingClose.value)
const notice = computed(() => props.controller.lastNotice.value)
const dirtyTargets = computed(() => {
  const req = pending.value
  if (!req) return []
  const set = new Set(req.dirtyKeys)
  return props.controller.tabs.value.filter(tab => set.has(tab.key))
})

watch(pending, async value => {
  if (value) {
    await nextTick()
    continueButtonEl.value?.focus()
  }
})

function onSelect(tab: WorkspaceTabView) {
  // TAB-008: Emit activation intent only; the navigation coordinator commits
  // activeKey strictly after router navigation succeeds.
  emit('activate', tab)
}

function focusTab(key: string | null) {
  if (!key) return
  void nextTick(() => {
    const el = tabElements.value.get(key)
    el?.focus()
    el?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  })
}

function onClose(tab: WorkspaceTabView) {
  const res = props.controller.closeTab(tab.key)
  if (res.ok) {
    emit('closed', res.closedKeys, res.nextActiveKey)
    focusTab(res.nextActiveKey)
  }
}

function onCancelClose() {
  const focusKey = pending.value?.targetKeys[0] ?? props.controller.activeKey.value
  props.controller.cancelPendingClose()
  focusTab(focusKey)
}

function onConfirmDiscard() {
  const res = props.controller.confirmPendingClose()
  if (res && res.ok) {
    emit('closed', res.closedKeys, res.nextActiveKey)
    focusTab(res.nextActiveKey)
  }
}

function onKeydown(event: KeyboardEvent, index: number) {
  const list = props.controller.tabs.value
  if (!list.length) return
  const forward = isRtl.value ? 'ArrowLeft' : 'ArrowRight'
  const backward = isRtl.value ? 'ArrowRight' : 'ArrowLeft'

  let nextIndex = -1
  if (event.key === forward) nextIndex = (index + 1) % list.length
  else if (event.key === backward) nextIndex = (index - 1 + list.length) % list.length
  else if (event.key === 'Home') nextIndex = 0
  else if (event.key === 'End') nextIndex = list.length - 1
  else if (event.key === 'Delete') {
    event.preventDefault()
    onClose(list[index])
    return
  } else {
    return
  }

  event.preventDefault()
  const target = list[nextIndex]
  onSelect(target)
  focusTab(target.key)
}

function tabPanelId(key: string): string {
  return `tabpanel-${key.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}

function tabButtonId(key: string): string {
  return `tab-${key.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}
</script>

<template>
  <div v-if="controller.tabs.value.length || notice" class="ws-tab-strip-wrap">
    <div v-if="notice" class="ws-tab-notice" role="status" aria-live="polite">
      <span>{{ t(notice.messageKey) }}</span>
      <button type="button" class="ws-tab-notice-close" :aria-label="t('Dismiss')" @click="controller.clearNotice()">×</button>
    </div>

    <div
      v-if="controller.tabs.value.length"
      ref="listEl"
      class="ws-tab-bar"
      role="tablist"
      :aria-label="t('Workspace tabs')"
    >
      <div
        v-for="(tab, index) in controller.tabs.value"
        :key="tab.key"
        class="ws-tab-item"
        :class="{ 'is-active': controller.activeKey.value === tab.key, 'is-dirty': tab.dirty }"
      >
        <button
          :id="tabButtonId(tab.key)"
          :ref="el => setTabRef(tab.key, el)"
          type="button"
          role="tab"
          class="ws-tab-trigger"
          :aria-selected="controller.activeKey.value === tab.key"
          :aria-controls="tabPanelId(tab.key)"
          :tabindex="controller.activeKey.value === tab.key ? 0 : -1"
          :title="controller.getTabTitle(tab)"
          @click="onSelect(tab)"
          @keydown="onKeydown($event, index)"
        >
          <span v-if="tab.dirty" class="ws-tab-dirty-dot" :aria-label="t('Unsaved changes')" :title="t('Unsaved changes')" />
          <span class="ws-tab-label">{{ controller.getTabTitle(tab) }}</span>
        </button>
        <button
          type="button"
          class="ws-tab-close"
          :aria-label="t('Close tab') + ': ' + controller.getTabTitle(tab)"
          :title="t('Close tab')"
          @click.stop="onClose(tab)"
        >×</button>
      </div>
    </div>

    <div v-if="pending" class="ws-tab-dialog-backdrop" role="presentation" @keydown.esc="onCancelClose">
      <div class="ws-tab-dialog" role="alertdialog" aria-modal="true" :aria-label="t('Unsaved changes')">
        <h2 class="ws-tab-dialog-title">{{ t('Unsaved changes') }}</h2>
        <p class="ws-tab-dialog-text">
          {{ pending.mode === 'single'
            ? t('This tab has unsaved changes. Discard them and close?')
            : t('Some tabs have unsaved changes. Review them before discarding.') }}
        </p>
        <ul v-if="dirtyTargets.length" class="ws-tab-dirty-list">
          <li v-for="item in dirtyTargets" :key="item.key">{{ controller.getTabTitle(item) }}</li>
        </ul>
        <div class="ws-tab-dialog-actions">
          <button ref="continueButtonEl" type="button" class="primary" @click="onCancelClose">
            {{ t('Continue Editing') }}
          </button>
          <button type="button" class="ws-tab-discard-btn" @click="onConfirmDiscard">
            {{ t('Discard Changes') }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ws-tab-strip-wrap {
  display: flex;
  flex-direction: column;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}

.ws-tab-notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.35rem 0.75rem;
  background: var(--warning-bg);
  color: var(--warning);
  border-bottom: 1px solid var(--border-subtle);
  font-size: 0.85rem;
}

.ws-tab-notice-close {
  background: transparent;
  border: 0;
  color: inherit;
  cursor: pointer;
  padding: 0.1rem 0.35rem;
  border-radius: 4px;
}

.ws-tab-bar {
  display: flex;
  align-items: stretch;
  gap: 0.2rem;
  padding: 0.25rem 0.5rem 0;
  overflow-x: auto;
  overflow-y: hidden;
  scrollbar-width: thin;
  scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);
}

.ws-tab-item {
  display: inline-flex;
  align-items: center;
  max-width: 14rem;
  min-width: 0;
  flex: 0 0 auto;
  background: var(--subtle);
  border: 1px solid var(--border-subtle);
  border-bottom: 0;
  border-radius: 6px 6px 0 0;
  color: var(--muted);
  transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease;
}

.ws-tab-item:hover {
  background: var(--hover);
  color: var(--ink);
}

.ws-tab-item.is-active {
  background: var(--canvas);
  color: var(--ink);
  border-color: var(--border-strong);
  box-shadow: inset 0 2px 0 var(--primary);
}

.ws-tab-trigger {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  min-width: 0;
  flex: 1 1 auto;
  padding: 0.4rem 0.55rem;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 0.84rem;
  cursor: pointer;
  text-align: start;
}

.ws-tab-trigger:focus-visible,
.ws-tab-close:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: -2px;
  border-radius: 4px;
}

.ws-tab-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ws-tab-dirty-dot {
  width: 0.45rem;
  height: 0.45rem;
  flex: 0 0 auto;
  border-radius: 999px;
  background: var(--warning);
}

.ws-tab-close {
  flex: 0 0 auto;
  border: 0;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  font-size: 0.95rem;
  line-height: 1;
  padding: 0.25rem 0.4rem;
  margin-inline-end: 0.15rem;
  border-radius: 4px;
}

.ws-tab-close:hover {
  background: var(--error-bg);
  color: var(--error);
}

.ws-tab-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 900;
  background: var(--overlay);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 1rem;
}

.ws-tab-dialog {
  width: min(26rem, 100%);
  background: var(--dialog-bg);
  color: var(--ink);
  border: 1px solid var(--border-strong);
  border-radius: 10px;
  padding: 1.25rem;
  box-shadow: var(--shadow-lg);
}

.ws-tab-dialog-title {
  margin: 0 0 0.5rem;
  font-size: 1.05rem;
}

.ws-tab-dialog-text {
  margin: 0 0 0.75rem;
  color: var(--muted);
  font-size: 0.9rem;
}

.ws-tab-dirty-list {
  margin: 0 0 1rem;
  padding-inline-start: 1.25rem;
  font-size: 0.88rem;
  color: var(--ink);
}

.ws-tab-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.5rem;
  flex-wrap: wrap;
}

.ws-tab-discard-btn {
  background: var(--error-bg);
  color: var(--error);
  border: 1px solid var(--error);
  border-radius: 6px;
  padding: 0.45rem 0.85rem;
  cursor: pointer;
  font: inherit;
}

@media (max-width: 640px) {
  .ws-tab-item {
    max-width: 11rem;
  }
}
</style>
