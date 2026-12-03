<template>
  <section class="wg-shell" :dir="isAr ? 'rtl' : 'ltr'">
    <header class="wg-head">
      <div>
        <h1>{{ isAr ? 'مجموعات العمل' : 'Work Groups' }}</h1>
        <p class="wg-sub">
          {{ isAr ? 'إدارة فرق العمل الداخلية بأدوار المدير والمراقب والعضو مع الإشارات @group_handle' : 'Manage internal teams with Managers, Observers, and Members roles & @group_handle mentions' }}
        </p>
      </div>
      <button type="button" class="btn-outline" @click="loadGroups" :disabled="loading">
        {{ isAr ? 'تحديث' : 'Refresh' }}
      </button>
    </header>


    <div v-if="banner.text" :class="['wg-banner', banner.type]">
      {{ banner.text }}
    </div>

    <!-- Full-Width Tabs Bar -->
    <div class="wg-tabs">
      <button
        type="button"
        :class="['tab-btn', { active: activeTab === 'list' }]"
        @click="activeTab = 'list'"
      >
        {{ isAr ? `قائمة مجموعات العمل (${groups.length})` : `Work Groups List (${groups.length})` }}
      </button>
      <button
        type="button"
        :class="['tab-btn', { active: activeTab === 'form' }]"
        @click="openCreateTab"
      >
        {{ editingGroupId ? (isAr ? 'تعديل مجموعة العمل' : 'Edit Work Group') : (isAr ? '+ إنشاء مجموعة عمل' : '+ Create Work Group') }}
      </button>
    </div>

    <!-- TAB 1: Full-Width List with Filtering, Pagination & Action Buttons -->
    <div v-if="activeTab === 'list'" class="wg-full-card">
      <div class="toolbar-row">
        <input
          v-model="searchQuery"
          type="text"
          class="wg-input search-box"
          :placeholder="isAr ? 'بحث باسم المجموعة أو @handle أو الوصف...' : 'Search by group name, @handle, or description...'"
          @input="currentPage = 1"
        />
        <select v-model="statusFilter" class="wg-select status-box" @change="currentPage = 1">
          <option value="all">{{ isAr ? 'كل الحالات' : 'All Statuses' }}</option>
          <option value="active">{{ isAr ? 'نشط (Active)' : 'Active' }}</option>
          <option value="inactive">{{ isAr ? 'غير نشط (Inactive)' : 'Inactive' }}</option>
        </select>
      </div>

      <div v-if="!paginatedGroups.length" class="empty-state">
        {{ isAr ? 'لا توجد مجموعات عمل مطابقة.' : 'No work groups found.' }}
      </div>

      <div v-else class="table-wrap">
        <table class="wg-table">
          <thead>
            <tr>
              <th>{{ isAr ? 'المجموعة' : 'Group Name' }}</th>
              <th>{{ isAr ? 'المعرّف (@Handle)' : 'Handle' }}</th>
              <th>{{ isAr ? 'الوصف' : 'Description' }}</th>
              <th>{{ isAr ? 'الأعضاء' : 'Members' }}</th>
              <th>{{ isAr ? 'الحالة' : 'Status' }}</th>
              <th>{{ isAr ? 'الإجراءات' : 'Actions' }}</th>
            </tr>
          </thead>

          <tbody>
            <tr v-for="g in paginatedGroups" :key="g.id" :class="{ 'row-selected': inspectedGroupId === g.id }">
              <td>
                <strong>{{ g.name }}</strong>
              </td>
              <td>
                <span class="handle-pill">@{{ g.handle }}</span>
              </td>
              <td class="desc-cell">{{ g.description || '—' }}</td>
              <td>{{ g.member_count }}</td>
              <td>
                <span :class="['status-badge', g.is_active ? 'active' : 'inactive']">
                  {{ g.is_active ? (isAr ? 'نشط' : 'Active') : (isAr ? 'معطّل' : 'Inactive') }}
                </span>
              </td>
              <td>
                <div class="action-group">
                  <button type="button" class="act-btn" @click="selectGroupForMembers(g)">
                    {{ isAr ? 'الأعضاء' : 'Members' }}
                  </button>
                  <button type="button" class="act-btn edit" @click="startEditGroup(g)">
                    {{ isAr ? 'تعديل' : 'Edit' }}
                  </button>
                  <button type="button" class="act-btn toggle" @click="toggleGroupActive(g)">
                    {{ g.is_active ? (isAr ? 'تعطيل' : 'Deactivate') : (isAr ? 'تفعيل' : 'Activate') }}
                  </button>
                  <button type="button" class="act-btn danger" @click="deleteGroup(g)">
                    {{ isAr ? 'حذف' : 'Delete' }}
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="totalPages > 1" class="pagination-bar">
        <span class="page-info">
          {{ isAr ? `صفحة ${currentPage} من ${totalPages} (${filteredGroups.length} مجموعة)` : `Page ${currentPage} of ${totalPages} (${filteredGroups.length} groups)` }}
        </span>
        <div class="page-btns">
          <button type="button" class="btn-page" :disabled="currentPage <= 1" @click="currentPage--">
            {{ isAr ? 'السابق' : 'Previous' }}
          </button>
          <button type="button" class="btn-page" :disabled="currentPage >= totalPages" @click="currentPage++">
            {{ isAr ? 'التالي' : 'Next' }}
          </button>
        </div>
      </div>

      <!-- Inline Members Management Panel with Fuzzy Search Picker + Filtering + Pagination -->
      <div v-if="inspectedGroup" class="members-drawer">
        <div class="drawer-head">
          <h3>
            {{ isAr ? `إدارة أعضاء: ${inspectedGroup.name} (@${inspectedGroup.handle})` : `Manage Members: ${inspectedGroup.name} (@${inspectedGroup.handle})` }}
          </h3>
          <button type="button" class="btn-outline" @click="inspectedGroupId = null">
            {{ isAr ? 'إغلاق' : 'Close' }}
          </button>
        </div>

        <!-- Add Member Row with Fuzzy Search -->

        <div class="add-member-row">
          <div class="user-picker-wrap">
            <input
              v-model="memberUserQuery"
              type="text"
              class="wg-input"
              :placeholder="isAr ? 'بحث ضبابي عن مستخدم لإضافته (بالاسم أو @username)...' : 'Fuzzy search user to add (by name or @username)...'"
              @focus="memberDropdownOpen = true"
              @input="memberDropdownOpen = true"
            />
            <button
              v-if="newMemberUserId || memberUserQuery"
              type="button"
              class="clear-btn"
              @click="clearMemberPicker"
            >×</button>

            <ul v-if="memberDropdownOpen" class="fuzzy-dropdown">
              <li
                v-for="u in fuzzyPickableUsers.slice(0, 25)"
                :key="u.id"
                :class="{ selected: newMemberUserId === u.id }"
                @mousedown.prevent="pickMemberUser(u)"
              >
                <span>{{ u.display_name }}</span>
                <span class="item-handle">@{{ u.username }}</span>
              </li>
              <li v-if="!fuzzyPickableUsers.length" class="empty-opt">
                {{ isAr ? 'لا يوجد مستخدمون مطابقون' : 'No matching users found' }}
              </li>
            </ul>
          </div>

          <select v-model="newMemberRole" class="wg-select role-sel">
            <option value="manager">Manager</option>
            <option value="member">Member</option>
            <option value="observer">Observer</option>
          </select>

          <button type="button" class="btn-primary" :disabled="!newMemberUserId" @click="addOrUpdateMember">
            {{ isAr ? 'إضافة / تحديث الدور' : 'Add / Update Role' }}
          </button>
        </div>

        <!-- Members List Filtering Toolbar -->
        <div class="members-filter-bar">
          <input
            v-model="membersSearch"
            type="text"
            class="wg-input member-search-input"
            :placeholder="isAr ? 'تصفية الأعضاء الحاليين بالاسم أو @username...' : 'Filter current members by name or @username...'"
            @input="membersPage = 1"
          />
          <select v-model="membersRoleFilter" class="wg-select role-filter-sel" @change="membersPage = 1">
            <option value="all">{{ isAr ? 'كل الأدوار' : 'All Roles' }}</option>
            <option value="manager">Manager</option>
            <option value="member">Member</option>
            <option value="observer">Observer</option>
          </select>
        </div>

        <div v-if="!paginatedMembers.length" class="empty-state">
          {{ isAr ? 'لا يوجد أعضاء مطابقون.' : 'No matching members found.' }}
        </div>

        <div v-else class="members-list">

          <div v-for="m in paginatedMembers" :key="m.id" class="member-item">
            <span>
              <strong>{{ m.user?.display_name }}</strong>
              <span class="muted"> (@{{ m.user?.username }})</span>
            </span>
            <div class="member-actions">
              <span class="role-tag">{{ m.role }}</span>
              <button type="button" class="act-btn danger" @click="removeMember(m.user.id)">
                {{ isAr ? 'إزالة' : 'Remove' }}
              </button>
            </div>
          </div>
        </div>

        <div v-if="totalMemberPages > 1" class="pagination-bar">
          <span class="page-info">
            {{ isAr ? `صفحة ${membersPage} من ${totalMemberPages} (${filteredMembers.length} عضو)` : `Page ${membersPage} of ${totalMemberPages} (${filteredMembers.length} members)` }}
          </span>
          <div class="page-btns">
            <button type="button" class="btn-page" :disabled="membersPage <= 1" @click="membersPage--">
              {{ isAr ? 'السابق' : 'Previous' }}
            </button>
            <button type="button" class="btn-page" :disabled="membersPage >= totalMemberPages" @click="membersPage++">
              {{ isAr ? 'التالي' : 'Next' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- TAB 2: Full-Width Create & Edit Form with Active/Deactive Checkbox & Cancel Button -->
    <div v-else class="wg-full-card">
      <h2>
        {{ editingGroupId ? (isAr ? 'تعديل مجموعة العمل' : 'Edit Work Group') : (isAr ? 'إنشاء مجموعة عمل جديدة' : 'Create New Work Group') }}
      </h2>

      <form class="wg-form" @submit.prevent="saveGroup">
        <div class="form-grid">
          <div class="field-group">
            <label>{{ isAr ? 'اسم المجموعة *' : 'Group Name *' }}</label>
            <input
              v-model="form.name"
              type="text"
              required
              class="wg-input"
              :placeholder="isAr ? 'مثال: فريق الصيانة' : 'e.g. Maintenance Team'"
            />
          </div>

          <div class="field-group">
            <label>{{ isAr ? 'المعرّف (@Handle)' : 'Handle (e.g. maintenance-team)' }}</label>
            <input
              v-model="form.handle"
              type="text"
              :disabled="Boolean(editingGroupId)"
              class="wg-input"
              placeholder="maintenance-team"
            />
          </div>
        </div>

        <div class="field-group">
          <label>{{ isAr ? 'الوصف' : 'Description' }}</label>
          <textarea
            v-model="form.description"
            rows="3"
            class="wg-textarea"
            :placeholder="isAr ? 'وصف مهام وصلاحيات المجموعة...' : 'Describe team scope and responsibilities...'"
          ></textarea>
        </div>


        <div class="checkbox-row">
          <label class="chk-label">
            <input v-model="form.is_active" type="checkbox" />
            <span>{{ isAr ? 'تفعيل المجموعة (Active / Deactive)' : 'Active Work Group (Active / Deactive)' }}</span>
          </label>
        </div>

        <div class="form-actions">
          <button type="submit" class="btn-primary" :disabled="saving || !form.name.trim()">
            {{ saving ? (isAr ? 'جارٍ الحفظ...' : 'Saving...') : (editingGroupId ? (isAr ? 'حفظ التعديلات' : 'Update Group') : (isAr ? 'إنشاء المجموعة' : 'Create Group')) }}
          </button>
          <button type="button" class="btn-outline" @click="cancelForm">
            {{ isAr ? 'إلغاء' : 'Cancel' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api } from '../../../frontend/src/api'

interface UserBrief {
  id: number
  username: string
  display_name: string
}

interface GroupMemberItem {
  id: number
  user: UserBrief
  role: string
}

interface WorkGroupItem {
  id: number
  handle: string
  name: string
  description: string
  is_active: boolean
  member_count: number
  members: GroupMemberItem[]
}

const isAr = computed(() => document.documentElement.lang === 'ar' || document.documentElement.dir === 'rtl')

const loading = ref(false)
const saving = ref(false)
const banner = ref<{ type: 'ok' | 'err'; text: string }>({ type: 'ok', text: '' })

const groups = ref<WorkGroupItem[]>([])
const users = ref<UserBrief[]>([])

const activeTab = ref<'list' | 'form'>('list')
const editingGroupId = ref<number | null>(null)
const inspectedGroupId = ref<number | null>(null)

const searchQuery = ref('')
const statusFilter = ref<'all' | 'active' | 'inactive'>('all')
const currentPage = ref(1)
const pageSize = 8


// Member picker & members list state
const memberUserQuery = ref('')
const memberDropdownOpen = ref(false)
const newMemberUserId = ref<number | null>(null)
const newMemberRole = ref<'manager' | 'member' | 'observer'>('member')

const membersSearch = ref('')
const membersRoleFilter = ref<'all' | 'manager' | 'member' | 'observer'>('all')
const membersPage = ref(1)
const membersPageSize = 6

const form = reactive({
  name: '',
  handle: '',
  description: '',
  is_active: true,
})

function fuzzyMatch(needle: string, haystack: string): boolean {
  const q = needle.trim().toLowerCase().replace(/^@/, '')
  if (!q) return true
  const h = haystack.toLowerCase()
  if (h.includes(q)) return true
  let qi = 0
  for (let i = 0; i < h.length && qi < q.length; i++) {
    if (h[i] === q[qi]) qi++
  }
  return qi === q.length
}

const filteredGroups = computed(() => {
  const q = searchQuery.value.trim().toLowerCase().replace(/^@/, '')
  return groups.value.filter(g => {
    if (statusFilter.value === 'active' && !g.is_active) return false
    if (statusFilter.value === 'inactive' && g.is_active) return false
    if (!q) return true
    return (
      g.name.toLowerCase().includes(q) ||
      g.handle.toLowerCase().includes(q) ||
      (g.description || '').toLowerCase().includes(q)
    )
  })
})

const totalPages = computed(() => Math.max(1, Math.ceil(filteredGroups.value.length / pageSize)))

const paginatedGroups = computed(() => {
  const start = (currentPage.value - 1) * pageSize
  return filteredGroups.value.slice(start, start + pageSize)
})

const inspectedGroup = computed(() =>
  groups.value.find(g => g.id === inspectedGroupId.value) || null
)

const fuzzyPickableUsers = computed(() =>
  users.value.filter(u => fuzzyMatch(memberUserQuery.value, `${u.display_name} ${u.username}`))
)

const filteredMembers = computed(() => {
  const list = inspectedGroup.value?.members || []
  return list.filter(m => {
    if (membersRoleFilter.value !== 'all' && m.role !== membersRoleFilter.value) return false
    if (!membersSearch.value.trim()) return true
    return fuzzyMatch(membersSearch.value, `${m.user?.display_name || ''} ${m.user?.username || ''} ${m.role}`)
  })
})

const totalMemberPages = computed(() => Math.max(1, Math.ceil(filteredMembers.value.length / membersPageSize)))

const paginatedMembers = computed(() => {
  const start = (membersPage.value - 1) * membersPageSize
  return filteredMembers.value.slice(start, start + membersPageSize)
})


function pickMemberUser(u: UserBrief) {
  newMemberUserId.value = u.id
  memberUserQuery.value = `${u.display_name} (@${u.username})`
  memberDropdownOpen.value = false
}

function clearMemberPicker() {
  newMemberUserId.value = null
  memberUserQuery.value = ''
}

function openCreateTab() {
  if (!editingGroupId.value) {
    form.name = ''
    form.handle = ''
    form.description = ''
    form.is_active = true
  }
  activeTab.value = 'form'
}

function startEditGroup(g: WorkGroupItem) {
  editingGroupId.value = g.id
  form.name = g.name
  form.handle = g.handle
  form.description = g.description || ''
  form.is_active = Boolean(g.is_active)
  activeTab.value = 'form'
}

function cancelForm() {
  editingGroupId.value = null
  form.name = ''
  form.handle = ''
  form.description = ''
  form.is_active = true
  activeTab.value = 'list'
}

function selectGroupForMembers(g: WorkGroupItem) {
  inspectedGroupId.value = inspectedGroupId.value === g.id ? null : g.id
  membersSearch.value = ''
  membersRoleFilter.value = 'all'
  membersPage.value = 1
  clearMemberPicker()
}

async function loadGroups() {
  loading.value = true
  banner.value = { type: 'ok', text: '' }
  try {
    const res = await api<{ groups: WorkGroupItem[]; users: UserBrief[] }>('/work-groups')
    groups.value = res.groups || []
    users.value = res.users || []
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'تعذر تحميل مجموعات العمل.' : 'Could not load work groups.' }
  } finally {
    loading.value = false
  }
}


async function saveGroup() {
  if (!form.name.trim()) return
  saving.value = true
  banner.value = { type: 'ok', text: '' }
  try {
    if (editingGroupId.value) {
      await api(`/work-groups/${editingGroupId.value}`, 'PATCH', {
        name: form.name.trim(),
        description: form.description.trim(),
        is_active: form.is_active,
      })
      banner.value = { type: 'ok', text: isAr.value ? 'تم تحديث مجموعة العمل.' : 'Work group updated.' }
    } else {
      const created = await api<WorkGroupItem>('/work-groups', 'POST', {
        name: form.name.trim(),
        handle: form.handle.trim(),
        description: form.description.trim(),
      })
      if (!form.is_active && created?.id) {
        await api(`/work-groups/${created.id}`, 'PATCH', { is_active: false })
      }
      banner.value = { type: 'ok', text: isAr.value ? 'تم إنشاء مجموعة العمل.' : 'Work group created.' }
    }
    cancelForm()
    await loadGroups()
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'فشل حفظ مجموعة العمل.' : 'Failed to save work group.' }
  } finally {
    saving.value = false
  }
}

async function toggleGroupActive(g: WorkGroupItem) {
  try {
    await api(`/work-groups/${g.id}`, 'PATCH', { is_active: !g.is_active })
    await loadGroups()
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'تعذر تغيير حالة المجموعة.' : 'Failed to update status.' }
  }
}

async function deleteGroup(g: WorkGroupItem) {
  try {
    await api(`/work-groups/${g.id}`, 'DELETE')
    if (inspectedGroupId.value === g.id) inspectedGroupId.value = null
    banner.value = { type: 'ok', text: isAr.value ? 'تم حذف المجموعة.' : 'Work group deleted.' }
    await loadGroups()
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'فشل حذف المجموعة.' : 'Failed to delete work group.' }
  }
}

async function addOrUpdateMember() {
  if (!inspectedGroup.value || !newMemberUserId.value) return
  try {
    await api(`/work-groups/${inspectedGroup.value.id}/members`, 'POST', {
      user_id: newMemberUserId.value,
      role: newMemberRole.value,
    })
    clearMemberPicker()
    await loadGroups()
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'تعذر إضافة العضو.' : 'Failed to update member.' }
  }
}

async function removeMember(userId: number) {
  if (!inspectedGroup.value) return
  try {
    await api(`/work-groups/${inspectedGroup.value.id}/members`, 'DELETE', { user_id: userId })
    await loadGroups()
  } catch {
    banner.value = { type: 'err', text: isAr.value ? 'تعذر إزالة العضو.' : 'Failed to remove member.' }
  }
}


onMounted(loadGroups)
</script>

<style scoped>
.wg-shell {
  width: 100%;
  padding: 1.25rem 1.5rem;
  color: var(--ink, #e2e8f0);
}
.wg-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 1rem;
  margin-bottom: 1.25rem;
}
.wg-head h1 {
  margin: 0 0 0.25rem;
  font-size: 1.65rem;
  color: var(--ink, #f8fafc);
}
.wg-sub {
  margin: 0;
  color: var(--muted, #94a3b8);
  font-size: 0.9rem;
}
.wg-banner {
  padding: 0.75rem 1rem;
  border-radius: 10px;
  margin-bottom: 1rem;
  font-size: 0.9rem;
}
.wg-banner.ok {
  background: rgba(16, 185, 129, 0.14);
  border: 1px solid rgba(16, 185, 129, 0.35);
  color: #34d399;
}
.wg-banner.err {
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.35);
  color: #f87171;
}
.wg-tabs {
  display: flex;
  gap: 0.5rem;
  border-bottom: 1px solid var(--line, rgba(148, 163, 184, 0.2));
  margin-bottom: 1rem;
}
.tab-btn {
  padding: 0.65rem 1.2rem;
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  color: var(--muted, #94a3b8);
  font-weight: 600;
  font-size: 0.95rem;
  cursor: pointer;
}
.tab-btn.active {
  color: var(--accent, #7dd3fc);
  border-bottom-color: var(--accent, #7dd3fc);
}
.wg-full-card {
  width: 100%;
  box-sizing: border-box;
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.18));
  border-radius: 14px;
  padding: 1.25rem;
}
.wg-full-card h2 {
  margin: 0 0 1rem;
  font-size: 1.15rem;
  color: var(--ink, #f8fafc);
}
.toolbar-row {
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
  margin-bottom: 1rem;
}

.wg-input,
.wg-select,
.wg-textarea {
  width: 100%;
  box-sizing: border-box;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  color: var(--ink, #f8fafc);
  border-radius: 8px;
  padding: 0.6rem 0.75rem;
  font-size: 0.9rem;
}
.search-box {
  flex: 1;
  min-width: 240px;
}
.status-box {
  width: 190px;
}
.table-wrap {
  width: 100%;
  overflow-x: auto;
}
.wg-table {
  width: 100%;
  border-collapse: collapse;
  text-align: start;
}
.wg-table th,
.wg-table td {
  padding: 0.75rem 0.85rem;
  border-bottom: 1px solid var(--line, rgba(148, 163, 184, 0.15));
  font-size: 0.9rem;
}
.wg-table th {
  color: var(--muted, #94a3b8);
  font-weight: 600;
}
.row-selected {
  background: rgba(125, 211, 252, 0.06);
}
.handle-pill {
  padding: 0.18rem 0.55rem;
  border-radius: 999px;
  background: rgba(125, 211, 252, 0.15);
  color: var(--accent, #7dd3fc);
  font-size: 0.82rem;
}
.desc-cell {
  max-width: 320px;
  color: var(--muted, #94a3b8);
}
.status-badge {
  padding: 0.2rem 0.6rem;
  border-radius: 999px;
  font-size: 0.78rem;
  font-weight: 600;
}
.status-badge.active {
  background: rgba(16, 185, 129, 0.16);
  color: #34d399;
}
.status-badge.inactive {
  background: rgba(248, 113, 113, 0.16);
  color: #f87171;
}
.action-group {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}
.act-btn {
  padding: 0.35rem 0.65rem;
  border-radius: 6px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  background: var(--panel, #0f172a);
  color: var(--ink, #e2e8f0);
  font-size: 0.8rem;
  cursor: pointer;
}

.act-btn.edit:hover {
  border-color: var(--accent, #7dd3fc);
  color: var(--accent, #7dd3fc);
}
.act-btn.toggle:hover {
  border-color: #fbbf24;
  color: #fbbf24;
}
.act-btn.danger:hover {
  border-color: #f87171;
  color: #f87171;
}
.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 1rem;
  margin-bottom: 1rem;
}
@media (max-width: 768px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
}
.field-group {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin-bottom: 1rem;
}
.field-group label {
  font-size: 0.85rem;
  color: var(--muted, #94a3b8);
}
.checkbox-row {
  margin-bottom: 1.25rem;
}
.chk-label {
  display: inline-flex;
  align-items: center;
  gap: 0.55rem;
  cursor: pointer;
  color: var(--ink, #f8fafc);
  font-weight: 500;
}
.form-actions {
  display: flex;
  gap: 0.75rem;
  flex-wrap: wrap;
}
.btn-primary {
  background: var(--accent, #7dd3fc);
  color: #0b1120;
  border: none;
  border-radius: 8px;
  padding: 0.65rem 1.25rem;
  font-weight: 700;
  cursor: pointer;
}
.btn-primary:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.btn-outline {
  background: transparent;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.3));
  color: var(--ink, #f8fafc);
  border-radius: 8px;
  padding: 0.6rem 1.1rem;
  cursor: pointer;
}
.members-drawer {
  margin-top: 1.25rem;
  padding-top: 1.25rem;
  border-top: 1px solid var(--line, rgba(148, 163, 184, 0.2));
}
.drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 0.85rem;
}

.drawer-head h3 {
  margin: 0;
  font-size: 1rem;
}
.add-member-row {
  display: flex;
  gap: 0.65rem;
  flex-wrap: wrap;
  margin-bottom: 0.85rem;
}
.user-picker-wrap {
  position: relative;
  flex: 1;
  min-width: 240px;
}
.clear-btn {
  position: absolute;
  inset-inline-end: 0.5rem;
  top: 50%;
  transform: translateY(-50%);
  background: transparent;
  border: none;
  color: var(--muted, #94a3b8);
  font-size: 1.1rem;
  cursor: pointer;
}
.fuzzy-dropdown {
  position: absolute;
  z-index: 30;
  left: 0;
  right: 0;
  max-height: 220px;
  overflow-y: auto;
  margin: 0.3rem 0 0;
  padding: 0.3rem;
  list-style: none;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.3));
  border-radius: 10px;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.45);
}
.fuzzy-dropdown li {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.5rem 0.65rem;
  border-radius: 7px;
  cursor: pointer;
  color: var(--ink, #f1f5f9);
  font-size: 0.88rem;
}
.fuzzy-dropdown li:hover,
.fuzzy-dropdown li.selected {
  background: rgba(125, 211, 252, 0.16);
}
.item-handle {
  color: var(--accent, #7dd3fc);
  font-size: 0.82rem;
}
.empty-opt {
  color: var(--muted, #94a3b8);
  cursor: default !important;
}
.add-member-row .role-sel {
  max-width: 160px;
}
.members-filter-bar {
  display: flex;
  gap: 0.65rem;
  flex-wrap: wrap;
  margin-bottom: 0.85rem;
}
.member-search-input {
  flex: 1;
  min-width: 220px;
}
.role-filter-sel {
  max-width: 170px;
}
.members-list {

  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.member-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0.55rem 0.75rem;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.18));
  border-radius: 8px;
}
.member-actions {
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
.role-tag {
  text-transform: capitalize;
  font-size: 0.78rem;
  padding: 0.15rem 0.55rem;
  border-radius: 999px;
  background: rgba(125, 211, 252, 0.15);
  color: var(--accent, #7dd3fc);
}
.muted {
  color: var(--muted, #94a3b8);
}
.empty-state {
  padding: 2rem 1rem;
  text-align: center;
  color: var(--muted, #94a3b8);
}
.pagination-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 1rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--line, rgba(148, 163, 184, 0.18));
}
.page-info {
  font-size: 0.84rem;
  color: var(--muted, #94a3b8);
}
.page-btns {
  display: flex;
  gap: 0.5rem;
}
.btn-page {
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  color: var(--ink, #f8fafc);
  border-radius: 6px;
  padding: 0.35rem 0.75rem;
  cursor: pointer;
}
.btn-page:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
