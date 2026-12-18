import type { DeepReadonly } from 'vue'

export type RouteQueryValue = string | number | boolean | null | undefined | Array<string | null | undefined>
export type RouteQuery = Record<string, RouteQueryValue>
export type RouteParams = Record<string, string | string[]>

export interface TabRouteSnapshot {
  name: string
  path: string
  fullPath: string
  params: RouteParams
  query: Record<string, string | string[]>
  hash: string
}

export type TabRouteSnapshotView = DeepReadonly<TabRouteSnapshot>

export interface TabScrollPosition {
  top: number
  left: number
}

export interface TabContextScope {
  username: string
  siteId: number | null
}

export interface TabTitleSource {
  /** Translation key passed to t() on every locale change. */
  labelKey?: string
  /** Optional localized map { en, ar, ... }. */
  labelMap?: Record<string, string | undefined>
  /** Optional dynamic suffix such as document number or record ID. */
  suffix?: string
  /** Fallback raw label if no key or map is supplied. */
  fallback?: string
}

export interface FromInboxContext {
  kind?: string
  site?: string
  action?: string
  raw: string
}

export interface WorkspaceTab {
  /** Stable tab identity key (never raw route.fullPath alone). */
  key: string
  /** Unique monotonic instance id distinguishing closed-and-reopened tabs on the same route. */
  instanceId: string
  /** Route name registered in vue-router. */
  routeName: string
  /** Screen id matching navigation.ts (used for RBAC/visibility checks). */
  screenId?: string
  /** Optional module id for module-level permission checks. */
  moduleId?: string
  /** Route snapshot isolated per tab. */
  route: TabRouteSnapshot
  /** Dynamic title source re-evaluated reactively when locale changes. */
  title: TabTitleSource
  /** Scroll position saved before switching away. */
  scroll: TabScrollPosition
  /** Whether any form inside this tab currently has unsaved changes. */
  dirty: boolean
  /** Monotonic revision incremented on every dirty-state update for safe close confirmation. */
  dirtyRevision: number
  /** Names of individual dirty form sources within this tab. */
  dirtySources: string[]
  /** Context captured when the tab was opened (user + site isolation). */
  scope: TabContextScope
  /** Transient navigation provenance (never part of tab identity). */
  fromInbox?: FromInboxContext
  /** One-time flags consumed once after opening (e.g. appearance=1). */
  consumedFlags: string[]
  /** Timestamp of creation in ms. */
  openedAt: number
  /** Timestamp of last activation in ms. */
  lastActivatedAt: number
  /** Whether the target screen is explicitly certified for tab keep-alive. */
  tabCompatible: boolean
}

/**
 * Public readonly projection exposed by `createWorkspaceTabs().tabs` and consumed
 * by WorkspaceTabBar, WorkspaceTabHost, and child components.
 */
export type WorkspaceTabView = DeepReadonly<WorkspaceTab>

export interface OpenTabInput {
  routeName: string
  path: string
  params?: RouteParams
  query?: RouteQuery
  hash?: string
  screenId?: string
  moduleId?: string
  title: TabTitleSource
  tabCompatible?: boolean
  /** Optional explicit identity param keys for detail pages (defaults to ['id', 'kind']). */
  identityParams?: string[]
  /** Optional allow-list of query keys preserved as tab filters. */
  allowedQueryKeys?: string[]
  /** If true, open as list tab grouped strictly by routeName. */
  isList?: boolean
  /** Optional scope assertion; rejected if it conflicts with the active currentScope. */
  scope?: TabContextScope
}

export type OpenTabFailureReason =
  | 'feature_disabled'
  | 'unauthenticated'
  | 'scope_mismatch'
  | 'forbidden'
  | 'limit_reached'
  | 'incompatible_screen'

export type OpenTabResult =
  | { ok: true; tab: WorkspaceTabView; reused: boolean; historyAction: 'push' | 'replace' | 'none' }
  | { ok: false; reason: OpenTabFailureReason; messageKey: string; tab?: WorkspaceTabView }

export type PendingCloseMode = 'single' | 'others' | 'all'

export interface PendingCloseTargetSnapshot {
  key: string
  instanceId: string
  dirty: boolean
  dirtyRevision: number
  dirtySources: string[]
}

export interface PendingCloseRequest {
  mode: PendingCloseMode
  /** Tab keys that would be closed if confirmed. */
  targetKeys: string[]
  /** Subset of targetKeys that currently have unsaved changes. */
  dirtyKeys: string[]
  /** Exact instance & dirty-revision snapshot captured when confirmation opened. */
  targets: PendingCloseTargetSnapshot[]
  /** Optional tab key to keep open when mode === 'others'. */
  keepKey?: string
}

export type CloseTabResult =
  | { ok: true; closedKeys: string[]; nextActiveKey: string | null }
  | { ok: false; reason: 'dirty_confirmation_required'; pending: PendingCloseRequest }
  | { ok: false; reason: 'stale_pending_close' }
  | { ok: false; reason: 'not_found' }

export interface WorkspaceTabPermissionCheck {
  (tab: { screenId?: string; moduleId?: string; routeName: string; path: string }): boolean
}

export interface SiteSwitchCheckResult {
  canSwitchImmediately: boolean
  dirtyTabKeys: string[]
}

export interface WorkspaceTabErrorNotice {
  code: OpenTabFailureReason
  messageKey: string
  timestamp: number
}
