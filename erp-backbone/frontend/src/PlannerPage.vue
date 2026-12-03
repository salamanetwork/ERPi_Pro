<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, type Workspace } from './api'

const props = defineProps<{ workspace: Workspace }>()
const boards = ref<any[]>([])
const sections = ref<any[]>([])
const boardId = ref<number | null>(null)
const board = ref<any>(null)
const viewMode = ref<'board' | 'list' | 'timeline'>('board')
const scopeFilter = ref<'all' | 'personal' | 'shared'>('all')
const search = ref('')
const loading = ref(false)
const err = ref('')

// Dropdown menu state for clean card & bucket actions
const openCardMenuId = ref<number | null>(null)
const openBucketMenuId = ref<number | null>(null)

// Board Create / Edit / Share Modals
const showShareModal = ref(false)
const shareSearchQuery = ref('')
const shareDropdownOpen = ref(false)
const selectedShareUser = ref<any>(null)
const shareRole = ref<'manager' | 'member' | 'viewer'>('member')
const shareBusy = ref(false)
const canManageBoard = computed(() => board.value?.my_role === 'manager')
const canEditBoard = computed(() => board.value?.my_role === 'manager' || board.value?.my_role === 'member')

// Members list filter & pagination (scales to 1000+ members)
const memberFilterQuery = ref('')
const memberFilterRole = ref<'all' | 'owner' | 'manager' | 'member' | 'viewer'>('all')
const memberPage = ref(1)
const memberPageSize = ref(5)
const showNewBoard = ref(false)
const newBoard = ref({ title: '', description: '', visibility: 'personal', background: '#2563eb', start_date: '', due_date: '' })
const editingBoard = ref<any>(null)

// Buckets & Quick Card Add
const newBucketName = ref('')
const quickCard = ref<Record<number, string>>({})
const quickPriority = ref<Record<number, string>>({})
const activeQuickBucketId = ref<number | null>(null)
const editingBucket = ref<any>(null)

// Active Card Modal & Checklist Inline Editing
const activeCard = ref<any>(null)
const newCheckItem = ref('')
const editingCheckId = ref<number | null>(null)
const editingCheckTitle = ref('')
const newComment = ref('')

// Selection & Visibility
const selectedCardIds = ref<number[]>([])
const hiddenCardIds = ref<number[]>([])
const hiddenBucketIds = ref<number[]>([])
const showHiddenPanel = ref(false)

// List View Toolbar & Pagination
const listFilterBucket = ref<number | 'all'>('all')
const listFilterPriority = ref<string>('all')
const listFilterStatus = ref<string>('all')
const listPage = ref(1)
const listPageSize = ref(10)

// Timeline (Gantt) Zoom / Offset
const ganttSpanDays = ref(21)
const ganttOffsetDays = ref(-3)

// Drag & Drop State
const dragCardId = ref<number | null>(null)
const dragOverCardId = ref<number | null>(null)
const dragOverBucketId = ref<number | null>(null)
const dragBucketId = ref<number | null>(null)
const dragOverBucketColId = ref<number | null>(null)

const tick = ref(0)
let timerHandle: any = null

const isAr = computed(() => props.workspace?.language === 'ar')

const isDark = computed(() => {
  const th = props.workspace?.theme
  if (th === 'dark') return true
  if (th === 'light') return false
  if (typeof document !== 'undefined') {
    const attr = document.documentElement.getAttribute('data-theme') || document.body.getAttribute('data-theme')
    if (attr === 'dark' || document.documentElement.classList.contains('dark')) return true
    if (attr === 'light') return false
  }
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches
})

const visibleBoards = computed(() =>
  boards.value.filter(b => scopeFilter.value === 'all' || b.visibility === scopeFilter.value)
)

const boardDates = computed(() => {
  const cfg = board.value?.custom_fields_config
  if (Array.isArray(cfg)) {
    const meta = cfg.find((x: any) => x && x.__board_meta__)
    if (meta) return { start_date: meta.start_date || '', due_date: meta.due_date || '' }
  }
  return { start_date: '', due_date: '' }
})

function extractCards(bk: any): any[] {
  if (Array.isArray(bk.cards)) return bk.cards
  if (Array.isArray(bk.items)) return bk.items
  if (Array.isArray(bk.tasks)) return bk.tasks
  if (Array.isArray(board.value?.cards)) {
    return board.value.cards.filter((c: any) => c.bucket_id === bk.id)
  }
  return []
}


const sortedBuckets = computed(() => {
  if (!board.value?.buckets) return []
  return [...board.value.buckets].sort((a: any, b: any) => (a.position ?? 0) - (b.position ?? 0))
})

const visibleBuckets = computed(() =>
  sortedBuckets.value.filter((bk: any) => !hiddenBucketIds.value.includes(bk.id))
)

const filteredBuckets = computed(() => {
  const q = search.value.trim().toLowerCase()
  return visibleBuckets.value.map((bk: any) => {
    const rawCards = extractCards(bk)
    const cards = rawCards
      .filter((c: any) => !hiddenCardIds.value.includes(c.id))
      .filter((c: any) => !q || (c.title || '').toLowerCase().includes(q) || (c.description || '').toLowerCase().includes(q))
      .sort((a: any, b: any) => (a.position ?? 0) - (b.position ?? 0))
    return { ...bk, cards }
  })
})

const allCards = computed(() =>
  filteredBuckets.value.flatMap((bk: any) =>
    bk.cards.map((c: any) => ({ ...c, bucket_name: bk.title, bucket_color: bk.color }))
  )
)

const boardStats = computed(() => {
  const total = allCards.value.length
  const completed = allCards.value.filter((c: any) => c.progress === 'completed').length
  const inProgress = allCards.value.filter((c: any) => c.progress === 'in_progress').length
  return { total, completed, inProgress }
})

const listFilteredCards = computed(() => {
  return allCards.value.filter((c: any) => {
    if (listFilterBucket.value !== 'all' && c.bucket_id !== listFilterBucket.value) return false
    if (listFilterPriority.value !== 'all' && (c.priority || 'medium') !== listFilterPriority.value) return false
    if (listFilterStatus.value !== 'all' && (c.progress || 'not_started') !== listFilterStatus.value) return false
    return true
  })
})


const listTotalPages = computed(() => Math.max(1, Math.ceil(listFilteredCards.value.length / listPageSize.value)))

const paginatedListCards = computed(() => {
  const safePage = Math.min(listPage.value, listTotalPages.value)
  const start = (safePage - 1) * listPageSize.value
  return listFilteredCards.value.slice(start, start + listPageSize.value)
})

watch([listFilterBucket, listFilterPriority, listFilterStatus, listPageSize], () => {
  listPage.value = 1
})

function addDays(baseDate: Date, days: number): Date {
  const d = new Date(baseDate)
  d.setDate(d.getDate() + days)
  return d
}

function toIsoDate(d: Date): string {
  return d.toISOString().slice(0, 10)
}

const todayIso = computed(() => toIsoDate(new Date()))

const ganttDays = computed(() => {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  const start = addDays(today, ganttOffsetDays.value)
  const arr: { iso: string; dayNum: string; monthShort: string; isToday: boolean; isWeekend: boolean }[] = []
  for (let i = 0; i < ganttSpanDays.value; i++) {
    const cur = addDays(start, i)
    const iso = toIsoDate(cur)
    const dow = cur.getDay()
    arr.push({
      iso,
      dayNum: String(cur.getDate()),
      monthShort: cur.toLocaleDateString(isAr.value ? 'ar-EG' : 'en-US', { month: 'short' }),
      isToday: iso === todayIso.value,
      isWeekend: dow === 5 || dow === 6,
    })
  }
  return arr
})


function computeGanttBar(c: any) {
  const days = ganttDays.value
  if (!days.length) return null
  const rangeStart = new Date(days[0].iso + 'T00:00:00').getTime()
  const rangeEnd = new Date(days[days.length - 1].iso + 'T23:59:59').getTime()
  const totalMs = rangeEnd - rangeStart

  const sIso = c.start_date || c.due_date || todayIso.value
  const eIso = c.due_date || c.start_date || sIso
  let sMs = new Date(sIso + 'T00:00:00').getTime()
  let eMs = new Date(eIso + 'T23:59:59').getTime()
  if (eMs < sMs) eMs = sMs + 86400000

  if (eMs < rangeStart || sMs > rangeEnd) return null
  const clampedStart = Math.max(sMs, rangeStart)
  const clampedEnd = Math.min(eMs, rangeEnd)
  const leftPct = ((clampedStart - rangeStart) / totalMs) * 100
  const widthPct = Math.max(4, ((clampedEnd - clampedStart) / totalMs) * 100)
  return {
    left: `${leftPct.toFixed(2)}%`,
    width: `${widthPct.toFixed(2)}%`,
    label: `${sIso} → ${eIso}`,
  }
}

function formatProgress(prog: any): string {
  if (prog === 'completed') return isAr.value ? 'مكتمل' : 'Completed'
  if (prog === 'in_progress') return isAr.value ? 'قيد التنفيذ' : 'In Progress'
  if (prog === 'not_started' || !prog) return isAr.value ? 'لم يبدأ' : 'Not Started'
  return String(prog)
}

function closeMenus() {
  openCardMenuId.value = null
  openBucketMenuId.value = null
}

function toggleCardMenu(id: number) {
  openBucketMenuId.value = null
  openCardMenuId.value = openCardMenuId.value === id ? null : id
}

function toggleBucketMenu(id: number) {
  openCardMenuId.value = null
  openBucketMenuId.value = openBucketMenuId.value === id ? null : id
}

function toggleSelectCard(cardId: number) {
  const idx = selectedCardIds.value.indexOf(cardId)
  if (idx >= 0) selectedCardIds.value.splice(idx, 1)
  else selectedCardIds.value.push(cardId)
}


function clearSelection() { selectedCardIds.value = [] }

function hideCard(cardId: number) {
  closeMenus()
  if (!hiddenCardIds.value.includes(cardId)) hiddenCardIds.value.push(cardId)
  selectedCardIds.value = selectedCardIds.value.filter(id => id !== cardId)
}

function hideSelectedCards() {
  for (const id of selectedCardIds.value) {
    if (!hiddenCardIds.value.includes(id)) hiddenCardIds.value.push(id)
  }
  clearSelection()
}

async function bulkMoveSelected(targetBucketId: number) {
  if (!board.value || !selectedCardIds.value.length) return
  const ids = [...selectedCardIds.value]
  clearSelection()
  await Promise.all(ids.map(id => api(`/planner/cards/${id}`, 'PATCH', { bucket_id: targetBucketId })))
  await loadBoard(board.value.id)
}

async function bulkDeleteSelected() {
  if (!board.value || !selectedCardIds.value.length) return
  if (!confirm(isAr.value ? `حذف ${selectedCardIds.value.length} بطاقة محددة؟` : `Delete ${selectedCardIds.value.length} selected cards?`)) return
  const ids = [...selectedCardIds.value]
  clearSelection()
  await Promise.all(ids.map(id => api(`/planner/cards/${id}`, 'DELETE')))
  await loadBoard(board.value.id)
}

function hideBucket(bucketId: number) {
  closeMenus()
  if (!hiddenBucketIds.value.includes(bucketId)) hiddenBucketIds.value.push(bucketId)
}

function restoreAllHidden() {
  hiddenCardIds.value = []
  hiddenBucketIds.value = []
  showHiddenPanel.value = false
}


async function loadBootstrap() {
  loading.value = true
  err.value = ''
  try {
    const res: any = await api('/planner/bootstrap')
    boards.value = res.boards || []
    sections.value = res.sections || []
    if ((!boardId.value || !boards.value.some(b => b.id === boardId.value)) && boards.value.length) {
      boardId.value = boards.value[0].id
    }
    if (boardId.value) await loadBoard(boardId.value)
    else board.value = null
  } catch (e: any) {
    err.value = e?.detail || e?.message || 'Error'
  } finally {
    loading.value = false
  }
}

async function loadBoard(id: number) {
  boardId.value = id
  const res: any = await api(`/planner/boards/${id}`)
  board.value = res
  if (activeCard.value) {
    const found = (res.buckets || []).flatMap((b: any) => extractCards(b)).find((c: any) => c.id === activeCard.value.id)
    if (found) {
      const fresh: any = await api(`/planner/cards/${found.id}`)
      if (!fresh.custom_values || typeof fresh.custom_values !== 'object') fresh.custom_values = {}
      activeCard.value = fresh
    }
  }
}

function buildBoardCustomConfig(existingCfg: any[], startDate: string, dueDate: string) {
  const clean = Array.isArray(existingCfg) ? existingCfg.filter((x: any) => !x || !x.__board_meta__) : []
  if (startDate || dueDate) {
    clean.push({ __board_meta__: true, start_date: startDate, due_date: dueDate })
  }
  return clean
}


async function createBoard() {
  if (!newBoard.value.title.trim()) return
  const payload: any = {
    title: newBoard.value.title.trim(),
    description: newBoard.value.description.trim(),
    visibility: newBoard.value.visibility,
    background: newBoard.value.background,
    custom_fields_config: buildBoardCustomConfig([], newBoard.value.start_date, newBoard.value.due_date),
  }
  const created: any = await api('/planner/boards', 'POST', payload)
  newBoard.value = { title: '', description: '', visibility: 'personal', background: '#2563eb', start_date: '', due_date: '' }
  showNewBoard.value = false
  await loadBootstrap()
  if (created?.id) await loadBoard(created.id)
}

function openEditBoard() {
  if (!board.value) return
  editingBoard.value = {
    id: board.value.id,
    title: board.value.title,
    description: board.value.description || '',
    visibility: board.value.visibility || 'personal',
    background: board.value.background || '#2563eb',
    start_date: boardDates.value.start_date,
    due_date: boardDates.value.due_date,
  }
}

async function saveBoardEdit() {
  if (!editingBoard.value) return
  await api(`/planner/boards/${editingBoard.value.id}`, 'PATCH', {
    title: editingBoard.value.title.trim() || 'Board',
    description: editingBoard.value.description,
    visibility: editingBoard.value.visibility,
    background: editingBoard.value.background,
    custom_fields_config: buildBoardCustomConfig(
      board.value?.custom_fields_config || [],
      editingBoard.value.start_date,
      editingBoard.value.due_date
    ),
  })
  const editedId = editingBoard.value.id
  editingBoard.value = null
  await loadBootstrap()
  await loadBoard(editedId)
}

const availableShareUsers = computed(() => {
  if (!board.value?.site_users) return []
  const existingIds = new Set<number>([
    board.value.owner?.id,
    ...(board.value.members || []).map((m: any) => m.user?.id),
  ])
  const rawQ = shareSearchQuery.value.trim().toLowerCase()
  const q = rawQ.replace(/^[@#]/, '')
  return board.value.site_users
    .filter((u: any) => u && !existingIds.has(u.id))
    .filter((u: any) => {
      if (!q) return true
      return (
        String(u.id) === q ||
        (u.username || '').toLowerCase().includes(q) ||
        (u.name || '').toLowerCase().includes(q) ||
        (u.email || '').toLowerCase().includes(q)
      )
    })
    .slice(0, 25)
})

function selectUserForShare(u: any) {
  selectedShareUser.value = u
  shareSearchQuery.value = `@${u.username} (${u.name})`
  shareDropdownOpen.value = false
}

function onShareSearchInput() {
  selectedShareUser.value = null
  shareDropdownOpen.value = true
}

function closeShareModal() {
  showShareModal.value = false
  shareDropdownOpen.value = false
  shareSearchQuery.value = ''
  selectedShareUser.value = null
}

const allAccessEntries = computed(() => {
  if (!board.value) return []
  const list: any[] = []
  if (board.value.owner) {
    list.push({
      key: `owner-${board.value.owner.id}`,
      isOwner: true,
      user: board.value.owner,
      role: 'owner',
    })
  }
  const seen = new Set<number>([board.value.owner?.id])
  for (const m of board.value.members || []) {
    if (m.user && !seen.has(m.user.id)) {
      seen.add(m.user.id)
      list.push({
        key: `mem-${m.id}`,
        isOwner: false,
        user: m.user,
        role: m.role,
      })
    }
  }
  return list
})

const filteredAccessEntries = computed(() => {
  const rawQ = memberFilterQuery.value.trim().toLowerCase()
  const q = rawQ.replace(/^[@#]/, '')
  return allAccessEntries.value.filter((entry: any) => {
    if (memberFilterRole.value !== 'all' && entry.role !== memberFilterRole.value) return false
    if (!q) return true
    const u = entry.user || {}
    return (
      String(u.id) === q ||
      (u.username || '').toLowerCase().includes(q) ||
      (u.name || '').toLowerCase().includes(q) ||
      (u.email || '').toLowerCase().includes(q)
    )
  })
})

const memberTotalPages = computed(() => Math.max(1, Math.ceil(filteredAccessEntries.value.length / memberPageSize.value)))

const paginatedAccessEntries = computed(() => {
  const safe = Math.min(memberPage.value, memberTotalPages.value)
  const start = (safe - 1) * memberPageSize.value
  return filteredAccessEntries.value.slice(start, start + memberPageSize.value)
})

watch([memberFilterQuery, memberFilterRole, memberPageSize], () => {
  memberPage.value = 1
})


async function addOrUpdateBoardMember(userId: number, role: string) {
  if (!board.value || !userId || userId === board.value.owner?.id) return
  shareBusy.value = true
  try {
    const updated: any = await api(`/planner/boards/${board.value.id}/members`, 'POST', {
      user_id: userId,
      role,
    })
    board.value = updated
    selectedShareUser.value = null
    shareSearchQuery.value = ''
    shareDropdownOpen.value = false
  } catch (e: any) {
    err.value = e?.detail || e?.message || 'Failed to share board'
  } finally {
    shareBusy.value = false
  }
}

async function removeBoardMember(userId: number) {
  if (!board.value || !userId) return
  shareBusy.value = true
  try {
    const updated: any = await api(`/planner/boards/${board.value.id}/members`, 'DELETE', {
      user_id: userId,
    })
    board.value = updated
  } catch (e: any) {
    err.value = e?.detail || e?.message || 'Failed to remove member'
  } finally {
    shareBusy.value = false
  }
}


function computeNextCloneTitle(baseTitle: string): string {
  const stripped = baseTitle.replace(/\s*\(Cloned(?:\s+\d+)?\)\s*$/i, '').trim()
  let n = 1
  const existing = new Set(boards.value.map(b => (b.title || '').toLowerCase()))
  while (existing.has(`${stripped} (cloned ${n})`.toLowerCase())) {
    n++
  }
  return `${stripped} (Cloned ${n})`
}

async function cloneCurrentBoard(openEditorAfter = false) {
  if (!board.value) return
  loading.value = true
  try {
    const exported: any = await api(`/planner/boards/${board.value.id}/export?format=json`)
    const clonedTitle = computeNextCloneTitle(board.value.title || 'Board')
    const payload = {
      ...exported,
      title: clonedTitle,
      board: exported.board ? { ...exported.board, title: clonedTitle } : undefined,
    }
    const created: any = await api('/planner/import', 'POST', payload)
    await loadBootstrap()
    if (created?.id) {
      await loadBoard(created.id)
      if (openEditorAfter) openEditBoard()
    }
  } catch (e: any) {
    err.value = e?.detail || e?.message || 'Clone failed'
  } finally {
    loading.value = false
  }
}

async function deleteCurrentBoard() {
  if (!board.value) return
  if (!confirm(isAr.value ? `هل تريد حذف اللوحة "${board.value.title}" نهائياً؟` : `Delete board "${board.value.title}" permanently?`)) return
  await api(`/planner/boards/${board.value.id}`, 'DELETE')
  boardId.value = null
  board.value = null
  await loadBootstrap()
}

async function addBucket() {
  if (!board.value || !newBucketName.value.trim()) return
  await api(`/planner/boards/${board.value.id}/buckets`, 'POST', { title: newBucketName.value.trim() })
  newBucketName.value = ''
  await loadBoard(board.value.id)
}

function openEditBucket(bk: any) {
  closeMenus()
  editingBucket.value = {
    id: bk.id,
    title: bk.title,
    color: bk.color || '#3b82f6',
    wip_limit: bk.wip_limit || 0,
  }
}

async function saveBucketEdit() {
  if (!editingBucket.value || !board.value) return
  await api(`/planner/buckets/${editingBucket.value.id}`, 'PATCH', {
    title: editingBucket.value.title.trim() || 'Bucket',
    color: editingBucket.value.color,
    wip_limit: Number(editingBucket.value.wip_limit) || 0,
  })
  editingBucket.value = null
  await loadBoard(board.value.id)
}


async function deleteBucket(bk: any) {
  closeMenus()
  if (!board.value) return
  if (sortedBuckets.value.length <= 1) {
    err.value = isAr.value ? 'لا يمكن حذف آخر عمود في اللوحة' : 'Cannot delete the last bucket'
    return
  }
  if (!confirm(isAr.value ? `حذف العمود "${bk.title}" ونقل بطاقاته لأول عمود؟` : `Delete bucket "${bk.title}" and move its cards to the first bucket?`)) return
  await api(`/planner/buckets/${bk.id}`, 'DELETE')
  await loadBoard(board.value.id)
}

async function moveBucket(bucketId: number, direction: -1 | 1) {
  closeMenus()
  if (!board.value) return
  const list = [...sortedBuckets.value]
  const idx = list.findIndex((b: any) => b.id === bucketId)
  const targetIdx = idx + direction
  if (idx < 0 || targetIdx < 0 || targetIdx >= list.length) return

  const [moved] = list.splice(idx, 1)
  list.splice(targetIdx, 0, moved)
  list.forEach((b: any, i: number) => { b.position = i })
  board.value.buckets = list

  await Promise.all(list.map((b: any, i: number) => api(`/planner/buckets/${b.id}`, 'PATCH', { position: i })))
  await loadBoard(board.value.id)
}

async function reorderBucketsByDrop(sourceId: number, targetId: number) {
  if (!board.value || sourceId === targetId) return
  const list = [...sortedBuckets.value]
  const fromIdx = list.findIndex((b: any) => b.id === sourceId)
  const toIdx = list.findIndex((b: any) => b.id === targetId)
  if (fromIdx < 0 || toIdx < 0) return

  const [moved] = list.splice(fromIdx, 1)
  list.splice(toIdx, 0, moved)
  list.forEach((b: any, i: number) => { b.position = i })
  board.value.buckets = list

  await Promise.all(list.map((b: any, i: number) => api(`/planner/buckets/${b.id}`, 'PATCH', { position: i })))
  await loadBoard(board.value.id)
}


async function addCard(bucketId: number) {
  const title = (quickCard.value[bucketId] || '').trim()
  if (!board.value || !title) return
  const priority = quickPriority.value[bucketId] || 'medium'
  quickCard.value[bucketId] = ''
  activeQuickBucketId.value = null
  await api(`/planner/boards/${board.value.id}/cards`, 'POST', {
    bucket_id: bucketId,
    title,
    priority,
    start_date: todayIso.value,
  })
  await loadBoard(board.value.id)
}

async function toggleQuickComplete(c: any) {
  const nextProg = c.progress === 'completed' ? 'not_started' : 'completed'
  await api(`/planner/cards/${c.id}`, 'PATCH', { progress: nextProg })
  await loadBoard(board.value.id)
}

async function startTaskNow(c: any) {
  await api(`/planner/cards/${c.id}`, 'PATCH', {
    progress: 'in_progress',
    start_date: c.start_date || todayIso.value,
  })
  await loadBoard(board.value.id)
}

async function openCard(c: any) {
  closeMenus()
  try {
    const data: any = await api(`/planner/cards/${c.id}`)
    if (!data.custom_values || typeof data.custom_values !== 'object') data.custom_values = {}
    editingCheckId.value = null
    activeCard.value = data
  } catch (e: any) {
    // Fallback to local card object if detail endpoint fails
    activeCard.value = { ...c, custom_values: c.custom_values || {}, checklist: c.checklist || [], comments: c.comments || [] }
  }
}


async function saveCard() {
  if (!activeCard.value) return
  await api(`/planner/cards/${activeCard.value.id}`, 'PATCH', {
    title: activeCard.value.title,
    description: activeCard.value.description,
    priority: activeCard.value.priority,
    progress: activeCard.value.progress,
    start_date: activeCard.value.start_date || null,
    due_date: activeCard.value.due_date || null,
    estimate_minutes: Number(activeCard.value.estimate_minutes) || 0,
    bucket_id: activeCard.value.bucket_id,
    cover_color: activeCard.value.cover_color || '',
    custom_values: activeCard.value.custom_values || {},
  })
  activeCard.value = null
  await loadBoard(board.value.id)
}

async function duplicateCardObj(c: any) {
  closeMenus()
  if (!board.value) return
  await api(`/planner/boards/${board.value.id}/cards`, 'POST', {
    bucket_id: c.bucket_id,
    title: `${c.title} (Copy)`,
    description: c.description || '',
    priority: c.priority || 'medium',
    start_date: c.start_date || null,
    due_date: c.due_date || null,
    estimate_minutes: c.estimate_minutes || 0,
  })
  if (activeCard.value?.id === c.id) activeCard.value = null
  await loadBoard(board.value.id)
}

async function deleteCard(id: number) {
  closeMenus()
  if (!confirm(isAr.value ? 'هل تريد حذف هذه البطاقة؟' : 'Delete this card?')) return
  await api(`/planner/cards/${id}`, 'DELETE')
  if (activeCard.value?.id === id) activeCard.value = null
  selectedCardIds.value = selectedCardIds.value.filter(x => x !== id)
  await loadBoard(board.value.id)
}

async function moveCardOrder(bucketId: number, cardId: number, direction: -1 | 1) {
  closeMenus()
  if (!board.value) return
  const bk = filteredBuckets.value.find((b: any) => b.id === bucketId)
  if (!bk) return
  const cardsList = [...bk.cards]
  const idx = cardsList.findIndex((c: any) => c.id === cardId)
  const targetIdx = idx + direction
  if (idx < 0 || targetIdx < 0 || targetIdx >= cardsList.length) return

  const [moved] = cardsList.splice(idx, 1)
  cardsList.splice(targetIdx, 0, moved)

  await Promise.all(cardsList.map((c: any, i: number) => api(`/planner/cards/${c.id}`, 'PATCH', { position: i })))
  await loadBoard(board.value.id)
}

async function moveCardToBucketAndPosition(cardId: number, targetBucketId: number, targetCardId: number | null = null) {
  if (!board.value) return
  const targetBucket = filteredBuckets.value.find((b: any) => b.id === targetBucketId)
  if (!targetBucket) return

  let targetCards = targetBucket.cards.filter((c: any) => c.id !== cardId)
  const draggedObj = filteredBuckets.value.flatMap((b: any) => b.cards).find((c: any) => c.id === cardId) || { id: cardId }

  if (targetCardId !== null) {
    const insertIdx = targetCards.findIndex((c: any) => c.id === targetCardId)
    if (insertIdx >= 0) targetCards.splice(insertIdx, 0, draggedObj)
    else targetCards.push(draggedObj)
  } else {
    targetCards.push(draggedObj)
  }

  await Promise.all(
    targetCards.map((c: any, idx: number) =>
      api(`/planner/cards/${c.id}`, 'PATCH', { bucket_id: targetBucketId, position: idx })
    )
  )
  await loadBoard(board.value.id)
}


function onCardDragStart(e: DragEvent, cardId: number) {
  e.stopPropagation()
  closeMenus()
  dragBucketId.value = null
  dragCardId.value = cardId
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', `card:${cardId}`)
  }
}

function onCardDragOver(e: DragEvent, targetCardId: number, bucketId: number) {
  if (dragCardId.value === null) return
  e.preventDefault()
  e.stopPropagation()
  dragOverBucketId.value = bucketId
  if (dragCardId.value !== targetCardId) dragOverCardId.value = targetCardId
}

async function onCardDrop(e: DragEvent, targetCardId: number, targetBucketId: number) {
  if (dragCardId.value === null) return
  e.preventDefault()
  e.stopPropagation()
  const cId = dragCardId.value
  onDragEnd()
  if (cId !== targetCardId) await moveCardToBucketAndPosition(cId, targetBucketId, targetCardId)
}

function onBucketDragStart(e: DragEvent, bucketId: number) {
  if (dragCardId.value !== null) return
  closeMenus()
  dragBucketId.value = bucketId
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    e.dataTransfer.setData('text/plain', `bucket:${bucketId}`)
  }
}

function onBucketDragOver(e: DragEvent, bucketId: number) {
  e.preventDefault()
  if (dragCardId.value !== null) dragOverBucketId.value = bucketId
  else if (dragBucketId.value !== null && dragBucketId.value !== bucketId) dragOverBucketColId.value = bucketId
}


async function onBucketDrop(e: DragEvent, targetBucketId: number) {
  e.preventDefault()
  const cId = dragCardId.value
  const bId = dragBucketId.value
  onDragEnd()
  if (cId !== null && board.value) await moveCardToBucketAndPosition(cId, targetBucketId, null)
  else if (bId !== null && bId !== targetBucketId) await reorderBucketsByDrop(bId, targetBucketId)
}

function onDragEnd() {
  dragCardId.value = null
  dragOverCardId.value = null
  dragBucketId.value = null
  dragOverBucketId.value = null
  dragOverBucketColId.value = null
}

async function cardOp(id: number, op: string, body: any = {}) {
  await api(`/planner/cards/${id}/${op}`, 'POST', body)
  await loadBoard(board.value.id)
  if (activeCard.value && activeCard.value.id === id) {
    try {
      const fresh: any = await api(`/planner/cards/${id}`)
      if (!fresh.custom_values || typeof fresh.custom_values !== 'object') fresh.custom_values = {}
      activeCard.value = fresh
    } catch {}
  }
}

async function addChecklist() {
  if (!activeCard.value || !newCheckItem.value.trim()) return
  await cardOp(activeCard.value.id, 'checklist', { action: 'add', title: newCheckItem.value.trim() })
  newCheckItem.value = ''
}

async function toggleChecklist(item: any) {
  await cardOp(activeCard.value.id, 'checklist', { action: 'toggle', id: item.id })
}

function startEditCheckItem(item: any) {
  editingCheckId.value = item.id
  editingCheckTitle.value = item.title
}

async function saveEditCheckItem(item: any) {
  if (!activeCard.value) return
  const title = editingCheckTitle.value.trim()
  editingCheckId.value = null
  if (!title) return
  await cardOp(activeCard.value.id, 'checklist', { action: 'update', id: item.id, title })
}

async function deleteCheckItem(item: any) {
  if (!activeCard.value) return
  await cardOp(activeCard.value.id, 'checklist', { action: 'delete', id: item.id })
}


async function addComment() {
  if (!activeCard.value || !newComment.value.trim()) return
  await cardOp(activeCard.value.id, 'comment', { body: newComment.value.trim() })
  newComment.value = ''
}


// Work Groups, Roles (Manager / Observer / Member) & DB-only Internal Messaging
const showGroupsModal = ref(false)
const workGroups = ref<any[]>([])
const siteUsers = ref<any[]>([])
const activeGroup = ref<any>(null)
const newGroupName = ref('')
const newGroupHandle = ref('')
const newGroupDesc = ref('')
const groupMsgBody = ref('')
const groupMemberUserId = ref<number | null>(null)
const groupMemberRole = ref<'manager' | 'observer' | 'member'>('member')
const groupMemberSearch = ref('')
const groupNotice = ref('')

async function openGroupsModal() {
  showGroupsModal.value = true
  await loadWorkGroups()
}


async function loadWorkGroups() {
  const data: any = await api('/planner/groups')
  workGroups.value = data.groups || []
  siteUsers.value = data.site_users || []
  if (activeGroup.value) {
    const found = workGroups.value.find((g: any) => g.id === activeGroup.value.id)
    if (found) await selectWorkGroup(found.id)
    else activeGroup.value = null
  } else if (workGroups.value.length) {
    await selectWorkGroup(workGroups.value[0].id)
  }
}

async function selectWorkGroup(id: number) {
  activeGroup.value = await api(`/planner/groups/${id}`)
}

async function createWorkGroup() {
  if (!newGroupName.value.trim()) return
  const created = await api('/planner/groups', 'POST', {
    name: newGroupName.value.trim(),
    handle: (newGroupHandle.value || newGroupName.value).trim(),
    description: newGroupDesc.value.trim(),
    linked_board_id: board.value?.id || null,
  })
  newGroupName.value = ''
  newGroupHandle.value = ''
  newGroupDesc.value = ''
  await loadWorkGroups()
  activeGroup.value = created
}

async function saveGroupMember() {
  if (!activeGroup.value || !groupMemberUserId.value) return
  activeGroup.value = await api(`/planner/groups/${activeGroup.value.id}/members`, 'POST', {
    user_id: groupMemberUserId.value,
    role: groupMemberRole.value,
  })
  groupMemberUserId.value = null
  await loadWorkGroups()
}


async function changeGroupMemberRole(userId: number, role: string) {
  if (!activeGroup.value) return
  activeGroup.value = await api(`/planner/groups/${activeGroup.value.id}/members`, 'POST', {
    user_id: userId,
    role,
  })
  await loadWorkGroups()
}

async function removeGroupMember(userId: number) {
  if (!activeGroup.value) return
  activeGroup.value = await api(`/planner/groups/${activeGroup.value.id}/members`, 'DELETE', {
    user_id: userId,
  })
  await loadWorkGroups()
}

async function sendGroupMessage() {
  if (!activeGroup.value || !groupMsgBody.value.trim()) return
  activeGroup.value = await api(`/planner/groups/${activeGroup.value.id}/messages`, 'POST', {
    body: groupMsgBody.value.trim(),
  })
  groupMsgBody.value = ''
  groupNotice.value = isAr.value ? 'تم إرسال الرسالة وتنبيه الأعضاء داخل النظام (بدون بريد إلكتروني)' : 'Sent & notified via in-app DB notices (no email)'
  setTimeout(() => { groupNotice.value = '' }, 3000)
}

function insertMentionToken(target: 'comment' | 'group', handle: string) {
  const token = `@${handle} `
  if (target === 'comment') newComment.value = `${newComment.value}${newComment.value && !newComment.value.endsWith(' ') ? ' ' : ''}${token}`
  else groupMsgBody.value = `${groupMsgBody.value}${groupMsgBody.value && !groupMsgBody.value.endsWith(' ') ? ' ' : ''}${token}`
}

function formatMentionParts(text: string) {
  return String(text || '').split(/(@[A-Za-z0-9_.-]+)/g)
}


function userInitials(u: any) {
  const name = String(u?.display_name || u?.username || '?').trim()
  return name.slice(0, 2).toUpperCase()
}

function formatShortTime(iso?: string) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  } catch { return '' }
}

async function exportJson() {
  if (!board.value) return
  const data = await api(`/planner/boards/${board.value.id}/export?format=json`)
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `${board.value.title || 'planner'}.json`
  a.click()
}

const importInput = ref<HTMLInputElement | null>(null)
function triggerImportJson() { importInput.value?.click() }

async function importJsonFile(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    err.value = ''
    const text = await file.text()
    const payload = JSON.parse(text)
    const created: any = await api('/planner/import', 'POST', payload)
    await loadBootstrap()
    if (created?.id) await loadBoard(created.id)
  } catch (ex: any) {
    err.value = ex?.message || (isAr.value ? 'فشل استيراد ملف JSON' : 'Failed to import JSON file')
  } finally {
    input.value = ''
  }
}

function fmtSeconds(sec: number) {
  const s = Math.max(0, Math.floor(sec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const r = s % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`
}


onMounted(() => {
  loadBootstrap()
  timerHandle = setInterval(() => { tick.value++ }, 1000)
})
onUnmounted(() => { if (timerHandle) clearInterval(timerHandle) })
watch(() => props.workspace?.sites, () => loadBootstrap())
</script>

<template>
  <div :class="['pl-root', isDark ? 'pl-dark' : 'pl-light']" :dir="isAr ? 'rtl' : 'ltr'" @click="closeMenus">
    <!-- TOP NAVIGATION & BOARD CONTROLS -->
    <div class="pl-topbar">
      <div class="pl-group">
        <div class="pl-seg">
          <button type="button" :class="['pl-seg-btn', scopeFilter === 'all' && 'active']" @click="scopeFilter = 'all'">{{ isAr ? 'الكل' : 'All' }}</button>
          <button type="button" :class="['pl-seg-btn', scopeFilter === 'personal' && 'active']" @click="scopeFilter = 'personal'">{{ isAr ? 'شخصي' : 'Personal' }}</button>
          <button type="button" :class="['pl-seg-btn', scopeFilter === 'shared' && 'active']" @click="scopeFilter = 'shared'">{{ isAr ? 'مشترك' : 'Shared' }}</button>
        </div>

        <select v-model="boardId" class="pl-select" @change="boardId && loadBoard(boardId)">
          <option v-for="b in visibleBoards" :key="b.id" :value="b.id">{{ b.title }}</option>
        </select>

        <button type="button" class="pl-btn pl-btn-primary" @click="showNewBoard = !showNewBoard">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 5v14M5 12h14"/></svg>
          <span>{{ isAr ? 'لوحة جديدة' : 'New Board' }}</span>
        </button>
      </div>

      <div class="pl-group">
        <div class="pl-search-box">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
          <input v-model="search" class="pl-search-inp" :placeholder="isAr ? 'بحث في المهام...' : 'Search tasks...'" />
        </div>

        <div class="pl-seg">
          <button type="button" :class="['pl-seg-btn', viewMode === 'board' && 'active']" @click="viewMode = 'board'">{{ isAr ? 'كانبان' : 'Board' }}</button>
          <button type="button" :class="['pl-seg-btn', viewMode === 'list' && 'active']" @click="viewMode = 'list'">{{ isAr ? 'قائمة' : 'List' }}</button>
          <button type="button" :class="['pl-seg-btn', viewMode === 'timeline' && 'active']" @click="viewMode = 'timeline'">{{ isAr ? 'الجدول الزمني' : 'Timeline' }}</button>
        </div>

        <button
          v-if="hiddenCardIds.length || hiddenBucketIds.length"
          type="button"
          class="pl-btn pl-btn-warn"
          @click="showHiddenPanel = !showHiddenPanel"
        >
          {{ isAr ? `المخفي (${hiddenBucketIds.length + hiddenCardIds.length})` : `Hidden (${hiddenBucketIds.length + hiddenCardIds.length})` }}
        </button>


        <button v-if="board" type="button" class="pl-btn" @click="exportJson">{{ isAr ? 'تصدير' : 'Export' }}</button>
        <button type="button" class="pl-btn" @click="triggerImportJson">{{ isAr ? 'استيراد' : 'Import' }}</button>
        <input ref="importInput" type="file" accept=".json,application/json" style="display:none" @change="importJsonFile" />
      </div>
    </div>

    <!-- BOARD HERO HEADER (TITLE + DESCRIPTION + DATES + STATS + CLONE/EDIT/DELETE) -->
    <div v-if="board" class="pl-hero" :style="board.background ? { borderInlineStart: `4px solid ${board.background}` } : {}">
      <div class="pl-hero-info">
        <div class="pl-hero-title-row">
          <h2 class="pl-hero-title">{{ board.title }}</h2>
          <span class="pl-chip">{{ board.visibility === 'shared' ? (isAr ? 'مشترك' : 'Shared') : (isAr ? 'شخصي' : 'Personal') }}</span>
          <span v-if="boardDates.start_date || boardDates.due_date" class="pl-chip pl-chip-date">
            📅 {{ boardDates.start_date || '—' }} → {{ boardDates.due_date || '—' }}
          </span>
        </div>
        <p v-if="board.description" class="pl-hero-desc">{{ board.description }}</p>
        <p v-else class="pl-hero-desc muted">{{ isAr ? 'لا يوجد وصف للوحة — اضغط على تحرير لإضافة وصف وتواريخ المشروع' : 'No board description — click Edit Board to add description & project dates' }}</p>
      </div>

      <div class="pl-hero-right">
        <div class="pl-stats">
          <div class="pl-stat"><strong>{{ boardStats.total }}</strong><span>{{ isAr ? 'الكل' : 'Total' }}</span></div>
          <div class="pl-stat"><strong>{{ boardStats.inProgress }}</strong><span>{{ isAr ? 'جاري' : 'Active' }}</span></div>
          <div class="pl-stat"><strong>{{ boardStats.completed }}</strong><span>{{ isAr ? 'مكتمل' : 'Done' }}</span></div>
        </div>
        <div class="pl-board-btns">
          <button
            v-if="board.visibility === 'shared' && canManageBoard"
            type="button"
            class="pl-btn pl-btn-primary"
            @click="showShareModal = true"
          >
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/></svg>
            <span>{{ isAr ? `مشاركة (${(board.members?.length || 0) + 1})` : `Share (${(board.members?.length || 0) + 1})` }}</span>
          </button>
          <button v-if="canManageBoard" type="button" class="pl-btn" @click="openEditBoard">
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>
            <span>{{ isAr ? 'تحرير' : 'Edit' }}</span>
          </button>
          <button type="button" class="pl-btn" @click="cloneCurrentBoard(false)">
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
            <span>{{ isAr ? 'نسخ' : 'Clone' }}</span>
          </button>
          <button type="button" class="pl-btn" @click="cloneCurrentBoard(true)">
            <span>{{ isAr ? 'نسخ وتعديل' : 'Clone & Edit' }}</span>
          </button>
          <button v-if="canManageBoard" type="button" class="pl-btn pl-btn-danger" :title="isAr ? 'حذف اللوحة' : 'Delete Board'" @click="deleteCurrentBoard">
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
          </button>
        </div>
      </div>
    </div>

    <!-- HIDDEN ITEMS BAR -->

    <div v-if="showHiddenPanel && (hiddenCardIds.length || hiddenBucketIds.length)" class="pl-banner-bar">
      <span>
        {{ isAr
          ? `يوجد ${hiddenBucketIds.length} عمود مخفي و ${hiddenCardIds.length} بطاقة مخفية`
          : `${hiddenBucketIds.length} hidden column(s) and ${hiddenCardIds.length} hidden task(s)` }}
      </span>
      <button type="button" class="pl-btn pl-btn-primary" @click="restoreAllHidden">{{ isAr ? 'إظهار الكل' : 'Show All Hidden' }}</button>
    </div>

    <!-- BULK SELECTION ACTION BAR -->
    <div v-if="selectedCardIds.length" class="pl-banner-bar">
      <strong>{{ isAr ? `تم تحديد ${selectedCardIds.length} مهمة` : `${selectedCardIds.length} task(s) selected` }}</strong>
      <div class="pl-group">
        <select class="pl-select" @change="($event.target as HTMLSelectElement).value && bulkMoveSelected(Number(($event.target as HTMLSelectElement).value))">
          <option value="">{{ isAr ? 'نقل المحدد إلى...' : 'Move selected to...' }}</option>
          <option v-for="bk in sortedBuckets" :key="bk.id" :value="bk.id">{{ bk.title }}</option>
        </select>
        <button type="button" class="pl-btn" @click="hideSelectedCards">{{ isAr ? 'إخفاء المحدد' : 'Hide' }}</button>
        <button type="button" class="pl-btn pl-btn-danger" @click="bulkDeleteSelected">{{ isAr ? 'حذف المحدد' : 'Delete' }}</button>
        <button type="button" class="pl-btn" @click="clearSelection">{{ isAr ? 'إلغاء' : 'Cancel' }}</button>
      </div>
    </div>

    <!-- NEW BOARD PANEL -->
    <div v-if="showNewBoard" class="pl-create-panel">
      <div class="pl-create-grid">
        <input v-model="newBoard.title" class="pl-input" :placeholder="isAr ? 'اسم اللوحة الجديدة...' : 'New board title...'" @keyup.enter="createBoard" />
        <input v-model="newBoard.description" class="pl-input" :placeholder="isAr ? 'وصف مختصر للوحة...' : 'Short description...'" />
        <select v-model="newBoard.visibility" class="pl-select">
          <option value="personal">{{ isAr ? 'شخصية' : 'Personal' }}</option>
          <option value="shared">{{ isAr ? 'مشتركة' : 'Shared' }}</option>
        </select>
        <label class="pl-inline-fld"><span>{{ isAr ? 'من:' : 'Start:' }}</span><input v-model="newBoard.start_date" type="date" class="pl-input" /></label>
        <label class="pl-inline-fld"><span>{{ isAr ? 'إلى:' : 'Due:' }}</span><input v-model="newBoard.due_date" type="date" class="pl-input" /></label>
        <label class="pl-color-swatch" :title="isAr ? 'لون اللوحة' : 'Board Color'">
          <input v-model="newBoard.background" type="color" />
        </label>
      </div>
      <div class="pl-group" style="justify-content:flex-end;">
        <button type="button" class="pl-btn" @click="showNewBoard = false">{{ isAr ? 'إلغاء' : 'Cancel' }}</button>
        <button type="button" class="pl-btn pl-btn-primary" @click="createBoard">{{ isAr ? 'إنشاء اللوحة' : 'Create Board' }}</button>
      </div>
    </div>

    <div v-if="err" class="pl-err">{{ err }}</div>
    <div v-else-if="loading" class="pl-loading">{{ isAr ? 'جاري التحميل...' : 'Loading workspace...' }}</div>

    <!-- 1) KANBAN BOARD VIEW -->

    <div v-else-if="board && viewMode === 'board'" class="pl-kanban">
      <div
        v-for="(bk, idx) in filteredBuckets"
        :key="bk.id"
        :class="[
          'pl-col',
          dragOverBucketId === bk.id && 'pl-col-drop-card',
          dragOverBucketColId === bk.id && 'pl-col-drop-move',
          dragBucketId === bk.id && 'pl-col-dragging'
        ]"
        :style="bk.color ? { borderTop: `3px solid ${bk.color}` } : {}"
        draggable="true"
        @dragstart="onBucketDragStart($event, bk.id)"
        @dragover="onBucketDragOver($event, bk.id)"
        @drop="onBucketDrop($event, bk.id)"
        @dragend="onDragEnd"
      >
        <!-- CLEAN BUCKET HEADER -->
        <div class="pl-col-head">
          <div class="pl-col-title-wrap">
            <span class="pl-grip" :title="isAr ? 'اسحب لترتيب العمود' : 'Drag to reorder'">⋮⋮</span>
            <h3 class="pl-col-title" :title="bk.title">{{ bk.title }}</h3>
            <span class="pl-count">{{ bk.cards.length }}</span>
          </div>

          <div class="pl-col-actions" @click.stop>
            <button type="button" class="pl-ico-btn" :disabled="idx === 0" :title="isAr ? 'تحريك لليمين' : 'Move Left'" @click="moveBucket(bk.id, -1)">{{ isAr ? '▶' : '◀' }}</button>
            <button type="button" class="pl-ico-btn" :disabled="idx === filteredBuckets.length - 1" :title="isAr ? 'تحريك لليسار' : 'Move Right'" @click="moveBucket(bk.id, 1)">{{ isAr ? '◀' : '▶' }}</button>
            <div class="pl-menu-anchor">
              <button type="button" class="pl-ico-btn" :title="isAr ? 'خيارات العمود' : 'Column options'" @click="toggleBucketMenu(bk.id)">⋯</button>
              <div v-if="openBucketMenuId === bk.id" class="pl-dropdown">
                <button type="button" class="pl-drop-item" @click="openEditBucket(bk)">✎ {{ isAr ? 'تحرير العمود' : 'Edit Column' }}</button>
                <button type="button" class="pl-drop-item" @click="hideBucket(bk.id)">👁 {{ isAr ? 'إخفاء العمود' : 'Hide Column' }}</button>
                <button type="button" class="pl-drop-item danger" @click="deleteBucket(bk)">🗑 {{ isAr ? 'حذف العمود' : 'Delete Column' }}</button>
              </div>
            </div>
          </div>
        </div>

        <!-- CARDS LIST -->

        <div class="pl-cards">
          <div
            v-for="(c, cIdx) in bk.cards"
            :key="c.id"
            :class="[
              'pl-card',
              c.progress === 'completed' && 'is-done',
              dragCardId === c.id && 'is-dragging',
              dragOverCardId === c.id && 'is-drop-line',
              selectedCardIds.includes(c.id) && 'is-selected'
            ]"
            :style="c.cover_color ? { borderInlineStart: `4px solid ${c.cover_color}` } : {}"
            draggable="true"
            @dragstart="onCardDragStart($event, c.id)"
            @dragover="onCardDragOver($event, c.id, bk.id)"
            @drop="onCardDrop($event, c.id, bk.id)"
            @dragend="onDragEnd"
            @click="openCard(c)"
          >
            <!-- CARD ROW 1: SELECT + COMPLETE CIRCLE + PRIORITY + CLEAN EDIT & MENU -->
            <div class="pl-card-top" @click.stop>
              <div class="pl-card-left">
                <input
                  type="checkbox"
                  class="pl-chk"
                  :checked="selectedCardIds.includes(c.id)"
                  :title="isAr ? 'تحديد' : 'Select'"
                  @change="toggleSelectCard(c.id)"
                />
                <button
                  type="button"
                  :class="['pl-done-dot', c.progress === 'completed' && 'checked']"
                  :title="c.progress === 'completed' ? (isAr ? 'إعادة فتح' : 'Reopen') : (isAr ? 'إكمال المهمة' : 'Complete task')"
                  @click="toggleQuickComplete(c)"
                >
                  <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="3"><path d="M20 6 9 17l-5-5"/></svg>
                </button>
                <span :class="['pl-prio', c.priority || 'medium']">{{ c.priority || 'medium' }}</span>
              </div>

              <div class="pl-card-right">
                <button type="button" class="pl-card-edit-btn" :title="isAr ? 'تحرير المهمة' : 'Edit Task'" @click="openCard(c)">
                  <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>
                </button>
                <div class="pl-menu-anchor">
                  <button type="button" class="pl-card-edit-btn" :title="isAr ? 'المزيد' : 'More'" @click="toggleCardMenu(c.id)">⋯</button>
                  <div v-if="openCardMenuId === c.id" class="pl-dropdown">
                    <button type="button" class="pl-drop-item" @click="openCard(c)">✎ {{ isAr ? 'فتح وتحرير' : 'Open & Edit' }}</button>
                    <button type="button" class="pl-drop-item" :disabled="cIdx === 0" @click="moveCardOrder(bk.id, c.id, -1)">▲ {{ isAr ? 'نقل لأعلى' : 'Move Up' }}</button>
                    <button type="button" class="pl-drop-item" :disabled="cIdx === bk.cards.length - 1" @click="moveCardOrder(bk.id, c.id, 1)">▼ {{ isAr ? 'نقل لأسفل' : 'Move Down' }}</button>
                    <button type="button" class="pl-drop-item" @click="duplicateCardObj(c)">⧉ {{ isAr ? 'نسخ المهمة' : 'Duplicate' }}</button>
                    <button type="button" class="pl-drop-item" @click="hideCard(c.id)">👁 {{ isAr ? 'إخفاء' : 'Hide' }}</button>
                    <button type="button" class="pl-drop-item danger" @click="deleteCard(c.id)">🗑 {{ isAr ? 'حذف' : 'Delete' }}</button>
                  </div>
                </div>
              </div>
            </div>

            <!-- CARD TITLE & DESC -->

            <div class="pl-card-title">{{ c.title }}</div>
            <div v-if="c.description" class="pl-card-desc">{{ c.description }}</div>

            <!-- CARD FOOTER: STATUS + START BUTTON + DATES -->
            <div class="pl-card-foot">
              <span :class="['pl-status', c.progress || 'not_started']">{{ formatProgress(c.progress) }}</span>
              <button
                v-if="!c.progress || c.progress === 'not_started'"
                type="button"
                class="pl-start-pill"
                @click.stop="startTaskNow(c)"
              >▶ {{ isAr ? 'ابدأ' : 'Start' }}</button>
              <span v-if="c.due_date" class="pl-date-tag">📅 {{ c.due_date }}</span>
              <span v-if="c.timer_running" class="pl-timer" :data-t="tick">● {{ fmtSeconds(c.live_seconds || 0) }}</span>
            </div>
          </div>

          <div v-if="!bk.cards.length" class="pl-empty-drop">
            {{ isAr ? 'اسحب مهمة هنا أو أضف بالأسفل' : 'Drop task here or add below' }}
          </div>
        </div>

        <!-- COMFORTABLE FULL-WIDTH ADD TASK COMPOSER -->
        <form class="pl-composer" @submit.prevent="addCard(bk.id)">
          <input
            v-model="quickCard[bk.id]"
            class="pl-composer-inp"
            :placeholder="isAr ? '+ اكتب عنوان المهمة...' : '+ Enter task title...'"
            @focus="activeQuickBucketId = bk.id"
          />
          <div v-if="activeQuickBucketId === bk.id || (quickCard[bk.id] && quickCard[bk.id].trim())" class="pl-composer-bar">
            <select v-model="quickPriority[bk.id]" class="pl-select sm">
              <option value="medium">{{ isAr ? 'أولوية متوسطة' : 'Medium' }}</option>
              <option value="low">{{ isAr ? 'منخفضة' : 'Low' }}</option>
              <option value="important">{{ isAr ? 'مهمة' : 'Important' }}</option>
              <option value="urgent">{{ isAr ? 'عاجلة' : 'Urgent' }}</option>
            </select>
            <button type="submit" class="pl-btn pl-btn-primary sm">+ {{ isAr ? 'إضافة' : 'Add Task' }}</button>
          </div>
        </form>
      </div>

      <!-- ADD NEW BUCKET COLUMN -->
      <form class="pl-col pl-add-col" @submit.prevent="addBucket">
        <h3 class="pl-col-title">{{ isAr ? 'عمود جديد' : 'New Column' }}</h3>
        <input v-model="newBucketName" class="pl-input" :placeholder="isAr ? 'اسم العمود...' : 'Column title...'" />
        <button type="submit" class="pl-btn pl-btn-primary" style="width:100%">+ {{ isAr ? 'إضافة عمود' : 'Add Column' }}</button>
      </form>
    </div>

    <!-- 2) LIST VIEW WITH TOOLBAR & PAGINATION -->

    <div v-else-if="board && viewMode === 'list'" class="pl-list-wrap">
      <div class="pl-toolbar">
        <div class="pl-group">
          <select v-model="listFilterBucket" class="pl-select">
            <option value="all">{{ isAr ? 'كل الأعمدة' : 'All Columns' }}</option>
            <option v-for="bk in sortedBuckets" :key="bk.id" :value="bk.id">{{ bk.title }}</option>
          </select>
          <select v-model="listFilterPriority" class="pl-select">
            <option value="all">{{ isAr ? 'كل الأولويات' : 'All Priorities' }}</option>
            <option value="urgent">Urgent</option>
            <option value="important">Important</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
          <select v-model="listFilterStatus" class="pl-select">
            <option value="all">{{ isAr ? 'كل الحالات' : 'All Statuses' }}</option>
            <option value="not_started">{{ isAr ? 'لم يبدأ' : 'Not Started' }}</option>
            <option value="in_progress">{{ isAr ? 'قيد التنفيذ' : 'In Progress' }}</option>
            <option value="completed">{{ isAr ? 'مكتمل' : 'Completed' }}</option>
          </select>
        </div>
        <div class="pl-group">
          <span class="pl-muted">{{ isAr ? `العدد: ${listFilteredCards.length}` : `Total: ${listFilteredCards.length}` }}</span>
          <select v-model.number="listPageSize" class="pl-select">
            <option :value="5">5 / {{ isAr ? 'صفحة' : 'page' }}</option>
            <option :value="10">10 / {{ isAr ? 'صفحة' : 'page' }}</option>
            <option :value="25">25 / {{ isAr ? 'صفحة' : 'page' }}</option>
            <option :value="50">50 / {{ isAr ? 'صفحة' : 'page' }}</option>
          </select>
        </div>
      </div>

      <table class="pl-table">
        <thead>
          <tr>
            <th style="width:36px"></th>
            <th>{{ isAr ? 'المهمة' : 'Task' }}</th>
            <th>{{ isAr ? 'العمود' : 'Column' }}</th>
            <th>{{ isAr ? 'الأولوية' : 'Priority' }}</th>
            <th>{{ isAr ? 'الحالة' : 'Status' }}</th>
            <th>{{ isAr ? 'البداية' : 'Start' }}</th>
            <th>{{ isAr ? 'الاستحقاق' : 'Due' }}</th>
            <th>{{ isAr ? 'تحكم' : 'Actions' }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="c in paginatedListCards" :key="c.id" @click="openCard(c)">
            <td @click.stop><input type="checkbox" class="pl-chk" :checked="selectedCardIds.includes(c.id)" @change="toggleSelectCard(c.id)" /></td>
            <td><strong>{{ c.title }}</strong></td>
            <td><span class="pl-chip">{{ c.bucket_name }}</span></td>
            <td><span :class="['pl-prio', c.priority || 'medium']">{{ c.priority || 'medium' }}</span></td>
            <td><span :class="['pl-status', c.progress || 'not_started']">{{ formatProgress(c.progress) }}</span></td>
            <td>{{ c.start_date || '—' }}</td>
            <td>{{ c.due_date || '—' }}</td>
            <td @click.stop>
              <div class="pl-group">
                <button v-if="c.progress !== 'in_progress'" type="button" class="pl-ico-btn" :title="isAr ? 'ابدأ' : 'Start'" @click="startTaskNow(c)">▶</button>
                <button type="button" class="pl-ico-btn" :title="isAr ? 'تحرير' : 'Edit'" @click="openCard(c)">✎</button>
                <button type="button" class="pl-ico-btn danger" :title="isAr ? 'حذف' : 'Delete'" @click="deleteCard(c.id)">🗑</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>


      <div class="pl-pagination">
        <button type="button" class="pl-btn" :disabled="listPage <= 1" @click="listPage--">{{ isAr ? 'السابق' : 'Previous' }}</button>
        <span>{{ isAr ? `صفحة ${listPage} من ${listTotalPages}` : `Page ${listPage} of ${listTotalPages}` }}</span>
        <button type="button" class="pl-btn" :disabled="listPage >= listTotalPages" @click="listPage++">{{ isAr ? 'التالي' : 'Next' }}</button>
      </div>
    </div>

    <!-- 3) TIMELINE / GANTT CHART VIEW -->
    <div v-else-if="board && viewMode === 'timeline'" class="pl-gantt-wrap">
      <div class="pl-toolbar">
        <div class="pl-group">
          <button type="button" class="pl-btn" @click="ganttOffsetDays -= 7">◀ {{ isAr ? 'أسبوع سابق' : 'Prev Week' }}</button>
          <button type="button" class="pl-btn pl-btn-primary" @click="ganttOffsetDays = -3">{{ isAr ? 'اليوم' : 'Today' }}</button>
          <button type="button" class="pl-btn" @click="ganttOffsetDays += 7">{{ isAr ? 'أسبوع تالي' : 'Next Week' }} ▶</button>
        </div>
        <div class="pl-seg">
          <button type="button" :class="['pl-seg-btn', ganttSpanDays === 14 && 'active']" @click="ganttSpanDays = 14">{{ isAr ? 'أسبوعين' : '2 Weeks' }}</button>
          <button type="button" :class="['pl-seg-btn', ganttSpanDays === 21 && 'active']" @click="ganttSpanDays = 21">{{ isAr ? '3 أسابيع' : '3 Weeks' }}</button>
          <button type="button" :class="['pl-seg-btn', ganttSpanDays === 30 && 'active']" @click="ganttSpanDays = 30">{{ isAr ? '30 يوم' : '30 Days' }}</button>
        </div>
      </div>

      <div class="pl-gantt-board">
        <div class="pl-gantt-row pl-gantt-head">
          <div class="pl-gantt-left">{{ isAr ? 'المهمة / العمود' : 'Task / Column' }}</div>
          <div class="pl-gantt-days" :style="{ gridTemplateColumns: `repeat(${ganttDays.length}, minmax(34px, 1fr))` }">
            <div v-for="d in ganttDays" :key="d.iso" :class="['pl-gantt-day', d.isToday && 'today', d.isWeekend && 'wknd']" :title="d.iso">
              <small>{{ d.monthShort }}</small>
              <strong>{{ d.dayNum }}</strong>
            </div>
          </div>
        </div>

        <div v-for="c in allCards" :key="c.id" class="pl-gantt-row" @click="openCard(c)">
          <div class="pl-gantt-left">
            <strong>{{ c.title }}</strong>
            <small class="pl-muted">{{ c.bucket_name }} • {{ formatProgress(c.progress) }}</small>
          </div>
          <div class="pl-gantt-track">
            <div class="pl-gantt-bg" :style="{ gridTemplateColumns: `repeat(${ganttDays.length}, minmax(34px, 1fr))` }">
              <div v-for="d in ganttDays" :key="d.iso" :class="['pl-gantt-cell', d.isToday && 'today', d.isWeekend && 'wknd']"></div>
            </div>
            <div
              v-if="computeGanttBar(c)"
              :class="['pl-gantt-bar', c.priority || 'medium', c.progress === 'completed' && 'done']"
              :style="{ left: computeGanttBar(c)!.left, width: computeGanttBar(c)!.width, background: c.cover_color || undefined }"
              :title="`${c.title} (${computeGanttBar(c)!.label})`"
            >
              <span>{{ c.title }}</span>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- SHARE & MEMBERS MODAL (SEARCHABLE @MENTION + PAGINATED MEMBERS) -->
    <div v-if="showShareModal && board && canManageBoard" class="pl-modal-bg" @click.self="closeShareModal">
      <div class="pl-modal" style="max-width:640px" @click="shareDropdownOpen = false">
        <div class="pl-modal-head">
          <h3>{{ isAr ? 'مشاركة اللوحة وإدارة الأعضاء' : 'Share Board & Manage Members' }}</h3>
          <button type="button" class="pl-ico-btn" @click="closeShareModal">✕</button>
        </div>

        <div class="pl-share-add-row" @click.stop>
          <div class="pl-user-search-wrap">
            <input
              v-model="shareSearchQuery"
              class="pl-input"
              style="width:100%"
              :placeholder="isAr ? 'ابحث بـ @username أو الاسم أو الإيميل أو رقم ID...' : 'Search by @username, name, email, or #ID...'"
              @focus="shareDropdownOpen = true"
              @input="onShareSearchInput"
            />
            <div v-if="shareDropdownOpen" class="pl-user-results">
              <button
                v-for="u in availableShareUsers"
                :key="u.id"
                type="button"
                class="pl-user-option"
                @click="selectUserForShare(u)"
              >
                <div class="pl-user-opt-main">
                  <strong>{{ u.name }}</strong>
                  <span class="pl-mention-tag">@{{ u.username }}</span>
                  <span class="pl-id-tag">#{{ u.id }}</span>
                </div>
                <small v-if="u.email" class="pl-muted">{{ u.email }}</small>
              </button>
              <div v-if="!availableShareUsers.length" class="pl-user-empty">
                {{ isAr ? 'لا يوجد مستخدم مطابق متاح للإضافة' : 'No matching available users' }}
              </div>
            </div>
          </div>

          <select v-model="shareRole" class="pl-select" style="min-width:140px">
            <option value="manager">{{ isAr ? 'مدير (Manager)' : 'Manager' }}</option>
            <option value="member">{{ isAr ? 'عضو (Member)' : 'Member (Edit)' }}</option>
            <option value="viewer">{{ isAr ? 'مشاهد (Viewer)' : 'Viewer (Read)' }}</option>
          </select>

          <button
            type="button"
            class="pl-btn pl-btn-primary"
            :disabled="!selectedShareUser || shareBusy"
            @click="selectedShareUser && addOrUpdateBoardMember(selectedShareUser.id, shareRole)"
          >
            + {{ isAr ? 'إضافة' : 'Add' }}
          </button>
        </div>

        <div class="pl-sub-section">
          <div class="pl-members-toolbar">
            <input
              v-model="memberFilterQuery"
              class="pl-input sm"
              style="flex:1; min-width:170px;"
              :placeholder="isAr ? 'فلترة الأعضاء (@اسم / إيميل / ID)...' : 'Filter members (@user, email, ID)...'"
            />


            <select v-model="memberFilterRole" class="pl-select sm">
              <option value="all">{{ isAr ? `الكل (${allAccessEntries.length})` : `All (${allAccessEntries.length})` }}</option>
              <option value="owner">Owner</option>
              <option value="manager">Manager</option>
              <option value="member">Member</option>
              <option value="viewer">Viewer</option>
            </select>
            <select v-model.number="memberPageSize" class="pl-select sm">
              <option :value="5">5 / {{ isAr ? 'صفحة' : 'pg' }}</option>
              <option :value="10">10 / {{ isAr ? 'صفحة' : 'pg' }}</option>
              <option :value="25">25 / {{ isAr ? 'صفحة' : 'pg' }}</option>
              <option :value="50">50 / {{ isAr ? 'صفحة' : 'pg' }}</option>
            </select>
          </div>

          <div class="pl-members-list">
            <div v-for="entry in paginatedAccessEntries" :key="entry.key" class="pl-member-row">
              <div class="pl-member-info">
                <div class="pl-member-line">
                  <strong>{{ entry.user?.name || entry.user?.username }}</strong>
                  <span class="pl-mention-tag">@{{ entry.user?.username }}</span>
                  <span class="pl-id-tag">#{{ entry.user?.id }}</span>
                </div>
                <small v-if="entry.user?.email" class="pl-muted">{{ entry.user.email }}</small>
              </div>

              <div v-if="entry.isOwner">
                <span class="pl-chip pl-chip-date">{{ isAr ? 'المالك (Owner)' : 'Owner' }}</span>
              </div>
              <div v-else class="pl-group">
                <select
                  class="pl-select sm"
                  :value="entry.role"
                  :disabled="shareBusy"
                  @change="addOrUpdateBoardMember(entry.user.id, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="manager">Manager</option>
                  <option value="member">Member</option>
                  <option value="viewer">Viewer</option>
                </select>
                <button type="button" class="pl-ico-btn danger" :disabled="shareBusy" @click="removeBoardMember(entry.user.id)">🗑</button>
              </div>
            </div>

            <div v-if="!paginatedAccessEntries.length" class="pl-muted" style="text-align:center; padding:1rem; font-size:.84rem;">
              {{ isAr ? 'لا يوجد أعضاء مطابقون لبحثك' : 'No members match your filter' }}
            </div>
          </div>

          <div v-if="filteredAccessEntries.length > memberPageSize" class="pl-pagination" style="margin-top:.35rem;">
            <button type="button" class="pl-btn sm" :disabled="memberPage <= 1" @click="memberPage--">{{ isAr ? 'السابق' : 'Previous' }}</button>
            <span style="font-size:.82rem;">{{ isAr ? `صفحة ${memberPage} من ${memberTotalPages} (${filteredAccessEntries.length})` : `Page ${memberPage} of ${memberTotalPages} (${filteredAccessEntries.length})` }}</span>
            <button type="button" class="pl-btn sm" :disabled="memberPage >= memberTotalPages" @click="memberPage++">{{ isAr ? 'التالي' : 'Next' }}</button>
          </div>
        </div>

        <div class="pl-modal-foot">
          <button type="button" class="pl-btn" @click="closeShareModal">{{ isAr ? 'إلغاء' : 'Cancel' }}</button>
          <button type="button" class="pl-btn pl-btn-primary" @click="closeShareModal">{{ isAr ? 'تم' : 'Done' }}</button>
        </div>
      </div>
    </div>

    <!-- EDIT BOARD MODAL -->

    <div v-if="editingBoard" class="pl-modal-bg" @click.self="editingBoard = null">
      <div class="pl-modal" style="max-width:500px">
        <div class="pl-modal-head">
          <h3>{{ isAr ? 'تحرير خصائص اللوحة' : 'Edit Board Properties' }}</h3>
          <button type="button" class="pl-ico-btn" @click="editingBoard = null">✕</button>
        </div>
        <label class="pl-fld"><span>{{ isAr ? 'اسم اللوحة' : 'Board Title' }}</span>
          <input v-model="editingBoard.title" class="pl-input" @keyup.enter="saveBoardEdit" />
        </label>
        <label class="pl-fld"><span>{{ isAr ? 'وصف اللوحة / المشروع' : 'Description' }}</span>
          <textarea v-model="editingBoard.description" class="pl-input" rows="3"></textarea>
        </label>
        <label class="pl-fld"><span>{{ isAr ? 'نوع اللوحة (شخصية / مشتركة)' : 'Board Visibility' }}</span>
          <select v-model="editingBoard.visibility" class="pl-select">
            <option value="personal">{{ isAr ? 'شخصية (Personal)' : 'Personal (Only me)' }}</option>
            <option value="shared">{{ isAr ? 'مشتركة (Shared with members)' : 'Shared (Team members)' }}</option>
          </select>
        </label>
                <div class="pl-grid-2">
          <label class="pl-fld"><span>{{ isAr ? 'تاريخ البداية' : 'Start From' }}</span>
            <input v-model="editingBoard.start_date" type="date" class="pl-input" />
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'تاريخ الانتهاء' : 'Due To' }}</span>
            <input v-model="editingBoard.due_date" type="date" class="pl-input" />
          </label>
        </div>
        <div class="pl-modal-foot">
          <button type="button" class="pl-btn" @click="editingBoard = null">{{ isAr ? 'إلغاء' : 'Cancel' }}</button>
          <button type="button" class="pl-btn pl-btn-primary" @click="saveBoardEdit">{{ isAr ? 'حفظ' : 'Save Board' }}</button>
        </div>
      </div>
    </div>

    <!-- EDIT BUCKET MODAL -->
    <div v-if="editingBucket" class="pl-modal-bg" @click.self="editingBucket = null">
      <div class="pl-modal" style="max-width:420px">
        <div class="pl-modal-head">
          <h3>{{ isAr ? 'تحرير العمود' : 'Edit Column' }}</h3>
          <button type="button" class="pl-ico-btn" @click="editingBucket = null">✕</button>
        </div>
        <label class="pl-fld"><span>{{ isAr ? 'اسم العمود' : 'Column Title' }}</span>
          <input v-model="editingBucket.title" class="pl-input" @keyup.enter="saveBucketEdit" />
        </label>
        <div class="pl-grid-2">
          <label class="pl-fld"><span>{{ isAr ? 'لون العمود' : 'Accent Color' }}</span>
            <input v-model="editingBucket.color" type="color" class="pl-input" style="height:38px; padding:2px;" />
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'الحد الأقصى (WIP)' : 'WIP Limit' }}</span>
            <input v-model.number="editingBucket.wip_limit" type="number" min="0" class="pl-input" />
          </label>
        </div>
        <div class="pl-modal-foot">
          <button type="button" class="pl-btn" @click="editingBucket = null">{{ isAr ? 'إلغاء' : 'Cancel' }}</button>
          <button type="button" class="pl-btn pl-btn-primary" @click="saveBucketEdit">{{ isAr ? 'حفظ' : 'Save' }}</button>
        </div>
      </div>
    </div>

    <!-- TASK DETAIL & CHECKLIST EDIT MODAL -->

    <div v-if="activeCard" class="pl-modal-bg" @click.self="activeCard = null">
      <div class="pl-modal">
        <div class="pl-modal-head">
          <button
            type="button"
            :class="['pl-done-dot lg', activeCard.progress === 'completed' && 'checked']"
            @click="activeCard.progress = activeCard.progress === 'completed' ? 'not_started' : 'completed'"
          >
            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="3"><path d="M20 6 9 17l-5-5"/></svg>
          </button>
          <input v-model="activeCard.title" class="pl-input pl-modal-title-inp" />
          <button type="button" class="pl-ico-btn" @click="activeCard = null">✕</button>
        </div>

        <div class="pl-grid-3">
          <label class="pl-fld"><span>{{ isAr ? 'العمود' : 'Column' }}</span>
            <select v-model="activeCard.bucket_id" class="pl-select">
              <option v-for="bk in sortedBuckets" :key="bk.id" :value="bk.id">{{ bk.title }}</option>
            </select>
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'الأولوية' : 'Priority' }}</span>
            <select v-model="activeCard.priority" class="pl-select">
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="important">Important</option>
              <option value="urgent">Urgent</option>
            </select>
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'الحالة' : 'Status' }}</span>
            <select v-model="activeCard.progress" class="pl-select">
              <option value="not_started">{{ isAr ? 'لم يبدأ' : 'Not Started' }}</option>
              <option value="in_progress">{{ isAr ? 'قيد التنفيذ' : 'In Progress' }}</option>
              <option value="completed">{{ isAr ? 'مكتمل' : 'Completed' }}</option>
            </select>
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'تاريخ البداية' : 'Start Date' }}</span>
            <input v-model="activeCard.start_date" type="date" class="pl-input" />
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'تاريخ الانتهاء' : 'Due Date' }}</span>
            <input v-model="activeCard.due_date" type="date" class="pl-input" />
          </label>
          <label class="pl-fld"><span>{{ isAr ? 'لون الشريط' : 'Cover Color' }}</span>
            <input v-model="activeCard.cover_color" type="color" class="pl-input" style="height:38px; padding:2px;" />
          </label>
        </div>

        <label class="pl-fld"><span>{{ isAr ? 'الوصف' : 'Description' }}</span>
          <textarea v-model="activeCard.description" class="pl-input" rows="3" :placeholder="isAr ? 'أضف تفاصيل المهمة...' : 'Add task details...'"></textarea>
        </label>

        <div class="pl-timer-box">
          <span>{{ isAr ? 'الوقت المسجل:' : 'Tracked Time:' }} <strong>{{ fmtSeconds(activeCard.live_seconds || activeCard.logged_seconds || 0) }}</strong></span>
          <button v-if="!activeCard.timer_running" type="button" class="pl-btn pl-btn-primary sm" @click="cardOp(activeCard.id, 'timer_start')">▶ {{ isAr ? 'بدء المؤقت' : 'Start Timer' }}</button>
          <button v-else type="button" class="pl-btn pl-btn-danger sm" @click="cardOp(activeCard.id, 'timer_stop')">■ {{ isAr ? 'إيقاف المؤقت' : 'Stop Timer' }}</button>
        </div>

        <!-- CHECKLIST WITH WORKING EDIT & DELETE -->

        <div class="pl-sub-section">
          <h4>{{ isAr ? 'قائمة المهام الفرعية (Checklist)' : 'Checklist Items' }}</h4>
          <div v-for="it in activeCard.checklist || []" :key="it.id" class="pl-check-item">
            <input type="checkbox" class="pl-chk" :checked="it.is_done" @change="toggleChecklist(it)" />

            <template v-if="editingCheckId === it.id">
              <input v-model="editingCheckTitle" class="pl-input sm" style="flex:1" @keyup.enter="saveEditCheckItem(it)" @keyup.esc="editingCheckId = null" />
              <button type="button" class="pl-btn pl-btn-primary sm" @click="saveEditCheckItem(it)">{{ isAr ? 'حفظ' : 'Save' }}</button>
              <button type="button" class="pl-btn sm" @click="editingCheckId = null">✕</button>
            </template>
            <template v-else>
              <span :class="['pl-check-txt', it.is_done && 'done']" @click="startEditCheckItem(it)">{{ it.title }}</span>
              <button type="button" class="pl-ico-btn" :title="isAr ? 'تعديل العنصر' : 'Edit item'" @click="startEditCheckItem(it)">✎</button>
              <button type="button" class="pl-ico-btn danger" :title="isAr ? 'حذف العنصر' : 'Delete item'" @click="deleteCheckItem(it)">🗑</button>
            </template>
          </div>
          <form class="pl-inline-add" @submit.prevent="addChecklist">
            <input v-model="newCheckItem" class="pl-input" :placeholder="isAr ? 'إضافة عنصر فرعي...' : 'Add checklist item...'" />
            <button type="submit" class="pl-btn pl-btn-primary">+</button>
          </form>
        </div>

        <!-- COMMENTS -->

        <div class="pl-sub-section">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
            <h4 style="margin:0">{{ isAr ? 'التعليقات والنشاط' : 'Comments & Activity' }} ({{ (activeCard.comments || []).length }})</h4>
            <div v-if="(board?.members || []).length" style="display:flex;gap:4px;flex-wrap:wrap">
              <button
                v-for="bm in (board?.members || []).slice(0, 5)"
                :key="bm.user?.id || bm.id"
                type="button"
                class="pl-chip-btn"
                @click="insertMentionToken('comment', bm.user?.username || '')"
              >@{{ bm.user?.username }}</button>
            </div>
          </div>
          <div class="pl-comments-list">
            <div v-if="!(activeCard.comments || []).length" class="pl-muted" style="font-size:12px;padding:6px 0">
              {{ isAr ? 'لا توجد تعليقات بعد. استخدم @username للإشارة إلى زميل وإرسال إشعار فوري له.' : 'No comments yet. Use @username to mention a teammate with an in-app notification.' }}
            </div>
            <div v-for="cm in activeCard.comments || []" :key="cm.id" class="pl-comment-card">
              <div class="pl-comment-avatar">{{ userInitials(cm.author) }}</div>
              <div class="pl-comment-bubble">
                <div class="pl-comment-head">
                  <span class="pl-comment-author">{{ cm.author?.display_name || cm.author?.username || 'User' }}</span>
                  <span v-if="cm.author?.username" class="pl-comment-handle">@{{ cm.author.username }}</span>
                  <span class="pl-comment-time">{{ formatShortTime(cm.created_at) }}</span>
                </div>
                <div class="pl-comment-text">
                  <template v-for="(part, idx) in formatMentionParts(cm.body)" :key="idx">
                    <span v-if="part.startsWith('@')" class="pl-mention-pill">{{ part }}</span>
                    <template v-else>{{ part }}</template>
                  </template>
                </div>
              </div>
            </div>
          </div>
          <form class="pl-inline-add" style="margin-top:8px" @submit.prevent="addComment">
            <input v-model="newComment" class="pl-input" :placeholder="isAr ? 'اكتب تعليقاً أو @username للإشارة...' : 'Write a comment or @username to mention...'" />
            <button type="submit" class="pl-btn pl-btn-primary">{{ isAr ? 'إرسال' : 'Post' }}</button>
          </form>
        </div>

        <div class="pl-modal-foot">
          <div class="pl-group">
            <button type="button" class="pl-btn pl-btn-danger" @click="deleteCard(activeCard.id)">🗑 {{ isAr ? 'حذف' : 'Delete' }}</button>
            <button type="button" class="pl-btn" @click="duplicateCardObj(activeCard)">⧉ {{ isAr ? 'نسخ' : 'Duplicate' }}</button>
          </div>
          <button type="button" class="pl-btn pl-btn-primary" @click="saveCard">{{ isAr ? 'حفظ التغييرات' : 'Save Changes' }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* Reset & Strict Isolation from Global Button/Input Overrides */
.pl-root *, .pl-root *::before, .pl-root *::after {
  box-sizing: border-box;
}

.pl-root.pl-dark {
  --bg: #0b1120;
  --surface: #131c31;
  --surface-2: #1b2640;
  --card: #0f172a;
  --card-hover: #17233c;
  --border: #29354f;
  --text: #f1f5f9;
  --muted: #94a3b8;
  --accent: #3b82f6;
  --accent-hover: #2563eb;
}

.pl-root.pl-light {
  --bg: #f8fafc;
  --surface: #f1f5f9;
  --surface-2: #e2e8f0;
  --card: #ffffff;
  --card-hover: #f8fafc;
  --border: #cbd5e1;
  --text: #0f172a;
  --muted: #475569;
  --accent: #2563eb;
  --accent-hover: #1d4ed8;
}


.pl-root {
  width: 100%;
  padding: 1rem;
  display: flex;
  flex-direction: column;
  gap: .9rem;
  color: var(--text);
  font-family: inherit;
}

.pl-topbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: .75rem; }
.pl-group { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }

/* Segmented Control */
.pl-seg { display: inline-flex; background: var(--surface); border: 1px solid var(--border); border-radius: .55rem; padding: 3px; gap: 2px; }
.pl-seg-btn {
  appearance: none; border: none; background: transparent; color: var(--muted);
  padding: .35rem .8rem; border-radius: .4rem; font-size: .83rem; font-weight: 500;
  cursor: pointer; min-width: auto; min-height: auto; line-height: 1.2;
}
.pl-seg-btn.active { background: var(--accent); color: #fff; font-weight: 600; }

/* Unified Buttons */
.pl-btn {
  appearance: none; display: inline-flex; align-items: center; justify-content: center; gap: .4rem;
  padding: .45rem .85rem; border-radius: .5rem; border: 1px solid var(--border);
  background: var(--surface); color: var(--text); font-size: .84rem; font-weight: 500;
  cursor: pointer; min-width: auto; min-height: auto; line-height: 1.2; transition: all .15s ease;
}
.pl-btn:hover:not(:disabled) { border-color: var(--accent); background: var(--surface-2); }
.pl-btn:disabled { opacity: .45; cursor: not-allowed; }
.pl-btn.sm { padding: .32rem .65rem; font-size: .78rem; }
.pl-btn-primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
.pl-btn-primary:hover:not(:disabled) { background: var(--accent-hover); border-color: var(--accent-hover); }
.pl-btn-danger { background: rgba(220, 38, 38, 0.16); border-color: #dc2626; color: #f87171; }
.pl-btn-danger:hover:not(:disabled) { background: #dc2626; color: #fff; }
.pl-btn-warn { border-color: #f59e0b; color: #fbbf24; }

/* Inputs & Selects */
.pl-input, .pl-select {
  padding: .45rem .7rem; border-radius: .5rem; border: 1px solid var(--border);
  background: var(--card); color: var(--text); font-size: .85rem; min-height: 34px;
}
.pl-input.sm, .pl-select.sm { padding: .3rem .55rem; font-size: .8rem; min-height: 28px; }
.pl-search-box {
  display: flex; align-items: center; gap: .45rem; padding: 0 .65rem;
  border-radius: .5rem; border: 1px solid var(--border); background: var(--card); min-height: 34px;
}
.pl-search-inp { border: none; background: transparent; color: var(--text); outline: none; font-size: .85rem; width: 180px; }

/* Hero Board Header */
.pl-hero {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 1rem;
  padding: 1rem 1.15rem; background: var(--surface); border: 1px solid var(--border); border-radius: .75rem;
}
.pl-hero-info { display: flex; flex-direction: column; gap: .35rem; flex: 1; min-width: 240px; }
.pl-hero-title-row { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; }
.pl-hero-title { margin: 0; font-size: 1.2rem; font-weight: 700; color: var(--text); }
.pl-hero-desc { margin: 0; font-size: .88rem; color: var(--text); opacity: .9; }
.pl-hero-desc.muted { color: var(--muted); font-style: italic; }
.pl-hero-right { display: flex; flex-wrap: wrap; align-items: center; gap: 1rem; }
.pl-stats { display: flex; gap: .75rem; padding-inline-end: .75rem; border-inline-end: 1px solid var(--border); }
.pl-stat { display: flex; flex-direction: column; align-items: center; min-width: 46px; }
.pl-stat strong { font-size: 1rem; color: var(--text); }
.pl-stat span { font-size: .72rem; color: var(--muted); }
.pl-board-btns { display: flex; flex-wrap: wrap; gap: .4rem; }

.pl-chip { font-size: .75rem; font-weight: 600; padding: .18rem .55rem; border-radius: 999px; background: var(--surface-2); color: var(--text); }
.pl-chip-date { background: rgba(59, 130, 246, 0.16); color: #60a5fa; }

.pl-banner-bar {
  display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: .6rem;
  padding: .65rem .9rem; background: rgba(59, 130, 246, 0.14); border: 1px solid var(--accent); border-radius: .6rem;
}


.pl-create-panel {
  display: flex; flex-direction: column; gap: .75rem; padding: 1rem;
  background: var(--surface); border: 1px solid var(--border); border-radius: .75rem;
}
.pl-create-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: .6rem; align-items: center; }
.pl-inline-fld { display: flex; align-items: center; gap: .4rem; font-size: .82rem; color: var(--muted); }
.pl-color-swatch { width: 38px; height: 34px; border-radius: .45rem; border: 1px solid var(--border); overflow: hidden; cursor: pointer; display: inline-flex; }
.pl-color-swatch input[type="color"] { width: 46px; height: 46px; border: none; padding: 0; background: transparent; }

/* Kanban Columns */
.pl-kanban { display: grid; grid-template-columns: repeat(auto-fit, minmax(275px, 1fr)); gap: 1rem; align-items: start; width: 100%; }
.pl-col {
  background: var(--surface); border: 1px solid var(--border); border-radius: .75rem;
  padding: .8rem; display: flex; flex-direction: column; gap: .7rem;
}
.pl-col-drop-card { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.3); }
.pl-col-drop-move { border-style: dashed; border-color: #10b981; }
.pl-col-dragging { opacity: .5; }

.pl-col-head { display: flex; justify-content: space-between; align-items: center; gap: .4rem; padding-bottom: .45rem; border-bottom: 1px solid var(--border); }
.pl-col-title-wrap { display: flex; align-items: center; gap: .4rem; min-width: 0; }
.pl-grip { cursor: grab; color: var(--muted); user-select: none; }
.pl-col-title { margin: 0; font-size: .95rem; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pl-count { font-size: .74rem; font-weight: 700; padding: .1rem .5rem; border-radius: 999px; background: var(--surface-2); color: var(--text); }
.pl-col-actions { display: flex; align-items: center; gap: .25rem; }

/* Clean Square Icon Buttons (Immune to global button padding) */
.pl-ico-btn, .pl-card-edit-btn {
  appearance: none; width: 26px; height: 26px; min-width: 26px; min-height: 26px; padding: 0;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: .4rem; border: 1px solid var(--border); background: var(--card); color: var(--text);
  font-size: .78rem; line-height: 1; cursor: pointer;
}
.pl-ico-btn:hover:not(:disabled), .pl-card-edit-btn:hover { background: var(--accent); border-color: var(--accent); color: #fff; }
.pl-ico-btn:disabled { opacity: .35; cursor: not-allowed; }
.pl-ico-btn.danger:hover { background: #dc2626; border-color: #dc2626; color: #fff; }

/* Dropdown Menu */
.pl-menu-anchor { position: relative; }
.pl-dropdown {
  position: absolute; top: 30px; inset-inline-end: 0; z-index: 50; min-width: 155px;
  background: var(--surface-2); border: 1px solid var(--border); border-radius: .55rem;
  padding: .3rem; box-shadow: 0 10px 25px rgba(0,0,0,.35); display: flex; flex-direction: column; gap: 2px;
}

.pl-drop-item {
  appearance: none; width: 100%; text-align: start; padding: .42rem .6rem; border: none; border-radius: .38rem;
  background: transparent; color: var(--text); font-size: .8rem; cursor: pointer; min-height: auto;
}
.pl-drop-item:hover:not(:disabled) { background: var(--accent); color: #fff; }
.pl-drop-item:disabled { opacity: .4; cursor: not-allowed; }
.pl-drop-item.danger { color: #f87171; }
.pl-drop-item.danger:hover { background: #dc2626; color: #fff; }

/* Task Cards */
.pl-cards { display: flex; flex-direction: column; gap: .6rem; min-height: 55px; }
.pl-card {
  background: var(--card); border: 1px solid var(--border); border-radius: .65rem;
  padding: .75rem; cursor: grab; display: flex; flex-direction: column; gap: .45rem;
  transition: border-color .15s ease, transform .12s ease;
}
.pl-card:hover { border-color: var(--accent); background: var(--card-hover); }
.pl-card.is-selected { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(59, 130, 246, 0.35); }
.pl-card.is-done .pl-card-title { text-decoration: line-through; opacity: .6; }
.pl-card.is-dragging { opacity: .45; }
.pl-card.is-drop-line { border-top: 3px solid #22c55e; }

.pl-card-top { display: flex; justify-content: space-between; align-items: center; gap: .4rem; }
.pl-card-left, .pl-card-right { display: flex; align-items: center; gap: .4rem; }

.pl-chk { width: 15px; height: 15px; min-width: 15px; min-height: 15px; margin: 0; cursor: pointer; accent-color: var(--accent); }

/* True Circular Complete Button (Fixed 20x20, never oval) */
.pl-done-dot {
  appearance: none; width: 20px; height: 20px; min-width: 20px; min-height: 20px; padding: 0;
  border-radius: 50%; border: 1.5px solid var(--muted); background: transparent; color: transparent;
  display: inline-flex; align-items: center; justify-content: center; cursor: pointer;
}
.pl-done-dot:hover { border-color: #22c55e; color: #22c55e; }
.pl-done-dot.checked { background: #22c55e; border-color: #22c55e; color: #fff; }
.pl-done-dot.lg { width: 26px; height: 26px; min-width: 26px; min-height: 26px; }

.pl-prio { text-transform: uppercase; font-weight: 700; font-size: .65rem; padding: .15rem .45rem; border-radius: .3rem; letter-spacing: .02em; }
.pl-prio.urgent { background: rgba(239, 68, 68, 0.2); color: #f87171; }
.pl-prio.important, .pl-prio.high { background: rgba(245, 158, 11, 0.2); color: #fbbf24; }
.pl-prio.medium { background: rgba(59, 130, 246, 0.2); color: #60a5fa; }
.pl-prio.low { background: rgba(148, 163, 184, 0.2); color: var(--muted); }

.pl-card-title { font-weight: 600; font-size: .94rem; color: var(--text); line-height: 1.35; }
.pl-card-desc { font-size: .8rem; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }


.pl-card-foot { display: flex; flex-wrap: wrap; align-items: center; gap: .45rem; font-size: .75rem; color: var(--muted); margin-top: .1rem; }
.pl-status { background: var(--surface-2); padding: .15rem .48rem; border-radius: .3rem; font-weight: 500; }
.pl-status.in_progress { background: rgba(59, 130, 246, 0.2); color: #60a5fa; }
.pl-status.completed { background: rgba(34, 197, 94, 0.2); color: #4ade80; }

.pl-start-pill {
  appearance: none; padding: .15rem .5rem; min-height: auto; border-radius: .3rem;
  border: 1px solid var(--accent); background: rgba(59, 130, 246, 0.14); color: #60a5fa;
  font-size: .72rem; font-weight: 600; cursor: pointer;
}
.pl-start-pill:hover { background: var(--accent); color: #fff; }
.pl-timer { color: #22c55e; font-weight: 600; }
.pl-empty-drop { border: 1px dashed var(--border); border-radius: .5rem; padding: 1rem .5rem; text-align: center; font-size: .8rem; color: var(--muted); }

/* Full-width Comfortable Quick Add Composer */
.pl-composer { display: flex; flex-direction: column; gap: .45rem; margin-top: .2rem; }
.pl-composer-inp {
  width: 100%; padding: .52rem .75rem; border-radius: .5rem; border: 1px solid var(--border);
  background: var(--card); color: var(--text); font-size: .86rem; min-height: 36px;
}
.pl-composer-inp:focus { outline: none; border-color: var(--accent); }
.pl-composer-bar { display: flex; justify-content: space-between; align-items: center; gap: .45rem; }
.pl-add-col { border-style: dashed; background: transparent; }

/* List View */
.pl-list-wrap { display: flex; flex-direction: column; gap: .75rem; }
.pl-toolbar { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: .6rem; padding: .7rem .85rem; background: var(--surface); border: 1px solid var(--border); border-radius: .65rem; }
.pl-table { width: 100%; border-collapse: collapse; background: var(--surface); border-radius: .65rem; overflow: hidden; }
.pl-table th, .pl-table td { padding: .75rem; border-bottom: 1px solid var(--border); text-align: start; }
.pl-table tbody tr { cursor: pointer; }
.pl-table tbody tr:hover { background: var(--card-hover); }
.pl-pagination { display: flex; justify-content: center; align-items: center; gap: 1rem; }


/* Gantt Timeline View */
.pl-gantt-wrap { display: flex; flex-direction: column; gap: .75rem; }
.pl-gantt-board { background: var(--surface); border: 1px solid var(--border); border-radius: .65rem; overflow-x: auto; }
.pl-gantt-row { display: grid; grid-template-columns: 230px 1fr; border-bottom: 1px solid var(--border); min-height: 48px; cursor: pointer; }
.pl-gantt-row:hover:not(.pl-gantt-head) { background: var(--card-hover); }
.pl-gantt-head { background: var(--card); font-size: .75rem; cursor: default; }
.pl-gantt-left { padding: .5rem .75rem; border-inline-end: 1px solid var(--border); display: flex; flex-direction: column; justify-content: center; }
.pl-gantt-days, .pl-gantt-bg { display: grid; height: 100%; }
.pl-gantt-day { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: .3rem 0; border-inline-end: 1px solid var(--border); color: var(--muted); }
.pl-gantt-day.today, .pl-gantt-cell.today { background: rgba(59, 130, 246, 0.16); color: #60a5fa; }
.pl-gantt-day.wknd, .pl-gantt-cell.wknd { background: rgba(15, 23, 42, 0.25); }
.pl-gantt-cell { border-inline-end: 1px solid rgba(148, 163, 184, 0.1); height: 100%; }
.pl-gantt-track { position: relative; min-height: 48px; }
.pl-gantt-bar { position: absolute; top: 10px; height: 28px; border-radius: .4rem; background: #2563eb; color: #fff; font-size: .76rem; font-weight: 600; padding: 0 .6rem; display: flex; align-items: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.pl-gantt-bar.urgent { background: #dc2626; }
.pl-gantt-bar.important { background: #d97706; }
.pl-gantt-bar.done { opacity: .6; text-decoration: line-through; }

/* Modals */
.pl-modal-bg { position: fixed; inset: 0; background: rgba(2, 6, 23, 0.75); display: flex; align-items: center; justify-content: center; z-index: 1000; padding: 1rem; }
.pl-modal { width: min(650px, 100%); max-height: 90vh; overflow-y: auto; background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: .8rem; padding: 1.25rem; display: flex; flex-direction: column; gap: .9rem; }
.pl-modal-head, .pl-modal-foot, .pl-timer-box, .pl-inline-add { display: flex; justify-content: space-between; align-items: center; gap: .55rem; }
.pl-modal-head h3 { margin: 0; font-size: 1.05rem; }
.pl-modal-title-inp { flex: 1; font-size: 1.05rem; font-weight: 700; }
.pl-grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: .65rem; }
.pl-grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: .65rem; }
.pl-fld { display: flex; flex-direction: column; gap: .3rem; font-size: .8rem; color: var(--muted); }
.pl-sub-section { display: flex; flex-direction: column; gap: .45rem; padding-top: .5rem; border-top: 1px solid var(--border); }
.pl-sub-section h4 { margin: 0; font-size: .9rem; }
.pl-check-item { display: flex; align-items: center; gap: .5rem; padding: .3rem .4rem; border-radius: .4rem; }
.pl-check-item:hover { background: var(--card-hover); }
.pl-check-txt { flex: 1; cursor: pointer; }
.pl-check-txt.done { text-decoration: line-through; opacity: .6; }
.pl-inline-add .pl-input { flex: 1; }
.pl-muted { color: var(--muted); }
.pl-err { color: #fca5a5; background: rgba(185, 28, 28, 0.25); border: 1px solid #dc2626; padding: .65rem; border-radius: .5rem; }

.pl-share-add-row { display: flex; flex-wrap: wrap; gap: .5rem; align-items: stretch; }
.pl-user-search-wrap { position: relative; flex: 1; min-width: 240px; }
.pl-user-results {
  position: absolute; top: calc(100% + 4px); inset-inline: 0; z-index: 60;
  max-height: 220px; overflow-y: auto; background: var(--card); border: 1px solid var(--accent);
  border-radius: .55rem; box-shadow: 0 12px 28px rgba(0,0,0,.45); padding: .25rem;
  display: flex; flex-direction: column; gap: 2px;
}
.pl-user-option {
  appearance: none; width: 100%; text-align: start; border: none; background: transparent;
  color: var(--text); padding: .45rem .6rem; border-radius: .4rem; cursor: pointer;
  display: flex; flex-direction: column; gap: 2px; min-height: auto;
}
.pl-user-option:hover { background: var(--accent); color: #fff; }
.pl-user-option:hover .pl-muted, .pl-user-option:hover .pl-mention-tag, .pl-user-option:hover .pl-id-tag { color: #fff; }
.pl-user-opt-main { display: flex; align-items: center; gap: .4rem; flex-wrap: wrap; }
.pl-user-empty { padding: .6rem; font-size: .82rem; color: var(--muted); text-align: center; }
.pl-mention-tag { font-size: .78rem; color: #60a5fa; font-weight: 600; }
.pl-id-tag { font-size: .72rem; color: var(--muted); background: var(--surface-2); padding: .05rem .35rem; border-radius: .25rem; }
.pl-members-toolbar { display: flex; flex-wrap: wrap; gap: .45rem; align-items: center; margin-bottom: .45rem; }
.pl-members-list { display: flex; flex-direction: column; gap: .35rem; max-height: 260px; overflow-y: auto; }
.pl-member-row {
  display: flex; justify-content: space-between; align-items: center; gap: .5rem;
  padding: .45rem .6rem; border-radius: .45rem; background: var(--card); border: 1px solid var(--border);
}
.pl-member-info { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.pl-member-line { display: flex; align-items: center; gap: .4rem; flex-wrap: wrap; }

.pl-comments-list { display: flex; flex-direction: column; gap: 10px; max-height: 260px; overflow-y: auto; padding: 4px 2px; }
.pl-comment-card { display: flex; align-items: flex-start; gap: 10px; }
.pl-comment-avatar { width: 32px; height: 32px; border-radius: 50%; background: linear-gradient(135deg, #1d4ed8, #0f172a); color: #fff; font-size: 11px; font-weight: 700; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
.pl-comment-bubble { flex: 1; background: var(--surface-2, #f1f5f9); border: 1px solid var(--border, #e2e8f0); border-radius: 12px; padding: 8px 12px; }
.pl-comment-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 4px; font-size: 12px; }
.pl-comment-author { font-weight: 700; }
.pl-comment-handle { opacity: 0.7; font-size: 11px; }
.pl-comment-time { margin-inline-start: auto; opacity: 0.6; font-size: 11px; }
.pl-comment-text { font-size: 13px; line-height: 1.45; white-space: pre-wrap; word-break: break-word; }
.pl-mention-pill { display: inline-block; padding: 1px 6px; border-radius: 999px; background: rgba(37, 99, 235, 0.14); color: #1d4ed8; font-weight: 600; font-size: 11px; }
.pl-chip-btn { border: 1px solid var(--border, #cbd5e1); background: transparent; border-radius: 999px; padding: 2px 8px; font-size: 11px; cursor: pointer; }

</style>
