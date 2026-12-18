import type { FromInboxContext, OpenTabInput, RouteParams, RouteQuery, TabRouteSnapshot, TabRouteSnapshotView } from './types'

/**
 * Query parameters that carry transient navigation intent and must NEVER
 * become part of a tab's stable identity key.
 */
export const TRANSIENT_QUERY_KEYS = new Set(['fromInbox', 'fromTask', 'appearance'])

/** Default route parameter keys that distinguish independent detail records. */
export const DEFAULT_IDENTITY_PARAMS = ['id', 'kind']

export interface RouteIdentityPolicy {
  /** Route parameter keys that define independent tab identities (never global wildcard). */
  identityParams: string[]
  /** Optional allow-list of filter query keys preserved on the tab. */
  allowedQueryKeys?: string[]
}

/**
 * Explicit route identity policies for routes with nonstandard parameter names
 * matching `erp-backbone/frontend/src/main.ts` (TAB-012).
 *
 * Examples for `suppliers` (`/suppliers/:entry(new|\d+)?/:edit(edit)?`):
 * - `/suppliers`         -> `tab:suppliers`
 * - `/suppliers/12`      -> `tab:suppliers:entry=12`
 * - `/suppliers/13`      -> `tab:suppliers:entry=13`
 * - `/suppliers/new`     -> `tab:suppliers:entry=new`
 * - `/suppliers/12/edit` -> `tab:suppliers:edit=edit&entry=12`
 */
const ROUTE_IDENTITY_POLICIES = new Map<string, RouteIdentityPolicy>([
  ['suppliers', { identityParams: ['entry', 'edit'] }],
  ['customers', { identityParams: ['entry', 'edit'] }],
  ['items', { identityParams: ['entry', 'edit'] }],
  ['hrSetup', { identityParams: ['kind', 'entry', 'edit'] }],
  ['supply', { identityParams: ['section', 'entry'] }],
  ['crm', { identityParams: ['section', 'entry'] }],
  ['attendanceCorrectionRequest', { identityParams: ['sessionId'] }],
  ['reportsDashboard', { identityParams: ['board'] }],
  ['reportsDetail', { identityParams: ['metric'] }],
])

export function registerRouteIdentityPolicy(routeName: string, policy: RouteIdentityPolicy): void {
  ROUTE_IDENTITY_POLICIES.set(routeName, {
    identityParams: [...policy.identityParams],
    allowedQueryKeys: policy.allowedQueryKeys ? [...policy.allowedQueryKeys] : undefined,
  })
}

export function getRouteIdentityPolicy(routeName: string): RouteIdentityPolicy | undefined {
  return ROUTE_IDENTITY_POLICIES.get(routeName)
}

/**
 * Normalize query values to plain strings / string arrays and omit nullish entries.
 */
export function normalizeQuery(query?: RouteQuery): Record<string, string | string[]> {
  const result: Record<string, string | string[]> = {}
  if (!query) return result
  for (const key of Object.keys(query).sort()) {
    const raw = query[key]
    if (raw === undefined || raw === null || raw === '') continue
    if (Array.isArray(raw)) {
      const cleaned = raw.filter((v): v is string => typeof v === 'string' && v !== '')
      if (cleaned.length) result[key] = cleaned
    } else {
      result[key] = String(raw)
    }
  }
  return result
}

/**
 * Filter query params down to allowed filter keys, stripping transient intent flags.
 */
export function filterTabQuery(
  query: Record<string, string | string[]>,
  allowedQueryKeys?: string[],
): Record<string, string | string[]> {
  const allowSet = allowedQueryKeys ? new Set(allowedQueryKeys) : null
  const out: Record<string, string | string[]> = {}
  for (const key of Object.keys(query).sort()) {
    if (TRANSIENT_QUERY_KEYS.has(key)) continue
    if (allowSet && !allowSet.has(key)) continue
    const val = query[key]
    out[key] = Array.isArray(val) ? [...val] : val
  }
  return out
}

/**
 * Deeply clone a route snapshot (including nested params & query arrays)
 * when crossing from readonly tab views into mutable Vue Router boundaries.
 */
export function cloneRouteSnapshot(snapshot: TabRouteSnapshot | TabRouteSnapshotView): TabRouteSnapshot {
  const params: RouteParams = {}
  for (const key of Object.keys(snapshot.params)) {
    const val = snapshot.params[key]
    params[key] = Array.isArray(val) ? [...val] : String(val)
  }
  const query: Record<string, string | string[]> = {}
  for (const key of Object.keys(snapshot.query)) {
    const val = snapshot.query[key]
    query[key] = Array.isArray(val) ? [...val] : String(val)
  }
  return {
    name: snapshot.name,
    path: snapshot.path,
    fullPath: snapshot.fullPath,
    params,
    query,
    hash: snapshot.hash,
  }
}

/**
 * Extract structured fromInbox context without polluting tab identity.
 */
export function extractFromInboxContext(query?: RouteQuery): FromInboxContext | undefined {
  const raw = query?.fromInbox
  if (typeof raw !== 'string' || !raw.trim()) return undefined
  const params = new URLSearchParams(raw)
  const ctx: FromInboxContext = { raw }
  const kind = params.get('kind')
  const site = params.get('site')
  const action = params.get('action')
  if (kind) ctx.kind = kind
  if (site) ctx.site = site
  if (action) ctx.action = action
  return ctx
}

/**
 * Consume one-time query flags (such as `appearance=1`) so they are not re-applied
 * on tab reactivation or browser history restoration.
 */
export function extractOneTimeFlags(query?: RouteQuery): {
  consumedFlags: string[]
  sanitizedQuery: RouteQuery
} {
  const consumedFlags: string[] = []
  const sanitizedQuery: RouteQuery = { ...(query ?? {}) }
  if (sanitizedQuery.appearance === '1' || sanitizedQuery.appearance === 1 || sanitizedQuery.appearance === true) {
    consumedFlags.push('appearance=1')
    delete sanitizedQuery.appearance
  }
  return { consumedFlags, sanitizedQuery }
}

/**
 * Build a deterministic URL fullPath string from path, sanitized query, and hash.
 */
export function buildFullPath(path: string, query: Record<string, string | string[]>, hash = ''): string {
  const params = new URLSearchParams()
  for (const key of Object.keys(query).sort()) {
    const val = query[key]
    if (Array.isArray(val)) {
      for (const item of val) params.append(key, item)
    } else if (val !== '') {
      params.append(key, val)
    }
  }
  const qs = params.toString()
  const normalizedHash = hash && !hash.startsWith('#') ? `#${hash}` : hash
  return `${path}${qs ? `?${qs}` : ''}${normalizedHash}`
}

/**
 * Build a stable tab key independent of transient query params or filter changes.
 *
 * Rules:
 * - List screens are grouped by `routeName` (e.g. `tab:purchaseOrders`).
 * - Detail screens include record identity params (e.g. `tab:purchaseOrder:id=12` vs `id=13`).
 * - Filter changes update the existing tab's query snapshot instead of creating a new tab.
 * - `fromInbox`, `fromTask`, and `appearance=1` never affect tab identity.
 */
export function computeTabKey(input: Pick<OpenTabInput, 'routeName' | 'params' | 'isList' | 'identityParams'>): string {
  const base = `tab:${input.routeName}`
  if (input.isList) return base
  const params: RouteParams = input.params ?? {}
  const policyParams = getRouteIdentityPolicy(input.routeName)?.identityParams
  const keys = (input.identityParams ?? policyParams ?? DEFAULT_IDENTITY_PARAMS).filter(k => {
    const val = params[k]
    if (Array.isArray(val)) return val.length > 0 && val.some(Boolean)
    return val !== undefined && val !== null && String(val).trim() !== ''
  })
  if (!keys.length) return base
  const parts = keys
    .sort()
    .map(k => {
      const val = params[k]
      const encoded = Array.isArray(val) ? val.join(',') : String(val).trim()
      return `${k}=${encoded}`
    })
  return `${base}:${parts.join('&')}`
}

/**
 * Create an immutable-shaped route snapshot suitable for per-tab isolation.
 */
export function createRouteSnapshot(
  routeName: string,
  path: string,
  params?: RouteParams,
  query?: RouteQuery,
  hash = '',
  allowedQueryKeys?: string[],
): TabRouteSnapshot {
  const normalizedParams: RouteParams = {}
  if (params) {
    for (const key of Object.keys(params).sort()) {
      const val = params[key]
      normalizedParams[key] = Array.isArray(val) ? [...val] : String(val)
    }
  }
  const normalizedQuery = filterTabQuery(normalizeQuery(query), allowedQueryKeys)
  return {
    name: routeName,
    path,
    params: normalizedParams,
    query: normalizedQuery,
    hash,
    fullPath: buildFullPath(path, normalizedQuery, hash),
  }
}

/**
 * Build a context isolation key for user + site scope.
 */
export function formatScopeKey(username: string, siteId: number | null): string {
  return `${username}::site:${siteId === null ? 'global' : String(siteId)}`
}
