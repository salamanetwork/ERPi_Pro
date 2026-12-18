import { isNavigationFailure, type RouteLocationNormalizedLoaded, type Router } from 'vue-router'
import { extractFromInboxContext } from './tabIdentity'
import type { CloseTabResult, OpenTabInput, WorkspaceTabPermissionCheck, WorkspaceTabView } from './types'
import type { WorkspaceTabsController } from './useWorkspaceTabs'

export interface NavigationCoordinatorOptions {
  controller: WorkspaceTabsController
  router: Router
  canAccessTab?: WorkspaceTabPermissionCheck
  /** Authorized landing route when closing the last open tab (defaults to '/'). */
  getFallbackPath?: () => string
  /** Optional title resolver used when reconciling router redirects. */
  resolveTitleForRoute?: (route: RouteLocationNormalizedLoaded) => { fallback: string; labelKey?: string }
  /** Optional screenId resolver used when reconciling router redirects. */
  resolveScreenIdForRoute?: (route: RouteLocationNormalizedLoaded) => string | undefined
}

export type CoordinateActivateResult =
  | { ok: true; status: 'activated' | 'redirected' | 'noop'; activeKey: string | null }
  | { ok: false; reason: 'not_found' | 'forbidden' | 'cancelled' | 'error' | 'superseded' }

export type CoordinateCloseResult =
  | { ok: true; closedKeys: string[]; nextActiveKey: string | null; navigatedTo: string | null }
  | { ok: false; reason: 'dirty_confirmation_required' | 'stale_pending_close' | 'not_found' | 'navigation_failed'; closeResult?: CloseTabResult }

/**
 * Single shared navigation coordinator used by BOTH production code (App.vue)
 * and integration tests (createMemoryHistory).
 *
 * Guarantees:
 * - Captures previous active tab BEFORE any mutation.
 * - Executes router navigation BEFORE committing active tab state.
 * - Keeps previous active tab untouched when navigation is cancelled or throws.
 * - Reconciles Vue Router redirects with the resolved route.
 * - Treats duplicate navigation to the active tab & URL as a safe no-op.
 * - Uses monotonic `navEpoch` so older async completions never overwrite newer decisions.
 * - Navigates to an authorized landing route when closing the last open tab (TAB-015).
 */
export function createWorkspaceNavigationCoordinator(options: NavigationCoordinatorOptions) {
  const { controller, router } = options
  const getFallbackPath = options.getFallbackPath ?? (() => '/')
  let navEpoch = 0

  async function activateTabWithRouter(targetKey: string): Promise<CoordinateActivateResult> {
    const prevKey = controller.activeKey.value
    const target: WorkspaceTabView | undefined = controller.tabs.value.find(tab => tab.key === targetKey)
    if (!target) return { ok: false, reason: 'not_found' }

    const currentFullPath = router.currentRoute.value.fullPath
    if (target.key === prevKey && currentFullPath === target.route.fullPath) {
      return { ok: true, status: 'noop', activeKey: prevKey }
    }

    if (options.canAccessTab) {
      const allowed = options.canAccessTab({
        screenId: target.screenId,
        moduleId: target.moduleId,
        routeName: target.routeName,
        path: target.route.path,
      })
      if (!allowed) {
        controller.reconcilePermissions(options.canAccessTab)
        return { ok: false, reason: 'forbidden' }
      }
    }

    const epoch = ++navEpoch
    const requestedPath = target.route.fullPath

    try {
      const failure = await router.push(requestedPath)
      // Drop superseded completions if a newer navigation decision already started.
      if (epoch !== navEpoch) {
        return { ok: false, reason: 'superseded' }
      }
      if (failure && isNavigationFailure(failure)) {
        // Guard cancelled, aborted, or failed navigation: keep previous tab untouched.
        return { ok: false, reason: 'cancelled' }
      }

      const resolved = router.currentRoute.value
      if (resolved.fullPath !== requestedPath) {
        // Reconcile Vue Router redirect with resolved destination.
        const resolvedName = String(resolved.name ?? 'home')
        const screenId = options.resolveScreenIdForRoute?.(resolved)
        const title = options.resolveTitleForRoute?.(resolved) ?? { fallback: resolvedName }
        const syncInput: OpenTabInput = {
          routeName: resolvedName,
          path: resolved.path,
          params: resolved.params as Record<string, string | string[]>,
          query: resolved.query as Record<string, string | string[] | null | undefined>,
          hash: resolved.hash,
          screenId,
          title,
          tabCompatible: true,
        }
        const synced = controller.syncFromRoute(syncInput)
        if (synced.ok) {
          return { ok: true, status: 'redirected', activeKey: synced.tab.key }
        }
        return { ok: false, reason: 'forbidden' }
      }

      const activated = controller.activateTab(target.key)
      if (!activated) {
        return { ok: false, reason: 'forbidden' }
      }
      return { ok: true, status: 'activated', activeKey: activated.key }
    } catch {
      if (epoch !== navEpoch) {
        return { ok: false, reason: 'superseded' }
      }
      return { ok: false, reason: 'error' }
    }
  }

  /**
   * Handle router navigation after a tab close (or bulk close) finishes.
   * Navigates to the MRU fallback tab or the authorized landing path if last tab closed (TAB-015).
   */
  async function navigateAfterClose(nextActiveKey: string | null): Promise<{ ok: boolean; navigatedTo: string | null }> {
    const epoch = ++navEpoch
    const nextTab = nextActiveKey ? controller.tabs.value.find(item => item.key === nextActiveKey) : undefined
    const destination = nextTab ? nextTab.route.fullPath : getFallbackPath()

    if (router.currentRoute.value.fullPath === destination) {
      return { ok: true, navigatedTo: destination }
    }

    try {
      const failure = await router.push(destination)
      if (epoch !== navEpoch) return { ok: false, navigatedTo: null }
      if (failure && isNavigationFailure(failure)) {
        return { ok: false, navigatedTo: null }
      }
      return { ok: true, navigatedTo: destination }
    } catch {
      return { ok: false, navigatedTo: null }
    }
  }

  /**
   * Close a tab and keep browser URL synchronized.
   * Preserves unresolved drafts when dirty confirmation is required.
   */
  async function closeTabWithRouter(targetKey: string, opts?: { force?: boolean }): Promise<CoordinateCloseResult> {
    const closeResult = controller.closeTab(targetKey, opts)
    if (!closeResult.ok) {
      return { ok: false, reason: closeResult.reason, closeResult }
    }
    const nav = await navigateAfterClose(closeResult.nextActiveKey)
    if (!nav.ok) {
      return { ok: false, reason: 'navigation_failed', closeResult }
    }
    return {
      ok: true,
      closedKeys: closeResult.closedKeys,
      nextActiveKey: closeResult.nextActiveKey,
      navigatedTo: nav.navigatedTo,
    }
  }

  /**
   * Synchronize Browser Back / Forward route changes with the tab engine
   * without pushing duplicate history entries.
   */
  function syncFromHistoryRoute(route: RouteLocationNormalizedLoaded, overrides?: Partial<OpenTabInput>) {
    const routeName = String(route.name ?? 'home')
    const input: OpenTabInput = {
      routeName,
      path: route.path,
      params: route.params as Record<string, string | string[]>,
      query: route.query as Record<string, string | string[] | null | undefined>,
      hash: route.hash,
      screenId: options.resolveScreenIdForRoute?.(route),
      title: options.resolveTitleForRoute?.(route) ?? { fallback: routeName },
      ...overrides,
    }
    // Keep fromInbox provenance attached via tabIdentity without affecting identity key.
    void extractFromInboxContext(input.query)
    return controller.syncFromRoute(input)
  }

  return {
    activateTabWithRouter,
    navigateAfterClose,
    closeTabWithRouter,
    syncFromHistoryRoute,
  }
}

export type WorkspaceNavigationCoordinator = ReturnType<typeof createWorkspaceNavigationCoordinator>
