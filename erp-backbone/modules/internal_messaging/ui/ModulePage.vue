<template>
  <section class="im-shell" :dir="isRtl ? 'rtl' : 'ltr'">
    <header class="im-head">
      <div>
        <h1>{{ t('Internal Messaging') }}</h1>
        <p class="im-sub">
          {{ t('Multi-recipient direct & group messaging with private attachments, bulk selection actions & multi-mentions') }}
        </p>
      </div>
      <div class="head-actions">
        <button
          v-if="(counts.unread || 0) > 0"
          type="button"
          class="btn-outline"
          @click="markAllRead"
        >
          {{ t('Mark All Read') }}
        </button>
        <button type="button" class="btn-outline" @click="loadData" :disabled="loading">
          {{ t('Refresh') }}
        </button>
      </div>
    </header>

    <!-- Primary Tabs -->

    <div class="im-tabs" role="tablist">
      <button
        type="button"
        role="tab"
        :class="['im-tab', { active: activeTab === 'feed' }]"
        @click="activeTab = 'feed'"
      >
        {{ t('Messages Feed') }}
        <span class="tab-badge">{{ counts.all ?? messages.length }}</span>
        <span v-if="counts.unread" class="tab-badge unread">{{ counts.unread }} {{ t('Unread') }}</span>
      </button>
      <button
        type="button"
        role="tab"
        :class="['im-tab', { active: activeTab === 'compose' }]"
        @click="activeTab = 'compose'"
      >
        ✍️ {{ t('Compose Message') }}
      </button>
    </div>

    <div v-if="banner.text" :class="['im-banner', banner.type]">
      {{ banner.text }}
    </div>

    <!-- TAB 1: MESSAGES FEED -->
    <div v-if="activeTab === 'feed'" class="im-layout-with-bulk">
      <div class="im-card full-card">
        <div class="feed-toolbar">
          <div class="filter-pills">
            <label class="select-all-wrap" :title="t('Select all messages on this page')">
              <input
                type="checkbox"
                :checked="allPageSelected"
                @change="toggleSelectAllPage"
              />
              <span>{{ t('Select All') }}</span>
            </label>

            <button
              v-for="f in filterOptions"
              :key="f.key"
              type="button"
              :class="['filter-pill', { active: feedFilter === f.key }]"
              @click="selectFilter(f.key)"
            >
              {{ f.label }}
              <span class="pill-cnt">{{ f.count }}</span>
            </button>
          </div>

          <div class="feed-controls">
            <input
              v-model="feedSearch"
              type="text"
              class="im-input-sm"
              :placeholder="t('Fuzzy search messages, @handles...')"
              @input="onSearchChange"
            />
            <select v-model.number="pageSize" class="im-select-sm" @change="changePage(1)">
              <option :value="8">8 / {{ t('page') }}</option>
              <option :value="15">15 / {{ t('page') }}</option>
              <option :value="30">30 / {{ t('page') }}</option>
            </select>
          </div>
        </div>

        <div v-if="loading && !messages.length" class="empty-state">
          {{ t('Loading messages...') }}
        </div>


        <div v-else-if="!messages.length" class="empty-state">
          {{ t('No internal messages match the current filter.') }}
        </div>

        <div v-else class="msg-list">
          <article
            v-for="m in messages"
            :key="m.id"
            :class="[
              'msg-bubble',
              {
                'is-selected': selectedIds.includes(m.id),
                'is-unread': !m.is_read && m.sender?.username !== currentUsername,
                'is-important': m.priority === 'important',
                'is-urgent': m.priority === 'urgent',
              }
            ]"
          >
            <div class="msg-meta">
              <div class="msg-actors">
                <input
                  type="checkbox"
                  class="msg-chk"
                  :checked="selectedIds.includes(m.id)"
                  @change="toggleSelectOne(m.id)"
                />
                <strong class="sender-name">{{ m.sender?.display_name || m.sender?.username }}</strong>
                <span class="handle-muted">@{{ m.sender?.username }}</span>

                <span v-if="m.group_handle" class="target-badge group">
                  → @{{ m.group_handle }} ({{ m.group_name }})
                </span>
                <template v-else-if="m.recipients && m.recipients.length">
                  <span
                    v-for="rc in m.recipients"
                    :key="rc?.username"
                    class="target-badge direct"
                  >→ @{{ rc?.username }}</span>
                </template>
                <span v-else-if="m.recipient" class="target-badge direct">
                  → @{{ m.recipient.username }}
                </span>

                <span v-if="m.priority === 'important'" class="prio-badge important">
                  ⭐ {{ t('Important') }}
                </span>
                <span v-else-if="m.priority === 'urgent'" class="prio-badge urgent">
                  🚨 {{ t('Urgent') }}
                </span>

                <span v-if="m.edited_at" class="edited-tag">
                  ({{ t('Edited') }})
                </span>
              </div>

              <div class="msg-meta-right">
                <span
                  :class="['read-chip', m.is_read ? 'read' : 'unread']"
                  :title="readTooltip(m)"
                >
                  {{ m.is_read ? ('✓✓ ' + t('Read')) : ('✓ ' + t('Unread')) }}
                </span>
                <time class="msg-time">{{ formatTime(m.created_at) }}</time>
              </div>
            </div>

            <!-- Inline Edit Mode -->
            <div v-if="editingId === m.id" class="edit-box">
              <div class="edit-row">
                <label class="field-lbl-inline">{{ t('Priority:') }}</label>
                <select v-model="editPriority" class="im-select-sm">
                  <option value="normal">{{ t('Normal') }}</option>
                  <option value="important">{{ t('Important') }}</option>
                  <option value="urgent">{{ t('Urgent') }}</option>
                </select>
              </div>
              <RichTextEditor
                v-model="editBody"
                v-model:modelHtml="editHtml"
                v-model:attachments="editAttachments"
                preset="medium"
                :minHeight="100"
              />
              <div class="edit-actions">
                <button type="button" class="btn-primary-sm" @click="saveEdit(m.id)">
                  {{ t('Save Changes') }}
                </button>
                <button type="button" class="btn-page" @click="cancelEdit">
                  {{ t('Cancel') }}
                </button>
              </div>
            </div>


            <!-- Normal Message Content -->
            <template v-else>
              <div
                v-if="m.body_html"
                class="msg-body rich-render"
                v-html="formatRichBody(m.body_html)"
              ></div>
              <p v-else class="msg-body" v-html="highlightMentions(m.body)"></p>

              <!-- Protected Attachments -->
              <div v-if="m.attachments && m.attachments.length" class="msg-att-grid">
                <div v-for="(att, i) in m.attachments" :key="att.url + '-' + i" class="msg-att-card">
                  <template v-if="att.is_image">
                    <ProtectedAttachmentImage
                      :src="att.url"
                      :alt="att.name"
                      imgClass="msg-att-img"
                      @click="openProtectedFile(att.url, att.name, true)"
                    />
                    <button
                      type="button"
                      class="att-open-btn"
                      @click="openProtectedFile(att.url, att.name, true)"
                    >🔍 {{ att.name }}</button>
                  </template>
                  <button
                    v-else
                    type="button"
                    class="att-doc-btn"
                    @click="openProtectedFile(att.url, att.name, false)"
                  >🔒 📎 {{ att.name }}</button>
                </div>
              </div>

              <!-- Read receipt details for sender -->
              <div v-if="m.sender?.username === currentUsername && m.read_by && m.read_by.length" class="receipts-line">
                {{ t('Read by:') }}
                <span v-for="r in m.read_by" :key="r.user?.username" class="receipt-user">
                  @{{ r.user?.username }} ({{ formatShortTime(r.read_at) }})
                </span>
              </div>

              <!-- Card Actions -->
              <div class="msg-actions">
                <button
                  v-if="!m.is_read && m.sender?.username !== currentUsername"
                  type="button"
                  class="btn-action"
                  @click="markAsRead(m.id)"
                >
                  ✓ {{ t('Mark as Read') }}
                </button>
                <button
                  v-if="m.can_edit"
                  type="button"
                  class="btn-action"
                  @click="startEdit(m)"
                >
                  ✏️ {{ t('Edit') }}
                </button>
                <button
                  v-if="m.can_delete"
                  type="button"
                  class="btn-action danger"
                  @click="deleteMsg(m.id)"
                >
                  🗑️ {{ t('Delete') }}
                </button>
              </div>
            </template>
          </article>
        </div>

        <!-- Pagination Bar -->

        <div class="pagination-bar">
          <span class="page-info">
            {{
t('Page {page} of {totalPages} ({total} messages)').replace('{page}', String(pagination.page)).replace('{totalPages}', String(pagination.total_pages)).replace('{total}', String(pagination.total))
            }}
          </span>
          <div class="page-btns">
            <button
              type="button"
              class="btn-page"
              :disabled="pagination.page <= 1"
              @click="changePage(pagination.page - 1)"
            >
              {{ t('Previous') }}
            </button>
            <button
              type="button"
              class="btn-page"
              :disabled="pagination.page >= pagination.total_pages"
              @click="changePage(pagination.page + 1)"
            >
              {{ t('Next') }}
            </button>
          </div>
        </div>
      </div>

      <!-- Bulk Actions Side Menu when items are selected -->
      <aside v-if="selectedIds.length > 0" class="bulk-side-menu">
        <div class="bulk-head">
          <strong>{{ t('Bulk Actions ({count})').replace('{count}', String(selectedIds.length)) }}</strong>
          <button type="button" class="bulk-close" @click="selectedIds = []">×</button>
        </div>
        <div class="bulk-btns">
          <button type="button" class="bulk-btn read" @click="runBulk('mark_read')">
            ✓✓ {{ t('Mark All Read') }}
          </button>
          <button type="button" class="bulk-btn unread" @click="runBulk('mark_unread')">
            ✓ {{ t('Mark All Unread') }}
          </button>
          <button type="button" class="bulk-btn delete" @click="runBulk('delete')">
            🗑️ {{ t('Delete Selected') }}
          </button>
        </div>
      </aside>
    </div>

    <!-- TAB 2: COMPOSE MESSAGE -->

    <div v-else class="im-card compose-card">
      <h2>{{ t('New Internal Message') }}</h2>

      <div class="compose-top-row">
        <div class="mode-switch">
          <button
            type="button"
            :class="['mode-btn', { active: targetMode === 'user' }]"
            @click="switchMode('user')"
          >
            {{ t('Direct (@User / Multiple)') }}
          </button>
          <button
            type="button"
            :class="['mode-btn', { active: targetMode === 'group' }]"
            @click="switchMode('group')"
          >
            {{ t('Group (@Group)') }}
          </button>
        </div>

        <div class="priority-box">
          <label class="field-lbl">{{ t('Message Priority') }}</label>
          <select v-model="priority" class="im-select-sm full-w">
            <option value="normal">{{ t('Normal') }}</option>
            <option value="important">{{ t('Important') }}</option>
            <option value="urgent">{{ t('Urgent') }}</option>
          </select>
        </div>
      </div>

      <!-- Fuzzy Searchable Picker (Supports Multiple Recipients in Direct mode!) -->
      <div ref="pickerBoxRef" class="picker-box">
        <label class="field-lbl">
          {{
            targetMode === 'user'
              ? t('Search & add one or more recipients (multi-select)')
              : t('Search & add one or more groups')
          }}
        </label>
        <div class="picker-input-wrap">
          <input
            v-model="targetQuery"
            type="text"
            class="im-input"
            :placeholder="
              targetMode === 'user'
                ? t('Fuzzy search by name or @username to add...')
                : t('Fuzzy search by group name or @handle...')
            "
            @focus="dropdownOpen = true"
            @input="dropdownOpen = true"
          />
          <button
            v-if="dropdownOpen"
            type="button"
            class="done-dd-btn"
            @click="dropdownOpen = false"
            :title="t('Close dropdown')"
          >✓</button>
          <button
            v-if="selectedUserIds.length || selectedGroupIds.length || targetQuery"
            type="button"
            class="clear-btn"
            @click="clearSelection"
            title="Clear"
          >×</button>
        </div>

        <!-- Selected Recipients Chips -->

        <div v-if="targetMode === 'user' && selectedUsersList.length" class="chips-wrap">
          <span v-for="u in selectedUsersList" :key="u.id" class="selected-pill">
            <span>{{ u.display_name }} (@{{ u.username }})</span>
            <button type="button" @click="removeSelectedUser(u.id)">×</button>
          </span>
        </div>
        <div v-else-if="targetMode === 'group' && selectedGroupsList.length" class="chips-wrap">
          <span v-for="g in selectedGroupsList" :key="g.id" class="selected-pill">
            <span>{{ g.name }} (@{{ g.handle }})</span>
            <button type="button" @click="removeSelectedGroup(g.id)">×</button>
          </span>
        </div>

        <ul v-if="dropdownOpen" class="fuzzy-dropdown">
          <template v-if="targetMode === 'user'">
            <li
              v-for="u in filteredUsers.slice(0, 25)"
              :key="u.id"
              :class="{ selected: selectedUserIds.includes(u.id) }"
              @mousedown.prevent="toggleSelectUser(u)"
            >
              <span class="item-main">
                {{ selectedUserIds.includes(u.id) ? '✓ ' : '+ ' }}{{ u.display_name }}
              </span>
              <span class="item-handle">@{{ u.username }}</span>
            </li>
            <li v-if="!filteredUsers.length" class="empty-opt">
              {{ t('No matching users found') }}
            </li>
          </template>
          <template v-else>
            <li
              v-for="g in filteredGroups.slice(0, 25)"
              :key="g.id"
              :class="{ selected: selectedGroupIds.includes(g.id) }"
              @mousedown.prevent="toggleSelectGroup(g)"
            >
              <span class="item-main">{{ selectedGroupIds.includes(g.id) ? '✓ ' : '+ ' }}{{ g.name }}</span>
              <span class="item-handle">@{{ g.handle }}</span>
            </li>
            <li v-if="!filteredGroups.length" class="empty-opt">
              {{ t('No matching groups found') }}
            </li>
          </template>
        </ul>
      </div>

      <!-- Reusable WYSIWYG RichTextEditor -->
      <div class="editor-wrap">
        <RichTextEditor
          v-model="bodyText"
          v-model:modelHtml="bodyHtml"
          v-model:attachments="attachments"
          preset="advanced"
          :minHeight="150"
          :mentions="quickMentionHandles"
          :placeholder="t('Write your message... you can @mention multiple users at once')"
        />
        <div class="upload-limit-note">
          {{
t('Permission-protected private attachments — Max upload size: {maxMb} MB').replace('{maxMb}', String(maxUploadMb))
          }}
        </div>
      </div>


      <div class="compose-footer">
        <button
          type="button"
          class="btn-primary"
          @click="requestSendConfirmation"
          :disabled="sending || !bodyText.trim() || !hasTargetSelected"
        >
          {{ sending ? t('Sending...') : t('Send Internal Message') }}
        </button>
      </div>
    </div>

    <div v-if="showConfirmModal" class="im-confirm-backdrop" @click.self="showConfirmModal = false">
      <div class="im-confirm-card">
        <h3>{{ t('Confirm Internal Message') }}</h3>
        <p class="im-confirm-line">
          <strong>{{ t('Recipients / Groups:') }}</strong>
          {{ targetSummaryText }}
        </p>
        <p class="im-confirm-line">
          <strong>{{ t('Priority:') }}</strong>
          {{ priority }}
        </p>
        <div class="im-confirm-actions">
          <button type="button" class="btn-secondary" @click="showConfirmModal = false">
            {{ t('Cancel') }}
          </button>
          <button type="button" class="btn-primary" :disabled="sending" @click="confirmAndSendMessage">
            {{ sending ? t('Sending...') : t('Confirm & Send') }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../../../frontend/src/api'
import { isRtl, t } from '../../../frontend/src/i18n'
import RichTextEditor, { type EditorAttachment } from '../../../frontend/src/RichTextEditor.vue'
import ProtectedAttachmentImage from '../../../frontend/src/ProtectedAttachmentImage.vue'

interface UserBrief {
  id: number
  username: string
  display_name: string
}

interface GroupBrief {
  id: number
  name: string
  handle: string
}

interface ReadReceiptItem {
  user: UserBrief | null
  read_at: string
}

interface MsgItem {
  id: number
  group_id: number | null
  group_name: string | null
  group_handle: string | null
  sender: UserBrief | null
  recipient: UserBrief | null
  recipients: UserBrief[]
  priority: 'normal' | 'important' | 'urgent'
  body: string
  body_html: string
  attachments: EditorAttachment[]
  is_read: boolean
  read_by: ReadReceiptItem[]
  can_edit: boolean
  can_delete: boolean
  edited_at: string | null
  created_at: string
}



const currentUsername = ref('')
const maxUploadMb = ref(10)

const activeTab = ref<'feed' | 'compose'>('feed')
const loading = ref(false)
const sending = ref(false)
const banner = ref<{ type: 'ok' | 'err'; text: string }>({ type: 'ok', text: '' })

const users = ref<UserBrief[]>([])
const groups = ref<GroupBrief[]>([])
const messages = ref<MsgItem[]>([])
const selectedIds = ref<number[]>([])

const counts = ref<{ all: number; unread: number; important: number; sent: number; attachments: number }>({
  all: 0, unread: 0, important: 0, sent: 0, attachments: 0,
})
const pagination = ref<{ page: number; page_size: number; total: number; total_pages: number }>({
  page: 1, page_size: 12, total: 0, total_pages: 1,
})

const feedFilter = ref<'all' | 'unread' | 'important' | 'sent' | 'attachments'>('all')
const feedSearch = ref('')
const pageSize = ref(12)

const targetMode = ref<'user' | 'group'>('user')
const targetQuery = ref('')
const dropdownOpen = ref(false)
const pickerBoxRef = ref<HTMLElement | null>(null)
const selectedUserIds = ref<number[]>([])
const selectedGroupIds = ref<number[]>([])
const priority = ref<'normal' | 'important' | 'urgent'>('normal')
const bodyText = ref('')
const bodyHtml = ref('')
const attachments = ref<EditorAttachment[]>([])

const editingId = ref<number | null>(null)
const editBody = ref('')
const editHtml = ref('')
const editPriority = ref<'normal' | 'important' | 'urgent'>('normal')
const editAttachments = ref<EditorAttachment[]>([])

const filterOptions = computed(() => [
  { key: 'all' as const, label: t('All'), count: counts.value.all ?? messages.value.length },
  { key: 'unread' as const, label: t('Unread'), count: counts.value.unread ?? 0 },
  { key: 'important' as const, label: t('Important'), count: counts.value.important ?? 0 },
  { key: 'sent' as const, label: t('Sent'), count: counts.value.sent ?? 0 },
  { key: 'attachments' as const, label: t('Attachments'), count: counts.value.attachments ?? 0 },
])

const allPageSelected = computed(() => {
  if (!messages.value.length) return false
  return messages.value.every(m => selectedIds.value.includes(m.id))
})

function toggleSelectAllPage() {
  if (allPageSelected.value) {
    const pageSet = new Set(messages.value.map(m => m.id))
    selectedIds.value = selectedIds.value.filter(id => !pageSet.has(id))
  } else {
    const merged = new Set(selectedIds.value)
    for (const m of messages.value) merged.add(m.id)
    selectedIds.value = Array.from(merged)
  }
}

function toggleSelectOne(id: number) {
  if (selectedIds.value.includes(id)) {
    selectedIds.value = selectedIds.value.filter(x => x !== id)
  } else {
    selectedIds.value = [...selectedIds.value, id]
  }
}

function fuzzyMatch(needle: string, haystack: string): boolean {
  const q = needle.trim().toLowerCase().replace(/^@/, '')
  if (!q) return true
  const h = (haystack || '').toLowerCase()
  if (h.includes(q)) return true
  let qi = 0
  for (let i = 0; i < h.length && qi < q.length; i++) {
    if (h[i] === q[qi]) qi++
  }
  return qi === q.length
}

const filteredUsers = computed(() =>
  users.value.filter(u => fuzzyMatch(targetQuery.value, `${u.display_name} ${u.username}`))
)

const filteredGroups = computed(() =>
  groups.value.filter(g => fuzzyMatch(targetQuery.value, `${g.name} ${g.handle}`))
)

const selectedUsersList = computed(() =>
  users.value.filter(u => selectedUserIds.value.includes(u.id))
)

const selectedGroupsList = computed(() =>
  groups.value.filter(g => selectedGroupIds.value.includes(g.id))
)

const quickMentionHandles = computed(() => {
  if (targetMode.value === 'group') {
    return filteredGroups.value.slice(0, 10).map(g => g.handle)
  }
  return filteredUsers.value.slice(0, 10).map(u => u.username)
})

function switchMode(mode: 'user' | 'group') {
  targetMode.value = mode
  targetQuery.value = ''
  selectedUserIds.value = []
  selectedGroupIds.value = []
  dropdownOpen.value = false
}

function toggleSelectUser(u: UserBrief) {
  if (selectedUserIds.value.includes(u.id)) {
    selectedUserIds.value = selectedUserIds.value.filter(id => id !== u.id)
  } else {
    selectedUserIds.value = [...selectedUserIds.value, u.id]
  }
  targetQuery.value = ''
}

function removeSelectedUser(id: number) {
  selectedUserIds.value = selectedUserIds.value.filter(x => x !== id)
}

function toggleSelectGroup(g: GroupBrief) {
  if (selectedGroupIds.value.includes(g.id)) {
    selectedGroupIds.value = selectedGroupIds.value.filter(id => id !== g.id)
  } else {
    selectedGroupIds.value = [...selectedGroupIds.value, g.id]
  }
  targetQuery.value = ''
}

function removeSelectedGroup(id: number) {
  selectedGroupIds.value = selectedGroupIds.value.filter(x => x !== id)
}

function clearSelection() {
  selectedUserIds.value = []
  selectedGroupIds.value = []
  targetQuery.value = ''
}




function onOutsideClick(ev: MouseEvent) {
  const target = ev.target as Node | null
  if (dropdownOpen.value && pickerBoxRef.value && target && !pickerBoxRef.value.contains(target)) {
    dropdownOpen.value = false
  }
}

function onEscapeKey(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    dropdownOpen.value = false
  }
}

function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function highlightMentions(text: string): string {
  return escapeHtml(text).replace(/@([A-Za-z0-9_.-]+)/g, '<span class="inline-mention">@$1</span>')
}

function formatRichBody(raw: string): string {
  return raw.replace(/(^|[\s>])@([A-Za-z0-9_.-]+)/g, '$1<span class="inline-mention">@$2</span>')
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString()
  } catch {
    return iso
  }
}

function formatShortTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  } catch {
    return iso
  }
}

function readTooltip(m: MsgItem): string {
  if (!m.read_by || !m.read_by.length) {
    return t('Not read yet')
  }
  return m.read_by.map(r => `@${r.user?.username} (${formatTime(r.read_at)})`).join(', ')
}

async function openProtectedFile(url: string, filename: string, isImage: boolean) {
  try {
    const path = url.startsWith('/api/') ? url : '/api' + url
    const res = await fetch(path, { method: 'GET', credentials: 'same-origin' })
    if (!res.ok) {
      banner.value = {
        type: 'err',
        text: t('Access denied or file not found.'),
      }
      return
    }
    const blob = await res.blob()
    const objUrl = URL.createObjectURL(blob)
    if (isImage) {
      window.open(objUrl, '_blank', 'noopener,noreferrer')
    } else {
      const a = document.createElement('a')
      a.href = objUrl
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
    }
    setTimeout(() => URL.revokeObjectURL(objUrl), 60000)
  } catch {
    banner.value = { type: 'err', text: t('Could not open attachment.') }
  }
}

function selectFilter(f: 'all' | 'unread' | 'important' | 'sent' | 'attachments') {
  feedFilter.value = f
  pagination.value.page = 1
  loadData()
}

function onSearchChange() {
  pagination.value.page = 1
  loadData()
}

function changePage(p: number) {
  pagination.value.page = Math.max(1, Math.min(pagination.value.total_pages || 1, p))
  loadData()
}


async function loadData() {
  loading.value = true
  banner.value = { type: 'ok', text: '' }
  try {
    if (!currentUsername.value) {
      try {
        const sess = await api<{ username?: string }>('/session')
        if (sess?.username) currentUsername.value = sess.username
      } catch {
        // ignore
      }
    }
    const params = new URLSearchParams({
      filter: feedFilter.value,
      q: feedSearch.value.trim(),
      page: String(pagination.value.page || 1),
      page_size: String(pageSize.value || 12),
    })
    const res = await api<{
      users: UserBrief[]
      groups: GroupBrief[]
      messages: MsgItem[]
      counts: typeof counts.value
      pagination: typeof pagination.value
      max_upload_mb?: number
    }>(`/internal-messaging?${params.toString()}`)
    users.value = res.users || []
    groups.value = res.groups || []
    messages.value = res.messages || []
    if (res.counts) counts.value = res.counts
    if (res.pagination) pagination.value = res.pagination
    if (typeof res.max_upload_mb === 'number') maxUploadMb.value = res.max_upload_mb
  } catch {
    banner.value = { type: 'err', text: t('Could not load internal messages.') }
  } finally {
    loading.value = false
  }
}

const showConfirmModal = ref(false)

const hasTargetSelected = computed(() =>
  targetMode.value === 'user' ? selectedUserIds.value.length > 0 : selectedGroupIds.value.length > 0
)

const targetSummaryText = computed(() => {
  if (targetMode.value === 'user') {
    return selectedUsersList.value.map((u) => `${u.display_name} (@${u.username})`).join(', ')
  }
  return selectedGroupsList.value.map((g) => `${g.name} (@${g.handle})`).join(', ')
})

function requestSendConfirmation() {
  if (!hasTargetSelected.value || !bodyText.value.trim() || sending.value) return
  showConfirmModal.value = true
}

async function confirmAndSendMessage() {
  showConfirmModal.value = false
  await sendMessage()
}

async function sendMessage() {
  if (!bodyText.value.trim()) return
  sending.value = true
  banner.value = { type: 'ok', text: '' }
  try {
    await api('/internal-messaging', 'POST', {
      recipient_ids: targetMode.value === 'user' ? selectedUserIds.value : [],
      recipient_id: targetMode.value === 'user' && selectedUserIds.value.length ? selectedUserIds.value[0] : null,
      group_ids: targetMode.value === 'group' ? selectedGroupIds.value : [],
      group_id: targetMode.value === 'group' && selectedGroupIds.value.length ? selectedGroupIds.value[0] : null,
      priority: priority.value,
      body: bodyText.value.trim(),
      body_html: bodyHtml.value,
      attachments: attachments.value,
    })
    bodyText.value = ''
    bodyHtml.value = ''
    attachments.value = []
    priority.value = 'normal'
    activeTab.value = 'feed'
    banner.value = {
      type: 'ok',
      text: t('Message sent & notified recipients/mentions in-app.'),
    }
    await loadData()
  } catch {
    banner.value = { type: 'err', text: t('Failed to send internal message.') }
  } finally {
    sending.value = false
  }
}


async function runBulk(action: 'mark_read' | 'mark_unread' | 'delete') {
  if (!selectedIds.value.length) return
  try {
    const res = await api<{ affected: number; skipped: number }>('/internal-messaging/bulk', 'POST', {
      action,
      ids: selectedIds.value,
    })
    selectedIds.value = []
    banner.value = {
      type: 'ok',
      text: t('Bulk action applied to {affected} message(s).').replace('{affected}', String(res.affected)),
    }
    await loadData()
  } catch {
    banner.value = { type: 'err', text: t('Bulk action failed.') }
  }
}

async function markAsRead(msgId: number) {
  try {
    await api(`/internal-messaging/${msgId}/read`, 'POST', {})
    await loadData()
  } catch {
    // ignore
  }
}

async function markAllRead() {
  try {
    await api('/internal-messaging/read-all', 'POST', {})
    await loadData()
  } catch {
    // ignore
  }
}

function startEdit(m: MsgItem) {
  editingId.value = m.id
  editBody.value = m.body
  editHtml.value = m.body_html || m.body
  editPriority.value = m.priority || 'normal'
  editAttachments.value = [...(m.attachments || [])]
}

function cancelEdit() {
  editingId.value = null
  editBody.value = ''
  editHtml.value = ''
  editAttachments.value = []
}

async function saveEdit(msgId: number) {
  if (!editBody.value.trim()) return
  try {
    await api(`/internal-messaging/${msgId}`, 'PATCH', {
      body: editBody.value.trim(),
      body_html: editHtml.value,
      priority: editPriority.value,
      attachments: editAttachments.value,
    })
    cancelEdit()
    banner.value = { type: 'ok', text: t('Message updated.') }
    await loadData()
  } catch {
    banner.value = { type: 'err', text: t('Could not update message.') }
  }
}


async function deleteMsg(msgId: number) {
  try {
    await api(`/internal-messaging/${msgId}`, 'DELETE')
    selectedIds.value = selectedIds.value.filter(id => id !== msgId)
    banner.value = { type: 'ok', text: t('Message deleted.') }
    await loadData()
  } catch {
    banner.value = { type: 'err', text: t('Could not delete message.') }
  }
}

onMounted(() => {
  loadData()
  document.addEventListener('click', onOutsideClick)
  document.addEventListener('keydown', onEscapeKey)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', onOutsideClick)
  document.removeEventListener('keydown', onEscapeKey)
})
</script>

<style scoped>
.im-shell {
  width: 100%;
  padding: 1.25rem 1.5rem;
  color: var(--ink, #e2e8f0);
}
.im-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 1rem;
  margin-bottom: 1rem;
}
.head-actions {
  display: flex;
  gap: 0.5rem;
}
.im-head h1 {
  margin: 0 0 0.25rem;
  font-size: 1.65rem;
  color: var(--ink, #f8fafc);
}
.im-sub {
  margin: 0;
  color: var(--muted, #94a3b8);
  font-size: 0.9rem;
}
.im-tabs {
  display: flex;
  gap: 0.5rem;
  margin-bottom: 1rem;
  border-bottom: 1px solid var(--line, rgba(148, 163, 184, 0.2));
  padding-bottom: 0.6rem;
}
.im-tab {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.55rem 1rem;
  border-radius: 9px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  background: var(--panel, #0f172a);
  color: var(--ink, #cbd5e1);
  font-weight: 600;
  cursor: pointer;
}

.im-tab.active {
  background: var(--accent, #7dd3fc);
  color: #0b1120;
  border-color: var(--accent, #7dd3fc);
}
.tab-badge {
  background: rgba(148, 163, 184, 0.22);
  color: inherit;
  padding: 0.1rem 0.45rem;
  border-radius: 999px;
  font-size: 0.75rem;
}
.tab-badge.unread {
  background: #f59e0b;
  color: #0b1120;
  font-weight: 700;
}
.im-banner {
  padding: 0.75rem 1rem;
  border-radius: 10px;
  margin-bottom: 1rem;
  font-size: 0.9rem;
}
.im-banner.ok {
  background: rgba(16, 185, 129, 0.14);
  border: 1px solid rgba(16, 185, 129, 0.35);
  color: #34d399;
}
.im-banner.err {
  background: rgba(239, 68, 68, 0.14);
  border: 1px solid rgba(239, 68, 68, 0.35);
  color: #f87171;
}
.im-layout-with-bulk {
  display: flex;
  gap: 1rem;
  align-items: flex-start;
}
@media (max-width: 960px) {
  .im-layout-with-bulk {
    flex-direction: column;
  }
}
.im-card {
  flex: 1;
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.18));
  border-radius: 14px;
  padding: 1.25rem;
}
.bulk-side-menu {
  width: 240px;
  flex-shrink: 0;
  position: sticky;
  top: 1rem;
  background: var(--surface, #131b2e);
  border: 1px solid var(--accent, #7dd3fc);
  border-radius: 14px;
  padding: 1rem;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.35);
}
@media (max-width: 960px) {
  .bulk-side-menu {
    width: 100%;
    position: static;
  }
}

.bulk-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 0.75rem;
  font-size: 0.88rem;
  color: var(--accent, #7dd3fc);
}
.bulk-close {
  background: none;
  border: none;
  color: var(--muted, #94a3b8);
  font-size: 1.15rem;
  cursor: pointer;
}
.bulk-btns {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}
.bulk-btn {
  width: 100%;
  text-align: start;
  padding: 0.5rem 0.7rem;
  border-radius: 8px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  background: var(--panel, #0f172a);
  color: var(--ink, #f8fafc);
  font-size: 0.82rem;
  font-weight: 600;
  cursor: pointer;
}
.bulk-btn.read:hover {
  border-color: #34d399;
  color: #34d399;
}
.bulk-btn.unread:hover {
  border-color: #fbbf24;
  color: #fbbf24;
}
.bulk-btn.delete:hover {
  border-color: #f87171;
  color: #f87171;
}
.compose-card {
  width: 100%; max-width: 100%; box-sizing: border-box;
}
.compose-top-row {
  display: grid;
  grid-template-columns: 1fr 220px;
  gap: 1rem;
  align-items: end;
  margin-bottom: 0.85rem;
}
@media (max-width: 720px) {
  .compose-top-row {
    grid-template-columns: 1fr;
  }
}
.mode-switch {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.5rem;
}

.mode-btn {
  padding: 0.55rem 0.75rem;
  border-radius: 8px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  background: var(--panel, #0f172a);
  color: var(--ink, #cbd5e1);
  font-weight: 600;
  cursor: pointer;
}
.mode-btn.active {
  background: var(--accent, #7dd3fc);
  color: #0b1120;
  border-color: var(--accent, #7dd3fc);
}
.field-lbl {
  display: block;
  font-size: 0.82rem;
  color: var(--muted, #94a3b8);
  margin-bottom: 0.35rem;
}
.picker-box {
  position: relative;
  margin-bottom: 0.95rem;
}
.picker-input-wrap {
  position: relative;
}
.im-input,
.im-input-sm,
.im-select-sm {
  width: 100%;
  box-sizing: border-box;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  color: var(--ink, #f8fafc);
  border-radius: 8px;
  padding: 0.58rem 0.75rem;
  font-size: 0.9rem;
}
.done-dd-btn {
  position: absolute;
  inset-inline-end: 2.1rem;
  top: 50%;
  transform: translateY(-50%);
  background: transparent;
  border: none;
  color: var(--accent, #7dd3fc);
  font-size: 1rem;
  font-weight: 700;
  cursor: pointer;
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
.chips-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-top: 0.5rem;
}

.selected-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  padding: 0.25rem 0.6rem;
  border-radius: 999px;
  background: rgba(125, 211, 252, 0.16);
  border: 1px solid rgba(125, 211, 252, 0.35);
  color: var(--accent, #7dd3fc);
  font-size: 0.82rem;
}
.selected-pill button {
  background: none;
  border: none;
  color: inherit;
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
.editor-wrap {
  margin-bottom: 1rem;
}
.upload-limit-note {
  margin-top: 0.35rem;
  font-size: 0.76rem;
  color: var(--muted, #94a3b8);
}
.compose-footer {
  display: flex;
  justify-content: flex-end;
}
.btn-primary,
.btn-primary-sm {
  background: var(--accent, #7dd3fc);
  color: #0b1120;
  border: none;
  border-radius: 8px;
  padding: 0.65rem 1.25rem;
  font-weight: 700;
  cursor: pointer;
}
.btn-primary-sm {
  padding: 0.42rem 0.9rem;
  font-size: 0.84rem;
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
  padding: 0.5rem 0.9rem;
  cursor: pointer;
}
.feed-toolbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.filter-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem;
}
.select-all-wrap {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.32rem 0.65rem;
  border-radius: 8px;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  font-size: 0.8rem;
  cursor: pointer;
}
.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  color: var(--ink, #cbd5e1);
  border-radius: 999px;
  padding: 0.35rem 0.75rem;
  font-size: 0.82rem;
  cursor: pointer;
}
.filter-pill.active {
  border-color: var(--accent, #7dd3fc);
  background: rgba(125, 211, 252, 0.16);
  color: var(--accent, #7dd3fc);
  font-weight: 700;
}
.pill-cnt {
  font-size: 0.74rem;
  opacity: 0.85;
}
.feed-controls {
  display: flex;
  gap: 0.5rem;
  flex-wrap: wrap;
}
.im-input-sm {
  width: 240px;
}
.im-select-sm {
  width: auto;
}
.msg-list {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.msg-bubble {
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  border-radius: 12px;
  padding: 0.9rem 1.05rem;
}

.msg-bubble.is-selected {
  border-color: var(--accent, #7dd3fc);
  background: rgba(125, 211, 252, 0.06);
}
.msg-bubble.is-unread {
  border-inline-start: 4px solid #f59e0b;
}
.msg-bubble.is-important {
  border-color: rgba(251, 191, 36, 0.45);
}
.msg-bubble.is-urgent {
  border-color: rgba(248, 113, 113, 0.65);
  box-shadow: 0 0 0 1px rgba(248, 113, 113, 0.2);
}
.msg-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.msg-actors,
.msg-meta-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.45rem;
}
.msg-chk {
  cursor: pointer;
}
.sender-name {
  color: var(--ink, #f8fafc);
  font-size: 0.92rem;
}
.handle-muted,
.edited-tag,
.msg-time {
  color: var(--muted, #94a3b8);
  font-size: 0.78rem;
}
.target-badge,
.prio-badge,
.read-chip {
  padding: 0.15rem 0.55rem;
  border-radius: 999px;
  font-size: 0.75rem;
  font-weight: 600;
}
.target-badge.direct {
  background: rgba(56, 189, 248, 0.16);
  color: #38bdf8;
  border: 1px solid rgba(56, 189, 248, 0.35);
}
.target-badge.group {
  background: rgba(167, 139, 250, 0.16);
  color: #c4b5fd;
  border: 1px solid rgba(167, 139, 250, 0.35);
}
.prio-badge.important {
  background: rgba(245, 158, 11, 0.18);
  color: #fbbf24;
  border: 1px solid rgba(245, 158, 11, 0.4);
}
.prio-badge.urgent {
  background: rgba(239, 68, 68, 0.2);
  color: #f87171;
  border: 1px solid rgba(239, 68, 68, 0.45);
}
.read-chip.read {
  background: rgba(16, 185, 129, 0.15);
  color: #34d399;
}
.read-chip.unread {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}

.msg-body {
  margin: 0;
  color: var(--ink, #e2e8f0);
  line-height: 1.58;
  white-space: pre-wrap;
}
.msg-body.rich-render {
  white-space: normal;
}
:deep(.inline-mention) {
  display: inline-block;
  padding: 0.05rem 0.4rem;
  border-radius: 6px;
  background: rgba(125, 211, 252, 0.16);
  color: var(--accent, #7dd3fc);
  font-weight: 600;
}
.msg-att-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 0.65rem;
  margin-top: 0.7rem;
}
.msg-att-card {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  border-radius: 8px;
  padding: 0.45rem 0.65rem;
}
.msg-att-img {
  max-width: 240px;
  max-height: 160px;
  border-radius: 6px;
  display: block;
  cursor: pointer;
}
.att-open-btn,
.att-doc-btn {
  background: transparent;
  border: none;
  color: var(--accent, #7dd3fc);
  font-size: 0.8rem;
  cursor: pointer;
  padding: 0.1rem 0;
  text-align: start;
}
.att-open-btn:hover,
.att-doc-btn:hover {
  text-decoration: underline;
}
.receipts-line {
  margin-top: 0.5rem;
  font-size: 0.76rem;
  color: var(--muted, #94a3b8);
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
}
.receipt-user {
  color: #34d399;
}
.msg-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  margin-top: 0.65rem;
}

.btn-action {
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  color: var(--ink, #e2e8f0);
  border-radius: 6px;
  padding: 0.25rem 0.6rem;
  font-size: 0.78rem;
  cursor: pointer;
}
.btn-action:hover {
  border-color: var(--accent, #7dd3fc);
  color: var(--accent, #7dd3fc);
}
.btn-action.danger:hover {
  border-color: #f87171;
  color: #f87171;
}
.edit-box {
  margin-top: 0.5rem;
}
.edit-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.field-lbl-inline {
  font-size: 0.8rem;
  color: var(--muted, #94a3b8);
}
.edit-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.55rem;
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

/* full-width-compose-override */
.im-page,
.compose-card,
.compose-box,
.editor-wrap {
  width: 100% !important;
  max-width: 100% !important;
  box-sizing: border-box;
}
.send-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  pointer-events: none;
}


.btn-primary:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.im-confirm-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(6, 11, 22, 0.72);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 9999;
  padding: 1rem;
}
.im-confirm-card {
  width: 100%;
  max-width: 480px;
  background: #131c31;
  border: 1px solid rgba(148, 163, 184, 0.25);
  border-radius: 14px;
  padding: 1.25rem 1.5rem;
  box-shadow: 0 20px 45px rgba(0, 0, 0, 0.45);
}
.im-confirm-card h3 {
  margin: 0 0 0.75rem;
  font-size: 1.1rem;
}
.im-confirm-line {
  margin: 0.4rem 0;
  font-size: 0.92rem;
  line-height: 1.5;
  word-break: break-word;
}
.im-confirm-actions {
  display: flex;
  justify-content: flex-end;
  gap: 0.65rem;
  margin-top: 1.15rem;
}

</style>
