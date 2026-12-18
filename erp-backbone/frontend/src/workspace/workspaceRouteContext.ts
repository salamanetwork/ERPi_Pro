import { computed, inject, provide, readonly, ref, type ComputedRef, type DeepReadonly, type InjectionKey } from 'vue'
import { useRoute, type RouteLocationNormalizedLoaded } from 'vue-router'
import { cloneRouteSnapshot } from './tabIdentity'
import type { FromInboxContext, TabRouteSnapshot, TabRouteSnapshotView } from './types'

export type CleanupCallback = () => void

export interface RequestGuardOptions {
  /**
   * 'deactivate' (default): immediately invalidated on tab deactivation and stays
   * invalid after reactivation.
   * 'close': survives deactivation/reactivation and invalidates only on tab close.
   */
  scope?: 'deactivate' | 'close'
  /** Optional independent latest-only channel name. */
  channel?: string
  /** If true (default), invalidates the guard when the tab's route snapshot changes. */
  invalidateOnRouteChange?: boolean
}

export interface RequestGuard {
  isValid: () => boolean
  cancel: () => void
}

export interface TabRouteContext {
  /** Stable key of the owning workspace tab. */
  tabKey: string
  /** Reactive, isolated readonly route snapshot for this tab only. */
  route: DeepReadonly<{ value: TabRouteSnapshot }> | ComputedRef<TabRouteSnapshotView>
  /** Reactive boolean indicating whether this tab is currently visible/active. */
  isTabActive: ComputedRef<boolean>
  /** Optional navigation provenance carried from Inbox without affecting tab identity. */
  fromInbox: ComputedRef<DeepReadonly<FromInboxContext> | undefined>
  /** Register an AbortController to be aborted automatically on deactivation or close. */
  registerAbortController: (controller: AbortController, scope?: 'deactivate' | 'close') => () => void
  /** Register a cleanup hook invoked when the tab is permanently closed. */
  onTabClose: (cb: CleanupCallback) => () => void
  /** Register a hook invoked when the tab becomes active again. */
  onTabActivate: (cb: CleanupCallback) => () => void
  /** Register a hook invoked when the tab is hidden/deactivated in the background. */
  onTabDeactivate: (cb: CleanupCallback) => () => void
  /** Create a tab-scoped DOM id to prevent duplicate IDs across open tabs. */
  tabDomId: (localId: string) => string
  /** Create a request guard scoped by lifecycle generation, route changes, and optional channel. */
  createRequestGuard: (options?: RequestGuardOptions) => RequestGuard
}

export const TAB_ROUTE_CONTEXT_KEY: InjectionKey<TabRouteContext> = Symbol('erpi:workspace-tab-route')

/**
 * Create a standalone TabRouteContext controller for a single tab instance.
 * Accepts either mutable or readonly route snapshots and clones nested arrays defensively.
 */
export function createTabRouteContext(options: {
  tabKey: string
  initialRoute: TabRouteSnapshot | TabRouteSnapshotView
  isActive: () => boolean
  fromInbox?: () => DeepReadonly<FromInboxContext> | undefined
}) {
  const route = ref<TabRouteSnapshot>(cloneRouteSnapshot(options.initialRoute))
  const activeFlag = ref<boolean>(options.isActive())
  const closed = ref(false)
  let activationEpoch = 0
  let routeEpoch = 0
  const channelEpochs = new Map<string, number>()

  const closeHooks = new Set<CleanupCallback>()
  const activateHooks = new Set<CleanupCallback>()
  const deactivateHooks = new Set<CleanupCallback>()
  const deactivateControllers = new Set<AbortController>()
  const closeControllers = new Set<AbortController>()

  function setRouteSnapshot(next: TabRouteSnapshot | TabRouteSnapshotView): void {
    if (closed.value) return
    const cloned = cloneRouteSnapshot(next)
    if (cloned.fullPath !== route.value.fullPath) {
      routeEpoch++
    }
    route.value = cloned
  }

  function setActive(next: boolean): void {
    if (closed.value || activeFlag.value === next) return
    activeFlag.value = next
    if (next) {
      for (const cb of activateHooks) cb()
    } else {
      // Advance lifecycle generation immediately so deactivation-scoped guards
      // become invalid right away and never become valid again after reactivation.
      activationEpoch++
      for (const controller of deactivateControllers) {
        if (!controller.signal.aborted) controller.abort()
      }
      deactivateControllers.clear()
      for (const cb of deactivateHooks) cb()
    }
  }

  function registerAbortController(
    controller: AbortController,
    scope: 'deactivate' | 'close' = 'deactivate',
  ): () => void {
    const target = scope === 'deactivate' ? deactivateControllers : closeControllers
    target.add(controller)
    return () => { target.delete(controller) }
  }

  function onTabClose(cb: CleanupCallback): () => void {
    closeHooks.add(cb)
    return () => { closeHooks.delete(cb) }
  }

  function onTabActivate(cb: CleanupCallback): () => void {
    activateHooks.add(cb)
    return () => { activateHooks.delete(cb) }
  }

  function onTabDeactivate(cb: CleanupCallback): () => void {
    deactivateHooks.add(cb)
    return () => { deactivateHooks.delete(cb) }
  }

  function tabDomId(localId: string): string {
    const safeKey = options.tabKey.replace(/[^a-zA-Z0-9_-]/g, '_')
    return `${safeKey}__${localId}`
  }

  function createRequestGuard(guardOptions: RequestGuardOptions = {}): RequestGuard {
    const scope = guardOptions.scope ?? 'deactivate'
    const invalidateOnRouteChange = guardOptions.invalidateOnRouteChange ?? true
    const channel = guardOptions.channel

    const capturedActivationEpoch = activationEpoch
    const capturedRouteEpoch = routeEpoch
    let capturedChannelEpoch: number | undefined
    if (channel !== undefined) {
      capturedChannelEpoch = (channelEpochs.get(channel) ?? 0) + 1
      channelEpochs.set(channel, capturedChannelEpoch)
    }

    let cancelled = false
    return {
      isValid: () => {
        if (closed.value || cancelled) return false
        if (scope === 'deactivate') {
          if (!activeFlag.value || activationEpoch !== capturedActivationEpoch) return false
        }
        if (invalidateOnRouteChange && routeEpoch !== capturedRouteEpoch) return false
        if (channel !== undefined && channelEpochs.get(channel) !== capturedChannelEpoch) return false
        return true
      },
      cancel: () => { cancelled = true },
    }
  }

  function dispose(): void {
    if (closed.value) return
    closed.value = true
    activeFlag.value = false
    activationEpoch++
    routeEpoch++
    channelEpochs.clear()
    for (const controller of deactivateControllers) {
      if (!controller.signal.aborted) controller.abort()
    }
    deactivateControllers.clear()
    for (const controller of closeControllers) {
      if (!controller.signal.aborted) controller.abort()
    }
    closeControllers.clear()
    for (const cb of closeHooks) cb()
    closeHooks.clear()
    activateHooks.clear()
    deactivateHooks.clear()
  }

  const readonlyRoute = readonly(route)

  const context: TabRouteContext = {
    tabKey: options.tabKey,
    route: readonlyRoute,
    isTabActive: computed(() => activeFlag.value && !closed.value),
    fromInbox: computed(() => options.fromInbox?.()),
    registerAbortController,
    onTabClose,
    onTabActivate,
    onTabDeactivate,
    tabDomId,
    createRequestGuard,
  }

  return {
    context,
    setRouteSnapshot,
    setActive,
    dispose,
    isClosed: () => closed.value,
  }
}

/**
 * Provide an isolated route context to descendants inside a WorkspaceTabHost slot.
 */
export function provideTabRoute(context: TabRouteContext): void {
  provide(TAB_ROUTE_CONTEXT_KEY, context)
}

/**
 * Consume the isolated route context for the current tab.
 * Falls back safely to Vue Router's global `useRoute()` when rendered outside a tab host
 * (e.g. when `workspaceTabsEnabled` is false).
 */
export function useTabRoute(): TabRouteSnapshotView | RouteLocationNormalizedLoaded {
  const ctx = inject(TAB_ROUTE_CONTEXT_KEY, null)
  if (ctx) return ctx.route.value
  return useRoute()
}

/**
 * Consume the full reactive TabRouteContext (or null outside WorkspaceTabHost).
 */
export function useTabContext(): TabRouteContext | null {
  return inject(TAB_ROUTE_CONTEXT_KEY, null)
}

/**
 * Reactive helper returning true if the enclosing tab is active
 * (always true when rendered outside a tab host).
 */
export function useIsTabActive(): ComputedRef<boolean> {
  const ctx = inject(TAB_ROUTE_CONTEXT_KEY, null)
  if (ctx) return ctx.isTabActive
  return computed(() => true)
}
