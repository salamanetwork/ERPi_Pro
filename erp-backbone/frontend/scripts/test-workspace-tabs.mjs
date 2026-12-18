import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { effectScope } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'

const frontendDir = resolve(new URL('..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1'))
const workspaceDir = join(frontendDir, 'src', 'workspace')
const tempDir = mkdtempSync(join(frontendDir, '.tmp-workspace-tabs-test-'))

function compileTsModule(filename) {
  const srcPath = join(workspaceDir, filename)
  const source = readFileSync(srcPath, 'utf8')
  const { outputText } = ts.transpileModule(source, {
    fileName: filename,
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
      moduleResolution: ts.ModuleResolutionKind.Bundler,
      esModuleInterop: true,
      strict: true,
    },
  })
  // Rewrite relative imports to compiled .mjs files in tempDir
  const rewritten = outputText.replace(
    /from\s+(['"])(\.\/[^'"]+)\1/g,
    (_, quote, spec) => `from ${quote}${spec.endsWith('.mjs') ? spec : `${spec}.mjs`}${quote}`,
  )
  const outPath = join(tempDir, filename.replace(/\.ts$/, '.mjs'))
  writeFileSync(outPath, rewritten, 'utf8')
  return outPath
}

try {
  // Ensure tempDir resolves `vue` and `vue-router` from the frontend node_modules.
  for (const file of [
    'types.ts',
    'featureFlag.ts',
    'tabIdentity.ts',
    'useTabDirty.ts',
    'workspaceRouteContext.ts',
    'useWorkspaceTabs.ts',
    'workspaceNavigationCoordinator.ts',
  ]) {
    compileTsModule(file)
  }

  const featureFlag = await import(pathToFileURL(join(tempDir, 'featureFlag.mjs')).href)
  const tabIdentity = await import(pathToFileURL(join(tempDir, 'tabIdentity.mjs')).href)
  const tabDirtyMod = await import(pathToFileURL(join(tempDir, 'useTabDirty.mjs')).href)
  const routeCtxMod = await import(pathToFileURL(join(tempDir, 'workspaceRouteContext.mjs')).href)
  const tabsMod = await import(pathToFileURL(join(tempDir, 'useWorkspaceTabs.mjs')).href)
  const navCoordMod = await import(pathToFileURL(join(tempDir, 'workspaceNavigationCoordinator.mjs')).href)

  let passed = 0
  function test(name, fn) {
    fn()
    passed++
    console.log(`PASS [${passed}] ${name}`)
  }
  async function asyncTest(name, fn) {
    await fn()
    passed++
    console.log(`PASS [${passed}] ${name}`)
  }

  function makeEngine(overrides = {}) {
    let tick = 1000
    const engine = tabsMod.createWorkspaceTabs({
      isEnabled: () => true,
      now: () => ++tick,
      bindBeforeUnload: false,
      ...overrides,
    })
    engine.setContextScope({ username: 'ahmed', siteId: 1 })
    return engine
  }

  // 1. Opening and activation
  test('Opening and activation', () => {
    const engine = makeEngine()
    const r1 = engine.openTab({ routeName: 'purchases', path: '/purchase-requests', title: { labelKey: 'Purchase requisitions' }, isList: true, tabCompatible: true })
    assert.equal(r1.ok, true)
    assert.equal(r1.reused, false)
    assert.equal(engine.activeKey.value, r1.tab.key)
    const r2 = engine.openTab({ routeName: 'orders', path: '/work-orders', title: { labelKey: 'Work orders' }, isList: true, tabCompatible: true })
    assert.equal(r2.ok, true)
    assert.equal(engine.activeKey.value, r2.tab.key)
    engine.activateTab(r1.tab.key)
    assert.equal(engine.activeKey.value, r1.tab.key)
  })

  // 2. Duplicate prevention (same record or list reuses tab)
  test('Duplicate prevention', () => {
    const engine = makeEngine()
    const r1 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/12', params: { id: '12' }, title: { fallback: 'PO #12' }, tabCompatible: true })
    const r2 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/12', params: { id: '12' }, query: { fromInbox: 'kind=po&site=1' }, title: { fallback: 'PO #12' }, tabCompatible: true })
    assert.equal(r1.ok && r2.ok, true)
    assert.equal(r2.reused, true)
    assert.equal(engine.tabCount.value, 1)
    assert.equal(r2.tab.fromInbox?.kind, 'po')
    assert.equal(r2.tab.route.query.fromInbox, undefined)
  })

  // 3. Independent record identities
  test('Independent record identities', () => {
    const engine = makeEngine()
    const r1 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/12', params: { id: '12' }, title: { fallback: 'PO #12' }, tabCompatible: true })
    const r2 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/13', params: { id: '13' }, title: { fallback: 'PO #13' }, tabCompatible: true })
    assert.equal(r1.ok && r2.ok, true)
    assert.notEqual(r1.tab.key, r2.tab.key)
    assert.equal(engine.tabCount.value, 2)
  })

  // 4. Route isolation (per-tab snapshot unaffected by other tab)
  test('Route isolation', () => {
    const ctx1 = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:purchaseOrder:id=12',
      initialRoute: tabIdentity.createRouteSnapshot('purchaseOrder', '/purchase-orders/12', { id: '12' }),
      isActive: () => true,
    })
    const ctx2 = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:purchaseOrder:id=13',
      initialRoute: tabIdentity.createRouteSnapshot('purchaseOrder', '/purchase-orders/13', { id: '13' }),
      isActive: () => false,
    })
    ctx2.setRouteSnapshot(tabIdentity.createRouteSnapshot('purchaseOrder', '/purchase-orders/13', { id: '13' }, { status: 'open' }))
    assert.equal(ctx1.context.route.value.params.id, '12')
    assert.equal(ctx1.context.route.value.query.status, undefined)
    assert.equal(ctx2.context.route.value.query.status, 'open')
    assert.notEqual(ctx1.context.tabDomId('notes'), ctx2.context.tabDomId('notes'))
  })

  // 5. Dirty state protection
  test('Dirty state protection', () => {
    const engine = makeEngine()
    const r = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/1', params: { id: '1' }, title: { fallback: 'PR #1' }, tabCompatible: true })
    engine.setTabDirty(r.tab.key, true, ['header'])
    const closeRes = engine.closeTab(r.tab.key)
    assert.equal(closeRes.ok, false)
    assert.equal(closeRes.reason, 'dirty_confirmation_required')
    assert.equal(engine.tabCount.value, 1)
  })

  // 6. Multiple dirty sources
  test('Multiple dirty sources', () => {
    const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
    tracker.markDirty('header')
    tracker.markDirty('lines')
    const tokenHeader = tracker.beginSave('header')
    assert.equal(tracker.markSaved(tokenHeader), true)
    assert.equal(tracker.isSourceDirty('header'), false)
    assert.equal(tracker.isSourceDirty('lines'), true)
    assert.equal(tracker.isDirty.value, true)
  })

  // 7. Failed save keeps dirty flag
  test('Failed save preserves dirty flag', () => {
    const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
    tracker.markDirty('header')
    tracker.markSaveFailed('header')
    assert.equal(tracker.isSourceDirty('header'), true)
    assert.equal(tracker.isDirty.value, true)
  })

  // 8. Stale save completion does NOT clear newer edits
  test('Stale save completion', () => {
    const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
    tracker.markDirty('description') // rev 1
    const staleToken = tracker.beginSave('description') // captures rev 1
    tracker.markDirty('description') // rev 2 (user typed more during save)
    const cleared = tracker.markSaved(staleToken)
    assert.equal(cleared, false)
    assert.equal(tracker.isDirty.value, true)
    assert.equal(tracker.getSourceRevision('description'), 2)
  })

  // 9. Maximum tab limit (10 tabs, refuses 11th without auto-closing)
  test('Maximum tab limit', () => {
    const engine = makeEngine()
    for (let i = 1; i <= 10; i++) {
      const r = engine.openTab({ routeName: 'purchaseOrder', path: `/purchase-orders/${i}`, params: { id: String(i) }, title: { fallback: `PO #${i}` }, tabCompatible: true })
      assert.equal(r.ok, true)
    }
    const r11 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/11', params: { id: '11' }, title: { fallback: 'PO #11' }, tabCompatible: true })
    assert.equal(r11.ok, false)
    assert.equal(r11.reason, 'limit_reached')
    assert.equal(engine.tabCount.value, 10)
    assert.ok(engine.lastNotice.value?.messageKey)
  })

  // 10. MRU fallback on close
  test('MRU fallback', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/1', params: { id: '1' }, title: { fallback: '1' }, tabCompatible: true }).tab
    const t2 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/2', params: { id: '2' }, title: { fallback: '2' }, tabCompatible: true }).tab
    const t3 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/3', params: { id: '3' }, title: { fallback: '3' }, tabCompatible: true }).tab
    engine.activateTab(t1.key)
    engine.activateTab(t3.key)
    const closed = engine.closeTab(t3.key)
    assert.equal(closed.ok, true)
    assert.equal(closed.nextActiveKey, t1.key)
    assert.notEqual(engine.activeKey.value, t2.key)
  })

  // 11. Close cancellation preserves tab and draft
  test('Close cancellation', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/5', params: { id: '5' }, title: { fallback: 'PR #5' }, tabCompatible: true }).tab
    engine.setTabDirty(t1.key, true, ['header'])
    const attempt = engine.closeTab(t1.key)
    assert.equal(attempt.ok, false)
    engine.cancelPendingClose()
    assert.equal(engine.pendingClose.value, null)
    assert.equal(engine.tabCount.value, 1)
    assert.equal(engine.activeTab.value?.dirty, true)
  })

  // 12. Logout cleanup clears tabs & MRU & dirty state
  test('Logout cleanup', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/1', params: { id: '1' }, title: { fallback: 'PR #1' }, tabCompatible: true }).tab
    engine.setTabDirty(t1.key, true, ['header'])
    engine.clearAllTabs()
    assert.equal(engine.tabCount.value, 0)
    assert.equal(engine.activeKey.value, null)
    assert.equal(engine.hasDirtyTabs.value, false)
    assert.equal(engine.mruKeys.value.length, 0)
  })

  // 13. Permission revocation purges forbidden tabs immediately
  test('Permission revocation', () => {
    let canAccessOrders = true
    const engine = makeEngine({
      canAccessTab: tab => tab.screenId !== 'work_orders' || canAccessOrders,
    })
    engine.openTab({ routeName: 'suppliers', path: '/suppliers', screenId: 'suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true })
    const wo = engine.openTab({ routeName: 'orders', path: '/work-orders', screenId: 'work_orders', isList: true, title: { fallback: 'WO' }, tabCompatible: true }).tab
    canAccessOrders = false
    const removed = engine.reconcilePermissions()
    assert.deepEqual(removed, [wo.key])
    assert.equal(engine.tabCount.value, 1)
  })

  // 14. Site isolation & user identity change
  test('Site isolation', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/9', params: { id: '9' }, title: { fallback: 'PR #9' }, tabCompatible: true }).tab
    engine.setTabDirty(t1.key, true, ['header'])
    const switchCheck = engine.checkSiteSwitch(2)
    assert.equal(switchCheck.canSwitchImmediately, false)
    assert.deepEqual(switchCheck.dirtyTabKeys, [t1.key])
    assert.equal(engine.setContextScope({ username: 'ahmed', siteId: 2 }, { force: false }), false)
    assert.equal(engine.tabCount.value, 1)
    assert.equal(engine.setContextScope({ username: 'other_user', siteId: 2 }), true)
    assert.equal(engine.tabCount.value, 0)
  })

  // 15. Feature flag disabled by default & refuses silent disable with dirty drafts
  test('Feature flag disabled', () => {
    assert.equal(featureFlag.isWorkspaceTabsEnabled(), false)
    const disabledEngine = tabsMod.createWorkspaceTabs({ bindBeforeUnload: false })
    disabledEngine.setContextScope({ username: 'ahmed', siteId: 1 })
    const r = disabledEngine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true })
    assert.equal(r.ok, false)
    assert.equal(r.reason, 'feature_disabled')
    assert.equal(featureFlag.setWorkspaceTabsEnabled(true).ok, true)
    assert.equal(featureFlag.setWorkspaceTabsEnabled(false, true).ok, false)
    assert.equal(featureFlag.setWorkspaceTabsEnabled(false, false).ok, true)
  })

  // 16. Scroll restoration
  test('Scroll restoration', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true }).tab
    engine.updateTabScroll(t1.key, { top: 420, left: 16 })
    assert.deepEqual(engine.getTabScroll(t1.key), { top: 420, left: 16 })
  })

  // 17. Resource cleanup (lifecycle hooks + AbortController)
  test('Resource cleanup', () => {
    let closed = false
    let deactivated = false
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true }).tab
    const controller = new AbortController()
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: t1.key,
      initialRoute: t1.route,
      isActive: () => true,
    })
    ctx.context.registerAbortController(controller, 'deactivate')
    ctx.context.onTabDeactivate(() => { deactivated = true })
    ctx.context.onTabClose(() => { closed = true })
    const guard = ctx.context.createRequestGuard()
    assert.equal(guard.isValid(), true)
    ctx.setActive(false)
    assert.equal(deactivated, true)
    assert.equal(controller.signal.aborted, true)
    engine.registerLifecycle(t1.key, { onBeforeClose: () => ctx.dispose() })
    engine.closeTab(t1.key)
    assert.equal(closed, true)
    assert.equal(guard.isValid(), false)
  })

  // 18. Browser history synchronization (no duplicate push + one-time appearance=1 consumption)
  test('Browser history synchronization', () => {
    const engine = makeEngine()
    const r = engine.syncFromRoute({
      routeName: 'applications',
      path: '/applications',
      query: { appearance: '1', filter: 'active' },
      isList: true,
      title: { fallback: 'Applications' },
      tabCompatible: true,
    })
    assert.equal(r.ok, true)
    assert.equal(r.historyAction, 'none')
    assert.equal(r.tab.route.query.appearance, undefined)
    assert.equal(r.tab.route.query.filter, 'active')
    assert.equal(engine.consumeOneTimeFlag(r.tab.key, 'appearance=1'), true)
    assert.equal(engine.consumeOneTimeFlag(r.tab.key, 'appearance=1'), false)
  })

  // 19. Lifecycle disposal via Vue effectScope (zero component warnings)
  test('Lifecycle disposal', () => {
    const scope = effectScope()
    let tracker
    scope.run(() => {
      tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
      tracker.markDirty('header')
      assert.equal(tracker.isDirty.value, true)
    })
    scope.stop()
    assert.equal(tracker.isDirty.value, false)
    assert.equal(tracker.dirtySourceIds.value.length, 0)
  })

  // 20. Repeated disposal safety (idempotent dispose)
  test('Repeated disposal safety', () => {
    let changeCount = 0
    const tracker = tabDirtyMod.useTabDirty({
      bindBeforeUnload: false,
      onChange: () => { changeCount++ },
    })
    tracker.markDirty('header')
    const beforeDispose = changeCount
    tracker.dispose()
    tracker.dispose()
    tracker.dispose()
    assert.equal(changeCount, beforeDispose + 1)
    assert.equal(tracker.isDirty.value, false)
  })

  // 21. Multiple dirty forms cleanup (clearing one preserves the other)
  test('Multiple dirty forms cleanup', () => {
    const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
    tracker.markDirty('header')
    tracker.markDirty('lines')
    tracker.markDirty('attachments')
    tracker.clearSource('lines')
    assert.equal(tracker.isSourceDirty('header'), true)
    assert.equal(tracker.isSourceDirty('lines'), false)
    assert.equal(tracker.isSourceDirty('attachments'), true)
    assert.deepEqual(tracker.dirtySourceIds.value, ['attachments', 'header'])
    tracker.clearAll()
    assert.equal(tracker.isDirty.value, false)
  })

  // 22. beforeunload registration and removal
  test('beforeunload registration and removal', () => {
    const listeners = new Map()
    const prevWindow = globalThis.window
    globalThis.window = {
      addEventListener: (type, fn) => {
        if (!listeners.has(type)) listeners.set(type, new Set())
        listeners.get(type).add(fn)
      },
      removeEventListener: (type, fn) => {
        listeners.get(type)?.delete(fn)
      },
    }
    try {
      const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: true })
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 0)
      const tok = tracker.beginSave('header')
      tracker.markDirty('header')
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 1)
      tracker.markDirty('lines')
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 1)
      tracker.clearSource('header')
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 1)
      tracker.clearSource('lines')
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 0)
      // Late save after clear does nothing
      assert.equal(tracker.markSaved(tok), false)
      tracker.dispose()
      assert.equal(listeners.get('beforeunload')?.size ?? 0, 0)
    } finally {
      if (prevWindow === undefined) delete globalThis.window
      else globalThis.window = prevWindow
    }
  })

  // 23. Isolation of nested route arrays
  test('Isolation of nested route arrays', () => {
    const originalParams = { tags: ['alpha', 'beta'], id: '42' }
    const originalQuery = { status: ['open', 'draft'] }
    const snap = tabIdentity.createRouteSnapshot('purchaseOrder', '/purchase-orders/42', originalParams, originalQuery)
    const cloned = tabIdentity.cloneRouteSnapshot(snap)
    // Mutating source and cloned arrays must NOT affect the stored snapshot
    originalParams.tags.push('mutated')
    originalQuery.status.push('mutated')
    cloned.params.tags.push('cloned-only')
    cloned.query.status.push('cloned-only')
    assert.deepEqual(snap.params.tags, ['alpha', 'beta'])
    assert.deepEqual(snap.query.status, ['open', 'draft'])
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:purchaseOrder:id=42',
      initialRoute: snap,
      isActive: () => true,
    })
    assert.deepEqual(ctx.context.route.value.params.tags, ['alpha', 'beta'])
    assert.deepEqual(ctx.context.route.value.query.status, ['open', 'draft'])
  })

  // 24. Late save completion after tab disposal
  test('Late save completion after tab disposal', () => {
    const tracker = tabDirtyMod.useTabDirty({ bindBeforeUnload: false })
    tracker.markDirty('description')
    const inFlight = tracker.beginSave('description')
    tracker.dispose()
    assert.equal(tracker.markSaved(inFlight), false)
    tracker.markSaveFailed('description')
    assert.equal(tracker.isDirty.value, false)
    assert.equal(tracker.dirtySourceIds.value.length, 0)
  })

  // --- TAB-005: Strict Tab Scope Isolation (Engine Unit Tests) ---
  test('TAB-005 Explicit different username rejected', () => {
    const engine = makeEngine()
    const res = engine.openTab({
      routeName: 'suppliers',
      path: '/suppliers',
      isList: true,
      scope: { username: 'other_user', siteId: 1 },
      title: { fallback: 'Suppliers' },
      tabCompatible: true,
    })
    assert.equal(res.ok, false)
    assert.equal(res.reason, 'scope_mismatch')
    assert.equal(engine.tabCount.value, 0)
  })

  test('TAB-005 Explicit different site rejected', () => {
    const engine = makeEngine()
    const res = engine.openTab({
      routeName: 'suppliers',
      path: '/suppliers',
      isList: true,
      scope: { username: 'ahmed', siteId: 2 },
      title: { fallback: 'Suppliers' },
      tabCompatible: true,
    })
    assert.equal(res.ok, false)
    assert.equal(res.reason, 'scope_mismatch')
    assert.equal(engine.tabCount.value, 0)
  })

  test('TAB-005 Missing active scope rejected even with input.scope', () => {
    const engine = tabsMod.createWorkspaceTabs({ isEnabled: () => true, bindBeforeUnload: false })
    const res = engine.openTab({
      routeName: 'suppliers',
      path: '/suppliers',
      isList: true,
      scope: { username: 'spoofed', siteId: 1 },
      title: { fallback: 'Suppliers' },
      tabCompatible: true,
    })
    assert.equal(res.ok, false)
    assert.equal(res.reason, 'unauthenticated')
    assert.equal(engine.tabCount.value, 0)
  })

  test('TAB-005 Unique tab keys prevent cross-scope duplicates', () => {
    const engine = makeEngine()
    const r1 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/12', params: { id: '12' }, title: { fallback: 'PO 12' }, tabCompatible: true })
    assert.equal(r1.ok, true)
    assert.equal(engine.setContextScope({ username: 'ahmed', siteId: 2 }, { force: true }), true)
    assert.equal(engine.tabCount.value, 0)
    const r2 = engine.openTab({ routeName: 'purchaseOrder', path: '/purchase-orders/12', params: { id: '12' }, title: { fallback: 'PO 12' }, tabCompatible: true })
    assert.equal(r2.ok, true)
    assert.equal(engine.tabCount.value, 1)
    assert.notEqual(r1.tab.instanceId, r2.tab.instanceId)
  })

  // --- TAB-006: Stale Async Request Protection (Lifecycle & Channel Tests) ---
  test('TAB-006 Deactivation-scoped guard invalid immediately and stays invalid after reactivation', () => {
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:orders',
      initialRoute: tabIdentity.createRouteSnapshot('orders', '/work-orders'),
      isActive: () => true,
    })
    const guard = ctx.context.createRequestGuard({ scope: 'deactivate' })
    const closeGuard = ctx.context.createRequestGuard({ scope: 'close' })
    assert.equal(guard.isValid(), true)
    assert.equal(closeGuard.isValid(), true)
    ctx.setActive(false)
    assert.equal(guard.isValid(), false)
    assert.equal(closeGuard.isValid(), true)
    ctx.setActive(true)
    assert.equal(guard.isValid(), false)
    assert.equal(closeGuard.isValid(), true)
    ctx.dispose()
    assert.equal(closeGuard.isValid(), false)
  })

  test('TAB-006 Independent request channels and latest-only within one channel', () => {
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:purchase',
      initialRoute: tabIdentity.createRouteSnapshot('purchase', '/purchase-requests/1', { id: '1' }),
      isActive: () => true,
    })
    const chA1 = ctx.context.createRequestGuard({ channel: 'lines' })
    const chB1 = ctx.context.createRequestGuard({ channel: 'approvals' })
    assert.equal(chA1.isValid(), true)
    assert.equal(chB1.isValid(), true)
    const chA2 = ctx.context.createRequestGuard({ channel: 'lines' })
    assert.equal(chA1.isValid(), false)
    assert.equal(chA2.isValid(), true)
    assert.equal(chB1.isValid(), true)
  })

  test('TAB-006 Guard invalidated after route snapshot replacement', () => {
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:suppliers',
      initialRoute: tabIdentity.createRouteSnapshot('suppliers', '/suppliers', {}, { q: 'a' }),
      isActive: () => true,
    })
    const guard = ctx.context.createRequestGuard({ invalidateOnRouteChange: true })
    assert.equal(guard.isValid(), true)
    ctx.setRouteSnapshot(tabIdentity.createRouteSnapshot('suppliers', '/suppliers', {}, { q: 'b' }))
    assert.equal(guard.isValid(), false)
  })

  // --- TAB-007: Safe Pending Close Confirmation (Engine Unit Tests) ---
  test('TAB-007 Pending close refreshes on additional edits or newly dirty tab', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/1', params: { id: '1' }, title: { fallback: 'PR 1' }, tabCompatible: true }).tab
    const t2 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/2', params: { id: '2' }, title: { fallback: 'PR 2' }, tabCompatible: true }).tab
    engine.setTabDirty(t1.key, true, ['header'])
    const first = engine.closeAllTabs()
    assert.equal(first.ok, false)
    assert.equal(first.reason, 'dirty_confirmation_required')
    // User edits t2 before confirming discard!
    engine.setTabDirty(t2.key, true, ['lines'])
    const retry = engine.confirmPendingClose()
    assert.equal(retry.ok, false)
    assert.equal(retry.reason, 'dirty_confirmation_required')
    assert.equal(retry.pending.dirtyKeys.length, 2)
    assert.equal(engine.tabCount.value, 2)
    // Confirming again with no further edits succeeds
    const confirmed = engine.confirmPendingClose()
    assert.equal(confirmed.ok, true)
    assert.equal(engine.tabCount.value, 0)
  })

  test('TAB-007 Stale pending close rejected after close and reopen of same route', () => {
    const engine = makeEngine()
    const t1 = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/7', params: { id: '7' }, title: { fallback: 'PR 7' }, tabCompatible: true }).tab
    engine.setTabDirty(t1.key, true, ['header'])
    const first = engine.closeTab(t1.key)
    assert.equal(first.ok, false)
    // Force close and reopen same route (brand new instanceId)
    engine.closeTab(t1.key, { force: true })
    const tReopened = engine.openTab({ routeName: 'purchase', path: '/purchase-requests/7', params: { id: '7' }, title: { fallback: 'PR 7' }, tabCompatible: true }).tab
    assert.notEqual(tReopened.instanceId, t1.instanceId)
    const stale = engine.confirmPendingClose()
    assert.equal(stale.ok, false)
    assert.equal(stale.reason, 'stale_pending_close')
    assert.equal(engine.tabCount.value, 1)
  })

  // --- TAB-009: Cleanup Executes Exactly Once (Lifecycle Integration) ---
  test('TAB-009 Hidden tab cleanup executes exactly once', () => {
    let closeCount = 0
    const ctx = routeCtxMod.createTabRouteContext({
      tabKey: 'tab:hidden',
      initialRoute: tabIdentity.createRouteSnapshot('orders', '/work-orders'),
      isActive: () => true,
    })
    ctx.context.onTabClose(() => { closeCount++ })
    ctx.dispose()
    ctx.dispose()
    assert.equal(closeCount, 1)
  })

  // --- TAB-008 & TAB-011: Production Navigation Coordinator + Vue Router createMemoryHistory ---
  await asyncTest('TAB-008 Production coordinator: success, guard cancel rollback, noop, redirect & history sync', async () => {
    let blockOrders = false
    let redirectToSuppliers = false
    let throwOnNavigate = false
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { render: () => null } },
        { path: '/suppliers', name: 'suppliers', component: { render: () => null } },
        { path: '/work-orders', name: 'orders', component: { render: () => null } },
      ],
    })
    router.beforeEach(to => {
      if (throwOnNavigate && to.name === 'orders') throw new Error('router_boom')
      if (blockOrders && to.name === 'orders') return false
      if (redirectToSuppliers && to.name === 'orders') return { name: 'suppliers' }
      return true
    })

    const engine = makeEngine()
    const sup = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true }).tab
    const wo = engine.openTab({ routeName: 'orders', path: '/work-orders', isList: true, title: { fallback: 'Work orders' }, tabCompatible: true }).tab
    await router.push('/suppliers')
    engine.activateTab(sup.key)

    const coordinator = navCoordMod.createWorkspaceNavigationCoordinator({
      controller: engine,
      router,
      getFallbackPath: () => '/',
    })

    // 1. Duplicate navigation to active tab & URL is a safe no-op
    const noopRes = await coordinator.activateTabWithRouter(sup.key)
    assert.equal(noopRes.ok, true)
    assert.equal(noopRes.status, 'noop')
    assert.equal(engine.activeKey.value, sup.key)

    // 2. Cancelled guard keeps previous active tab untouched (never restores null)
    blockOrders = true
    const cancelRes = await coordinator.activateTabWithRouter(wo.key)
    assert.equal(cancelRes.ok, false)
    assert.equal(cancelRes.reason, 'cancelled')
    assert.equal(engine.activeKey.value, sup.key)
    assert.equal(router.currentRoute.value.name, 'suppliers')
    blockOrders = false

    // 3. Thrown router error keeps previous active tab untouched
    throwOnNavigate = true
    const errRes = await coordinator.activateTabWithRouter(wo.key)
    assert.equal(errRes.ok, false)
    assert.equal(errRes.reason, 'error')
    assert.equal(engine.activeKey.value, sup.key)
    throwOnNavigate = false

    // 4. Successful activation commits target tab
    const okRes = await coordinator.activateTabWithRouter(wo.key)
    assert.equal(okRes.ok, true)
    assert.equal(okRes.status, 'activated')
    assert.equal(engine.activeKey.value, wo.key)
    assert.equal(router.currentRoute.value.name, 'orders')

    // 5. Redirect reconciliation resolves to destination tab
    await router.push('/')
    redirectToSuppliers = true
    const redirRes = await coordinator.activateTabWithRouter(wo.key)
    assert.equal(redirRes.ok, true)
    assert.equal(redirRes.status, 'redirected')
    assert.equal(engine.activeKey.value, sup.key)
    assert.equal(router.currentRoute.value.name, 'suppliers')
    redirectToSuppliers = false

    // 6. Browser Back/Forward sync produces historyAction 'none'
    await router.push('/work-orders')
    const synced = coordinator.syncFromHistoryRoute(router.currentRoute.value, {
      isList: true,
      title: { fallback: 'Work orders' },
      tabCompatible: true,
    })
    assert.equal(synced.ok, true)
    assert.equal(synced.historyAction, 'none')
    assert.equal(engine.activeKey.value, wo.key)
  })

  // --- TAB-008: Rapid consecutive navigation supersedes older async completion ---
  await asyncTest('TAB-008 Rapid consecutive navigation supersedes stale completion', async () => {
    let releaseFirst
    const firstBlocked = new Promise(resolve => { releaseFirst = resolve })
    let delayFirst = true
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/suppliers', name: 'suppliers', component: { render: () => null } },
        { path: '/work-orders', name: 'orders', component: { render: () => null } },
        { path: '/purchase-requests', name: 'purchases', component: { render: () => null } },
      ],
    })
    router.beforeEach(async to => {
      if (delayFirst && to.name === 'orders') {
        delayFirst = false
        await firstBlocked
      }
      return true
    })

    const engine = makeEngine()
    const sup = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true }).tab
    const wo = engine.openTab({ routeName: 'orders', path: '/work-orders', isList: true, title: { fallback: 'Work orders' }, tabCompatible: true }).tab
    const pr = engine.openTab({ routeName: 'purchases', path: '/purchase-requests', isList: true, title: { fallback: 'Purchases' }, tabCompatible: true }).tab
    await router.push('/suppliers')
    engine.activateTab(sup.key)

    const coordinator = navCoordMod.createWorkspaceNavigationCoordinator({ controller: engine, router })
    const p1 = coordinator.activateTabWithRouter(wo.key)
    const p2 = coordinator.activateTabWithRouter(pr.key)
    releaseFirst()
    const [r1, r2] = await Promise.all([p1, p2])
    assert.equal(r1.ok, false)
    assert.equal(r1.reason, 'superseded')
    assert.equal(r2.ok, true)
    assert.equal(engine.activeKey.value, pr.key)
    assert.equal(router.currentRoute.value.name, 'purchases')
  })

  // --- TAB-012: Explicit RouteIdentityPolicy for nonstandard route params ---
  test('TAB-012 Explicit RouteIdentityPolicy separates suppliers records & modes', () => {
    const engine = makeEngine()
    const list = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true })
    const rec12 = engine.openTab({ routeName: 'suppliers', path: '/suppliers/12', params: { entry: '12' }, title: { fallback: 'Supplier 12' }, tabCompatible: true })
    const rec13 = engine.openTab({ routeName: 'suppliers', path: '/suppliers/13', params: { entry: '13' }, title: { fallback: 'Supplier 13' }, tabCompatible: true })
    const createNew = engine.openTab({ routeName: 'suppliers', path: '/suppliers/new', params: { entry: 'new' }, title: { fallback: 'New Supplier' }, tabCompatible: true })
    const edit12 = engine.openTab({ routeName: 'suppliers', path: '/suppliers/12/edit', params: { entry: '12', edit: 'edit' }, title: { fallback: 'Edit Supplier 12' }, tabCompatible: true })
    assert.equal(list.ok && rec12.ok && rec13.ok && createNew.ok && edit12.ok, true)
    const keys = new Set([list.tab.key, rec12.tab.key, rec13.tab.key, createNew.tab.key, edit12.tab.key])
    assert.equal(keys.size, 5)
    assert.equal(engine.tabCount.value, 5)
  })

  // --- TAB-013: Close and reopen uses fresh instanceId & isolated cleanup ---
  test('TAB-013 Reopened tab gets fresh instanceId without old cleanup interference', () => {
    const engine = makeEngine()
    let oldCleanupCalls = 0
    let newCleanupCalls = 0
    const first = engine.openTab({ routeName: 'suppliers', path: '/suppliers/12', params: { entry: '12' }, title: { fallback: 'Supplier 12' }, tabCompatible: true }).tab
    engine.registerLifecycle(first.key, { onBeforeClose: () => { oldCleanupCalls++ } })
    assert.equal(engine.closeTab(first.key).ok, true)
    assert.equal(oldCleanupCalls, 1)

    const second = engine.openTab({ routeName: 'suppliers', path: '/suppliers/12', params: { entry: '12' }, title: { fallback: 'Supplier 12' }, tabCompatible: true }).tab
    assert.equal(second.key, first.key)
    assert.notEqual(second.instanceId, first.instanceId)
    engine.registerLifecycle(second.key, { onBeforeClose: () => { newCleanupCalls++ } })
    assert.equal(engine.closeTab(second.key).ok, true)
    assert.equal(oldCleanupCalls, 1)
    assert.equal(newCleanupCalls, 1)
  })

  // --- TAB-014: Explicit tabCompatible opt-in required ---
  test('TAB-014 Missing or false tabCompatible is rejected as incompatible_screen', () => {
    const engine = makeEngine()
    const omitted = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' } })
    assert.equal(omitted.ok, false)
    assert.equal(omitted.reason, 'incompatible_screen')

    const explicitFalse = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: false })
    assert.equal(explicitFalse.ok, false)
    assert.equal(explicitFalse.reason, 'incompatible_screen')
    assert.equal(engine.tabCount.value, 0)
  })

  // --- TAB-015: Closing last tab navigates to authorized landing path ---
  await asyncTest('TAB-015 Closing last tab navigates to authorized landing path', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'home', component: { render: () => null } },
        { path: '/profile', name: 'profile', component: { render: () => null } },
        { path: '/suppliers', name: 'suppliers', component: { render: () => null } },
      ],
    })
    const engine = makeEngine()
    const sup = engine.openTab({ routeName: 'suppliers', path: '/suppliers', isList: true, title: { fallback: 'Suppliers' }, tabCompatible: true }).tab
    await router.push('/suppliers')

    const coordinator = navCoordMod.createWorkspaceNavigationCoordinator({
      controller: engine,
      router,
      getFallbackPath: () => '/profile',
    })
    const res = await coordinator.closeTabWithRouter(sup.key)
    assert.equal(res.ok, true)
    assert.equal(res.nextActiveKey, null)
    assert.equal(res.navigatedTo, '/profile')
    assert.equal(router.currentRoute.value.path, '/profile')
    assert.equal(engine.tabCount.value, 0)
  })

  console.log(`\nALL ${passed}/${passed} workspace tab tests PASSED (Engine Unit + Lifecycle + Coordinator + Vue Router MemoryHistory).`)
  console.log('NOTE: Live browser acceptance tests remain NOT_VERIFIED until manually verified in a browser.')
} finally {
  rmSync(tempDir, { recursive: true, force: true })
}
