<script setup lang="ts">
import TableToolbar from './TableToolbar.vue'
const pg=ref(1),ps=ref(10),term=ref(''),total=ref(0)
function pagedQuery(){return '?'+new URLSearchParams({page:String(pg.value),page_size:String(ps.value),q:term.value})}

import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { allows, api, createRequest, requestKey, type Workspace } from './api'
import { message, t } from './i18n'
import DocumentTools from './DocumentTools.vue'

type Match = {movement_id: number; receipt: string; receipt_id: number; item_id: number; unit_id: number; po_line_id: number;
  quantity: string; unit_price: string; expected_price: string; available: string; returned: string; billed: string; amount: string; issues: string[]}
type Line = {movement_id: number; quantity: string; unit_price: string}
type Invoice = {id: number; number: string; supplier_number: string; supplier: string; supplier_id: number; site_id: number;
  order_id: number; order: string; currency: string; exchange_rate: string; transaction_total?: string; invoice_date: string; due_date: string; posting_date: string | null;
  status: string; revision: number; total: string; declared_total: string; entry_id: number | null; reversal_entry_id: number | null; balance: string;
  can_post?: boolean; posting_routing?: {site_id: number; created_by: string; eligible_reviewers: string[]};
  lines: Line[]; match: Match[];
  settlements: {kind: string; date: string; reference: string; amount: string; entry_id: number; reason: string; return_id: number | null}[]}
type Credit = {movement_id: number; receipt: string; ready: boolean; amount: string}
type Templates = {items: Match[]; matched: boolean; total: string; issues: string[]}
type Aging = {as_of: string; items: (Invoice & {paid: string; credited: string; tx_balance?: string; bucket: string})[]; total: string;
  buckets: Record<string, string>; currency_totals?: Record<string, string>}
type Order = {id: number; number: string; supplier: string; supplier_id?: number; site_id: number; currency?: string; exchange_rate?: string}
type SupplierPrepayment = {id: number; number: string; supplier_id: number; supplier: string; site_id: number; purchase_order_id?: number | null; purchase_order_number?: string | null; reference: string; reason: string; status: 'open' | 'applied' | 'reversed'; currency: string; exchange_rate: string; transaction_amount: string; amount: string; remaining_transaction_amount: string; remaining_amount: string; reserved_transaction_amount?: string; available_transaction_amount?: string; posting_date: string | null; entry_id: number | null; reversed_entry_id?: number | null}

const {workspace} = defineProps<{workspace: Workspace}>()
const route = useRoute()
const router = useRouter()
const invoiceId = computed(() => Number(route.params.id) || 0)
const section = computed(() => {
  const s = String(route.params.section || 'invoices')
  if (s === 'aging' || s === 'prepayments' || s === 'record-prepayment') return s
  return 'invoices'
})
const permits = (action: string, site?: number) => allows(workspace, 'ap.' + action, site)
const orders = ref<Order[]>([])
const rows = ref<Invoice[]>([])
const current = ref<Invoice>()
const eligible = ref<Match[]>([])
const uncredited = ref<Credit[]>([])
const busy = ref(false)
const loading = ref(false)
const error = ref('')
const status = ref('')
const createMode = ref(false)
const order = ref<number>()
const form = ref({supplier_number: '', invoice_date: '', due_date: '', declared_total: ''})
const quantities = ref<Record<number, {quantity: string; unit_price: string}>>({})
const today = () => new Intl.DateTimeFormat('sv-SE').format(new Date())
const date = ref(today())
const exchangeRate = ref('')
const preview = ref<Templates>()
const result = ref<Aging>()
const prepayments = ref<SupplierPrepayment[]>([])
const prepayTotal = ref(0)
const prepayPage = ref(1)
const prepayPageSize = ref(10)
const prepayQuery = ref('')
const prepayStatusFilter = ref<'all' | 'open' | 'applied' | 'reversed'>('all')
const editingPrepayId = ref<number | null>(null)
const prepayView = ref<'list' | 'record' | 'edit' | 'apply' | 'refund'>('list')
type CashAccount = {id: number; code: string; name: string; kind: string; detail: boolean; active: boolean; control: boolean}
const bankAccounts = ref<CashAccount[]>([])
const refundTarget = ref<SupplierPrepayment | null>(null)
const refundForm = ref({posting_date: today(), bank_account_id: undefined as number | undefined, exchange_rate: '1.00000000', amount: '', reference: '', reason: ''})
const baseCurrency = computed(() => (workspace as Workspace & {base_currency?: string}).base_currency || 'AED')
const prepayForm = ref({site_id: undefined as number | undefined, supplier_id: undefined as number | undefined, purchase_order_id: undefined as number | undefined, posting_date: today(), reference: '', currency: (workspace as Workspace & {base_currency?: string}).base_currency || 'AED', exchange_rate: '1.00000000', amount: '', reason: ''})
const applyTarget = ref<SupplierPrepayment | null>(null)
const applyDate = ref(today())
const applyAllocations = ref<Record<number, string>>({})
const asOf = ref(today())
const agingSite = ref('')
const agingSupplier = ref('')
function fuzzyMatches(query: string, fields: Array<unknown>): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  const hay = fields.filter(v => v !== null && v !== undefined).map(v => String(v).toLowerCase()).join(' ')
  return q.split(/\s+/).every(tok => {
    if (hay.includes(tok)) return true
    let idx = 0
    for (const ch of tok) {
      idx = hay.indexOf(ch, idx)
      if (idx === -1) return false
      idx++
    }
    return true
  })
}
const agingPg = ref(1), agingPs = ref(10), agingTerm = ref('')
const agingFiltered = computed(() => {
  const items = result.value?.items ?? []
  return items.filter(r => fuzzyMatches(agingTerm.value, [r.number, r.supplier_number, r.supplier, siteName(r.site_id), r.due_date, r.currency, r.bucket]))
})
const agingPaged = computed(() => {
  const start = (agingPg.value - 1) * agingPs.value
  return agingFiltered.value.slice(start, start + agingPs.value)
})
const rowsFiltered = computed(() => rows.value.filter(r => fuzzyMatches(term.value, [r.number, r.supplier_number, r.supplier, r.order, r.status, r.declared_total])))
const prepaymentsFiltered = computed(() => prepayments.value.filter(p => fuzzyMatches(prepayQuery.value, [p.number, p.purchase_order_number, p.reference, p.supplier, siteName(p.site_id), p.status, p.currency])))

const settlement = ref<'payment' | 'credit' | 'reverse'>()
const reference = ref('')
const reason = ref('')
const creditMove = ref<number>()
const allocations = ref<Record<number, string>>({})
const amount = ref('')
let create = createRequest()
let replay: {payload: string; key: string} | undefined
let sequence = 0

const editable = computed(() => createMode.value || (current.value?.status === 'draft' && permits('create', current.value.site_id)))
const candidateOrders = computed(() => orders.value.filter(row => permits('create', row.site_id)))
const supplierOptions = computed(() => Array.from(new Map(rows.value.map(row => [row.supplier_id, row.supplier]))))
const candidates = computed(() => current.value ? rows.value.filter(row => row.status === 'posted' &&
  row.supplier_id === current.value?.supplier_id && row.site_id === current.value?.site_id &&
  (row.currency || 'AED') === (current.value?.currency || 'AED')) : [])
const activeCurrency = computed(() => current.value?.currency || candidateOrders.value.find(row => row.id === order.value)?.currency || baseCurrency.value)
const siteName = (id: number) => workspace.sites.find(row => row.id === id)?.name ?? String(id)
const issue = (code: string) => t(issueLabels[code] ?? code)
const issueLabels: Record<string, string> = {
  ap_invalid_receipt: 'Select a confirmed receipt line from this purchase order.',
  ap_quantity_conflict: 'Quantity exceeds the remaining unbilled receipt quantity.',
  ap_price_mismatch: 'Unit price differs from the issued purchase order.',
  ap_receipt_not_posted: 'Post the receipt and any pending returns first.',
  ap_before_source: 'The posting date is before a source entry.',
  ap_before_invoice: 'The posting date is before the invoice date.',
  ap_total_mismatch: 'The declared amount does not match the allocated amount.',
  ap_duplicate_prepayment: 'A prepayment with this reference already exists for this supplier.',
  ap_prepayment_locked: 'This prepayment has already been applied or reversed and cannot be modified.',
  ap_prepayment_already_reversed: 'This prepayment has already been reversed.',
  ap_order_mismatch: 'Purchase order does not match the selected supplier or site.',
  ap_currency_mismatch: 'Currency does not match the selected purchase order.',
  ap_prepayment_reserved_for_invoice: 'This prepayment balance is reserved for an open invoice and cannot be refunded.',
}
const prepayCandidateOrders = computed(() => orders.value.filter(o =>
  !prepayForm.value.supplier_id || !o.supplier_id || Number(o.supplier_id) === Number(prepayForm.value.supplier_id)
))
const supplierOpenPrepayments = computed(() => prepayForm.value.supplier_id
  ? prepayments.value.filter(p => p.supplier_id === prepayForm.value.supplier_id && p.status === 'open' && Number(p.remaining_transaction_amount) > 0 && p.id !== editingPrepayId.value)
  : [])
const duplicatePrepayRef = computed(() => {
  const refVal = prepayForm.value.reference.trim().toLowerCase()
  if (!refVal || !prepayForm.value.supplier_id) return false
  return prepayments.value.some(p => p.supplier_id === prepayForm.value.supplier_id && p.reference.trim().toLowerCase() === refVal && p.id !== editingPrepayId.value)
})
function onSelectPrepayOrder(poId: number | undefined) {
  prepayForm.value.purchase_order_id = poId
  if (!poId) return
  const po = candidateOrders.value.find(o => o.id === poId)
  if (!po) return
  prepayForm.value.site_id = po.site_id
  if (po.supplier_id) prepayForm.value.supplier_id = po.supplier_id
  if (po.currency) prepayForm.value.currency = po.currency
  if (po.exchange_rate) prepayForm.value.exchange_rate = po.exchange_rate
}

async function loadReceipts(key?: number) {
  eligible.value = key ? (await api<{items: Match[]}>('/ap/orders/' + key + '/receipts')).items : []
  quantities.value = Object.fromEntries(eligible.value.map(row => {
    const existing = current.value?.lines.find(line => line.movement_id === row.movement_id)
    return [row.movement_id, {quantity: existing?.quantity ?? '', unit_price: existing?.unit_price ?? row.expected_price}]
  }))
}
async function load() {
  const token = ++sequence
  loading.value = true
  current.value = undefined
  createMode.value = false
  preview.value = undefined
  settlement.value = undefined
  error.value = ''
  try {
    const [list, record] = await Promise.all([
      api<{items: Invoice[];count:number}>('/ap/invoices'+pagedQuery()),
      invoiceId.value ? api<Invoice>('/ap/invoices/' + invoiceId.value) : Promise.resolve(undefined),
    ])
    if (token !== sequence) return
    rows.value = list.items;total.value=list.count
    current.value = record
    if (record) {
      order.value = record.order_id
      form.value = {supplier_number: record.supplier_number, invoice_date: record.invoice_date, due_date: record.due_date,
        declared_total: record.declared_total}
      if (record.status === 'draft') await loadReceipts(record.order_id)
      else {
        uncredited.value = (await api<{items: Credit[]}>('/ap/invoices/' + record.id + '/credits')).items
      }
    }
  } catch (failure) {
    if (token === sequence) error.value = message(failure)
  } finally {
    if (token === sequence) loading.value = false
  }
}
watch([pg,ps,term],load)
watch([invoiceId, section], () => { void load() }, {immediate: true})
watch(form, () => { preview.value = undefined }, {deep: true})
watch(quantities, () => { preview.value = undefined }, {deep: true})
watch(date, () => { preview.value = undefined })

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = status.value = ''
  try { await action() } catch (failure) { error.value = message(failure) } finally { busy.value = false }
}
function start() {
  return run(async () => {
    create = createRequest()
    orders.value = (await api<{items: Order[]}>('/ap/orders')).items
    const from = Number(route.query.order)
    order.value = candidateOrders.value.find(row => row.id === from)?.id
    form.value = {supplier_number: '', invoice_date: today(), due_date: '', declared_total: ''}
    await loadReceipts(order.value)
    createMode.value = true
  })
}
const enteredLines = computed(() => Object.entries(quantities.value)
  .filter(([, line]) => line.quantity && Number(line.quantity) !== 0)
  .map(([key, line]) => ({movement_id: Number(key), ...line})))
function invoiceLineField(movement: number, field: string) {
  const index = enteredLines.value.findIndex(row => row.movement_id === movement)
  return index < 0 ? undefined : `lines.${index}.${field}`
}
function save() {
  return run(async () => {
    const data = {...form.value, lines: enteredLines.value}
    if (current.value) {
      await api('/ap/invoices/' + current.value.id, 'PATCH', {...data, revision: current.value.revision})
      await load()
      status.value = 'Changes saved.'
    } else {
      const row = await create<Invoice>('/ap/invoices', {...data, order_id: order.value})
      await router.push('/payables/invoices/' + row.id)
    }
  })
}
async function mutate(path: string, data: object) {
  const payload = JSON.stringify([path, data])
  if (replay?.payload !== payload) replay = {payload, key: requestKey()}
  await api(path, 'POST', data, replay.key)
}
function match(post = false) {
  const row = current.value
  if (!row) return
  return run(async () => {
    const path = '/ap/invoices/' + row.id
    const rateVal = exchangeRate.value.trim()
    const data = {posting_date: date.value, revision: row.revision, ...(rateVal && (row.currency || 'AED') !== 'AED' ? {exchange_rate: rateVal} : {})}
    if (post) {
      await mutate(path + '/post', data)
      await load()
      status.value = 'Supplier invoice posted.'
    } else preview.value = await api<Templates>(path + '/match', 'POST', data)
  })
}
function startSettlement(kind: 'payment' | 'credit' | 'reverse') {
  settlement.value = kind
  reference.value = reason.value = amount.value = exchangeRate.value = ''
  creditMove.value = undefined
  allocations.value = {}
}
function settle() {
  const row = current.value
  if (!row) return
  return run(async () => {
    const data = {posting_date: date.value, reference: reference.value, reason: reason.value}
    if (settlement.value === 'payment') {
      const rateVal = exchangeRate.value.trim()
      await mutate('/ap/payments', {...data, ...(rateVal && (row.currency || 'AED') !== 'AED' ? {exchange_rate: rateVal} : {}), allocations: Object.entries(allocations.value)
        .filter(([, amount]) => Number(amount) > 0).map(([id, amount]) => ({invoice_id: Number(id), amount}))})
    } else if (settlement.value === 'reverse') await mutate('/ap/invoices/' + row.id + '/reverse', {...data, revision: row.revision})
    else await mutate('/ap/invoices/' + row.id + '/credits', {...data, movement_id: creditMove.value, amount: amount.value})
    await load()
    status.value = 'Supplier settlement posted.'
  })
}
const showAging = () => run(async () => {
  result.value = await api<Aging>('/ap/aging?' + new URLSearchParams({as_of: asOf.value, site: agingSite.value,
    supplier: agingSupplier.value}))
})
async function loadPrepayments() {
  if (!orders.value.length) {
    orders.value = (await api<{items: Order[]}>('/ap/orders')).items
  }
  const params = new URLSearchParams({
    page: String(prepayPage.value),
    page_size: String(prepayPageSize.value),
    status: prepayStatusFilter.value,
  })
  if (prepayQuery.value.trim()) params.set('q', prepayQuery.value.trim())
  const res = await api<{items: SupplierPrepayment[]; total: number; page: number; page_size: number}>('/ap/prepayments?' + params.toString())
  prepayments.value = res.items
  prepayTotal.value = res.total ?? res.items.length
  if (res.page) prepayPage.value = res.page
}
function resetPrepayForm(returnToList = false) {
  editingPrepayId.value = null
  prepayForm.value = {
    site_id: prepayForm.value.site_id ?? workspace.sites.find(s => s.active && permits('pay', s.id))?.id,
    supplier_id: undefined,
    purchase_order_id: undefined,
    posting_date: today(),
    reference: '',
    currency: baseCurrency.value,
    exchange_rate: '1.00000000',
    amount: '',
    reason: '',
  }
  if (returnToList) prepayView.value = 'list'
}
function openNewPrepayment() {
  resetPrepayForm(false)
  applyTarget.value = null
  prepayView.value = 'record'
}
function startEditPrepayment(item: SupplierPrepayment) {
  editingPrepayId.value = item.id
  prepayForm.value = {
    site_id: item.site_id,
    supplier_id: item.supplier_id,
    purchase_order_id: item.purchase_order_id ?? undefined,
    posting_date: item.posting_date || today(),
    reference: item.reference,
    currency: item.currency,
    exchange_rate: item.exchange_rate,
    amount: item.transaction_amount,
    reason: item.reason || '',
  }
  applyTarget.value = null
  prepayView.value = 'edit'
  window.scrollTo({top: 0, behavior: 'smooth'})
}
function reversePrepayment(item: SupplierPrepayment) {
  if (!window.confirm(t('Reverse / Void') + ` ${item.number} (${item.remaining_transaction_amount} ${item.currency})?`)) return
  return run(async () => {
    await mutate('/ap/prepayments/' + item.id + '/reverse', {posting_date: today()})
    if (editingPrepayId.value === item.id) resetPrepayForm(true)
    if (applyTarget.value?.id === item.id) { applyTarget.value = null; prepayView.value = 'list' }
    await loadPrepayments()
    status.value = 'Supplier prepayment reversed.'
  })
}
function createPrepayment() {
  return run(async () => {
    if (editingPrepayId.value) {
      await api('/ap/prepayments/' + editingPrepayId.value, 'PATCH', {
        reference: prepayForm.value.reference,
        reason: prepayForm.value.reason,
        purchase_order_id: prepayForm.value.purchase_order_id ?? null,
      })
      resetPrepayForm(true)
      await loadPrepayments()
      status.value = 'Supplier prepayment updated.'
      return
    }
    const cur = (prepayForm.value.currency || baseCurrency.value).toUpperCase()
    await mutate('/ap/prepayments', {
      site_id: prepayForm.value.site_id,
      supplier_id: prepayForm.value.supplier_id,
      ...(prepayForm.value.purchase_order_id ? {purchase_order_id: prepayForm.value.purchase_order_id} : {}),
      posting_date: prepayForm.value.posting_date,
      reference: prepayForm.value.reference,
      currency: cur,
      ...(cur !== baseCurrency.value && prepayForm.value.exchange_rate ? {exchange_rate: prepayForm.value.exchange_rate} : {}),
      amount: prepayForm.value.amount,
      reason: prepayForm.value.reason,
    })
    resetPrepayForm(true)
    await loadPrepayments()
    status.value = 'Supplier prepayment recorded.'
  })
}
const applyInvoices = ref<Invoice[]>([])

const applyCandidateInvoices = computed(() => {
  if (!applyTarget.value) return []
  const t = applyTarget.value
  const pool = applyInvoices.value.length ? applyInvoices.value : rows.value
  return pool.filter(r =>
    r.status === 'posted' &&
    Number(r.supplier_id) === Number(t.supplier_id) &&
    Number(r.site_id) === Number(t.site_id) &&
    (r.currency || baseCurrency.value).toUpperCase() === (t.currency || baseCurrency.value).toUpperCase() &&
    Number(r.balance) > 0
  )
})

const applyDraftInvoices = computed(() => {
  if (!applyTarget.value) return []
  const t = applyTarget.value
  const pool = applyInvoices.value.length ? applyInvoices.value : rows.value
  return pool.filter(r =>
    r.status === 'draft' &&
    Number(r.supplier_id) === Number(t.supplier_id) &&
    Number(r.site_id) === Number(t.site_id) &&
    (r.currency || baseCurrency.value).toUpperCase() === (t.currency || baseCurrency.value).toUpperCase()
  )
})

async function startApplyPrepayment(item: SupplierPrepayment) {
  const all: Invoice[] = []
  let page = 1
  while (true) {
    const res = await api<{items: Invoice[]; count: number}>(`/ap/invoices?page=${page}&page_size=100`)
    const batch = res.items || []
    all.push(...batch)
    if (all.length >= (res.count || 0) || batch.length < 100) break
    page += 1
  }
  applyInvoices.value = all
  applyTarget.value = item
  applyDate.value = today()
  applyAllocations.value = {}
  prepayView.value = 'apply'
  window.scrollTo({top: 0, behavior: 'smooth'})
}
function submitApplyPrepayment() {
  const item = applyTarget.value
  if (!item) return
  return run(async () => {
    const lines = Object.entries(applyAllocations.value)
      .filter(([, amt]) => Number(amt) > 0)
      .map(([invId, amt]) => ({invoice_id: Number(invId), amount: amt}))
    await mutate('/ap/prepayments/' + item.id + '/apply', {
      posting_date: applyDate.value,
      allocations: lines,
    })
    applyTarget.value = null
    prepayView.value = 'list'
    await Promise.all([loadPrepayments(), load()])
    status.value = 'Supplier prepayment applied.'
  })
}

async function loadBankAccounts() {
  if (bankAccounts.value.length) return
  try {
    const res = await api<{items?: CashAccount[]} | CashAccount[]>('/accounting/accounts')
    const list = Array.isArray(res) ? res : (res.items || [])
    bankAccounts.value = list.filter(a => a.kind === 'asset' && a.detail && a.active && !a.control && (a.code.startsWith('11') || a.code.startsWith('10')))
  } catch {}
}

async function startRefundPrepayment(item: SupplierPrepayment) {
  await loadBankAccounts()
  const defaultBank = bankAccounts.value.find(a => a.code === '1100') ?? bankAccounts.value[0]
  refundTarget.value = item
  refundForm.value = {
    posting_date: today(),
    bank_account_id: defaultBank?.id,
    exchange_rate: item.exchange_rate || '1.00000000',
    amount: item.available_transaction_amount ?? item.remaining_transaction_amount,
    reference: `REFUND-${item.number}`,
    reason: '',
  }
  prepayView.value = 'refund'
  window.scrollTo({top: 0, behavior: 'smooth'})
}

function submitRefundPrepayment() {
  const item = refundTarget.value
  if (!item) return
  run(async () => {
    const isFx = item.currency.toUpperCase() !== baseCurrency.value
    await mutate('/ap/prepayments/' + item.id + '/refund', {
      posting_date: refundForm.value.posting_date,
      ...(refundForm.value.bank_account_id ? {bank_account_id: refundForm.value.bank_account_id} : {}),
      ...(isFx && refundForm.value.exchange_rate ? {exchange_rate: refundForm.value.exchange_rate} : {}),
      amount: refundForm.value.amount,
      reference: refundForm.value.reference,
      reason: refundForm.value.reason,
    })
    refundTarget.value = null
    prepayView.value = 'list'
    await Promise.all([loadPrepayments(), load()])
    status.value = 'Supplier prepayment refunded.'
  })
}
import DateInput from './DateInput.vue'
</script>

<template>
  <RouterLink v-if="invoiceId" class="back-link" to="/payables/invoices">‹ {{ t('Supplier invoices') }}</RouterLink>
  <h1>{{ current?.number ?? t(section === 'aging' ? 'AP aging' : section === 'prepayments' ? 'Supplier prepayments' : section === 'record-prepayment' ? 'Record prepayment' : 'Supplier invoices') }}</h1>
  <nav v-if="!invoiceId" class="section-tabs">
    <RouterLink class="tab-link" to="/payables/invoices" :aria-current="section === 'invoices' ? 'page' : undefined">{{ t('Supplier invoices') }}</RouterLink>
    <RouterLink class="tab-link" to="/payables/prepayments" :aria-current="section === 'prepayments' ? 'page' : undefined" @click="prepayView = 'list'; run(loadPrepayments)">{{ t('Supplier prepayments') }}</RouterLink>
    <RouterLink v-if="permits('pay')" class="tab-link" to="/payables/record-prepayment" :aria-current="section === 'record-prepayment' ? 'page' : undefined" @click="openNewPrepayment">{{ t('Record prepayment') }}</RouterLink>
    <RouterLink class="tab-link" to="/payables/aging" :aria-current="section === 'aging' ? 'page' : undefined">{{ t('AP aging') }}</RouterLink>
  </nav>
  <div v-if="!invoiceId" class="actions"><button v-if="section === 'invoices' && permits('create') && !createMode" class="primary" @click="start">{{ t('New supplier invoice') }}</button></div>
  <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
  <p v-if="status" class="success" role="status">{{ t(status) }}</p>
  <p v-if="loading">{{ t('Loading') }}…</p>
  <template v-else-if="section === 'prepayments' || section === 'record-prepayment'">
    <div v-if="section === 'prepayments' && prepayView !== 'list'" class="actions">
      <button type="button" class="secondary" @click="resetPrepayForm(true); applyTarget = null; refundTarget = null">‹ {{ t('Back to list') }}</button>
    </div>

    <form v-if="(section === 'record-prepayment' || prepayView === 'record' || prepayView === 'edit') && permits('pay')" v-validated-form class="panel record-form" @submit.prevent="createPrepayment">
      <h2>{{ prepayView === 'edit' ? t('Edit prepayment') : t('Record supplier prepayment') }}</h2>
      <EntityAutocomplete
        data-field="purchase_order_id"
        :label="t('Purchase order') + ' (' + t('optional') + ')'"
        :choices="prepayCandidateOrders.map(po => ({ id: po.id, name: `${po.number} · ${po.supplier} (${po.currency || baseCurrency})` }))"
        :placeholder="t('Search purchase order or leave empty for general advance')"
        :empty-value="undefined"
        :model-value="prepayForm.purchase_order_id"
        @update:model-value="(val: unknown) => onSelectPrepayOrder(val ? Number(val) : undefined)"
      />
      <div class="field-wrap"><label>{{ t('Site') }}<select data-field="site_id" v-model="prepayForm.site_id" :disabled="prepayView === 'edit'" required>
        <option v-for="site in workspace.sites.filter(s => s.active && permits('pay', s.id))" :key="site.id" :value="site.id">{{ site.name }}</option>
      </select></label><FieldHint :label="t('Site')" required /></div>
      <EntityAutocomplete data-field="supplier_id" :label="t('Supplier')" lookup="suppliers" :choices="Array.from(supplierOptions).map(([key, supplier]) => ({ id: Number(key), name: String(supplier) }))" :placeholder="t('Select supplier')" :empty-value="undefined" :disabled="prepayView === 'edit'" required v-model="prepayForm.supplier_id" />
      <p v-if="supplierOpenPrepayments.length" class="alert">
        {{ t('Open prepayments already exist for this supplier') }}:
        <span v-for="(op, idx) in supplierOpenPrepayments" :key="op.id">{{ idx > 0 ? ', ' : '' }}{{ op.number }} ({{ op.remaining_transaction_amount }} {{ op.currency }}{{ op.purchase_order_number ? ' · ' + op.purchase_order_number : '' }})</span>
      </p>
      <DateInput data-field="posting_date" :label="t('Posting date')" v-model="prepayForm.posting_date" :disabled="prepayView === 'edit'" type="date" required />
      <div class="field-wrap"><label>{{ t('Reference') }}<input data-field="reference" :placeholder="t('e.g., ADV-001')" v-model="prepayForm.reference" required maxlength="100"></label><FieldHint :label="t('Reference')" required /></div>
      <p v-if="duplicatePrepayRef" class="alert">{{ t('A prepayment with this reference already exists for this supplier.') }}</p>
      <div class="field-wrap"><label>{{ t('Currency') }}<input data-field="currency" v-model.trim="prepayForm.currency" :disabled="prepayView === 'edit'" maxlength="3" pattern="[A-Za-z]{3}" :placeholder="baseCurrency" required></label><FieldHint :label="t('Currency')" required /></div>
      <div v-if="prepayForm.currency && prepayForm.currency.toUpperCase() !== baseCurrency" class="field-wrap"><label>{{ t('Exchange rate') }}<input data-field="exchange_rate" placeholder="3.67250000" v-model="prepayForm.exchange_rate" :disabled="prepayView === 'edit'" inputmode="decimal" required></label><FieldHint :label="t('Exchange rate')" required /></div>
      <div class="field-wrap"><label>{{ t('Amount') }}<input data-field="amount" :placeholder="t('e.g., 125.50')" v-model="prepayForm.amount" :disabled="prepayView === 'edit'" inputmode="decimal" required></label><FieldHint :label="t('Amount')" required /></div>
      <div class="field-wrap"><label>{{ t('Reason') }}<input data-field="reason" :placeholder="t('Explain the reason')" v-model="prepayForm.reason" maxlength="1000"></label><FieldHint :label="t('Reason')" /></div>
      <div class="actions">
        <button class="primary" :disabled="busy || duplicatePrepayRef">{{ prepayView === 'edit' ? t('Update') : t('Save') }}</button>
        <button type="button" class="secondary" :disabled="busy" @click="resetPrepayForm(true)">{{ t('Cancel') }}</button>
      </div>
    </form>

    <section v-else-if="prepayView === 'list'" class="panel table-panel">
      <TableToolbar
        :page="prepayPage"
        :size="prepayPageSize"
        :count="prepayTotal"
        :query="prepayQuery"
        @search="val => { prepayQuery = val; prepayPage = 1; run(loadPrepayments) }"
        @page="p => { prepayPage = p; run(loadPrepayments) }"
        @size="s => { prepayPageSize = s; prepayPage = 1; run(loadPrepayments) }"
      >
        <label>{{ t('Status') }}
          <select v-model="prepayStatusFilter" @change="prepayPage = 1; run(loadPrepayments)">
            <option value="all">{{ t('all') }}</option>
            <option value="open">{{ t('Open') }}</option>
            <option value="applied">{{ t('Applied') }}</option>
            <option value="reversed">{{ t('Reversed') }}</option>
          </select>
        </label>
      </TableToolbar>
      <table v-if="prepaymentsFiltered.length" class="prepay-compact-table">
        <thead><tr><th>{{ t('Record number') }}</th><th>{{ t('Purchase order') }}</th><th>{{ t('Reference') }}</th><th>{{ t('Supplier') }}</th><th>{{ t('Site') }}</th><th>{{ t('Status') }}</th><th>{{ t('Currency') }}</th><th>{{ t('Amount') }}</th><th>{{ t('Remaining') }}</th><th>{{ t('Base amount') }} ({{ baseCurrency }})</th><th>{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="item in prepaymentsFiltered" :key="item.id">
          <td>{{ item.number }}</td><td>{{ item.purchase_order_number || '—' }}</td><td>{{ item.reference }}</td><td>{{ item.supplier }}</td><td>{{ siteName(item.site_id) }}</td>
          <td><span class="badge">{{ t(item.status) }}</span></td>
          <td>{{ item.currency }}</td><td>{{ item.transaction_amount }}</td><td><div>{{ item.remaining_transaction_amount }}</div><small v-if="Number(item.reserved_transaction_amount || 0) > 0" class="muted">{{ t('Reserved') }}: {{ item.reserved_transaction_amount }} · {{ t('Available to refund') }}: {{ item.available_transaction_amount ?? '0.00' }}</small></td><td>{{ item.remaining_amount }} {{ baseCurrency }}</td>
          <td>
            <div class="table-actions-inline">
              <button v-if="permits('pay', item.site_id) && item.status === 'open' && Number(item.remaining_transaction_amount) > 0" class="primary" :disabled="busy" @click="run(() => startApplyPrepayment(item))">{{ t('Apply') }}</button>
              <button v-if="permits('pay', item.site_id) && item.status === 'open' && Number(item.available_transaction_amount ?? item.remaining_transaction_amount) > 0" class="secondary" :disabled="busy" @click="startRefundPrepayment(item)">{{ t('Refund') }}</button>
              <button v-if="permits('pay', item.site_id) && item.status === 'open' && Number(item.remaining_transaction_amount) === Number(item.transaction_amount)" class="secondary" :disabled="busy" @click="startEditPrepayment(item)">{{ t('Edit') }}</button>
              <button v-if="permits('pay', item.site_id) && item.status === 'open' && Number(item.remaining_transaction_amount) === Number(item.transaction_amount)" class="secondary" :disabled="busy" @click="reversePrepayment(item)">{{ t('Void') }}</button>
            </div>
          </td>
        </tr></tbody>
      </table>
      <p v-else class="empty muted">{{ t('No supplier prepayments.') }}</p>
    </section>

    <form v-else-if="prepayView === 'apply' && applyTarget" v-validated-form class="panel record-form" @submit.prevent="submitApplyPrepayment">
      <h2>{{ t('Apply prepayment') }} · {{ applyTarget.number }} ({{ applyTarget.remaining_transaction_amount }} {{ applyTarget.currency }})</h2>
      <DateInput data-field="applyDate" :label="t('Posting date')" v-model="applyDate" type="date" required />
      <template v-if="applyCandidateInvoices.length">
        <div class="field-wrap" v-for="inv in applyCandidateInvoices" :key="inv.id">
          <label>{{ inv.number }} · {{ inv.supplier_number }} ({{ inv.currency || baseCurrency }} · {{ t('Open balance') }}: {{ inv.balance }})
            <input :placeholder="t('e.g., 125.50')" v-model="applyAllocations[inv.id]" inputmode="decimal">
          </label><FieldHint :label="inv.number" />
        </div>
      </template>
      <div v-else class="alert">
        <p>{{ t('No posted supplier invoices.') }} ({{ applyTarget.supplier }} · {{ applyTarget.currency }})</p>
        <p v-if="applyDraftInvoices.length">
          {{ t('Draft invoices exist for this supplier — match and post them in Supplier invoices first:') }}
          <strong>{{ applyDraftInvoices.map(r => r.number).join(', ') }}</strong>
        </p>
      </div>
      <div class="actions">
        <button class="primary" :disabled="busy || !Object.values(applyAllocations).some(v => Number(v) > 0)">{{ t('Post settlement') }}</button>
        <button type="button" class="secondary" @click="applyTarget = null; prepayView = 'list'">{{ t('Cancel') }}</button>
      </div>
    </form>

    <form v-else-if="prepayView === 'refund' && refundTarget" v-validated-form class="panel record-form" @submit.prevent="submitRefundPrepayment">
      <h2>{{ t('Refund prepayment') }} · {{ refundTarget.number }} ({{ refundTarget.available_transaction_amount ?? refundTarget.remaining_transaction_amount }} {{ refundTarget.currency }})</h2>
      <p v-if="Number(refundTarget.reserved_transaction_amount || 0) > 0" class="alert">{{ t('Reserved for open invoices') }}: {{ refundTarget.reserved_transaction_amount }} {{ refundTarget.currency }} · {{ t('Available to refund') }}: {{ refundTarget.available_transaction_amount ?? '0.00' }} {{ refundTarget.currency }}</p>
      <p class="muted">{{ refundTarget.supplier }} · {{ siteName(refundTarget.site_id) }}</p>
      <DateInput data-field="posting_date" :label="t('Posting date')" v-model="refundForm.posting_date" type="date" required />
      <div v-if="bankAccounts.length" class="field-wrap">
        <label>{{ t('Bank / cash account') }}
          <select data-field="bank_account_id" v-model="refundForm.bank_account_id">
            <option v-for="acc in bankAccounts" :key="acc.id" :value="acc.id">{{ acc.code }} · {{ acc.name }}</option>
          </select>
        </label>
        <FieldHint :label="t('Bank / cash account')" />
      </div>
      <div v-if="refundTarget.currency.toUpperCase() !== baseCurrency" class="field-wrap">
        <label>{{ t('Exchange rate') }}<input data-field="exchange_rate" v-model="refundForm.exchange_rate" inputmode="decimal" required></label>
        <FieldHint :label="t('Exchange rate')" required />
      </div>
      <div class="field-wrap">
        <label>{{ t('Refund amount') }} ({{ refundTarget.currency }})<input data-field="amount" v-model="refundForm.amount" inputmode="decimal" required></label>
        <FieldHint :label="t('Refund amount')" required />
      </div>
      <div class="field-wrap">
        <label>{{ t('Reference') }}<input data-field="reference" v-model="refundForm.reference" maxlength="100" required></label>
        <FieldHint :label="t('Reference')" required />
      </div>
      <div class="field-wrap">
        <label>{{ t('Reason') }}<input data-field="reason" v-model="refundForm.reason" maxlength="1000" :placeholder="t('Explain the reason')"></label>
        <FieldHint :label="t('Reason')" />
      </div>
      <div class="actions">
        <button class="primary" :disabled="busy || !(Number(refundForm.amount) > 0)">{{ t('Post refund') }}</button>
        <button type="button" class="secondary" @click="refundTarget = null; prepayView = 'list'">{{ t('Cancel') }}</button>
      </div>
    </form>
  </template>
  <template v-else-if="section === 'aging'">
    <form v-validated-form class="actions" @submit.prevent="showAging">
      <DateInput data-field="asOf" :label="t('As of date')" v-model="asOf" type="date" required />
      <div class="field-wrap"><label>{{ t('Site') }}<select data-field="agingSite" v-model="agingSite"><option value="">{{ t('all') }}</option>
        <option v-for="site in workspace.sites.filter(s => permits('view', s.id))" :key="site.id" :value="String(site.id)">{{ site.name }}</option></select></label><FieldHint :label="t('Site')" /></div>
      <EntityAutocomplete data-field="agingSupplier" :label="t('Supplier')" lookup="suppliers" :choices="Array.from(supplierOptions).map(([key, supplier]) => ({ id: String(key), name: String(supplier) }))" :placeholder="t('all')" :empty-value="''" v-model="agingSupplier" />
      <button class="primary" :disabled="busy">{{ t('Run report') }}</button>
    </form>
    <section v-if="result" class="panel table-panel">
      <p>{{ t('As of date') }} · {{ result.as_of }} · {{ t('Base amount (AED)') }} · <strong>{{ result.total }} AED</strong><template v-if="result.currency_totals"> · <span v-for="(val, cur) in result.currency_totals" :key="cur">[{{ cur }}: {{ val }}] </span></template></p>
      <p v-for="(value, key) in result.buckets" :key="key">{{ t(key === 'current' ? 'Not overdue' : key === 'credit' ? 'Supplier credits' : key) }} · {{ value }}</p>
      <TableToolbar :page="agingPg" :size="agingPs" :count="agingFiltered.length" :query="agingTerm" @page="agingPg=$event" @size="agingPs=$event;agingPg=1" @search="agingTerm=$event;agingPg=1" />
      <table><thead><tr><th>{{ t('Record number') }}</th><th>{{ t('Supplier') }}</th><th>{{ t('Site') }}</th><th>{{ t('Due date') }}</th><th>{{ t('Currency') }}</th>
        <th>{{ t('Total') }}</th><th>{{ t('Paid') }}</th><th>{{ t('Credited') }}</th><th>{{ t('Foreign balance') }}</th><th>{{ t('Base amount (AED)') }}</th><th>{{ t('Aging bucket') }}</th></tr></thead>
        <tbody><tr v-for="row in agingPaged" :key="row.id">
          <td><RouterLink :to="'/payables/invoices/' + row.id">{{ row.number }}</RouterLink> · <bdi>{{ row.supplier_number }}</bdi></td>
          <td>{{ row.supplier }}</td><td>{{ siteName(row.site_id) }}</td><td>{{ row.due_date }}</td><td>{{ row.currency || 'AED' }}</td><td>{{ row.total }}</td><td>{{ row.paid }}</td>
          <td>{{ row.credited }}</td><td><bdi>{{ row.tx_balance ?? row.balance }} {{ row.currency || 'AED' }}</bdi></td><td>{{ row.balance }}</td><td>{{ t(row.bucket === 'current' ? 'Not overdue' : row.bucket === 'credit' ? 'Supplier credits' : row.bucket) }}</td>
        </tr></tbody></table>
    </section>
  </template>
  <section v-else-if="!invoiceId && !createMode" class="panel table-panel">
    <TableToolbar v-if="!invoiceId" :page="pg" :size="ps" :count="total" :query="term" @page="pg=$event" @size="ps=$event;pg=1" @search="term=$event;pg=1"/><table v-if="rowsFiltered.length"><thead><tr><th>{{ t('Record number') }}</th><th>{{ t('Supplier invoice number') }}</th><th>{{ t('Supplier') }}</th>
      <th>{{ t('Purchase order') }}</th><th>{{ t('Status') }}</th><th>{{ t('Total') }}</th></tr></thead>
      <tbody><tr v-for="row in rowsFiltered" :key="row.id"><td><RouterLink :to="'/payables/invoices/' + row.id">{{ row.number }}</RouterLink></td>
        <td>{{ row.supplier_number }}</td><td>{{ row.supplier }}</td><td>{{ row.order }}</td><td>{{ t(row.status === 'draft' ? 'Draft' : row.status === 'reversed' ? 'Reversed' : 'Posted') }}</td>
        <td><bdi>{{ row.declared_total }} {{ row.currency || 'AED' }}</bdi></td></tr></tbody></table>
    <p v-else class="empty muted">{{ t('No supplier invoices.') }}</p>
  </section>
  <template v-else-if="createMode || current">
    <form v-validated-form class="panel record-form" @submit.prevent="save">
      <div class="field-wrap" v-if="createMode"><label>{{ t('Purchase order') }}<select data-field="order" v-model="order" required @change="run(() => loadReceipts(order))">
        <option v-for="row in candidateOrders" :key="row.id" :value="row.id">{{ row.number }} · {{ row.supplier }} · {{ siteName(row.site_id) }}</option>
      </select></label><FieldHint :label="t('Purchase order')" required /></div>
      <p v-else-if="current">{{ t('Purchase order') }} · {{ current.order }} · {{ current.supplier }} · {{ siteName(current.site_id) }} · {{ current.currency || 'AED' }}<span v-if="current.currency && current.currency !== 'AED'"> ({{ t('Exchange rate') }}: {{ current.exchange_rate }})</span></p>
      <div class="field-wrap"><label>{{ t('Supplier invoice number') }}<input data-field="supplier_number" :placeholder="t('Enter {field}').replace('{field}', t('Supplier invoice number'))" v-model="form.supplier_number" required maxlength="100" :readonly="!editable"></label><FieldHint :label="t('Supplier invoice number')" required :readonly="!editable" /></div>
      <DateInput data-field="invoice_date" :label="t('Invoice date')" v-model="form.invoice_date" type="date" required :readonly="!editable" />
      <DateInput data-field="due_date" :label="t('Due date')" v-model="form.due_date" type="date" required :readonly="!editable" />
      <div class="field-wrap"><label>{{ t('Total') }} ({{ activeCurrency }})<input data-field="declared_total" :placeholder="t('e.g., 125.50')" v-model="form.declared_total" inputmode="decimal" required :readonly="!editable"></label><FieldHint :label="t('Total')" required :readonly="!editable" /></div>
      <div v-if="editable" class="table-panel">
        <table><thead><tr><th>{{ t('Goods receipt') }}</th><th>{{ t('PO line') }}</th><th>{{ t('Available') }}</th>
          <th>{{ t('Billed quantity') }}</th><th>{{ t('Returned quantity') }}</th><th>{{ t('Quantity') }}</th><th>{{ t('Unit price') }}</th></tr></thead>
          <tbody><tr v-for="row in eligible" :key="row.movement_id">
            <td>{{ row.receipt }} · #{{ row.movement_id }}</td><td>{{ row.po_line_id }}</td><td>{{ row.available }}</td><td>{{ row.billed }}</td><td>{{ row.returned }}</td>
            <td style="min-inline-size: 125px;"><div class="field-wrap table-field"><input style="min-inline-size: 85px;" :data-field="invoiceLineField(row.movement_id, 'quantity')" :placeholder="t('e.g., 2.500')" v-model="quantities[row.movement_id]!.quantity" inputmode="decimal" :aria-label="t('Quantity') + ' ' + row.movement_id"><FieldHint :label="t('Quantity')" /></div></td>
            <td style="min-inline-size: 155px;"><div class="field-wrap table-field"><input style="min-inline-size: 115px;" :data-field="invoiceLineField(row.movement_id, 'unit_price')" :placeholder="t('e.g., 125.50')" v-model="quantities[row.movement_id]!.unit_price" inputmode="decimal" :aria-label="t('Unit price') + ' ' + row.movement_id"><FieldHint :label="t('Unit price')" /></div></td>
          </tr></tbody></table>
      </div>
      <button v-if="editable" class="primary" :disabled="busy">{{ t('Save draft') }}</button>
    </form>
    <section v-if="current?.status === 'draft'" class="panel record-form approval-section">
      <h2>{{ t('Three-way match') }}</h2>
      <div v-if="current.posting_routing">
        <h3>{{ t('Posting routing') }}</h3>
        <p>{{ t('Site') }} · {{ siteName(current.posting_routing.site_id) }} ·
          {{ t('Created by') }} · <bdi>{{ current.posting_routing.created_by }}</bdi></p>
        <p>{{ t('A different user needs both permissions at this site.') }}
          <bdi><code>ap.view</code> + <code>ap.post</code></bdi></p>
        <p v-if="current.posting_routing.eligible_reviewers.length">
          {{ t('Eligible reviewers') }} · <bdi>{{ current.posting_routing.eligible_reviewers.join(', ') }}</bdi></p>
        <p v-else class="alert">{{ t('No eligible supplier invoice reviewer at this site.') }}</p>
        <RouterLink to="/access">{{ t('Access control') }}</RouterLink>
      </div>
      <form v-validated-form class="record-form" @submit.prevent="match(($event as SubmitEvent).submitter?.getAttribute('value') === 'post')">
        <DateInput data-field="posting_date" :label="t('Posting date')" v-model="date" type="date" required />
        <div v-if="current.currency && current.currency !== 'AED'" class="field-wrap"><label>{{ t('Exchange rate') }}<input data-field="exchange_rate" placeholder="3.67250000" v-model="exchangeRate" inputmode="decimal"></label><FieldHint :label="t('Exchange rate')" /></div>
        <div class="actions">
          <button class="secondary" :disabled="busy">{{ t('Match') }}</button>
          <button v-if="current.can_post" class="primary" value="post" :disabled="busy || !preview?.matched">{{ t('Post supplier invoice') }}</button>
        </div>
      </form>
      <template v-if="preview">
        <p>{{ t('Matched amount') }} · {{ preview.total }} {{ activeCurrency }}</p>
        <p v-for="code in preview.issues" :key="code" class="alert">{{ issue(code) }}</p>
        <ul><li v-for="row in preview.items" :key="row.movement_id">{{ row.receipt }} · #{{ row.movement_id }} · {{ t('PO price') }} {{ row.expected_price }}
          · {{ t('Unit price') }} {{ row.unit_price }} · {{ t('Available') }} {{ row.available }} · {{ row.amount }} AED
          <span v-for="code in row.issues" :key="code" class="alert">{{ issue(code) }}</span></li></ul>
      </template>
    </section>
    <section v-else-if="current" class="panel record-form approval-section">
      <h2>{{ t('Supplier settlements') }}</h2>
      <p>{{ t('Open balance') }} · {{ current.balance }} {{ baseCurrency }}<template v-if="current.currency && current.currency !== baseCurrency"> ({{ current.currency }})</template> · {{ t('Posting date') }} · {{ current.posting_date }}
        · <RouterLink :to="{path: '/accounting/journals', query: {entry: current.entry_id}}">JE-{{ current.entry_id }}</RouterLink></p>
      <ul><li v-for="line in current.match" :key="line.movement_id">{{ line.receipt }} · #{{ line.movement_id }}
        · {{ line.quantity }} × {{ line.unit_price }} · {{ line.amount }} AED</li></ul>
      <ul><li v-for="row in current.settlements" :key="row.entry_id + ':' + row.return_id">{{ t(row.kind === 'payment' ? 'Payment' : row.kind === 'prepayment' ? 'Supplier prepayment' : 'Supplier credit note') }}
        · {{ row.reference }} · {{ row.date }} · {{ row.amount }} AED
        · <RouterLink :to="{path: '/accounting/journals', query: {entry: row.entry_id}}">JE-{{ row.entry_id }}</RouterLink></li></ul>
      <p v-if="current.reversal_entry_id"><RouterLink :to="{path: '/accounting/journals', query: {entry: current.reversal_entry_id}}">{{ t('Reversal journal') }}</RouterLink></p>
      <div v-if="current.status === 'posted'" class="actions">
        <button v-if="permits('post', current.site_id) && !current.settlements.length" class="secondary" @click="startSettlement('reverse')">{{ t('Reverse supplier invoice') }}</button>
        <button v-if="permits('pay', current.site_id)" class="secondary" @click="startSettlement('payment')">{{ t('Record supplier payment') }}</button>
        <button v-if="permits('credit', current.site_id) && uncredited.length" class="secondary" @click="startSettlement('credit')">{{ t('Supplier credit note') }}</button>
      </div>
      <form v-validated-form v-if="settlement" class="record-form" @submit.prevent="settle">
        <DateInput data-field="date" :label="t('Posting date')" v-model="date" type="date" required />
        <div v-if="settlement === 'payment' && current.currency && current.currency !== 'AED'" class="field-wrap"><label>{{ t('Exchange rate') }}<input data-field="exchange_rate" placeholder="3.67250000" v-model="exchangeRate" inputmode="decimal"></label><FieldHint :label="t('Exchange rate')" /></div>
        <div class="field-wrap" v-if="settlement !== 'reverse'"><label>{{ t('Reference') }}<input data-field="reference" :placeholder="t('e.g., REF-001')" v-model="reference" required maxlength="100"></label><FieldHint :label="t('Reference')" required /></div>
        <div class="field-wrap"><label>{{ t('Reason') }}<input data-field="reason" :placeholder="t('Explain the reason')" v-model="reason" :required="settlement !== 'payment'" maxlength="1000"></label><FieldHint :label="t('Reason')" :required="settlement !== 'payment'" /></div>
        <template v-if="settlement === 'credit'">
          <div class="field-wrap"><label>{{ t('Supplier return') }}<select data-field="creditMove" v-model="creditMove" required>
            <option v-for="row in uncredited.filter(item => item.ready)" :key="row.movement_id + ':' + row.amount" :value="row.movement_id">
              {{ row.receipt }} · #{{ row.movement_id }} · {{ row.amount }} AED
            </option></select></label><FieldHint :label="t('Supplier return')" required /></div>
          <div class="field-wrap"><label>{{ t('Credit amount (AED)') }}<input data-field="amount" :placeholder="t('e.g., 125.50')" v-model="amount" required inputmode="decimal"></label><FieldHint :label="t('Credit amount (AED)')" required /></div>
        </template>
        <div class="field-wrap" v-for="row in settlement === 'payment' ? candidates : []" :key="row.id"><label>{{ row.number }} · {{ row.supplier_number }}
          <input :placeholder="t('e.g., 125.50')" v-model="allocations[row.id]" inputmode="decimal"></label><FieldHint :label="row.number" /></div>
        <button class="primary" :disabled="busy">{{ t('Post settlement') }}</button>
      </form>
    </section>
    <DocumentTools v-if="current" :key="current.id" :id="current.id" :revision="current.revision" kind="si"
      :editable="editable" :archived="false" :show-actions="false" />
  </template>
</template>
