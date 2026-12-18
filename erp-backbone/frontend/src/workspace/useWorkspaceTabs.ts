import { computed, readonly, ref, type InjectionKey, inject, provide } from 'vue'
import { isWorkspaceTabsEnabled } from './featureFlag'
import {
  computeTabKey,
  createRouteSnapshot,
  extractFromInboxContext,
  extractOneTimeFlags,
  filterTabQuery,
  formatScopeKey,
  normalizeQuery,
} from './tabIdentity'
import type {
  CloseTabResult,
  OpenTabInput,
  OpenTabResult,
  PendingCloseRequest,
  PendingCloseTargetSnapshot,
  RouteQuery,
  SiteSwitchCheckResult,
  TabContextScope,
  TabRouteSnapshot,
  TabScrollPosition,
  WorkspaceTab,
  WorkspaceTabErrorNotice,
  WorkspaceTabView,
  WorkspaceTabPermissionCheck,
} from './types'

export const MAX_OPEN_TABS = 10

export interface CreateWorkspaceTabsOptions {
  /** Permission verifier wired to navigation.ts `visibleScreen` / `screenVisible`. */
  canAccessTab?: WorkspaceTabPermissionCheck
  /** Translation resolver (defaults to identity; wired to `i18n.t` in app runtime). */
  translate?: (key: string) => string
  /** Localized map resolver (defaults to en/first value; wired to `i18n.localizedText` in app runtime). */
  pickLocalized?: (map: Record<string, string | undefined>) => string
  /** Optional clock override for deterministic tests. */
  now?: () => number
  /** Optional flag override for unit testing engine behavior independently. */
  isEnabled?: () => boolean
  /** Optional maximum tab limit (defaults to MAX_OPEN_TABS = 10). */
  maxTabs?: number
  /** Bind window `beforeunload` when dirty tabs exist (defaults to true in browser). */
  bindBeforeUnload?: boolean
}

export interface WorkspaceTabLifecycleCallbacks {
  onBeforeClose?: () => void
  onActivate?: () => void
  onDeactivate?: () => void
}

/**
 * Core in-memory Multi-Tab Workspace engine.
 *
 * Security & privacy guarantee:
 * - No form drafts, attachments, or session secrets are EVER written to localStorage.
 * - Tabs are strictly scoped to `(username, siteId)`.
 * - Unauthorized tabs are purged immediately on permission revocation or logout.
 */
export function createWorkspaceTabs(options: CreateWorkspaceTabsOptions = {}) {
  const tabs = ref<WorkspaceTab[]>([])
  const activeKey = ref<string | null>(null)
  const mruKeys = ref<string[]>([])
  const currentScope = ref<TabContextScope | null>(null)
  const pendingClose = ref<PendingCloseRequest | null>(null)
  const lastNotice = ref<WorkspaceTabErrorNotice | null>(null)
  const maxTabs = options.maxTabs ?? MAX_OPEN_TABS
  const now = options.now ?? (() => Date.now())
  const translate = options.translate ?? ((key: string) => key)
  const pickLocalized = options.pickLocalized ?? ((map: Record<string, string | undefined>) => map.en ?? Object.values(map).find(Boolean) ?? '')
  const isEnabled = options.isEnabled ?? isWorkspaceTabsEnabled

  const lifecycleMap = new Map<string, Set<WorkspaceTabLifecycleCallbacks>>()
  let instanceSeq = 0

  const activeTab = computed<WorkspaceTabView | null>(() => {
    if (!activeKey.value) return null
    return tabs.value.find(tab => tab.key === activeKey.value) ?? null
  })

  const tabCount = computed<number>(() => tabs.value.length)
  const hasDirtyTabs = computed<boolean>(() => tabs.value.some(tab => tab.dirty))
  const dirtyTabs = computed<WorkspaceTabView[]>(() => tabs.value.filter(tab => tab.dirty))
  const isAtLimit = computed<boolean>(() => tabs.value.length >= maxTabs)

  let beforeUnloadBound = false
  function handleBeforeUnload(event: BeforeUnloadEvent) {
    if (!hasDirtyTabs.value) return
    event.preventDefault()
    event.returnValue = ''
  }

  function syncBeforeUnload() {
    if (options.bindBeforeUnload === false || typeof window === 'undefined') return
    const shouldBind = hasDirtyTabs.value
    if (shouldBind && !beforeUnloadBound) {
      window.addEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = true
    } else if (!shouldBind && beforeUnloadBound) {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = false
    }
  }

  function emitNotice(code: WorkspaceTabErrorNotice['code'], messageKey: string) {
    lastNotice.value = { code, messageKey, timestamp: now() }
  }

  function clearNotice() {
    lastNotice.value = null
  }

  function touchMru(key: string) {
    mruKeys.value = [key, ...mruKeys.value.filter(k => k !== key)]
  }

  function removeMru(key: string) {
    mruKeys.value = mruKeys.value.filter(k => k !== key)
  }

  function invokeDeactivate(key: string | null) {
    if (!key) return
    const hooks = lifecycleMap.get(key)
    if (!hooks) return
    for (const h of hooks) h.onDeactivate?.()
  }

  function invokeActivate(key: string | null) {
    if (!key) return
    const hooks = lifecycleMap.get(key)
    if (!hooks) return
    for (const h of hooks) h.onActivate?.()
  }

  function invokeBeforeClose(key: string) {
    const hooks = lifecycleMap.get(key)
    if (hooks) {
      for (const h of hooks) h.onBeforeClose?.()
      lifecycleMap.delete(key)
    }
  }

  function registerLifecycle(key: string, callbacks: WorkspaceTabLifecycleCallbacks): () => void {
    let set = lifecycleMap.get(key)
    if (!set) {
      set = new Set()
      lifecycleMap.set(key, set)
    }
    set.add(callbacks)
    return () => {
      const current = lifecycleMap.get(key)
      if (!current) return
      current.delete(callbacks)
      if (!current.size) lifecycleMap.delete(key)
    }
  }

  function destroyTabsInternal(keysToClose: string[]): { closedKeys: string[]; nextActiveKey: string | null } {
    if (!keysToClose.length) return { closedKeys: [], nextActiveKey: activeKey.value }
    const closingSet = new Set(keysToClose)
    const closedKeys: string[] = []

    for (const key of keysToClose) {
      if (tabs.value.some(tab => tab.key === key)) {
        invokeBeforeClose(key)
        removeMru(key)
        closedKeys.push(key)
      }
    }

    const wasActiveClosed = activeKey.value !== null && closingSet.has(activeKey.value)
    tabs.value = tabs.value.filter(tab => !closingSet.has(tab.key))

    let nextActiveKey = activeKey.value
    if (wasActiveClosed) {
      const remainingKeys = new Set(tabs.value.map(tab => tab.key))
      nextActiveKey = mruKeys.value.find(k => remainingKeys.has(k)) ?? tabs.value[tabs.value.length - 1]?.key ?? null
      activeKey.value = nextActiveKey
      if (nextActiveKey) {
        const target = tabs.value.find(t => t.key === nextActiveKey)
        if (target) target.lastActivatedAt = now()
        touchMru(nextActiveKey)
        invokeActivate(nextActiveKey)
      }
    }

    syncBeforeUnload()
    return { closedKeys, nextActiveKey }
  }

  /**
   * Recompute a localized tab title reactively whenever locale changes.
   */
  function getTabTitle(tab: WorkspaceTabView): string {
    let base = ''
    if (tab.title.labelMap) base = pickLocalized(tab.title.labelMap)
    if (!base && tab.title.labelKey) base = translate(tab.title.labelKey)
    if (!base) base = tab.title.fallback || tab.routeName
    return tab.title.suffix ? `${base} · ${tab.title.suffix}` : base
  }

  /**
   * Check whether a voluntary site switch requires resolving drafts first.
   */
  function checkSiteSwitch(nextSiteId: number | null): SiteSwitchCheckResult {
    if (!currentScope.value || currentScope.value.siteId === nextSiteId) {
      return { canSwitchImmediately: true, dirtyTabKeys: [] }
    }
    const dirtyTabKeys = tabs.value.filter(t => t.dirty).map(t => t.key)
    return {
      canSwitchImmediately: dirtyTabKeys.length === 0,
      dirtyTabKeys,
    }
  }

  /**
   * Update active `(username, siteId)` context.
   * - Changing user identity ALWAYS clears all tabs immediately.
   * - Changing site clears previous site's tabs immediately (after optional prompt).
   */
  function setContextScope(nextScope: TabContextScope | null, options?: { force?: boolean }): boolean {
    if (!nextScope) {
      clearAllTabs()
      currentScope.value = null
      return true
    }

    if (!currentScope.value) {
      currentScope.value = { ...nextScope }
      return true
    }

    const userChanged = currentScope.value.username !== nextScope.username
    const siteChanged = currentScope.value.siteId !== nextScope.siteId

    if (!userChanged && !siteChanged) return true

    if (userChanged) {
      // Never leak tabs across user identities.
      clearAllTabs()
      currentScope.value = { ...nextScope }
      return true
    }

    if (siteChanged) {
      if (!options?.force && hasDirtyTabs.value) {
        return false
      }
      clearAllTabs()
      currentScope.value = { ...nextScope }
      return true
    }

    return true
  }

  /**
   * Immediately purge all tabs, MRU history, pending prompts, and lifecycle hooks.
   * Used on logout, session expiration, and user identity change.
   */
  function clearAllTabs(): void {
    const allKeys = tabs.value.map(tab => tab.key)
    for (const key of allKeys) {
      invokeBeforeClose(key)
    }
    tabs.value = []
    activeKey.value = null
    mruKeys.value = []
    pendingClose.value = null
    lastNotice.value = null
    syncBeforeUnload()
  }

  /**
   * Re-validate every open tab against the current permission check.
   * Immediately purges unauthorized tabs (including any cached state/listeners).
   */
  function reconcilePermissions(checker: WorkspaceTabPermissionCheck = options.canAccessTab ?? (() => true)): string[] {
    const forbiddenKeys = tabs.value
      .filter(tab => !checker({
        screenId: tab.screenId,
        moduleId: tab.moduleId,
        routeName: tab.routeName,
        path: tab.route.path,
      }))
      .map(tab => tab.key)

    if (!forbiddenKeys.length) return []
    const result = destroyTabsInternal(forbiddenKeys)
    return result.closedKeys
  }

  /**
   * Open a tab or activate an existing tab with the same stable identity key.
   */
  function openTab(input: OpenTabInput): OpenTabResult {
    if (!isEnabled()) {
      return { ok: false, reason: 'feature_disabled', messageKey: 'Multi-tab workspace is currently disabled.' }
    }

    // TAB-005: currentScope is the sole authoritative session identity & site context.
    const activeScope = currentScope.value
    if (!activeScope?.username) {
      emitNotice('unauthenticated', 'Your session ended. Sign in again.')
      return { ok: false, reason: 'unauthenticated', messageKey: 'Your session ended. Sign in again.' }
    }
    if (input.scope && (input.scope.username !== activeScope.username || input.scope.siteId !== activeScope.siteId)) {
      emitNotice('scope_mismatch', 'This module is disabled or outside your permissions.')
      return { ok: false, reason: 'scope_mismatch', messageKey: 'This module is disabled or outside your permissions.' }
    }
    const effectiveScope = activeScope

    // TAB-014: Require explicit compatibility registration before retaining a screen.
    if (input.tabCompatible !== true) {
      emitNotice('incompatible_screen', 'This screen is not yet supported in multi-tab mode.')
      return { ok: false, reason: 'incompatible_screen', messageKey: 'This screen is not yet supported in multi-tab mode.' }
    }

    if (options.canAccessTab) {
      const allowed = options.canAccessTab({
        screenId: input.screenId,
        moduleId: input.moduleId,
        routeName: input.routeName,
        path: input.path,
      })
      if (!allowed) {
        emitNotice('forbidden', 'This module is disabled or outside your permissions.')
        return { ok: false, reason: 'forbidden', messageKey: 'This module is disabled or outside your permissions.' }
      }
    }

    // Extract transient provenance & one-time flags BEFORE computing snapshot/identity.
    const fromInbox = extractFromInboxContext(input.query)
    const { consumedFlags, sanitizedQuery } = extractOneTimeFlags(input.query)
    const snapshot = createRouteSnapshot(
      input.routeName,
      input.path,
      input.params,
      sanitizedQuery,
      input.hash,
      input.allowedQueryKeys,
    )

    const baseKey = computeTabKey({
      routeName: input.routeName,
      params: input.params,
      isList: input.isList,
      identityParams: input.identityParams,
    })
    const scopeKey = formatScopeKey(effectiveScope.username, effectiveScope.siteId)
    const existing = tabs.value.find(tab => tab.key === baseKey)
    if (existing && formatScopeKey(existing.scope.username, existing.scope.siteId) !== scopeKey) {
      emitNotice('scope_mismatch', 'This module is disabled or outside your permissions.')
      return { ok: false, reason: 'scope_mismatch', messageKey: 'This module is disabled or outside your permissions.' }
    }

    if (existing) {
      const previousActive = activeKey.value
      const filtersChanged = existing.route.fullPath !== snapshot.fullPath
      if (filtersChanged) {
        existing.route = snapshot
      }
      if (fromInbox) {
        existing.fromInbox = fromInbox
      }
      for (const flag of consumedFlags) {
        if (!existing.consumedFlags.includes(flag)) existing.consumedFlags.push(flag)
      }
      existing.lastActivatedAt = now()

      if (previousActive !== existing.key) {
        invokeDeactivate(previousActive)
        activeKey.value = existing.key
        touchMru(existing.key)
        invokeActivate(existing.key)
      } else {
        touchMru(existing.key)
      }

      clearNotice()
      return {
        ok: true,
        tab: existing,
        reused: true,
        historyAction: filtersChanged ? 'replace' : (previousActive !== existing.key ? 'push' : 'none'),
      }
    }

    if (tabs.value.length >= maxTabs) {
      const messageKey = 'Maximum open tabs reached. Close an existing tab to open another.'
      emitNotice('limit_reached', messageKey)
      return { ok: false, reason: 'limit_reached', messageKey }
    }

    const timestamp = now()
    const newTab: WorkspaceTab = {
      key: baseKey,
      instanceId: `inst-${++instanceSeq}`,
      routeName: input.routeName,
      screenId: input.screenId,
      moduleId: input.moduleId,
      route: snapshot,
      title: { ...input.title },
      scroll: { top: 0, left: 0 },
      dirty: false,
      dirtyRevision: 0,
      dirtySources: [],
      scope: { ...effectiveScope },
      fromInbox,
      consumedFlags,
      openedAt: timestamp,
      lastActivatedAt: timestamp,
      tabCompatible: input.tabCompatible === true,
    }

    const previousActive = activeKey.value
    if (previousActive) invokeDeactivate(previousActive)

    tabs.value = [...tabs.value, newTab]
    activeKey.value = newTab.key
    touchMru(newTab.key)
    invokeActivate(newTab.key)
    clearNotice()

    return { ok: true, tab: newTab, reused: false, historyAction: 'push' }
  }

  /**
   * Activate an already-open tab without triggering a duplicate `/workspace` refresh.
   */
  function activateTab(key: string): WorkspaceTabView | null {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return null

    if (options.canAccessTab) {
      const allowed = options.canAccessTab({
        screenId: target.screenId,
        moduleId: target.moduleId,
        routeName: target.routeName,
        path: target.route.path,
      })
      if (!allowed) {
        destroyTabsInternal([target.key])
        emitNotice('forbidden', 'This module is disabled or outside your permissions.')
        return null
      }
    }

    if (activeKey.value === target.key) {
      touchMru(target.key)
      return target
    }

    invokeDeactivate(activeKey.value)
    target.lastActivatedAt = now()
    activeKey.value = target.key
    touchMru(target.key)
    invokeActivate(target.key)
    clearNotice()
    return target
  }

  /**
   * Update query filter parameters on an existing tab in place (never spawns a duplicate).
   */
  function updateTabQuery(key: string, query: RouteQuery, allowedQueryKeys?: string[]): TabRouteSnapshot | null {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return null
    const filtered = filterTabQuery(normalizeQuery(query), allowedQueryKeys)
    target.route = createRouteSnapshot(target.route.name, target.route.path, target.route.params, filtered, target.route.hash)
    return target.route
  }

  /**
   * Check and consume a one-time query flag (e.g. `appearance=1`) so it fires only once.
   */
  function consumeOneTimeFlag(key: string, flag: string): boolean {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return false
    const idx = target.consumedFlags.indexOf(flag)
    if (idx === -1) return false
    target.consumedFlags.splice(idx, 1)
    return true
  }

  /**
   * Save per-tab scroll position before switching away.
   */
  function updateTabScroll(key: string, scroll: TabScrollPosition): void {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return
    target.scroll = {
      top: Math.max(0, Number.isFinite(scroll.top) ? scroll.top : 0),
      left: Math.max(0, Number.isFinite(scroll.left) ? scroll.left : 0),
    }
  }

  function getTabScroll(key: string): TabScrollPosition {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return { top: 0, left: 0 }
    return { ...target.scroll }
  }

  /**
   * Update dirty status for a tab from `useTabDirty`.
   */
  function setTabDirty(key: string, dirty: boolean, dirtySources: string[] = []): void {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return
    target.dirty = dirty
    target.dirtySources = dirty ? [...dirtySources].sort() : []
    target.dirtyRevision++
    syncBeforeUnload()
  }

  function snapshotTargets(targetTabs: WorkspaceTab[]): PendingCloseTargetSnapshot[] {
    return targetTabs.map(tab => ({
      key: tab.key,
      instanceId: tab.instanceId,
      dirty: tab.dirty,
      dirtyRevision: tab.dirtyRevision,
      dirtySources: [...tab.dirtySources].sort(),
    }))
  }

  function sameSources(a: string[], b: string[]): boolean {
    if (a.length !== b.length) return false
    for (let i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) return false
    }
    return true
  }

  /**
   * Request closing a single tab.
   * If dirty and `!force`, stores a pending confirmation request instead of closing.
   */
  function closeTab(key: string, opts?: { force?: boolean }): CloseTabResult {
    const target = tabs.value.find(tab => tab.key === key)
    if (!target) return { ok: false, reason: 'not_found' }

    if (target.dirty && !opts?.force) {
      const pending: PendingCloseRequest = {
        mode: 'single',
        targetKeys: [key],
        dirtyKeys: [key],
        targets: snapshotTargets([target]),
      }
      pendingClose.value = pending
      return { ok: false, reason: 'dirty_confirmation_required', pending }
    }

    const res = destroyTabsInternal([key])
    return { ok: true, ...res }
  }

  /**
   * Request closing all tabs except `keepKey`.
   * Reviews ALL dirty tabs BEFORE destroying any tab.
   */
  function closeOtherTabs(keepKey: string, opts?: { force?: boolean }): CloseTabResult {
    const targets = tabs.value.filter(tab => tab.key !== keepKey)
    if (!targets.length) return { ok: true, closedKeys: [], nextActiveKey: activeKey.value }
    const targetKeys = targets.map(t => t.key)
    const dirtyKeys = targets.filter(t => t.dirty).map(t => t.key)

    if (dirtyKeys.length && !opts?.force) {
      const pending: PendingCloseRequest = {
        mode: 'others',
        targetKeys,
        dirtyKeys,
        targets: snapshotTargets(targets),
        keepKey,
      }
      pendingClose.value = pending
      return { ok: false, reason: 'dirty_confirmation_required', pending }
    }

    const res = destroyTabsInternal(targetKeys)
    return { ok: true, ...res }
  }

  /**
   * Request closing all open tabs.
   * Reviews ALL dirty tabs BEFORE destroying any tab.
   */
  function closeAllTabs(opts?: { force?: boolean }): CloseTabResult {
    if (!tabs.value.length) return { ok: true, closedKeys: [], nextActiveKey: null }
    const targetKeys = tabs.value.map(t => t.key)
    const dirtyKeys = tabs.value.filter(t => t.dirty).map(t => t.key)

    if (dirtyKeys.length && !opts?.force) {
      const pending: PendingCloseRequest = {
        mode: 'all',
        targetKeys,
        dirtyKeys,
        targets: snapshotTargets(tabs.value),
      }
      pendingClose.value = pending
      return { ok: false, reason: 'dirty_confirmation_required', pending }
    }

    const res = destroyTabsInternal(targetKeys)
    return { ok: true, ...res }
  }

  function cancelPendingClose(): void {
    pendingClose.value = null
  }

  function confirmPendingClose(): CloseTabResult | null {
    const req = pendingClose.value
    if (!req) return null

    // TAB-007: Revalidate every target tab instance and dirty revision before destroying anything.
    const liveTargets: WorkspaceTab[] = []
    let changed = false
    for (const snap of req.targets) {
      const live = tabs.value.find(tab => tab.key === snap.key)
      if (!live || live.instanceId !== snap.instanceId) {
        // Tab was already closed or reopened with a brand new instance id.
        pendingClose.value = null
        return { ok: false, reason: 'stale_pending_close' }
      }
      if (
        live.dirty !== snap.dirty ||
        live.dirtyRevision !== snap.dirtyRevision ||
        !sameSources(live.dirtySources, snap.dirtySources)
      ) {
        changed = true
      }
      liveTargets.push(live)
    }

    if (changed) {
      const refreshed: PendingCloseRequest = {
        mode: req.mode,
        targetKeys: liveTargets.map(t => t.key),
        dirtyKeys: liveTargets.filter(t => t.dirty).map(t => t.key),
        targets: snapshotTargets(liveTargets),
        keepKey: req.keepKey,
      }
      pendingClose.value = refreshed
      return { ok: false, reason: 'dirty_confirmation_required', pending: refreshed }
    }

    pendingClose.value = null
    const res = destroyTabsInternal(req.targetKeys)
    return { ok: true, ...res }
  }

  /**
   * Restore active tab pointer after a cancelled or failed router navigation
   * without pushing a duplicate history entry.
   */
  function restoreActiveKey(key: string | null): void {
    if (key === activeKey.value) return
    if (key !== null && !tabs.value.some(tab => tab.key === key)) return
    invokeDeactivate(activeKey.value)
    activeKey.value = key
    if (key) {
      touchMru(key)
      invokeActivate(key)
    }
  }

  /**
   * Synchronize browser history navigation (back/forward/deep-link) with the tab engine
   * WITHOUT pushing a duplicate history entry.
   */
  function syncFromRoute(input: OpenTabInput): OpenTabResult {
    const res = openTab(input)
    if (!res.ok) return res
    // History restoration must never push a duplicate browser history record.
    return { ...res, historyAction: 'none' }
  }

  function dispose(): void {
    clearAllTabs()
    if (beforeUnloadBound && typeof window !== 'undefined') {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = false
    }
  }

  return {
    tabs: readonly(tabs),
    activeKey: readonly(activeKey),
    activeTab,
    mruKeys: readonly(mruKeys),
    tabCount,
    hasDirtyTabs,
    dirtyTabs,
    isAtLimit,
    maxTabs,
    pendingClose: readonly(pendingClose),
    lastNotice: readonly(lastNotice),
    currentScope: readonly(currentScope),
    openTab,
    activateTab,
    restoreActiveKey,
    closeTab,
    closeOtherTabs,
    closeAllTabs,
    confirmPendingClose,
    cancelPendingClose,
    updateTabScroll,
    getTabScroll,
    updateTabQuery,
    consumeOneTimeFlag,
    setTabDirty,
    setContextScope,
    checkSiteSwitch,
    reconcilePermissions,
    clearAllTabs,
    syncFromRoute,
    getTabTitle,
    registerLifecycle,
    clearNotice,
    dispose,
  }
}

export type WorkspaceTabsController = ReturnType<typeof createWorkspaceTabs>

export const WORKSPACE_TABS_KEY: InjectionKey<WorkspaceTabsController> = Symbol('erpi:workspace-tabs')

export function provideWorkspaceTabs(controller: WorkspaceTabsController): void {
  provide(WORKSPACE_TABS_KEY, controller)
}

export function useWorkspaceTabs(): WorkspaceTabsController | null {
  return inject(WORKSPACE_TABS_KEY, null)
}
