import { readonly, ref } from 'vue'

/**
 * Single central runtime feature flag for the Unified Multi-Tab Workspace.
 * Default MUST remain false during Phase 1 so the legacy single-view rendering
 * path stays completely unchanged unless explicitly opted in.
 */
const _workspaceTabsEnabled = ref(false)

export const workspaceTabsEnabled = readonly(_workspaceTabsEnabled)

export function isWorkspaceTabsEnabled(): boolean {
  return _workspaceTabsEnabled.value
}

export type SetFeatureFlagResult =
  | { ok: true; enabled: boolean }
  | { ok: false; reason: 'unresolved_drafts' }

/**
 * Toggle the workspace tabs feature flag.
 * Disabling the feature while unsaved drafts exist is refused until drafts are resolved.
 */
export function setWorkspaceTabsEnabled(next: boolean, hasDirtyTabs = false): SetFeatureFlagResult {
  if (!next && _workspaceTabsEnabled.value && hasDirtyTabs) {
    return { ok: false, reason: 'unresolved_drafts' }
  }
  _workspaceTabsEnabled.value = next
  return { ok: true, enabled: next }
}
