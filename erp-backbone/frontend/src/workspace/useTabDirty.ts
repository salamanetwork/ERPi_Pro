import { computed, getCurrentInstance, getCurrentScope, onBeforeUnmount, onScopeDispose, reactive, readonly, ref } from 'vue'

export interface UseTabDirtyOptions {
  /** Optional callback fired whenever aggregate dirty state changes for this tab. */
  onChange?: (dirty: boolean, sources: string[]) => void
  /** If true, attaches a window `beforeunload` guard while this tab has unsaved drafts. */
  bindBeforeUnload?: boolean
}

export interface SaveToken {
  source: string
  revision: number
}

/**
 * Multi-form dirty state tracker for a single tab instance.
 *
 * Guarantees:
 * - Multiple forms inside the same tab use independent `source` keys.
 * - Saving form A never clears dirty edits on form B.
 * - Each edit increments a local monotonic revision counter per source.
 * - A stale save response (started at an earlier revision) NEVER clears newer edits.
 * - A failed save leaves the source marked dirty.
 * - Draft contents are kept strictly in memory (never written to localStorage).
 * - Lifecycle integration only registers hooks when an active component instance or
 *   effectScope exists, preventing Vue lifecycle warnings in standalone tests/stores.
 */
export function useTabDirty(options: UseTabDirtyOptions = {}) {
  const dirtySources = reactive<Map<string, number>>(new Map())
  const latestRevision = reactive<Map<string, number>>(new Map())
  const active = ref(true)
  let disposed = false

  const dirtySourceIds = computed<string[]>(() => Array.from(dirtySources.keys()).sort())
  const isDirty = computed<boolean>(() => dirtySources.size > 0)

  function emitChange() {
    options.onChange?.(dirtySources.size > 0, Array.from(dirtySources.keys()).sort())
  }

  function handleBeforeUnload(event: BeforeUnloadEvent) {
    if (dirtySources.size === 0) return
    event.preventDefault()
    event.returnValue = ''
  }

  let beforeUnloadBound = false
  function syncBeforeUnload() {
    if (!options.bindBeforeUnload || typeof window === 'undefined') return
    const shouldBind = dirtySources.size > 0 && !disposed
    if (shouldBind && !beforeUnloadBound) {
      window.addEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = true
    } else if (!shouldBind && beforeUnloadBound) {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = false
    }
  }

  function markDirty(source = 'default'): number {
    if (!active.value || disposed) return latestRevision.get(source) ?? 0
    const next = (latestRevision.get(source) ?? 0) + 1
    latestRevision.set(source, next)
    dirtySources.set(source, next)
    syncBeforeUnload()
    emitChange()
    return next
  }

  /**
   * Capture the current revision right before starting an async save request.
   * Pass the returned token to `markSaved()` when the save succeeds.
   */
  function beginSave(source = 'default'): SaveToken {
    const revision = latestRevision.get(source) ?? 0
    return { source, revision }
  }

  /**
   * Clear dirty state for `source` ONLY if no newer edit happened since `beginSave()`.
   * Returns `true` if the dirty flag was cleared, or `false` if preserved or already disposed.
   */
  function markSaved(sourceOrToken: string | SaveToken, expectedRevision?: number): boolean {
    if (disposed || !active.value) return false
    const source = typeof sourceOrToken === 'string' ? sourceOrToken : sourceOrToken.source
    const savedRevision = typeof sourceOrToken === 'string' ? expectedRevision : sourceOrToken.revision
    const current = dirtySources.get(source)
    if (current === undefined) return false
    if (savedRevision !== undefined && current > savedRevision) {
      // Stale save completed after newer edits were made; preserve dirty flag.
      return false
    }
    dirtySources.delete(source)
    syncBeforeUnload()
    emitChange()
    return true
  }

  /**
   * Mark a save attempt as failed. Intentionally keeps the source dirty.
   */
  function markSaveFailed(source = 'default'): void {
    if (disposed || !active.value) return
    if (!dirtySources.has(source)) {
      const rev = latestRevision.get(source) ?? 1
      dirtySources.set(source, rev)
    }
    syncBeforeUnload()
    emitChange()
  }

  function clearSource(source: string): void {
    if (disposed) return
    if (!dirtySources.delete(source)) return
    syncBeforeUnload()
    emitChange()
  }

  function clearAll(): void {
    if (disposed || dirtySources.size === 0) return
    dirtySources.clear()
    syncBeforeUnload()
    emitChange()
  }

  function isSourceDirty(source: string): boolean {
    return dirtySources.has(source)
  }

  function getSourceRevision(source: string): number {
    return latestRevision.get(source) ?? 0
  }

  /**
   * Idempotent cleanup: safe to call multiple times.
   */
  function dispose(): void {
    if (disposed) return
    disposed = true
    active.value = false
    if (beforeUnloadBound && typeof window !== 'undefined') {
      window.removeEventListener('beforeunload', handleBeforeUnload)
      beforeUnloadBound = false
    }
    const hadDirty = dirtySources.size > 0
    dirtySources.clear()
    latestRevision.clear()
    if (hadDirty) emitChange()
  }

  // Register lifecycle hook cleanly only when inside a valid Vue context.
  if (getCurrentInstance()) {
    onBeforeUnmount(dispose)
  } else if (getCurrentScope()) {
    onScopeDispose(dispose)
  }

  return {
    isDirty: readonly(isDirty),
    dirtySourceIds: readonly(dirtySourceIds),
    markDirty,
    beginSave,
    markSaved,
    markSaveFailed,
    clearSource,
    clearAll,
    isSourceDirty,
    getSourceRevision,
    dispose,
  }
}
