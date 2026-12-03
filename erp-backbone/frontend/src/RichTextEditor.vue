<template>
  <div class="rte-box" :class="['preset-' + activePreset, { 'is-disabled': disabled }]" :dir="dirMode">
    <!-- Toolbar -->
    <div class="rte-toolbar" role="toolbar" aria-label="Rich text formatting">
      <div class="rte-group">
        <button
          v-if="showFmt('bold')"
          type="button"
          class="rte-btn"
          :class="{ active: activeCmds.bold }"
          title="Bold"
          @mousedown.prevent="exec('bold')"
        >
          <strong>B</strong>
        </button>
        <button
          v-if="showFmt('italic')"
          type="button"
          class="rte-btn"
          :class="{ active: activeCmds.italic }"
          title="Italic"
          @mousedown.prevent="exec('italic')"
        >
          <em>I</em>
        </button>
        <button
          v-if="showFmt('underline')"
          type="button"
          class="rte-btn"
          :class="{ active: activeCmds.underline }"
          title="Underline"
          @mousedown.prevent="exec('underline')"
        >
          <span class="ul">U</span>
        </button>
        <button
          v-if="showFmt('mark')"
          type="button"
          class="rte-btn rte-redmark"
          :class="{ active: activeCmds.mark }"
          title="Red Highlight / Mark"
          @mousedown.prevent="toggleRedMark"
        >
          <span class="mark-pill">{{ t('Red Mark') }}</span>
        </button>
      </div>


      <div v-if="showFmt('lists') || showFmt('align') || showFmt('extra')" class="rte-group">
        <button
          v-if="showFmt('lists')"
          type="button"
          class="rte-btn"
          title="Bullet List"
          @mousedown.prevent="exec('insertUnorderedList')"
        >• {{ t('List') }}</button>
        <button
          v-if="showFmt('lists')"
          type="button"
          class="rte-btn"
          title="Numbered List"
          @mousedown.prevent="exec('insertOrderedList')"
        >1.</button>
        <button
          v-if="showFmt('align')"
          type="button"
          class="rte-btn"
          title="RTL"
          @mousedown.prevent="setDir('rtl')"
        >RTL</button>
        <button
          v-if="showFmt('align')"
          type="button"
          class="rte-btn"
          title="LTR"
          @mousedown.prevent="setDir('ltr')"
        >LTR</button>
        <button
          v-if="showFmt('extra')"
          type="button"
          class="rte-btn"
          title="Quote"
          @mousedown.prevent="insertQuote"
        >“”</button>
        <button
          v-if="showFmt('extra')"
          type="button"
          class="rte-btn"
          title="Code"
          @mousedown.prevent="insertCode"
        >&lt;/&gt;</button>
      </div>


      <div class="rte-group rte-end">
        <!-- Emoji Picker Toggle -->
        <div v-if="effectiveEmoji" ref="emojiWrapRef" class="rte-pop-wrap">
          <button
            type="button"
            class="rte-btn"
            :class="{ active: emojiOpen }"
            @mousedown.prevent="toggleEmojiPicker"
          >
            😊 {{ t('Emoji') }}
          </button>
          <div v-if="emojiOpen" class="rte-popover emoji-pop" @click.stop>
            <input
              ref="emojiSearchRef"
              v-model="emojiSearch"
              type="text"
              class="emoji-search-inp"
              :placeholder="t('Search emoji (sad, love, heart, check)...')"
            />
            <div class="emoji-grid">
              <button
                v-for="item in filteredEmojis"
                :key="item.char + item.label"
                type="button"
                class="emoji-item"
                :title="item.label"
                @click="pickEmoji(item.char)"
              >{{ item.char }}</button>
              <div v-if="!filteredEmojis.length" class="emoji-empty">
                {{ t('No matching emoji') }}
              </div>
            </div>
          </div>
        </div>

        <!-- Attachment / Image Upload -->
        <template v-if="effectiveAttachments || effectiveImages">
          <button
            type="button"
            class="rte-btn"
            :disabled="uploading"
            @click="triggerFilePicker"
          >
            📎 {{ uploading ? t('Uploading...') : t('Attach') }}
          </button>
          <input
            ref="fileInputRef"
            type="file"
            class="sr-only-input"
            :accept="fileAccept"
            multiple
            @change="onFilesSelected"
          />
        </template>

        <!-- Editor Settings Popover (Simple / Medium / Large / Advanced) -->

        <div v-if="showSettingsToggle" class="rte-pop-wrap">
          <button
            type="button"
            class="rte-btn rte-gear"
            :class="{ active: settingsOpen }"
            :title="t('Editor Settings')"
            @mousedown.prevent="settingsOpen = !settingsOpen; emojiOpen = false"
          >
            ⚙️ {{ presetLabel(activePreset) }}
          </button>
          <div v-if="settingsOpen" class="rte-popover settings-pop" @mousedown.prevent>
            <div class="pop-title">{{ t('Editor Style / Size') }}</div>
            <div class="preset-grid">
              <button
                v-for="p in ['simple', 'medium', 'large', 'advanced']"
                :key="p"
                type="button"
                class="preset-opt"
                :class="{ active: activePreset === p }"
                @click="activePreset = p as PresetType"
              >
                {{ presetLabel(p as PresetType) }}
              </button>
            </div>
            <label class="pop-chk">
              <input type="checkbox" v-model="localEmoji" />
              <span>{{ t('Enable Emoji') }}</span>
            </label>
            <label class="pop-chk">
              <input type="checkbox" v-model="localAttachments" />
              <span>{{ t('Enable Attachments & Images') }}</span>
            </label>
          </div>
        </div>
      </div>
    </div>


    <!-- Editable WYSIWYG Area -->
    <div
      ref="editorRef"
      class="rte-editor"
      contenteditable="true"
      :style="{ minHeight: minHeight + 'px' }"
      :data-placeholder="placeholder"
      @input="onEditorInput"
      @keydown="onEditorKeydown"
      @mouseup="refreshCmds; saveSelectionRange()"
      @keyup="refreshCmds; saveSelectionRange()"
     @blur="saveSelectionRange()"></div>

    <!-- Mentions chips if provided -->
    <div v-if="mentions && mentions.length" class="rte-mentions">
      <span class="rte-mentions-lbl">{{ t('Quick @:') }}</span>
      <button
        v-for="m in mentions.slice(0, 10)"
        :key="m"
        type="button"
        class="rte-mention-chip"
        @mousedown.prevent="insertMention(m)"
      >@{{ m }}</button>
    </div>

    <!-- Attachments Preview List -->
    <div v-if="attachments && attachments.length" class="rte-att-list">
      <div v-for="(att, idx) in attachments" :key="att.url + '-' + idx" class="rte-att-item">
        <ProtectedAttachmentImage v-if="att.is_image" :src="att.url" :alt="att.name" imgClass="rte-att-thumb" />
        <span v-else class="rte-att-file-icon">📄</span>
        <span class="rte-att-name">{{ att.name }}</span>
        <button type="button" class="rte-att-remove" @click="removeAttachment(idx)" title="Remove">×</button>
      </div>
    </div>
  </div>
</template>


<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api } from './api'
import { isRtl, t } from './i18n'
import ProtectedAttachmentImage from './ProtectedAttachmentImage.vue'

export type PresetType = 'simple' | 'medium' | 'large' | 'advanced'

export interface EditorAttachment {
  name: string
  url: string
  mime?: string
  size?: number
  is_image?: boolean
}

const props = withDefaults(defineProps<{
  modelValue?: string
  modelHtml?: string
  attachments?: EditorAttachment[]
  preset?: PresetType
  placeholder?: string
  minHeight?: number
  disabled?: boolean
  allowEmoji?: boolean
  allowAttachments?: boolean
  allowImages?: boolean
  showSettingsToggle?: boolean
  mentions?: string[]
  uploadUrl?: string
}>(), {
  modelValue: '',
  modelHtml: '',
  attachments: () => [],
  preset: 'medium',
  placeholder: '',
  minHeight: 110,
  disabled: false,
  allowEmoji: true,
  allowAttachments: true,
  allowImages: true,
  showSettingsToggle: true,
  mentions: () => [],
  uploadUrl: '/internal-messaging/upload',
})


const emit = defineEmits<{
  (e: 'update:modelValue', v: string): void
  (e: 'update:modelHtml', v: string): void
  (e: 'update:attachments', v: EditorAttachment[]): void
}>()


const activePreset = ref<PresetType>(props.preset)
const localEmoji = ref<boolean>(props.allowEmoji)
const localAttachments = ref<boolean>(props.allowAttachments)
const dirMode = ref<'rtl' | 'ltr'>(isRtl.value ? 'rtl' : 'ltr')
watch(isRtl, (rtl) => { setDir(rtl ? 'rtl' : 'ltr') })

const editorRef = ref<HTMLDivElement | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)
const emojiOpen = ref(false)
const settingsOpen = ref(false)
const uploading = ref(false)
const activeCmds = ref({ bold: false, italic: false, underline: false, mark: false })

const emojiList = ['👍', '✅', '🔥', '⚠️', '📌', '🚀', '💬', '🙏', '❤️', '🎉', '🛠️', '📋']

const effectiveEmoji = computed(() => {
  if (!localEmoji.value) return false
  return ['simple', 'medium', 'large', 'advanced'].includes(activePreset.value)
})
const effectiveAttachments = computed(() => {
  if (!localAttachments.value || !props.allowAttachments) return false
  return ['medium', 'large', 'advanced'].includes(activePreset.value)
})
const effectiveImages = computed(() => {
  if (!localAttachments.value || !props.allowImages) return false
  return ['simple', 'medium', 'large', 'advanced'].includes(activePreset.value)
})

const fileAccept = computed(() => {
  if (effectiveImages.value && !effectiveAttachments.value) return 'image/*'
  return 'image/*,.pdf,.txt,.csv,.xlsx,.docx'
})


function showFmt(key: 'bold' | 'italic' | 'underline' | 'mark' | 'lists' | 'align' | 'extra'): boolean {
  const p = activePreset.value
  if (key === 'bold' || key === 'italic') return p !== 'simple'
  if (key === 'underline' || key === 'mark' || key === 'lists') return p === 'medium' || p === 'large' || p === 'advanced'
  if (key === 'align') return p === 'large' || p === 'advanced'
  if (key === 'extra') return p === 'advanced' || p === 'large'
  return false
}

function presetLabel(p: PresetType): string {
  const map: Record<PresetType, string> = {
    simple: 'Simple',
    medium: 'Medium',
    large: 'Large',
    advanced: 'Advanced',
  }
  return t(map[p])
}

function setDir(d: 'rtl' | 'ltr') {
  dirMode.value = d
  if (editorRef.value) {
    editorRef.value.dir = d
  }
}

function refreshCmds() {
  try {
    activeCmds.value = {
      bold: document.queryCommandState('bold'),
      italic: document.queryCommandState('italic'),
      underline: document.queryCommandState('underline'),
      mark: activeCmds.value.mark,
    }
  } catch {
    // ignore
  }
}

function exec(cmd: string, val?: string) {
  if (!editorRef.value) return
  editorRef.value.focus()
  try {
    document.execCommand(cmd, false, val)
  } catch {
    // ignore
  }
  refreshCmds()
  onEditorInput()
}

function toggleRedMark() {
  if (!editorRef.value) return
  editorRef.value.focus()
  const sel = window.getSelection()
  if (sel && sel.rangeCount > 0 && !sel.isCollapsed) {
    const range = sel.getRangeAt(0)
    const span = document.createElement('mark')
    span.className = 'rte-red-highlight'
    span.style.backgroundColor = 'rgba(239, 68, 68, 0.24)'
    span.style.color = '#fca5a5'
    span.style.padding = '0.05rem 0.3rem'
    span.style.borderRadius = '4px'
    try {
      range.surroundContents(span)
    } catch {
      const frag = range.extractContents()
      span.appendChild(frag)
      range.insertNode(span)
    }
    sel.removeAllRanges()
    const nr = document.createRange()
    nr.setStartAfter(span)
    nr.collapse(true)
    sel.addRange(nr)
  } else {
    exec('insertHTML', '<mark class="rte-red-highlight" style="background-color:rgba(239,68,68,0.24);color:#fca5a5;padding:0.05rem 0.3rem;border-radius:4px;">!</mark>')
  }
  onEditorInput()
}


function insertQuote() {
  exec('insertHTML', '<blockquote style="border-inline-start:3px solid #7dd3fc;padding-inline-start:0.75rem;margin:0.4rem 0;color:#cbd5e1;">Quote</blockquote>')
}

function insertCode() {
  exec('insertHTML', '<code style="background:rgba(15,23,42,0.8);padding:0.1rem 0.35rem;border-radius:5px;font-family:monospace;">code</code>')
}

let savedEditorRange: Range | null = null

function saveSelectionRange() {
  const el = editorRef.value
  const sel = window.getSelection()
  if (!el || !sel || sel.rangeCount === 0) return
  const r = sel.getRangeAt(0)
  if (el.contains(r.commonAncestorContainer)) {
    savedEditorRange = r.cloneRange()
  }
}

function insertEmoji(em: string) {
  const el = editorRef.value
  if (!el) return
  el.focus()
  const sel = window.getSelection()
  if (sel) {
    sel.removeAllRanges()
    if (savedEditorRange && el.contains(savedEditorRange.commonAncestorContainer)) {
      sel.addRange(savedEditorRange)
    } else {
      const fallbackRange = document.createRange()
      fallbackRange.selectNodeContents(el)
      fallbackRange.collapse(false)
      sel.addRange(fallbackRange)
    }
    const range = sel.getRangeAt(0)
    range.deleteContents()
    const node = document.createTextNode(em)
    range.insertNode(node)
    range.setStartAfter(node)
    range.collapse(true)
    sel.removeAllRanges()
    sel.addRange(range)
    savedEditorRange = range.cloneRange()
  }
  el.dispatchEvent(new Event('input', { bubbles: true }))
}

function insertMention(handle: string) {
  exec('insertText', `@${handle} `)
}

function extractPlainText(el: HTMLElement): string {
  return (el.innerText || el.textContent || '').replace(/\n{3,}/g, '\n\n').trim()
}

function onEditorInput() {
  if (!editorRef.value) return
  const htmlVal = editorRef.value.innerHTML
  const plain = extractPlainText(editorRef.value)
  emit('update:modelHtml', htmlVal)
  emit('update:modelValue', plain)
}

function onEditorKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'b' && showFmt('bold')) {
    e.preventDefault()
    exec('bold')
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'i' && showFmt('italic')) {
    e.preventDefault()
    exec('italic')
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'u' && showFmt('underline')) {
    e.preventDefault()
    exec('underline')
  }
}

function triggerFilePicker() {
  fileInputRef.value?.click()
}


async function onFilesSelected(e: Event) {
  const input = e.target as HTMLInputElement
  const files = input.files ? Array.from(input.files) : []
  if (!files.length) return
  uploading.value = true
  const nextList: EditorAttachment[] = [...(props.attachments || [])]
  try {
    for (const f of files) {
      const fd = new FormData()
      fd.append('file', f)
      const res = await api<EditorAttachment>(props.uploadUrl, 'POST', fd)
      nextList.push(res)
      // Images render securely via attachment cards & protected preview
    }
    emit('update:attachments', nextList)
  } finally {
    uploading.value = false
    input.value = ''
  }
}

function removeAttachment(idx: number) {
  const nextList = [...(props.attachments || [])]
  nextList.splice(idx, 1)
  emit('update:attachments', nextList)
}

watch(() => props.preset, (val) => {
  if (val) activePreset.value = val
})

watch(() => props.modelValue, (val) => {
  if (!editorRef.value) return
  const cur = extractPlainText(editorRef.value)
  if ((val || '') === '' && cur !== '') {
    editorRef.value.innerHTML = ''
  }
})


watch(() => props.modelHtml, (val) => {
  if (!editorRef.value) return
  if (typeof val === 'string' && editorRef.value.innerHTML !== val) {
    editorRef.value.innerHTML = val
  }
})

onMounted(() => {
  if (editorRef.value) {
    if (props.modelHtml) {
      editorRef.value.innerHTML = props.modelHtml
    } else if (props.modelValue) {
      editorRef.value.textContent = props.modelValue
    }
  }
})


const emojiSearch = ref('')
const emojiWrapRef = ref<HTMLElement | null>(null)
const emojiSearchRef = ref<HTMLInputElement | null>(null)
const settingsWrapRef = ref<HTMLElement | null>(null)

const emojiCatalog: { char: string; label: string }[] = [
  { char: '👍', label: 'thumbs up like ok approve' },
  { char: '👎', label: 'thumbs down dislike no' },
  { char: '✅', label: 'check done complete ok yes' },
  { char: '❌', label: 'cross error cancel wrong no' },
  { char: '🔥', label: 'fire hot trend urgent' },
  { char: '⚠️', label: 'warning alert caution care' },
  { char: '📌', label: 'pin note important mark' },
  { char: '🚀', label: 'rocket launch fast go' },
  { char: '💬', label: 'chat message comment talk' },
  { char: '🙏', label: 'please thanks pray hope' },
  { char: '❤️', label: 'heart love like red' },
  { char: '💙', label: 'blue heart love trust' },
  { char: '💚', label: 'green heart love ok' },
  { char: '🎉', label: 'party celebrate congrats done' },
  { char: '🛠️', label: 'tools fix maintenance gear' },
  { char: '📋', label: 'clipboard list notes task' },
  { char: '😊', label: 'smile happy good friendly' },
  { char: '😂', label: 'laugh lol funny joy' },
  { char: '😢', label: 'sad cry tear unhappy' },
  { char: '😭', label: 'sad sobbing crying hard' },
  { char: '😔', label: 'sad pensive sorry down' },
  { char: '😡', label: 'angry mad rage upset' },
  { char: '🤔', label: 'think hmm question idea' },
  { char: '👀', label: 'eyes look see check review' },
  { char: '💡', label: 'idea bulb tip smart' },
  { char: '⏰', label: 'alarm clock time deadline' },
  { char: '📎', label: 'paperclip attach file' },
  { char: '🔒', label: 'lock secure private protected' },
  { char: '📢', label: 'announcement megaphone broadcast' },
  { char: '🌟', label: 'star special important' },
]

const filteredEmojis = computed(() => {
  const q = emojiSearch.value.trim().toLowerCase()
  if (!q) return emojiCatalog
  return emojiCatalog.filter(e => e.label.toLowerCase().includes(q) || e.char.includes(q))
})

function toggleEmojiPicker() {
  emojiOpen.value = !emojiOpen.value
  settingsOpen.value = false
  if (emojiOpen.value) {
    emojiSearch.value = ''
    setTimeout(() => emojiSearchRef.value?.focus(), 20)
  }
}

function pickEmoji(em: string) {
  insertEmoji(em)
}

function handleDocumentClick(ev: MouseEvent) {
  const target = ev.target as Node | null
  if (!target) return
  if (emojiOpen.value && emojiWrapRef.value && !emojiWrapRef.value.contains(target)) {
    emojiOpen.value = false
  }
  if (settingsOpen.value && settingsWrapRef.value && !settingsWrapRef.value.contains(target)) {
    settingsOpen.value = false
  }
}

function handleKeydown(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    emojiOpen.value = false
    settingsOpen.value = false
  }
}

onMounted(() => {
  document.addEventListener('click', handleDocumentClick)
  document.addEventListener('keydown', handleKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('click', handleDocumentClick)
  document.removeEventListener('keydown', handleKeydown)
})

</script>


<style scoped>
.rte-box {
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  border-radius: 10px;
  overflow: visible;
}
.rte-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
  padding: 0.45rem 0.6rem;
  background: rgba(15, 23, 42, 0.65);
  border-bottom: 1px solid var(--line, rgba(148, 163, 184, 0.18));
  border-radius: 10px 10px 0 0;
}
.rte-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem;
}
.rte-btn {
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  color: var(--ink, #e2e8f0);
  border-radius: 6px;
  padding: 0.25rem 0.5rem;
  font-size: 0.8rem;
  cursor: pointer;
}
.rte-btn:hover,
.rte-btn.active {
  border-color: var(--accent, #7dd3fc);
  color: var(--accent, #7dd3fc);
}
.rte-redmark .mark-pill {
  color: #f87171;
  font-weight: 600;
}
.rte-pop-wrap {
  position: relative;
}
.rte-popover {
  position: absolute;
  z-index: 40;
  inset-inline-end: 0;
  top: calc(100% + 0.35rem);
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.3));
  border-radius: 10px;
  padding: 0.6rem;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.45);
}
.emoji-pop {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 0.25rem;
  width: 210px;
}
.emoji-item {
  background: transparent;
  border: none;
  font-size: 1.15rem;
  padding: 0.25rem;
  border-radius: 6px;
  cursor: pointer;
}

.emoji-item:hover {
  background: rgba(125, 211, 252, 0.15);
}
.settings-pop {
  width: 240px;
}
.pop-title {
  font-size: 0.78rem;
  color: var(--muted, #94a3b8);
  margin-bottom: 0.4rem;
}
.preset-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.3rem;
  margin-bottom: 0.55rem;
}
.preset-opt {
  background: var(--panel, #0f172a);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  color: var(--ink, #e2e8f0);
  border-radius: 6px;
  padding: 0.3rem 0.4rem;
  font-size: 0.78rem;
  cursor: pointer;
}
.preset-opt.active {
  background: var(--accent, #7dd3fc);
  color: #0b1120;
  font-weight: 700;
}
.pop-chk {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.8rem;
  color: var(--ink, #e2e8f0);
  margin-top: 0.35rem;
  cursor: pointer;
}

.sr-only-input {
  display: none;
}
.rte-editor {
  padding: 0.7rem 0.8rem;
  color: var(--ink, #f8fafc);
  font-size: 0.92rem;
  line-height: 1.55;
  outline: none;
  overflow-y: auto;
}
.rte-editor:empty::before {
  content: attr(data-placeholder);
  color: var(--muted, #94a3b8);
  pointer-events: none;
}
.rte-mentions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
  padding: 0.45rem 0.65rem;
  border-top: 1px dashed var(--line, rgba(148, 163, 184, 0.18));
}
.rte-mentions-lbl {
  font-size: 0.75rem;
  color: var(--muted, #94a3b8);
}
.rte-mention-chip {
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.22));
  color: var(--accent, #7dd3fc);
  border-radius: 999px;
  padding: 0.15rem 0.55rem;
  font-size: 0.76rem;
  cursor: pointer;
}
.rte-att-list {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  padding: 0.55rem 0.65rem;
  border-top: 1px solid var(--line, rgba(148, 163, 184, 0.18));
}

.rte-att-item {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  background: var(--surface, #131b2e);
  border: 1px solid var(--line, rgba(148, 163, 184, 0.25));
  border-radius: 8px;
  padding: 0.3rem 0.55rem;
  font-size: 0.8rem;
}
.rte-att-thumb {
  width: 34px;
  height: 34px;
  object-fit: cover;
  border-radius: 5px;
}
.rte-att-remove {
  background: none;
  border: none;
  color: #f87171;
  cursor: pointer;
  font-size: 1rem;
}
.ul {
  text-decoration: underline;
}
</style>

<style scoped>

.emoji-pop {
  display: flex !important;
  flex-direction: column !important;
  width: 312px !important;
  max-width: calc(100vw - 2rem);
  padding: 0.55rem !important;
  box-sizing: border-box;
  z-index: 45;
}
.emoji-search-inp {
  width: 100%;
  box-sizing: border-box;
  padding: 0.38rem 0.55rem;
  margin-bottom: 0.45rem;
  border-radius: 7px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.28));
  background: var(--surface, #131b2e);
  color: var(--ink, #f8fafc);
  font-size: 0.8rem;
}
.emoji-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 0.25rem;
  max-height: 185px;
  overflow-y: auto;
}
.emoji-item {
  width: 100%;
  aspect-ratio: 1 / 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 1.05rem;
  border-radius: 6px;
  border: none;
  background: transparent;
  cursor: pointer;
  padding: 0;
  box-sizing: border-box;
}
.emoji-item:hover {
  background: rgba(125, 211, 252, 0.18);
}
.emoji-empty {
  grid-column: 1 / -1;
  text-align: center;
  padding: 0.65rem;
  font-size: 0.78rem;
  color: var(--muted, #94a3b8);
}


.rte-popover.emoji-pop {
  display: flex !important;
  flex-direction: column !important;
  width: 312px !important;
  max-width: calc(100vw - 2rem);
  padding: 0.55rem !important;
  box-sizing: border-box;
  z-index: 60;
}
.emoji-search-inp {
  width: 100%;
  box-sizing: border-box;
  padding: 0.4rem 0.6rem;
  margin-bottom: 0.45rem;
  border-radius: 7px;
  border: 1px solid var(--line, rgba(148, 163, 184, 0.28));
  background: var(--surface, #131b2e);
  color: var(--ink, #f8fafc);
  font-size: 0.82rem;
}
.emoji-grid {
  display: grid !important;
  grid-template-columns: repeat(6, minmax(0, 1fr)) !important;
  gap: 0.25rem;
  max-height: 190px;
  overflow-y: auto;
}
.emoji-item {
  width: 100%;
  aspect-ratio: 1 / 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 1.05rem;
  border-radius: 6px;
  border: none;
  background: transparent;
  cursor: pointer;
  padding: 0;
  box-sizing: border-box;
}
.emoji-item:hover {
  background: rgba(125, 211, 252, 0.18);
}
.emoji-empty {
  grid-column: 1 / -1;
  text-align: center;
  padding: 0.65rem;
  font-size: 0.78rem;
  color: var(--muted, #94a3b8);
}

</style>
