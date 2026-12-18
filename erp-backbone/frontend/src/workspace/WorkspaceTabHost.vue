<script setup lang="ts">
import { defineComponent, h, nextTick, onBeforeUnmount, ref, watch, type Component, type PropType } from 'vue'
import { createTabRouteContext, provideTabRoute } from './workspaceRouteContext'
import type { WorkspaceTabsController } from './useWorkspaceTabs'
import type { WorkspaceTabView } from './types'

const props = defineProps<{
  controller: WorkspaceTabsController
  /**
   * Registry mapping route names to tab-compatible components.
   * Screens not registered here are never kept alive inside the tab host.
   */
  componentMap: Record<string, Component>
  /** Optional scroll container element shared by the host layout. */
  scrollContainer?: HTMLElement | null
}>()

const panelElements = ref<Map<string, HTMLElement>>(new Map())

function setPanelRef(key: string, el: unknown) {
  if (el instanceof HTMLElement) panelElements.value.set(key, el)
  else panelElements.value.delete(key)
}

function tabPanelId(key: string): string {
  return `tabpanel-${key.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}

function tabButtonId(key: string): string {
  return `tab-${key.replace(/[^a-zA-Z0-9_-]/g, '_')}`
}

function getScrollTarget(key: string): HTMLElement | null {
  return props.scrollContainer ?? panelElements.value.get(key) ?? null
}

/**
 * Isolated tab slot wrapper providing per-tab route snapshot & lifecycle guards.
 * Uses render function `h()` so it works cleanly in runtime-only Vite builds.
 */
const TabSlotProvider = defineComponent({
  name: 'WorkspaceTabSlotProvider',
  inheritAttrs: false,
  props: {
    tab: { type: Object as PropType<WorkspaceTabView>, required: true },
    controller: { type: Object as PropType<WorkspaceTabsController>, required: true },
    component: { type: Object as PropType<Component>, required: true },
  },
  setup(slotProps, { attrs }) {
    const tabCtrl = createTabRouteContext({
      tabKey: slotProps.tab.key,
      initialRoute: slotProps.tab.route,
      isActive: () => slotProps.controller.activeKey.value === slotProps.tab.key,
      fromInbox: () => slotProps.tab.fromInbox,
    })

    provideTabRoute(tabCtrl.context)

    const unregisterLifecycle = slotProps.controller.registerLifecycle(slotProps.tab.key, {
      onActivate: () => tabCtrl.setActive(true),
      onDeactivate: () => tabCtrl.setActive(false),
      onBeforeClose: () => tabCtrl.dispose(),
    })

    watch(
      () => slotProps.tab.route,
      nextRoute => {
        tabCtrl.setRouteSnapshot(nextRoute)
      },
      { deep: true },
    )

    watch(
      () => slotProps.controller.activeKey.value === slotProps.tab.key,
      active => tabCtrl.setActive(active),
      { immediate: true },
    )

    onBeforeUnmount(() => {
      unregisterLifecycle()
      tabCtrl.dispose()
    })

    return () => h(slotProps.component, attrs)
  },
})

// Save outgoing tab scroll before switch and restore incoming tab scroll after render.
watch(
  () => props.controller.activeKey.value,
  async (nextKey, prevKey) => {
    if (prevKey) {
      const prevEl = getScrollTarget(prevKey)
      if (prevEl) {
        props.controller.updateTabScroll(prevKey, {
          top: prevEl.scrollTop,
          left: prevEl.scrollLeft,
        })
      }
    }
    if (nextKey) {
      await nextTick()
      const nextEl = getScrollTarget(nextKey)
      if (nextEl) {
        const pos = props.controller.getTabScroll(nextKey)
        nextEl.scrollTo({ top: pos.top, left: pos.left, behavior: 'auto' })
      }
    }
  },
)
</script>

<template>
  <div class="ws-tab-host">
    <div
      v-for="tab in controller.tabs.value"
      :key="tab.instanceId"
      :id="tabPanelId(tab.key)"
      :ref="el => setPanelRef(tab.key, el)"
      role="tabpanel"
      class="ws-tab-panel"
      :aria-labelledby="tabButtonId(tab.key)"
      :aria-hidden="controller.activeKey.value !== tab.key"
      :inert="controller.activeKey.value !== tab.key || undefined"
      v-show="controller.activeKey.value === tab.key"
    >
      <TabSlotProvider
        v-if="componentMap[tab.routeName] && tab.tabCompatible"
        :tab="tab"
        :controller="controller"
        :component="componentMap[tab.routeName]"
      />
    </div>
  </div>
</template>

<style scoped>
.ws-tab-host {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
}

.ws-tab-panel {
  flex: 1 1 auto;
  min-height: 0;
}
</style>
