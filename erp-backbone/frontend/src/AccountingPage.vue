<script setup lang="ts">
import TableToolbar from './TableToolbar.vue'
import {watch as watchPaging,ref as pagingRef} from 'vue'
const pg=pagingRef(1),ps=pagingRef(25),term=pagingRef(''),total=pagingRef(0)
function queryPage(){return new URLSearchParams({page:String(pg.value),page_size:String(ps.value),q:term.value}).toString()}

import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { allows, api, createRequest, requestKey, type Workspace } from './api'
import { locale, message, t } from './i18n'

type Account = {id: number; code: string; name: string; kind: string; parent_id: number | null; detail: boolean; control: boolean; active: boolean}
type Period = {id: number; start: string; end: string; closed_at: string | null}
type Rule = {id: number; kind: string; starts: string; inventory_id: number; offset_id: number; variance_id?: number | null}
type Reference = {center_active?:boolean|null;center_site_id?:number|null;id: number; code: string; name: string; kind: string; rate: string | null; starts: string | null}
type FxRate = {id: number; from_currency: string; to_currency: string; rate: string; effective_date: string; rate_type: string}
type FxRevalItem = {kind?: string; invoice_id?: number; profile_id?: number; run_id?: number; claim_id?: number; number: string; site_id: number; currency: string; open_tx_amount: string; carrying_base_amount: string; closing_rate: string; revalued_base_amount: string; unrealized_fx_diff: string}
type FxRevalResult = {run_id?: number | null; run_number?: string | null; as_of_date: string; dry_run: boolean; auto_reverse_next_period?: boolean; items: FxRevalItem[]; total_unrealized_gain?: string; total_unrealized_loss?: string; net_unrealized_delta?: string; total_unrealized_fx_diff: string; entry_id?: number | null; entry_number?: string | null; reversal_entry_id?: number | null; reversal_entry_number?: string | null}
type Setup = {cutoff: string | null; activated_at: string | null; accounts: Account[]; periods: Period[]; rules: Rule[]; references: Reference[]}
type PeriodReadinessCheck = {
  key: 'pending_postings' | 'draft_entries' | 'orphan_fx' | 'provenance_exceptions' | string
  severity: 'blocking' | 'warning'
  status: 'PASS' | 'WARN' | 'FAIL'
  count: number
  critical_count?: number
  warning_count?: number
  target_section: string
}
type PeriodReadinessReport = {
  period: { id: number; start: string; end: string; closed_at: string | null }
  ledger_activated: boolean
  status: 'READY' | 'WARNINGS' | 'BLOCKED'
  can_close: boolean
  blockers_count: number
  warnings_count: number
  checks: PeriodReadinessCheck[]
  details: {
    pending_postings: Array<{ id: number; movement_id: number | null; sale_id: number | null; error: string }>
    draft_entries: Array<{ id: number; number: string; date: string; kind: string; description: string }>
    orphan_fx: {
      status: string
      critical_errors_count: number
      review_warnings_count: number
      account_orphans: Array<Record<string, unknown>>
      document_orphans: Array<Record<string, unknown>>
      unbalanced_entries: Array<Record<string, unknown>>
      review_warnings: Array<Record<string, unknown>>
    }
    provenance_exceptions: Array<{
      id: number
      entry_id?: number | null
      entry_number: string
      prepayment_number: string
      invoice_number: string
      currency: string
      transaction_amount: string
      carrying_amount: string
      recomputed_reference: string
      source: string
    }>
  }
}
type Line = {account_id?: number; site_id?: number | null; cost_center_id?: number | null; debit: string; credit: string}
type Entry = {id: number; number: string; date: string; source_date: string | null; kind: string; description: string;
  posted_at: string | null; posted_by: string; posting_note: string; revision: number; reversal_of_id: number | null;
  original_entry_id: number | null; rule_id: number | null; lines: Line[];
  source?: {ap_invoice_ids?: number[]; work_order_id?: number; sale__document_id: number | null; movement_id: number | null; movement__receipt_id: number | null; movement__receipt__order_id: number | null}}
type Preview = {token: string; cutoff: string; movement_count: number; inventory: {site_id: number; value: string}[];
  in_transit?: {movement_id:number;site_id:number;value:string}[];
  grni: {movement_id: number; site_id: number; value: string; receipt: string | null; supplier: string | null}[]}
type Posting = {id: number; movement_id: number | null; sale_number?: string; entry_id: number | null; kind: string; state: string; error: string; source_date: string}
type FxExposureRow = {currency: string; spot_rate: string | null; missing_rate: boolean; ar_open_tx: string; ar_carrying_base: string; ar_revalued_base: string; ap_open_tx: string; ap_carrying_base: string; ap_revalued_base: string; net_open_tx: string; net_carrying_base: string; net_revalued_base: string; unrealized_fx_gain_loss: string}
type FxExposureReport = {base_currency: string; as_of_date: string; start_date: string | null; by_currency: FxExposureRow[]; fx_summary: {realized_gain: string; realized_loss: string; net_realized_fx: string; posted_unrealized_fx: string}; totals: {ar_carrying_base: string; ar_revalued_base: string; ap_carrying_base: string; ap_revalued_base: string; net_carrying_base: string; net_revalued_base: string; unrealized_fx_gain_loss: string}}
type Report = {opening?: string; items: Record<string, string | number | null>[]}
type AssetRegisterRow = {
  asset_id: number; asset_tag: string; asset_name: string; site_id: number | null; site_name: string;
  purchased_on: string; available_for_use_date: string; depreciation_method: string; useful_life_months: number | null;
  salvage_value: string; status: string; disposal_date: string; disposal_type: string;
  opening_cost: string; additions: string; disposals_cost: string; closing_cost: string;
  opening_accumulated_depreciation: string; period_depreciation: string; disposals_accumulated_depreciation: string;
  closing_accumulated_depreciation: string; closing_net_book_value: string; disposal_proceeds: string; disposal_gain_loss: string;
}
type AssetRegisterReport = {
  date_from: string; date_to: string; currency: string; group_by: string; status_filter: string;
  summary: Record<string, string | number>;
  groups: Record<string, string | number>[];
  rows: AssetRegisterRow[];
  reconciliation: {
    cost_account_code: string; register_closing_cost: string; gl_cost_balance: string; cost_variance: string;
    accumulated_account_code: string; register_closing_accumulated: string; gl_accumulated_balance: string; accumulated_variance: string;
    is_reconciled: boolean;
  };
}
type ProvenanceRecord = {application_id: number; entry_id: number; entry_number: string; prepayment_id: number; prepayment_number: string; invoice_id: number; invoice_number: string; currency: string; transaction_amount: string; invoice_base_amount: string; carrying_amount: string; recomputed_reference: string; candidate_line_ids: number[]; source: string; is_exception: boolean}
type ProvenanceReport = {status: string; site_id: number | null; total_applications: number; filtered_total: number; summary: {direct_gl_line: number; proportional_allocation: number; ambiguous_gl_lines: number; recomputed_fallback: number}; exceptions_count: number; records: ProvenanceRecord[]}
type FxAdjustmentLinkRow = {id: number; entry_id: number; entry_number: string; entry_date: string | null; entry_description: string; prepayment_id: number; prepayment_number: string; refund_id: number | null; refund_number: string | null; application_id?: number | null; target_type: string; base_amount: string; source: string; notes: string}
const route = useRoute()
const router = useRouter()
const {workspace} = defineProps<{workspace: Workspace}>()
const permissions = (key: string) => allows(workspace, 'accounting.' + key, null)
const sections: Record<string, string> = {
  journals: 'Journal entries',
  postings: 'Posting queue',
  reports: 'Reports',
  reconciliation: 'Subledger reconciliation (18)',
  ias34: 'IAS 34 Interim',
  ifrs7: 'IFRS 7 Disclosures',
  ifrs13: 'IFRS 13 Fair Value',
  accounts: 'Chart of accounts',
  periods: 'Financial periods',
  rules: 'Posting rules',
  cutover: 'Cutover',
  references: 'Reference data',
  rates: 'Exchange rates',
  revaluation: 'FX revaluation',
  amortization: 'Amortization',
  ias20: 'IAS 20 Grants',
  ias40: 'IAS 40 Property',
  ifrs5: 'IFRS 5 Held for Sale',
  ifrs9: 'IFRS 9 Hedges',
  ifrs2: 'IFRS 2 Share-based',
  ias33: 'IAS 33 EPS',
  ias28: 'IAS 28 Associates',
  ifrs3: 'IFRS 3 Combinations',
  ifrs8: 'IFRS 8 Segments',
  ias19: 'IAS 19 Benefits',
  ias24: 'IAS 24 Related Parties',
  ias10: 'IAS 10 Events',
  ias41: 'IAS 41 Agriculture',
  ifrs18: 'IFRS 18 Presentation',
}
const tabs = Object.entries(sections)
const setupSectionIds = new Set(['accounts', 'periods', 'rules', 'cutover', 'references', 'rates', 'revaluation', 'amortization'])
const ifrsSectionIds = new Set(['ias20', 'ias40', 'ifrs5', 'ifrs9', 'ifrs2', 'ias33', 'ias28', 'ifrs3', 'ifrs8', 'ias19', 'ias24', 'ias10', 'ias41', 'ifrs18'])
const currentSection = computed(() => {
  const raw = String(route.params.section || 'journals')
  if (raw === 'setup') return 'accounts'
  if (raw === 'standards') return 'ias20'
  return sections[raw] ? raw : 'journals'
})
const tab = computed(() => {
  const sec = currentSection.value
  if (setupSectionIds.has(sec)) return 'Accounting setup'
  if (ifrsSectionIds.has(sec)) return 'IFRS / IAS Standards'
  return sections[sec] ?? sections.journals
})
const config = ref<Setup>()
const rows = ref<Entry[]>([])
const nextBefore = ref<number | null>(null)
const entry = ref<Entry>()
const queue = ref<Posting[]>([])
const queueCount = ref(0)
const queueBefore = ref<number | null>(null)
const filter = ref('pending')
const retryRow = ref<Posting>()
const retryDate = ref('')
const retryReason = ref('')
const statement = ref('trial')
const report = ref<Report>()
const fxExposure = ref<FxExposureReport>()
const assetRegisterReport = ref<AssetRegisterReport>()
const assetRegisterStatus = ref<'all' | 'active' | 'disposed' | 'fully_depreciated'>('all')
const assetRegisterGroupBy = ref<'none' | 'site' | 'status'>('none')
const fxCurrencyFilter = ref('')
const reportSiteId = ref<number | ''>('')
const provenanceReport = ref<ProvenanceReport>()
const fxAdjLinks = ref<FxAdjustmentLinkRow[]>([])
const provenanceSourceFilter = ref('')
const provenanceExceptionsOnly = ref(false)
const provenancePeriodId = ref<number | ''>('')
const provenanceDateFrom = ref('')
type AmortizationScheduleLineRow = {
  id: number
  period_start: string
  period_end: string
  amount: string
  status: string
  entry_id: number | null
  entry_number: string
}
type AmortizationScheduleRow = {
  id: number
  number: string
  name: string
  kind: 'prepaid_expense' | 'deferred_revenue'
  method: 'straight_line' | 'actual_days'
  total_amount: string
  recognized_amount: string
  remaining_amount: string
  start_date: string
  duration_months: number
  asset_or_liability_account_id: number
  asset_or_liability_account_code: string
  asset_or_liability_account_name: string
  recognition_account_id: number
  recognition_account_code: string
  recognition_account_name: string
  site_id: number | null
  status: string
  notes: string
  lines?: AmortizationScheduleLineRow[]
}
type ComparativeStatementLine = {
  account_id: number
  code: string
  name: string
  group: string
  current_amount: string
  prior_amount: string
  variance_amount: string
  variance_pct: string | null
  budget_amount: string | null
  budget_variance: string | null
  budget_variance_pct: string | null
}
type ComparativeStatementReport = {
  statement: 'income_statement' | 'balance_sheet'
  current_start: string
  current_end: string
  prior_start: string
  prior_end: string
  site_id: number | null
  budget_version_id: number | null
  summary: Record<string, string | null>
  lines: ComparativeStatementLine[]
}
const amortizationSchedules = ref<AmortizationScheduleRow[]>([])
const selectedAmortSchedule = ref<AmortizationScheduleRow | null>(null)
const amortStatusFilter = ref<'all' | 'active' | 'completed' | 'cancelled'>('all')
const amortForm = ref<{
  name: string
  kind: 'prepaid_expense' | 'deferred_revenue'
  method: 'straight_line' | 'actual_days'
  total_amount: string
  start_date: string
  duration_months: number
  asset_or_liability_account_id: number | ''
  recognition_account_id: number | ''
  site_id: number | ''
  notes: string
}>({
  name: '',
  kind: 'prepaid_expense',
  method: 'straight_line',
  total_amount: '',
  start_date: '',
  duration_months: 12,
  asset_or_liability_account_id: '',
  recognition_account_id: '',
  site_id: '',
  notes: '',
})
const amortRunPeriodId = ref<number | ''>('')
const comparativeReport = ref<ComparativeStatementReport | null>(null)
const cashFlowReport = ref<any>(null)
const vatReturnReport = ref<any>(null)
const vatFilings = ref<any[]>([])
const vatFilingRef = ref('')
const vatFilingNotes = ref('')
const consolidatedReport = ref<any>(null)
const consolidatedStatementKind = ref<'income_statement' | 'balance_sheet'>('income_statement')
const intercompanyRules = ref<any[]>([])
const newIcRule = ref({ code: '', name: '', elimination_kind: 'income_statement', source_account_id: '', reciprocal_account_id: '' })
const priorDateFrom = ref('')
const priorDateTo = ref('')
const budgetVersionId = ref<number | ''>('')
const provenanceDateTo = ref('')
const dateFrom = ref('')
const dateTo = ref('')
const accountId = ref<number>()
const opening = ref<Preview>()
const cutoff = ref('')
const accept = ref(false)
const periodMonth = ref('')
const periodYear = ref<number | ''>('')
const monthChoices = computed(() => {
  const format = new Intl.DateTimeFormat(locale.value, {month: 'long', timeZone: 'UTC'})
  return Array.from({length: 12}, (_, index) => ({
    value: String(index + 1).padStart(2, '0'),
    label: format.format(new Date(Date.UTC(2000, index, 1))),
  }))
})
const periodStart = computed(() => {
  const year = periodYear.value
  if (!periodMonth.value || typeof year !== 'number' || !Number.isInteger(year) || year < 1 || year > 9999) return ''
  return String(year).padStart(4, '0') + '-' + periodMonth.value + '-01'
})
type PeriodAuditLogEntry = {
  id: number
  action: 'closed' | 'reopened'
  actor_id: number
  actor_username: string
  created_at: string
  readiness_status: string
  warnings_count: number
  blocking_count: number
  warnings_acknowledged: boolean
  reason: string
  readiness_snapshot: Record<string, unknown>
}
const readinessPeriodId = ref<number | ''>('')
const periodReadiness = ref<PeriodReadinessReport | null>(null)
type GovernanceActorStat = {
  actor_username: string
  closes: number
  reopens: number
  overrides: number
  total: number
}
type GovernanceEventRow = {
  id: number
  period_id: number
  period_start: string
  period_end: string
  action: 'closed' | 'reopened'
  actor_id: number
  actor_username: string
  created_at: string
  readiness_status: string
  blocking_count: number
  warnings_count: number
  warnings_acknowledged: boolean
  reason: string
}
type GovernanceSummaryReport = {
  kpis: {
    total_periods: number
    closed_periods: number
    open_periods: number
    total_closes: number
    clean_closes: number
    noted_clean_closes: number
    total_reopens: number
    warning_override_closes: number
    exception_events: number
    warning_override_rate_pct: number
    clean_close_rate_pct: number
    reopen_rate_pct: number
    override_rate_pct: number
  }
  top_actors: GovernanceActorStat[]
  count: number
  events: GovernanceEventRow[]
}
const periodAuditLogs = ref<PeriodAuditLogEntry[]>([])
const periodAuditLoading = ref(false)
const readinessLoading = ref(false)
const governanceSummary = ref<GovernanceSummaryReport | null>(null)
const governanceLoading = ref(false)
const govYearFilter = ref('')
const govActionFilter = ref('')
const govActorFilter = ref('')
const govOverridesOnly = ref(false)
const setupForm = ref('accounts')
const form = computed(() => {
  const sec = currentSection.value
  if (setupSectionIds.has(sec)) return sec
  if (ifrsSectionIds.has(sec)) return 'standards'
  return setupForm.value
})
const kinds = ['asset', 'liability', 'equity', 'revenue', 'expense']
const acct = ref<Partial<Account>>({kind: 'asset', detail: true, active: true})
const rule = ref<Partial<Rule>>({kind: 'receipt'})
const refForm = ref<Partial<Reference>>({kind: 'tax'})
const fxRates = ref<FxRate[]>([])
const fxRevalDate = ref('')
const fxRevalAutoReverse = ref(true)
const fxRevalNotes = ref('')
const fxRevalResult = ref<FxRevalResult | null>(null)
const fxForm = ref<{id?: number; from_currency: string; to_currency: string; rate: string; effective_date: string; rate_type: string}>({from_currency: 'USD', to_currency: 'AED', rate: '', effective_date: '', rate_type: 'spot'})
const draft = ref<{id?: number; revision?: number; date: string; description: string; lines: Line[]; reverse?: number}>()
const blankLine = (): Line => ({debit: '0.00', credit: '0.00'})
const error = ref('')
const notice = ref('')
const busy = ref(false)
let saveRequest = createRequest()
const code = (id?: number | null) => config.value?.accounts.find(a => a.id === id)?.code ?? '—'
const siteName = (id: number) => workspace.sites.find(s => s.id === id)?.name ?? '#' + id
const explain = (value: string) => t(value ? value : 'Waiting to post')
const normalAccounts = computed(() => config.value?.accounts.filter(a => a.active && a.detail && !a.control) ?? [])

const tblState = ref<Record<string, {page: number; size: number; query: string}>>({})
function fuzzyMatches(haystack: string, query: string): boolean {
  const text = haystack.toLowerCase()
  const tokens = query.toLowerCase().split(/\s+/).filter(Boolean)
  if (!tokens.length) return true
  return tokens.every(tok => {
    if (text.includes(tok)) return true
    let ti = 0
    for (let ci = 0; ci < text.length && ti < tok.length; ci++) {
      if (text[ci] === tok[ti]) ti++
    }
    return ti === tok.length
  })
}
function tbl(key: string) {
  if (!tblState.value[key]) tblState.value[key] = {page: 1, size: 10, query: ''}
  return tblState.value[key]!
}
function filterAndPage<T>(key: string, items: T[], extract: (row: T) => (string | number | null | undefined)[]) {
  const s = tbl(key)
  const q = s.query.trim()
  const filtered = q
    ? items.filter(row => fuzzyMatches(extract(row).filter(v => v != null).map(String).join(' '), q))
    : items
  const maxPage = Math.max(1, Math.ceil(filtered.length / Math.max(1, s.size)))
  if (s.page > maxPage) s.page = maxPage
  const start = (s.page - 1) * s.size
  return {total: filtered.length, rows: filtered.slice(start, start + s.size)}
}
const reportPaged = computed(() => filterAndPage('report', report.value?.items ?? [], r => Object.values(r)))
const fxExposureFiltered = computed(() => {
  const rows = fxExposure.value?.by_currency ?? []
  return fxCurrencyFilter.value ? rows.filter(r => r.currency === fxCurrencyFilter.value) : rows
})
const fxExposurePaged = computed(() => filterAndPage('fxExposure', fxExposureFiltered.value, r => [r.currency, r.spot_rate, r.ar_open_tx, r.ap_open_tx, r.unrealized_fx_gain_loss]))
const accountsPaged = computed(() => filterAndPage('accounts', config.value?.accounts ?? [], a => [a.code, a.name, a.kind, code(a.parent_id)]))
const periodsPaged = computed(() => filterAndPage('periods', config.value?.periods ?? [], p => [p.start, p.end, p.closed_at ? 'closed' : 'open']))
const rulesPaged = computed(() => filterAndPage('rules', config.value?.rules ?? [], r => [r.id, r.kind, r.starts, code(r.inventory_id), code(r.offset_id), code(r.variance_id)]))
const refsPaged = computed(() => filterAndPage('refs', config.value?.references ?? [], r => [r.code, r.name, r.kind, r.starts, r.rate]))
const ratesPaged = computed(() => filterAndPage('rates', fxRates.value, r => [r.from_currency, r.to_currency, r.rate, r.rate_type, r.effective_date]))
const revalPaged = computed(() => filterAndPage('revaluation', fxRevalResult.value?.items ?? [], r => [r.kind ?? 'ap', r.number, siteName(r.site_id), r.currency, r.open_tx_amount, r.unrealized_fx_diff]))
const cutoverInvPaged = computed(() => filterAndPage('cutoverInv', opening.value?.inventory ?? [], r => [siteName(r.site_id), r.value]))
const cutoverGrniPaged = computed(() => filterAndPage('cutoverGrni', opening.value?.grni ?? [], r => [siteName(r.site_id), r.movement_id, r.supplier, r.receipt, r.value]))
const cutoverTransitPaged = computed(() => filterAndPage('cutoverTransit', opening.value?.in_transit ?? [], r => [siteName(r.site_id), r.movement_id, r.value]))

async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await task() } catch (failure) { error.value = message(failure) } finally { busy.value = false }
}
async function getSetup() {
  config.value = await api<Setup>('/accounting/setup')
  try { const fx = await api<{items: FxRate[]}>('/accounting/exchange-rates'); fxRates.value = fx.items } catch (failure) { fxRates.value = []; error.value = message(failure) }
}
interface FxRevalRunLine {
  id: number; source_kind: string; source_id: number; source_reference: string;
  account_code: string; account_name: string; currency: string; foreign_balance: string;
  book_rate: string; closing_rate: string; carrying_base_amount: string;
  revalued_base_amount: string; unrealized_delta: string;
}
interface FxRevalRunRow {
  id: number; number: string; period: string; as_of_date: string; status: string;
  total_unrealized_gain: string; total_unrealized_loss: string; net_unrealized_delta: string;
  entry_id: number | null; reversal_entry_id: number | null; created_by: string; posted_by: string;
  lines_count: number; lines: FxRevalRunLine[];
}
const fxRevalSubTab = ref<'run' | 'history'>('run')
const fxRevalRuns = ref<FxRevalRunRow[]>([])
// v2.38.1 / v2.39.0 Flat Top-Level Screens State
const reconDomain = ref('all')
const reconAsOf = ref('')
const reconResult = ref<Record<string, any> | null>(null)
const reconStatusFilter = ref<'all' | 'CLEAN' | 'VARIANCE'>('all')
const ias34Start = ref(new Date().getFullYear() + '-01-01')
const ias34End = ref(new Date().toISOString().slice(0, 10))
const ias34Seasonality = ref('')
const ias34PolicyChanges = ref('')
const ias34Report = ref<Record<string, any> | null>(null)
const ifrs7AsOf = ref(new Date().toISOString().slice(0, 10))
const ifrs7Report = ref<Record<string, any> | null>(null)
const ifrs13AsOf = ref(new Date().toISOString().slice(0, 10))
const ifrs13LevelFilter = ref<'all' | 'level_1' | 'level_2' | 'level_3'>('all')
const ifrs13Report = ref<Record<string, any> | null>(null)
const ifrs13Form = ref({
  code: '',
  instrument_name: '',
  hierarchy_level: 'level_1',
  measurement_date: new Date().toISOString().slice(0, 10),
  valuation_technique: 'market_approach',
  opening_fair_value_base: '0.00',
  closing_fair_value_base: '',
  unobservable_inputs_note: '',
})

const reconRowsFiltered = computed(() => {
  const items: any[] = reconResult.value?.invariants ?? reconResult.value?.results ?? []
  if (reconStatusFilter.value === 'all') return items
  return items.filter(r => (reconStatusFilter.value === 'CLEAN' ? Number(r.variance ?? 0) === 0 : Number(r.variance ?? 0) !== 0))
})
const reconPaged = computed(() => filterAndPage('recon18', reconRowsFiltered.value, r => [r.index, r.name, r.key, r.subledger_total, r.gl_total, r.variance, r.status]))
const ifrs7AccountsList = computed(() => {
  const cats = ifrs7Report.value?.categories ?? {}
  const out: any[] = []
  for (const [cat, obj] of Object.entries(cats) as [string, any][]) {
    for (const acc of (obj?.accounts ?? [])) out.push({ category: cat, ...acc })
  }
  return out
})
const ifrs7Paged = computed(() => filterAndPage('ifrs7', ifrs7AccountsList.value, r => [r.category, r.code, r.name, r.carrying_amount]))
const ifrs13ItemsList = computed(() => {
  const lvls = ifrs13Report.value?.levels ?? {}
  const out: any[] = []
  for (const [lvl, obj] of Object.entries(lvls) as [string, any][]) {
    if (ifrs13LevelFilter.value !== 'all' && lvl !== ifrs13LevelFilter.value) continue
    for (const it of (obj?.items ?? [])) out.push({ level: lvl, ...it })
  }
  return out
})
const ias20Paged = computed(() => filterAndPage('ias20', ias20Grants.value, (r: any) => [r.code, r.title, r.grant_type, r.grant_date, r.status]))
const ias40Paged = computed(() => filterAndPage('ias40', ias40Properties.value, (r: any) => [r.code, r.name, r.measurement_model, r.acquisition_date, r.status]))
const ifrs5Paged = computed(() => filterAndPage('ifrs5', ifrs5Assets.value, (r: any) => [r.code, r.name, r.classification_date, r.status]))
const ifrs9Paged = computed(() => filterAndPage('ifrs9', ifrs9Hedges.value, (r: any) => [r.code, r.name, r.hedge_type, r.hedged_item_description, r.status]))
const ifrs2Paged = computed(() => filterAndPage('ifrs2', ifrs2Plans.value, (r: any) => [r.code, r.name, r.settlement_type, r.grant_date, r.status]))
const ias33Paged = computed(() => filterAndPage('ias33', ias33Capital.value, (r: any) => [r.code, r.name, r.share_class, r.effective_date]))
const ias28Paged = computed(() => filterAndPage('ias28', ias28Associates.value, (r: any) => [r.code, r.associate_name, r.acquisition_date, r.status]))
const ifrs3Paged = computed(() => filterAndPage('ifrs3', ifrs3Combinations.value, (r: any) => [r.code, r.acquiree_name, r.acquisition_date, r.status]))
const ifrs8Paged = computed(() => filterAndPage('ifrs8', ifrs8Segments.value, (r: any) => [r.code, r.name, r.segment_type, r.cost_center_prefix]))
const ias19Paged = computed(() => filterAndPage('ias19', ias19Plans.value, (r: any) => [r.code, r.name, r.plan_type]))
const ias24Paged = computed(() => filterAndPage('ias24', ias24Transactions.value, (r: any) => [r.related_party_name, r.nature, r.description, r.transaction_date]))
const ias10Paged = computed(() => filterAndPage('ias10', ias10Events.value, (r: any) => [r.code, r.title, r.event_type, r.event_date, r.status]))
const ias41Paged = computed(() => filterAndPage('ias41', ias41Assets.value, (r: any) => [r.code, r.name, r.category, r.acquisition_date, r.status]))
const ifrs18Paged = computed(() => filterAndPage('ifrs18', ifrs18Mpms.value, (r: any) => [r.code, r.name, r.subtotal_category, r.rationale]))
const ifrs13Paged = computed(() => filterAndPage('ifrs13', ifrs13ItemsList.value, r => [r.level, r.code, r.instrument_name, r.valuation_technique, r.closing_fair_value_base]))

async function loadSubledgerReconciliation() {
  const params = new URLSearchParams()
  if (reconDomain.value && reconDomain.value !== 'all') params.set('domain', reconDomain.value)
  if (reconAsOf.value) params.set('as_of', reconAsOf.value)
  const qs = params.toString() ? `?${params.toString()}` : ''
  reconResult.value = await api<Record<string, any>>(`/accounting/audit-subledger-reconciliation${qs}`)
}
async function loadIas34Report() {
  const params = new URLSearchParams({ start: ias34Start.value, end: ias34End.value })
  if (ias34Seasonality.value.trim()) params.set('seasonality_note', ias34Seasonality.value.trim())
  if (ias34PolicyChanges.value.trim()) params.set('accounting_policy_changes', ias34PolicyChanges.value.trim())
  ias34Report.value = await api<Record<string, any>>(`/accounting/ias34-interim-report?${params.toString()}`)
}
async function loadIfrs7Report() {
  const qs = ifrs7AsOf.value ? `?as_of=${encodeURIComponent(ifrs7AsOf.value)}` : ''
  ifrs7Report.value = await api<Record<string, any>>(`/accounting/ifrs7-disclosures${qs}`)
}
async function loadIfrs13Report() {
  const qs = ifrs13AsOf.value ? `?as_of=${encodeURIComponent(ifrs13AsOf.value)}` : ''
  ifrs13Report.value = await api<Record<string, any>>(`/accounting/ifrs13-fair-value${qs}`)
}
async function saveIfrs13Measurement() {
  await api('/accounting/ifrs13-fair-value', 'POST', { ledger_id: 1, ...ifrs13Form.value }, requestKey())
  ifrs13Form.value = {
    code: '',
    instrument_name: '',
    hierarchy_level: 'level_1',
    measurement_date: ifrs13AsOf.value || new Date().toISOString().slice(0, 10),
    valuation_technique: 'market_approach',
    opening_fair_value_base: '0.00',
    closing_fair_value_base: '',
    unobservable_inputs_note: '',
  }
  await loadIfrs13Report()
  notice.value = t('Record saved.')
}
const selectedRevalRun = ref<FxRevalRunRow | null>(null)
async function loadFxRevalRuns() {
  try {
    const res = await api<{runs: FxRevalRunRow[]}>('/accounting/fx-revaluation-runs')
    fxRevalRuns.value = res.runs ?? []
  } catch {
    fxRevalRuns.value = []
  }
}
const showInlineFxWizard = ref(false)
function openInlineFxWizardForReadiness() {
  if (periodReadiness.value?.period?.end) {
    fxRevalDate.value = periodReadiness.value.period.end
  }
  fxRevalResult.value = null
  showInlineFxWizard.value = true
  runFxRevaluation(true)
}
interface DepreciationPreviewItem {
  asset_id: number
  asset_tag: string
  asset_name: string
  site_id: number | null
  base_purchase_cost: string
  salvage_value: string
  useful_life_months: number
  accumulated_before: string
  depreciation_amount: string
  accumulated_after: string
  net_book_value_after: string
}
interface DepreciationRunRow {
  id: number
  number: string
  period_id: number
  period_start: string
  period_end: string
  run_date: string
  status: string
  expense_account_code: string
  expense_account_name: string
  accumulated_account_code: string
  accumulated_account_name: string
  assets_count: number
  total_amount: string
  entry_id: number
  entry_number: string
  created_by: string
  created_at: string
}
interface DepreciationPreviewReport {
  period: { id: number; start: string; end: string; closed_at: string | null }
  ledger_currency: string
  already_posted: boolean
  has_prior_runs?: boolean
  requires_supplementary_run?: boolean
  already_posted_count?: number
  already_posted_amount?: string
  existing_run: DepreciationRunRow | null
  assets_count: number
  total_amount: string
  expense_account_code: string
  accumulated_account_code: string
  items: DepreciationPreviewItem[]
}
const showInlineDepreciationWizard = ref(false)
const deprExpenseAccount = ref('DEPR-EXP')
const deprAccumulatedAccount = ref('ACCUM-DEPR')
const depreciationPreview = ref<DepreciationPreviewReport | null>(null)
const depreciationRuns = ref<DepreciationRunRow[]>([])
async function loadDepreciationRuns() {
  try {
    const res = await api<{ items: DepreciationRunRow[] }>('/accounting/depreciation-runs')
    depreciationRuns.value = res.items ?? []
  } catch {
    depreciationRuns.value = []
  }
}
function loadPeriodDepreciationPreview() {
  const pid = readinessPeriodId.value
  if (typeof pid !== 'number') return
  void run(async () => {
    const params = new URLSearchParams({
      expense_account: deprExpenseAccount.value.trim() || 'DEPR-EXP',
      accumulated_account: deprAccumulatedAccount.value.trim() || 'ACCUM-DEPR',
    })
    depreciationPreview.value = await api<DepreciationPreviewReport>(
      `/accounting/periods/${pid}/depreciation-preview?${params.toString()}`
    )
    await loadDepreciationRuns()
  })
}
function openInlineDepreciationWizardForReadiness() {
  depreciationPreview.value = null
  showInlineDepreciationWizard.value = true
  loadPeriodDepreciationPreview()
}
function postPeriodDepreciation() {
  const pid = readinessPeriodId.value
  if (typeof pid !== 'number') return
  void run(async () => {
    const res = await api<DepreciationRunRow>(`/accounting/periods/${pid}/depreciation-run`, 'POST', {
      expense_account: deprExpenseAccount.value.trim() || 'DEPR-EXP',
      accumulated_account: deprAccumulatedAccount.value.trim() || 'ACCUM-DEPR',
    })
    notice.value = `${res.number} · ${t('Journal entry')} · ${res.entry_number} · ${res.total_amount}`
    await loadPeriodDepreciationPreview()
    await loadPeriodReadiness(pid)
  })
}
function runFxRevaluation(dryRun: boolean) {
  void run(async () => {
    const res = await api<FxRevalResult>('/accounting/revalue-fx', 'POST', {
      as_of_date: fxRevalDate.value,
      dry_run: dryRun,
      auto_reverse_next_period: fxRevalAutoReverse.value,
      notes: fxRevalNotes.value.trim(),
    })
    fxRevalResult.value = res
    if (!dryRun) {
      const parts = [res.run_number, res.entry_number ? `${t('Journal entry')} · ${res.entry_number}` : '', res.reversal_entry_number ? `${t('Auto-reversal entry')} · ${res.reversal_entry_number}` : ''].filter(Boolean)
      notice.value = parts.length ? parts.join(' · ') : 'Changes saved.'
      await loadFxRevalRuns()
      if (typeof readinessPeriodId.value === 'number') {
        await loadPeriodReadiness(readinessPeriodId.value)
      }
    }
  })
}
function saveFxRate() {
  void run(async () => {
    const code = fxForm.value.from_currency.trim().toUpperCase()
    const payload = {...fxForm.value, from_currency: code, to_currency: fxForm.value.to_currency.trim().toUpperCase() || 'AED'}
    await api('/accounting/currencies', 'POST', {code, name: code, active: true})
    if (fxForm.value.id) {
      await api('/accounting/exchange-rates/' + fxForm.value.id, 'PATCH', payload)
    } else {
      await api('/accounting/exchange-rates', 'POST', payload)
    }
    await getSetup()
    fxForm.value = {from_currency: 'USD', to_currency: 'AED', rate: '', effective_date: '', rate_type: 'spot'}
    notice.value = 'Changes saved.'
  })
}
function saveRule() {
  void run(async () => {
    if (rule.value.id) {
      await api('/accounting/rules/' + rule.value.id, 'PATCH', rule.value)
    } else {
      await api('/accounting/rules', 'POST', rule.value)
    }
    await getSetup()
    rule.value = {kind: 'receipt'}
    notice.value = 'Changes saved.'
  })
}
function saveReference() {
  void run(async () => {
    if (refForm.value.id) {
      await api('/accounting/references/' + refForm.value.id, 'PATCH', refForm.value)
    } else {
      await api('/accounting/references', 'POST', refForm.value)
    }
    await getSetup()
    refForm.value = {kind: 'tax'}
    notice.value = 'Changes saved.'
  })
}
function toggleAccountActive(a: Account) {
  void run(async () => {
    await api('/accounting/accounts', 'POST', {...a, active: !a.active})
    await getSetup()
    notice.value = 'Changes saved.'
  })
}
function removeSetupItem(path: string, reset?: () => void) {
  if (!window.confirm(t('Delete this item?'))) return
  void run(async () => {
    await api('/accounting/' + path, 'DELETE')
    if (reset) reset()
    await getSetup()
    notice.value = 'Changes saved.'
  })
}
async function journals(before?: number) {
  const result = await api<{items: Entry[];count:number; next_before: number | null}>('/accounting/journals?' +queryPage()+ (before ? '&before=' + before : ''))
  rows.value = before ? [...rows.value, ...result.items] : result.items
  nextBefore.value = result.next_before;total.value=result.count
}
watchPaging([pg,ps,term],()=> (route.params.section==='postings'?postings():journals()).catch(e=>error.value=message(e)))
async function postings(before?: number) {
  const result = await api<{items: Posting[]; count: number; next_before: number | null}>('/accounting/postings?'+queryPage()+'&state=' + filter.value + (before ? '&before=' + before : ''))
  queue.value = before ? [...queue.value, ...result.items] : result.items
  queueBefore.value = result.next_before;total.value=result.count
  queueCount.value = result.count
}
function navigate(section: string) {
  void router.push('/accounting/' + section)
}
type IfrsStandardTab = 'ias20' | 'ias40' | 'ifrs5' | 'ifrs9' | 'ifrs2' | 'ias33' | 'ias28' | 'ifrs3' | 'ifrs8' | 'ias19' | 'ias24' | 'ias10' | 'ias41' | 'ifrs18'
const ifrsSubTab = ref<IfrsStandardTab>('ias20')
const ifrsPeriodId = ref<number | ''>('')
const ifrsPreview = ref<Record<string, unknown> | null>(null)
const ifrsRunResult = ref<Record<string, unknown> | null>(null)
const ias20Grants = ref<Array<Record<string, unknown>>>([])
const ias40Properties = ref<Array<Record<string, unknown>>>([])
const ifrs5Assets = ref<Array<Record<string, unknown>>>([])
const ifrs9Hedges = ref<Array<Record<string, unknown>>>([])
const ifrs2Plans = ref<Array<Record<string, unknown>>>([])
const ias33Capital = ref<Array<Record<string, unknown>>>([])
const ias28Associates = ref<Array<Record<string, unknown>>>([])
const ifrs3Combinations = ref<Array<Record<string, unknown>>>([])
const ifrs8Segments = ref<Array<Record<string, unknown>>>([])
const ias19Plans = ref<Array<Record<string, unknown>>>([])
const ias24Parties = ref<Array<Record<string, unknown>>>([])
const ias24Transactions = ref<Array<Record<string, unknown>>>([])
const ias10Events = ref<Array<Record<string, unknown>>>([])
const ias41Assets = ref<Array<Record<string, unknown>>>([])
const ifrs18Mpms = ref<Array<Record<string, unknown>>>([])
const epsProfitOverride = ref('')

const ias20Form = ref({ code: '', title: '', grant_type: 'asset', grant_amount_base: '', grant_date: '', useful_life_months: 60, conditions_met: true, notes: '' })
const ias40Form = ref({ code: '', name: '', measurement_model: 'fair_value', acquisition_date: '', initial_cost_base: '', latest_fair_value_base: '', useful_life_months: 240, notes: '' })
const ifrs5Form = ref({ code: '', name: '', classification_date: '', initial_carrying_amount_base: '', fair_value_less_costs_to_sell_base: '', is_discontinued_operation: false, notes: '' })
const ifrs9Form = ref({ code: '', name: '', hedge_type: 'cash_flow', hedged_item_description: '', notional_amount_base: '', designation_date: '', maturity_date: '', instrument_fv_change_base: '0.00', hedged_item_fv_change_base: '0.00', notes: '' })
const ifrs2Form = ref({ code: '', name: '', settlement_type: 'equity', grant_date: '', granted_units: '', grant_date_fair_value_base: '', vesting_months: 36, elapsed_months: 0, expected_forfeiture_rate_pct: '0.0000', current_fair_value_base: '', notes: '' })
const ias33Form = ref({ code: '', name: '', share_class: 'ordinary', shares_count: '', effective_date: '', weighting_factor: '1.0000', preference_dividend_base: '0.00', incremental_earnings_effect_base: '0.00', active: true })
const ias28Form = ref({ code: '', associate_name: '', ownership_pct: '25.0000', acquisition_date: '', initial_cost_base: '', notes: '' })
const ias28ShareProfit = ref('0.00')
const ias28Dividends = ref('0.00')
const ias28AuditReason = ref('')
const ias28ReceiptForm = ref({ associate_id: '', amount: '', receipt_date: '', declaration_id: '' })
const ifrs3AuditReason = ref('')
const ias19AuditReason = ref('')
const ias41AuditReason = ref('')
const ifrs3Form = ref({ code: '', acquiree_name: '', acquisition_date: '', ownership_acquired_pct: '100.0000', consideration_transferred_base: '', non_controlling_interest_base: '0.00', identifiable_net_assets_fv_base: '', notes: '' })
const ifrs8Form = ref({ code: '', name: '', segment_type: 'operating', cost_center_prefix: '', allocated_assets_base: '0.00', allocated_liabilities_base: '0.00', active: true })
const ias19Form = ref({ code: '', name: '', plan_type: 'eosb', discount_rate_pct: '4.5000', present_value_obligation_base: '0.00', plan_assets_fv_base: '0.00', current_service_cost_base: '0.00', actuarial_gain_loss_oci_base: '0.00', active: true })
const ias24PartyForm = ref({ code: '', name: '', relationship_type: 'kmp', tax_id: '', active: true })
const ias24TxForm = ref({ related_party_id: '', transaction_date: '', nature: 'goods_services', description: '', transaction_amount_base: '', outstanding_balance_base: '0.00', arms_length: true })
const ias10Form = ref({ code: '', title: '', event_date: '', event_type: 'non_adjusting', financial_impact_base: '0.00', description: '' })
const ias41Form = ref({ code: '', name: '', category: 'consumable_crops', acquisition_date: '', quantity: '1.00', carrying_amount_base: '', fair_value_less_costs_to_sell_base: '', notes: '' })
const ifrs18Form = ref({ code: '', name: '', subtotal_category: 'operating', adjustment_amount_base: '0.00', tax_effect_base: '0.00', nci_effect_base: '0.00', rationale: '', active: true })

function activeIfrsPeriodId(): number | undefined {
  if (typeof ifrsPeriodId.value === 'number') return ifrsPeriodId.value
  if (typeof readinessPeriodId.value === 'number') {
    ifrsPeriodId.value = readinessPeriodId.value
    return readinessPeriodId.value
  }
  const openP = config.value?.periods?.find(p => !p.closed_at) ?? config.value?.periods?.[0]
  if (openP) {
    ifrsPeriodId.value = openP.id
    return openP.id
  }
  return undefined
}

async function loadIfrsStandardsData() {
  const pid = activeIfrsPeriodId()
  const pidQuery = pid ? `&period_id=${pid}` : ''
  const [g, ip, hfs, hdg, sbp, eps, assoc, bc, seg, ben, rp, rptx, evt, bio, mpm] = await Promise.all([
    api<{items: Array<Record<string, unknown>>}>('/accounting/government-grants?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/investment-properties?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/held-for-sale?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/hedging-instruments?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/share-based-payments?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/share-capital?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/associate-investments?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/business-combinations?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/operating-segments?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/employee-benefit-plans?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/related-parties?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>(`/accounting/related-party-transactions?ledger_id=1${pidQuery}`),
    api<{items: Array<Record<string, unknown>>}>(`/accounting/subsequent-events?ledger_id=1${pidQuery}`),
    api<{items: Array<Record<string, unknown>>}>('/accounting/biological-assets?ledger_id=1'),
    api<{items: Array<Record<string, unknown>>}>('/accounting/ifrs18-mpms?ledger_id=1'),
  ])
  ias20Grants.value = g.items ?? []
  ias40Properties.value = ip.items ?? []
  ifrs5Assets.value = hfs.items ?? []
  ifrs9Hedges.value = hdg.items ?? []
  ifrs2Plans.value = sbp.items ?? []
  ias33Capital.value = eps.items ?? []
  ias28Associates.value = assoc.items ?? []
  ifrs3Combinations.value = bc.items ?? []
  ifrs8Segments.value = seg.items ?? []
  ias19Plans.value = ben.items ?? []
  ias24Parties.value = rp.items ?? []
  ias24Transactions.value = rptx.items ?? []
  ias10Events.value = evt.items ?? []
  ias41Assets.value = bio.items ?? []
  ifrs18Mpms.value = mpm.items ?? []
}

function submitIfrsEntity(kind: IfrsStandardTab | 'ias24_tx') {
  const pid = activeIfrsPeriodId()
  void run(async () => {
    if (kind === 'ias20') {
      await api('/accounting/government-grants', 'POST', { ledger_id: 1, ...ias20Form.value }, requestKey())
      ias20Form.value = { code: '', title: '', grant_type: 'asset', grant_amount_base: '', grant_date: '', useful_life_months: 60, conditions_met: true, notes: '' }
    } else if (kind === 'ias40') {
      const fv = ias40Form.value.latest_fair_value_base || ias40Form.value.initial_cost_base
      await api('/accounting/investment-properties', 'POST', { ledger_id: 1, ...ias40Form.value, latest_fair_value_base: fv }, requestKey())
      ias40Form.value = { code: '', name: '', measurement_model: 'fair_value', acquisition_date: '', initial_cost_base: '', latest_fair_value_base: '', useful_life_months: 240, notes: '' }
    } else if (kind === 'ifrs5') {
      await api('/accounting/held-for-sale', 'POST', { ledger_id: 1, ...ifrs5Form.value }, requestKey())
      ifrs5Form.value = { code: '', name: '', classification_date: '', initial_carrying_amount_base: '', fair_value_less_costs_to_sell_base: '', is_discontinued_operation: false, notes: '' }
    } else if (kind === 'ifrs9') {
      await api('/accounting/hedging-instruments', 'POST', { ledger_id: 1, ...ifrs9Form.value }, requestKey())
      ifrs9Form.value = { code: '', name: '', hedge_type: 'cash_flow', hedged_item_description: '', notional_amount_base: '', designation_date: '', maturity_date: '', instrument_fv_change_base: '0.00', hedged_item_fv_change_base: '0.00', notes: '' }
    } else if (kind === 'ifrs2') {
      const payload: Record<string, unknown> = { ledger_id: 1, ...ifrs2Form.value }
      if (!payload.current_fair_value_base) delete payload.current_fair_value_base
      await api('/accounting/share-based-payments', 'POST', payload, requestKey())
      ifrs2Form.value = { code: '', name: '', settlement_type: 'equity', grant_date: '', granted_units: '', grant_date_fair_value_base: '', vesting_months: 36, elapsed_months: 0, expected_forfeiture_rate_pct: '0.0000', current_fair_value_base: '', notes: '' }
    } else if (kind === 'ias33') {
      await api('/accounting/share-capital', 'POST', { ledger_id: 1, ...ias33Form.value }, requestKey())
      ias33Form.value = { code: '', name: '', share_class: 'ordinary', shares_count: '', effective_date: '', weighting_factor: '1.0000', preference_dividend_base: '0.00', incremental_earnings_effect_base: '0.00', active: true }
    } else if (kind === 'ias28') {
      await api('/accounting/associate-investments', 'POST', { ledger_id: 1, ...ias28Form.value }, requestKey())
      ias28Form.value = { code: '', associate_name: '', ownership_pct: '25.0000', acquisition_date: '', initial_cost_base: '', notes: '' }
    } else if (kind === 'ifrs3') {
      await api('/accounting/business-combinations', 'POST', { ledger_id: 1, ...ifrs3Form.value }, requestKey())
      ifrs3Form.value = { code: '', acquiree_name: '', acquisition_date: '', ownership_acquired_pct: '100.0000', consideration_transferred_base: '', non_controlling_interest_base: '0.00', identifiable_net_assets_fv_base: '', notes: '' }
    } else if (kind === 'ifrs8') {
      await api('/accounting/operating-segments', 'POST', { ledger_id: 1, ...ifrs8Form.value }, requestKey())
      ifrs8Form.value = { code: '', name: '', segment_type: 'operating', cost_center_prefix: '', allocated_assets_base: '0.00', allocated_liabilities_base: '0.00', active: true }
    } else if (kind === 'ias19') {
      await api('/accounting/employee-benefit-plans', 'POST', { ledger_id: 1, ...ias19Form.value }, requestKey())
      ias19Form.value = { code: '', name: '', plan_type: 'eosb', discount_rate_pct: '4.5000', present_value_obligation_base: '0.00', plan_assets_fv_base: '0.00', current_service_cost_base: '0.00', actuarial_gain_loss_oci_base: '0.00', active: true }
    } else if (kind === 'ias24') {
      await api('/accounting/related-parties', 'POST', { ledger_id: 1, ...ias24PartyForm.value }, requestKey())
      ias24PartyForm.value = { code: '', name: '', relationship_type: 'kmp', tax_id: '', active: true }
    } else if (kind === 'ias24_tx') {
      if (!pid) return
      await api('/accounting/related-party-transactions', 'POST', { ledger_id: 1, period_id: pid, ...ias24TxForm.value }, requestKey())
      ias24TxForm.value = { related_party_id: '', transaction_date: '', nature: 'goods_services', description: '', transaction_amount_base: '', outstanding_balance_base: '0.00', arms_length: true }
    } else if (kind === 'ias10') {
      if (!pid) return
      await api('/accounting/subsequent-events', 'POST', { ledger_id: 1, period_id: pid, ...ias10Form.value }, requestKey())
      ias10Form.value = { code: '', title: '', event_date: '', event_type: 'non_adjusting', financial_impact_base: '0.00', description: '' }
    } else if (kind === 'ias41') {
      await api('/accounting/biological-assets', 'POST', { ledger_id: 1, ...ias41Form.value }, requestKey())
      ias41Form.value = { code: '', name: '', category: 'consumable_crops', acquisition_date: '', quantity: '1.00', carrying_amount_base: '', fair_value_less_costs_to_sell_base: '', notes: '' }
    } else if (kind === 'ifrs18') {
      await api('/accounting/ifrs18-mpms', 'POST', { ledger_id: 1, ...ifrs18Form.value }, requestKey())
      ifrs18Form.value = { code: '', name: '', subtotal_category: 'operating', adjustment_amount_base: '0.00', tax_effect_base: '0.00', nci_effect_base: '0.00', rationale: '', active: true }
    }
    await loadIfrsStandardsData()
    notice.value = t('Record saved.')
  })
}

function previewIfrsPeriod(kind: IfrsStandardTab) {
  const pid = activeIfrsPeriodId()
  if (!pid) return
  const slugMap: Partial<Record<IfrsStandardTab, string>> = {
    ias20: 'government-grants-preview',
    ias40: 'investment-properties-preview',
    ifrs5: 'held-for-sale-preview',
    ifrs9: 'hedges-preview',
    ifrs2: 'sbp-preview',
    ias33: 'eps-preview',
    ias28: 'associates-preview',
    ifrs8: 'segment-report',
    ias19: 'employee-benefits-preview',
    ias24: 'related-party-disclosures',
    ias41: 'biological-assets-preview',
    ifrs18: 'ifrs18-statement',
  }
  const slug = slugMap[kind]
  if (!slug) return
  const qs = kind === 'ias33' && epsProfitOverride.value.trim() ? `?net_profit_override=${encodeURIComponent(epsProfitOverride.value.trim())}` : ''
  void run(async () => {
    ifrsPreview.value = await api<Record<string, unknown>>(`/accounting/periods/${pid}/${slug}${qs}`)
  })
}

function executeIfrsPeriod(kind: IfrsStandardTab) {
  const pid = activeIfrsPeriodId()
  if (!pid) return
  const slugMap: Partial<Record<IfrsStandardTab, string>> = {
    ias20: 'government-grants-run',
    ias40: 'investment-properties-run',
    ifrs5: 'held-for-sale-run',
    ifrs9: 'hedges-run',
    ifrs2: 'sbp-run',
    ias33: 'eps-run',
    ias28: 'associates-run',
    ias19: 'employee-benefits-run',
    ias41: 'biological-assets-run',
  }
  const slug = slugMap[kind]
  if (!slug) return
  let bodyPayload: Record<string, unknown> = {}
  if (kind === 'ias33' && epsProfitOverride.value.trim()) {
    bodyPayload = { net_profit_override: epsProfitOverride.value.trim() }
  } else if (kind === 'ias28') {
    const shares: Record<string, string> = {}
    const divs: Record<string, string> = {}
    for (const inv of ias28Associates.value) {
      const code = String(inv.code ?? '')
      if (code) {
        shares[code] = ias28ShareProfit.value || '0.00'
        divs[code] = ias28Dividends.value || '0.00'
      }
    }
    bodyPayload = {
      profit_shares: shares,
      dividends: divs,
      ...(ias28AuditReason.value.trim() ? { audit_reason: ias28AuditReason.value.trim() } : {}),
    }
  } else if (kind === 'ias19' && ias19AuditReason.value.trim()) {
    bodyPayload = { audit_reason: ias19AuditReason.value.trim() }
  } else if (kind === 'ias41' && ias41AuditReason.value.trim()) {
    bodyPayload = { audit_reason: ias41AuditReason.value.trim() }
  }
  void run(async () => {
    ifrsRunResult.value = await api<Record<string, unknown>>(`/accounting/periods/${pid}/${slug}`, 'POST', bodyPayload, requestKey())
    await loadIfrsStandardsData()
    if (typeof readinessPeriodId.value === 'number') await loadPeriodReadiness(readinessPeriodId.value)
    notice.value = t('Period run executed.')
  })
}

function receiveAssociateDividendAction() {
  const assocId = ias28ReceiptForm.value.associate_id
  if (!assocId || !ias28ReceiptForm.value.amount) return
  const pid = activeIfrsPeriodId()
  const payload: Record<string, unknown> = {
    amount: ias28ReceiptForm.value.amount,
    ...(pid ? { period_id: pid } : {}),
    ...(ias28ReceiptForm.value.receipt_date ? { receipt_date: ias28ReceiptForm.value.receipt_date } : {}),
    ...(ias28ReceiptForm.value.declaration_id.trim() ? { declaration_id: Number(ias28ReceiptForm.value.declaration_id.trim()) } : {}),
  }
  void run(async () => {
    ifrsRunResult.value = await api<Record<string, unknown>>(`/accounting/associate-investments/${assocId}/receive-dividend`, 'POST', payload, requestKey())
    ias28ReceiptForm.value = { associate_id: assocId, amount: '', receipt_date: '', declaration_id: '' }
    await loadIfrsStandardsData()
    if (typeof readinessPeriodId.value === 'number') await loadPeriodReadiness(readinessPeriodId.value)
    notice.value = t('Period run executed.')
  })
}

function postBusinessCombinationAction(id: unknown) {
  const pid = activeIfrsPeriodId()
  const payload: Record<string, unknown> = {
    ...(pid ? { period_id: pid } : {}),
    ...(ifrs3AuditReason.value.trim() ? { audit_reason: ifrs3AuditReason.value.trim() } : {}),
  }
  void run(async () => {
    ifrsRunResult.value = await api<Record<string, unknown>>(`/accounting/business-combinations/${id}/post`, 'POST', payload, requestKey())
    await loadIfrsStandardsData()
    if (typeof readinessPeriodId.value === 'number') await loadPeriodReadiness(readinessPeriodId.value)
    notice.value = t('Period run executed.')
  })
}

function resolveSubsequentEventAction(id: unknown) {
  void run(async () => {
    ifrsRunResult.value = await api<Record<string, unknown>>(`/accounting/subsequent-events/${id}/resolve`, 'POST', {}, requestKey())
    await loadIfrsStandardsData()
    if (typeof readinessPeriodId.value === 'number') await loadPeriodReadiness(readinessPeriodId.value)
    notice.value = t('Record saved.')
  })
}

function showSetup(section: string) {
  setupForm.value = section
  navigate(section)
}
function openEntry(id: number) {
  void router.push({path: '/accounting/journals', query: {entry: id}})
}
function newDraft(row?: Entry, reverse = false) {
  saveRequest = createRequest()
  draft.value = row ? {date: row.date, description: reverse ? '' : row.description,
    lines: row.lines.map(line => ({...line})), ...(reverse ? {reverse: row.id} : {id: row.id, revision: row.revision})}
    : {date: '', description: '', lines: [blankLine(), blankLine()]}
}
function saveDraft() {
  void run(async () => {
    const data = draft.value!
    if (data.reverse) {
      entry.value = await saveRequest<Entry>('/accounting/journals/' + data.reverse + '/reverse',
        {date: data.date, description: data.description})
    } else if (data.id) {
      entry.value = await api<Entry>('/accounting/journals/' + data.id, 'PATCH', data)
    } else {
      entry.value = await saveRequest<Entry>('/accounting/journals', data)
    }
    draft.value = undefined
    await journals()
    notice.value = 'Journal draft saved.'
  })
}
function post() {
  void run(async () => {
    if (!entry.value) return
    entry.value = await api<Entry>('/accounting/journals/' + entry.value.id + '/post', 'POST', {revision: entry.value.revision})
    await journals()
    notice.value = 'Journal posted.'
  })
}
function saveConfig(path: string, payload: object, reset?: () => void) {
  void run(async () => {
    await api('/accounting/' + path, 'POST', payload)
    if (reset) reset()
    await getSetup()
    opening.value = undefined
    notice.value = 'Changes saved.'
  })
}
function openPeriod() {
  if (periodStart.value) { saveConfig('periods', {start: periodStart.value}); void loadGovernanceSummary(); void loadGovernancePolicy() }
}
async function loadPeriodAuditLogs(periodId: number) {
  periodAuditLoading.value = true
  try {
    const res = await api<{logs: PeriodAuditLogEntry[]}>('/accounting/periods/' + periodId + '/audit-log')
    periodAuditLogs.value = res.logs ?? []
  } catch {
    periodAuditLogs.value = []
  } finally {
    periodAuditLoading.value = false
  }
}
function buildGovernanceQuery(exportCsv = false): string {
  const params = new URLSearchParams()
  const yr = govYearFilter.value.trim()
  if (yr) params.set('year', yr)
  if (govActionFilter.value) params.set('action', govActionFilter.value)
  const act = govActorFilter.value.trim()
  if (act) params.set('actor', act)
  if (govOverridesOnly.value) params.set('overrides_only', 'true')
  if (exportCsv) params.set('export', 'csv')
  const qs = params.toString()
  return qs ? '?' + qs : ''
}
const governanceCsvUrl = computed(() => '/api/accounting/periods/governance-summary' + buildGovernanceQuery(true))
async function loadGovernanceSummary() {
  governanceLoading.value = true
  try {
    governanceSummary.value = await api<GovernanceSummaryReport>(
      '/accounting/periods/governance-summary' + buildGovernanceQuery(false)
    )
  } catch {
    governanceSummary.value = null
  } finally {
    governanceLoading.value = false
  }
}
type GovernancePolicy = {
  require_override_reason: boolean
  min_governance_reason_length: number
  enforce_reopen_sod: boolean
  emit_governance_outbox_alerts: boolean
}
const governancePolicy = ref<GovernancePolicy>({
  require_override_reason: true,
  min_governance_reason_length: 8,
  enforce_reopen_sod: false,
  emit_governance_outbox_alerts: true,
})
const governancePolicySaving = ref(false)
async function loadGovernancePolicy() {
  try {
    governancePolicy.value = await api<GovernancePolicy>('/accounting/periods/governance-policy')
  } catch {
    // Keep defaults if unavailable
  }
}
async function saveGovernancePolicy() {
  governancePolicySaving.value = true
  error.value = ''
  notice.value = ''
  try {
    governancePolicy.value = await api<GovernancePolicy>(
      '/accounting/periods/governance-policy',
      'POST',
      governancePolicy.value
    )
    notice.value = 'Governance policy updated.'
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    governancePolicySaving.value = false
  }
}
async function loadPeriodReadiness(explicitId?: number) {
  const targetId = explicitId ?? (typeof readinessPeriodId.value === 'number' ? readinessPeriodId.value : undefined)
  if (!targetId) {
    periodReadiness.value = null
    periodAuditLogs.value = []
    return
  }
  readinessPeriodId.value = targetId
  readinessLoading.value = true
  try {
    periodReadiness.value = await api<PeriodReadinessReport>('/accounting/periods/' + targetId + '/readiness')
    await loadPeriodAuditLogs(targetId)
  } catch (err: unknown) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    readinessLoading.value = false
  }
}
function nextDayIso(isoDate: string): string {
  const [y, m, d] = isoDate.split('-').map(Number)
  const dt = new Date(Date.UTC(y, (m || 1) - 1, (d || 1) + 1))
  return dt.toISOString().slice(0, 10)
}
const nextOpenPeriodAfterSelected = computed(() => {
  const cur = periodReadiness.value?.period
  const list = config.value?.periods ?? []
  if (!cur) return null
  const openAfter = list
    .filter(p => !p.closed_at && p.start > cur.end)
    .sort((a, b) => a.start.localeCompare(b.start))
  return openAfter[0] ?? null
})
function onReadinessPeriodChange() {
  showInlineFxWizard.value = false
  fxRevalResult.value = null
  void loadPeriodReadiness()
}
function openNextPeriodFromReadiness() {
  const cur = periodReadiness.value?.period
  if (!cur) return
  const nextStart = nextDayIso(cur.end)
  void run(async () => {
    const created = await api<{id: number}>('/accounting/periods', 'POST', {start: nextStart})
    await getSetup()
    if (created?.id) {
      await loadPeriodReadiness(created.id)
    }
    notice.value = 'Next financial period opened.'
  })
}
function closePeriodWithCheck(periodId: number) {
  const rep = periodReadiness.value && periodReadiness.value.period.id === periodId ? periodReadiness.value : null
  let acknowledgeWarnings = false
  let reason = ''
  if (rep && rep.warnings_count > 0) {
    const ok = window.confirm(
      t('This period has audit warnings. Are you sure you want to close it?')
    )
    if (!ok) return
    acknowledgeWarnings = true
    const minLen = governancePolicy.value.min_governance_reason_length || 3
    const promptLabel = governancePolicy.value.require_override_reason
      ? t('Mandatory override justification for audit log:')
      : t('Optional override note for audit log:')
    const note = window.prompt(promptLabel, '')
    if (note === null) return
    reason = note.trim()
    if (governancePolicy.value.require_override_reason && reason.length < minLen) {
      error.value = t('Override justification must meet the minimum governance length.') + ` (${minLen})`
      return
    }
  }
  void run(async () => {
    await api('/accounting/periods/' + periodId + '/close', 'POST', {
      acknowledge_warnings: acknowledgeWarnings,
      reason,
    })
    await getSetup()
    const closedPeriod = config.value?.periods?.find(p => p.id === periodId)
    const nextOpen = closedPeriod
      ? (config.value?.periods ?? [])
          .filter(p => !p.closed_at && p.start > closedPeriod.end)
          .sort((a, b) => a.start.localeCompare(b.start))[0]
      : undefined
    if (nextOpen) {
      await loadPeriodReadiness(nextOpen.id)
      notice.value = 'Period closed. Switched readiness audit to next open period.'
    } else {
      await loadPeriodReadiness(periodId)
      notice.value = 'Period closed.'
    }
  })
}
function reopenPeriodWithReason(periodId: number) {
  const input = window.prompt(t('Enter reason for reopening this financial period:'))
  if (input === null) return
  const reason = input.trim()
  const minLen = Math.max(3, governancePolicy.value.min_governance_reason_length || 3)
  if (reason.length < minLen) {
    error.value = t('Enter a reason (at least 3 characters) to reopen this closed financial period.') + ` (${minLen})`
    return
  }
  void run(async () => {
    await api('/accounting/periods/' + periodId + '/reopen', 'POST', {reason})
    await getSetup()
    await loadPeriodReadiness(periodId)
    await loadGovernanceSummary()
    void loadGovernancePolicy()
    notice.value = 'Period reopened.'
  })
}
function navigateToAuditTarget(section: string) {
  if (section === 'postings') {
    navigate('postings')
  } else if (section === 'journals') {
    navigate('journals')
  } else if (section === 'revaluation') {
    showSetup('revaluation')
  } else if (section === 'depreciation') {
    openInlineDepreciationWizardForReadiness()
  } else if (section === 'amortization') {
    if (typeof readinessPeriodId.value === 'number') {
      amortRunPeriodId.value = readinessPeriodId.value
    }
    showSetup('amortization')
    void loadAmortizationSchedules()
  } else if (section === 'prepayments') {
    statement.value = 'provenance'
    provenanceExceptionsOnly.value = true
    if (typeof readinessPeriodId.value === 'number') {
      provenancePeriodId.value = readinessPeriodId.value
    }
    navigate('reports')
  } else if (['government_grants', 'investment_properties', 'held_for_sale', 'hedges', 'sbp', 'eps', 'standards'].includes(section)) {
    const subMap: Record<string, string> = {
      government_grants: 'ias20',
      investment_properties: 'ias40',
      held_for_sale: 'ifrs5',
      hedges: 'ifrs9',
      sbp: 'ifrs2',
      eps: 'ias33',
      standards: 'ias20',
    }
    if (typeof readinessPeriodId.value === 'number') {
      ifrsPeriodId.value = readinessPeriodId.value
    }
    navigate(subMap[section] ?? 'ias20')
  }
}
function readinessCheckTitle(key: string) {
  if (key === 'prior_open_periods') return t('Sequential period order')
  if (key === 'pending_postings') return t('Pending postings')
  if (key === 'draft_entries') return t('Draft journal entries')
  if (key === 'unposted_fx_revaluation') return t('Unposted FX revaluation runs')
  if (key === 'orphan_fx') return t('Orphan FX & parity')
  if (key === 'missing_fx_revaluation') return t('Period-end FX revaluation coverage')
  if (key === 'provenance_exceptions') return t('Prepayment provenance')
  if (key === 'unposted_period_depreciation') return t('Period-end asset depreciation')
  if (key === 'unposted_period_amortization') return t('Period-end amortization schedules')
  if (key === 'unamortized_government_grants') return t('Period-end government grants recognition (IAS 20)')
  if (key === 'unvalued_investment_properties') return t('Period-end investment property valuation (IAS 40)')
  if (key === 'unassessed_held_for_sale_assets') return t('Period-end held-for-sale assessment (IFRS 5)')
  if (key === 'unassessed_hedge_instruments') return t('Period-end hedge effectiveness assessment (IFRS 9)')
  if (key === 'unvested_share_based_payments') return t('Period-end share-based payment vesting (IFRS 2)')
  if (key === 'uncomputed_earnings_per_share') return t('Period-end earnings per share computation (IAS 33)')
  return t(key)
}
function cutover(activate = false) {
  void run(async () => {
    if (!activate) {
      opening.value = await api<Preview>('/accounting/cutover', 'POST', {cutoff: cutoff.value})
      accept.value = false
    } else {
      await api('/accounting/cutover', 'POST', {cutoff: opening.value!.cutoff, token: opening.value!.token})
      await getSetup()
      opening.value = undefined
      notice.value = 'Accounting activated.'
    }
  })
}
function retry() {
  void run(async () => {
    if (!retryRow.value) return
    const result = await api<Posting>('/accounting/postings/' + retryRow.value.id + '/retry', 'POST', {
      date: retryDate.value || undefined, reason: retryReason.value,
    })
    if (result.state !== 'pending') { retryRow.value = undefined; notice.value = 'Posting processed.' }
    else error.value = explain(result.error)
    await postings()
  })
}
function buildAssetRegisterQuery(): URLSearchParams {
  const q = new URLSearchParams()
  if (dateFrom.value) q.set('date_from', dateFrom.value)
  if (dateTo.value) q.set('date_to', dateTo.value)
  if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
  if (assetRegisterStatus.value && assetRegisterStatus.value !== 'all') q.set('status', assetRegisterStatus.value)
  if (assetRegisterGroupBy.value && assetRegisterGroupBy.value !== 'none') q.set('group_by', assetRegisterGroupBy.value)
  return q
}
async function downloadAssetRegisterCsv() {
  const q = buildAssetRegisterQuery()
  q.set('format', 'csv')
  const response = await fetch('/api/accounting/reports/asset-register?' + q.toString())
  if (!response.ok) {
    let errMsg = 'Export failed.'
    try {
      const body = await response.json()
      errMsg = body.error || body.detail || errMsg
    } catch {}
    throw new Error(errMsg)
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = `asset_register_${dateFrom.value || 'start'}_${dateTo.value || 'end'}.csv`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function loadAmortizationSchedules() {
  const q = new URLSearchParams()
  if (amortStatusFilter.value !== 'all') q.set('status', amortStatusFilter.value)
  const qs = q.toString()
  const res = await api<{items: AmortizationScheduleRow[]}>('/accounting/amortization-schedules' + (qs ? '?' + qs : ''))
  amortizationSchedules.value = res.items ?? []
  if (selectedAmortSchedule.value) {
    await inspectAmortizationSchedule(selectedAmortSchedule.value.id)
  }
}
async function inspectAmortizationSchedule(id: number) {
  selectedAmortSchedule.value = await api<AmortizationScheduleRow>(`/accounting/amortization-schedules/${id}`)
}
function createAmortizationSchedule() {
  void run(async () => {
    await api('/accounting/amortization-schedules', 'POST', {
      name: amortForm.value.name.trim(),
      kind: amortForm.value.kind,
      method: amortForm.value.method,
      total_amount: amortForm.value.total_amount,
      start_date: amortForm.value.start_date,
      duration_months: Number(amortForm.value.duration_months),
      asset_or_liability_account_id: Number(amortForm.value.asset_or_liability_account_id),
      recognition_account_id: Number(amortForm.value.recognition_account_id),
      site_id: amortForm.value.site_id === '' ? null : Number(amortForm.value.site_id),
      notes: amortForm.value.notes.trim(),
    })
    amortForm.value = {
      name: '',
      kind: 'prepaid_expense',
      method: 'straight_line',
      total_amount: '',
      start_date: '',
      duration_months: 12,
      asset_or_liability_account_id: '',
      recognition_account_id: '',
      site_id: '',
      notes: '',
    }
    await loadAmortizationSchedules()
    notice.value = 'Amortization schedule created.'
  })
}
function cancelAmortizationSchedule(id: number) {
  if (!window.confirm(t('Cancel remaining unposted lines of this amortization schedule?'))) return
  void run(async () => {
    await api(`/accounting/amortization-schedules/${id}/cancel`, 'POST', {})
    await loadAmortizationSchedules()
    notice.value = 'Amortization schedule cancelled.'
  })
}
function runPeriodAmortization() {
  const pid = amortRunPeriodId.value
  if (!pid) return
  void run(async () => {
    const res = await api<{number: string; entry_number?: string; total_amount: string; lines_posted: number}>(
      `/accounting/periods/${pid}/amortization-run`,
      'POST',
      {}
    )
    notice.value = `${res.number} · ${res.lines_posted} ${t('lines')} · ${res.total_amount}`
    await loadAmortizationSchedules()
    if (typeof readinessPeriodId.value === 'number') {
      await loadPeriodReadiness(readinessPeriodId.value)
    }
  })
}
function buildComparativeQuery(exportCsv = false): URLSearchParams {
  const q = new URLSearchParams({
    current_start: dateFrom.value,
    current_end: dateTo.value,
    prior_start: priorDateFrom.value,
    prior_end: priorDateTo.value,
  })
  if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
  if (budgetVersionId.value !== '') q.set('budget_version_id', String(budgetVersionId.value))
  if (exportCsv) q.set('export', 'csv')
  return q
}
async function downloadComparativeCsv() {
  const endpoint = statement.value === 'comparative_balance_sheet'
    ? '/api/accounting/reports/comparative-balance-sheet?'
    : '/api/accounting/reports/comparative-income-statement?'
  const response = await fetch(endpoint + buildComparativeQuery(true).toString())
  if (!response.ok) {
    let errMsg = 'Export failed.'
    try {
      const body = await response.json()
      errMsg = body.error || body.detail || errMsg
    } catch {}
    throw new Error(errMsg)
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = `${statement.value}_${dateFrom.value}_${dateTo.value}.csv`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function downloadV224Csv(endpoint: string, filename: string, extraParams: Record<string, string> = {}) {
  const q = new URLSearchParams({ start: dateFrom.value, end: dateTo.value, format: 'csv', ...extraParams })
  if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
  const response = await fetch(endpoint + '?' + q.toString())
  if (!response.ok) throw new Error('Export failed.')
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
async function submitVatFiling(markFiled: boolean) {
  await run(async () => {
    await api('/accounting/vat-filings', 'POST', {
      date_from: dateFrom.value,
      date_to: dateTo.value,
      site_id: reportSiteId.value !== '' ? Number(reportSiteId.value) : null,
      reference: vatFilingRef.value,
      notes: vatFilingNotes.value,
      mark_filed: markFiled,
    })
    vatFilingRef.value = ''
    vatFilingNotes.value = ''
    loadReport()
  })
}
async function finalizeVatFiling(filingId: number) {
  await run(async () => {
    await api(`/accounting/vat-filings/${filingId}/submit`, 'POST', {})
    loadReport()
  })
}
async function createIntercompanyRule() {
  await run(async () => {
    await api('/accounting/intercompany-rules', 'POST', {
      code: newIcRule.value.code,
      name: newIcRule.value.name,
      elimination_kind: newIcRule.value.elimination_kind,
      source_account_id: Number(newIcRule.value.source_account_id),
      reciprocal_account_id: Number(newIcRule.value.reciprocal_account_id),
    })
    newIcRule.value = { code: '', name: '', elimination_kind: 'income_statement', source_account_id: '', reciprocal_account_id: '' }
    loadReport()
  })
}
async function deleteIntercompanyRule(ruleId: number) {
  await run(async () => {
    await api(`/accounting/intercompany-rules/${ruleId}`, 'DELETE')
    loadReport()
  })
}
function loadReport() {
  void run(async () => {
    if (statement.value === 'asset-register') {
      const q = buildAssetRegisterQuery()
      assetRegisterReport.value = await api<AssetRegisterReport>('/accounting/reports/asset-register?' + q.toString())
      fxExposure.value = undefined
      report.value = undefined
      return
    }
    if (statement.value === 'fx_exposure') {
      const query = new URLSearchParams({as_of: dateTo.value})
      if (dateFrom.value) query.set('start', dateFrom.value)
      if (reportSiteId.value !== '') query.set('site', String(reportSiteId.value))
      fxExposure.value = await api<FxExposureReport>('/accounting/reports/fx_exposure?' + query)
      report.value = undefined
      return
    }
    if (statement.value === 'prepayment_provenance') {
      const pQuery = new URLSearchParams({limit: '200'})
      const lQuery = new URLSearchParams({limit: '200'})
      if (reportSiteId.value !== '') {
        pQuery.set('site_id', String(reportSiteId.value))
        lQuery.set('site_id', String(reportSiteId.value))
      }
      if (provenanceSourceFilter.value) pQuery.set('source', provenanceSourceFilter.value)
      if (provenanceExceptionsOnly.value) pQuery.set('exceptions_only', '1')
      if (provenancePeriodId.value) {
        pQuery.set('period_id', String(provenancePeriodId.value))
        lQuery.set('period_id', String(provenancePeriodId.value))
      }
      if (provenanceDateFrom.value) {
        pQuery.set('date_from', provenanceDateFrom.value)
        lQuery.set('date_from', provenanceDateFrom.value)
      }
      if (provenanceDateTo.value) {
        pQuery.set('date_to', provenanceDateTo.value)
        lQuery.set('date_to', provenanceDateTo.value)
      }
      const [provRes, linksRes] = await Promise.all([
        api<ProvenanceReport>('/accounting/prepayment-provenance?' + pQuery),
        api<{count: number; links: FxAdjustmentLinkRow[]}>('/accounting/fx-adjustment-links?' + lQuery),
      ])
      provenanceReport.value = provRes
      fxAdjLinks.value = linksRes.links
      fxExposure.value = undefined
      report.value = undefined
      return
    }
    if (statement.value === 'cash_flow') {
      const q = new URLSearchParams({ start: dateFrom.value, end: dateTo.value })
      if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
      if (priorDateFrom.value && priorDateTo.value) {
        q.set('prior_start', priorDateFrom.value)
        q.set('prior_end', priorDateTo.value)
      }
      cashFlowReport.value = await api<any>('/accounting/reports/cash-flow?' + q.toString())
      report.value = undefined
      fxExposure.value = undefined
      assetRegisterReport.value = undefined
      comparativeReport.value = null
      vatReturnReport.value = null
      consolidatedReport.value = null
      return
    }
    if (statement.value === 'vat_return') {
      const q = new URLSearchParams({ start: dateFrom.value, end: dateTo.value })
      if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
      const [repData, filingsData] = await Promise.all([
        api<any>('/accounting/reports/vat-return?' + q.toString()),
        api<{ filings: any[] }>('/accounting/vat-filings'),
      ])
      vatReturnReport.value = repData
      vatFilings.value = filingsData.filings ?? []
      report.value = undefined
      fxExposure.value = undefined
      assetRegisterReport.value = undefined
      comparativeReport.value = null
      cashFlowReport.value = null
      consolidatedReport.value = null
      return
    }
    if (statement.value === 'consolidated_statements') {
      const q = new URLSearchParams({ statement: consolidatedStatementKind.value, end: dateTo.value })
      if (consolidatedStatementKind.value === 'income_statement') q.set('start', dateFrom.value)
      const [consData, rulesData] = await Promise.all([
        api<any>('/accounting/reports/consolidated-statements?' + q.toString()),
        api<{ rules: any[] }>('/accounting/intercompany-rules'),
      ])
      consolidatedReport.value = consData
      intercompanyRules.value = rulesData.rules ?? []
      report.value = undefined
      fxExposure.value = undefined
      assetRegisterReport.value = undefined
      comparativeReport.value = null
      cashFlowReport.value = null
      vatReturnReport.value = null
      return
    }
    cashFlowReport.value = null
    vatReturnReport.value = null
    consolidatedReport.value = null
    if (statement.value === 'comparative_income_statement' || statement.value === 'comparative_balance_sheet') {
      const ep = statement.value === 'comparative_balance_sheet'
        ? '/accounting/reports/comparative-balance-sheet?'
        : '/accounting/reports/comparative-income-statement?'
      comparativeReport.value = await api<ComparativeStatementReport>(ep + buildComparativeQuery(false).toString())
      report.value = undefined
      fxExposure.value = undefined
      assetRegisterReport.value = undefined
      return
    }
    comparativeReport.value = null
    const query = new URLSearchParams({start: dateFrom.value, end: dateTo.value})
    if (accountId.value) query.set('account_id', String(accountId.value))
    fxExposure.value = undefined
    report.value = await api<Report>('/accounting/reports/' + statement.value + '?' + query)
  })
}
function buildProvenanceQuery(includeReportFilters: boolean): URLSearchParams {
  const q = new URLSearchParams()
  if (reportSiteId.value !== '') q.set('site_id', String(reportSiteId.value))
  if (provenancePeriodId.value) q.set('period_id', String(provenancePeriodId.value))
  if (provenanceDateFrom.value) q.set('date_from', provenanceDateFrom.value)
  if (provenanceDateTo.value) q.set('date_to', provenanceDateTo.value)
  if (includeReportFilters) {
    if (provenanceSourceFilter.value) q.set('source', provenanceSourceFilter.value)
    if (provenanceExceptionsOnly.value) q.set('exceptions_only', '1')
  }
  return q
}

async function downloadProvenanceCsv(kind: 'provenance' | 'links') {
  const isProv = kind === 'provenance'
  const q = buildProvenanceQuery(isProv)
  q.set('export', 'csv')
  const endpoint = isProv ? '/api/accounting/prepayment-provenance?' : '/api/accounting/fx-adjustment-links?'
  const response = await fetch(endpoint + q.toString())
  if (!response.ok) {
    let errMsg = 'Export failed.'
    try {
      const body = await response.json()
      errMsg = body.error || body.detail || errMsg
    } catch {}
    throw new Error(errMsg)
  }
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = isProv ? 'prepayment-provenance.csv' : 'fx-adjustment-links.csv'
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function exportProvenancePdf() {
  if (!provenanceReport.value) return
  const rep = provenanceReport.value
  const links = fxAdjLinks.value
  const dir = document.documentElement.dir || 'ltr'
  const lang = document.documentElement.lang || 'en'
  const esc = (v: unknown) => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const siteLabel = reportSiteId.value !== ''
    ? (workspace.sites.find(s => s.id === reportSiteId.value)?.name ?? String(reportSiteId.value))
    : t('All sites')
  const periodObj = provenancePeriodId.value
    ? config.value?.periods.find(p => p.id === provenancePeriodId.value)
    : undefined
  const periodLabel = periodObj ? `${periodObj.start} → ${periodObj.end}` : t('All')
  const rangeLabel = `${provenanceDateFrom.value || '—'} → ${provenanceDateTo.value || '—'}`
  const sourceLabel = (src: string) =>
    src === 'direct_gl_line' ? t('Direct GL line')
    : src === 'proportional_allocation' ? t('Proportional allocation')
    : src === 'ambiguous_gl_lines' ? t('Ambiguous GL lines')
    : t('Recomputed fallback')

  const provRowsHtml = rep.records.map(r => `
    <tr>
      <td>${esc(r.entry_number)}</td>
      <td>${esc(r.prepayment_number)}</td>
      <td>${esc(r.invoice_number)}</td>
      <td>${esc(r.currency)}</td>
      <td>${esc(r.transaction_amount)}</td>
      <td>${esc(r.carrying_amount)}</td>
      <td>${esc(r.recomputed_reference)}</td>
      <td>${esc(sourceLabel(r.source))}</td>
      <td>${r.candidate_line_ids.length ? esc(r.candidate_line_ids.map(id => '#' + id).join(', ')) : '—'}</td>
    </tr>`).join('')

  const linkRowsHtml = links.map(l => `
    <tr>
      <td>${esc(l.entry_number)}</td>
      <td>${esc(l.entry_date || '—')}</td>
      <td>${esc(l.prepayment_number)}</td>
      <td>${esc(l.refund_number || (l.application_id ? 'APP-' + l.application_id : l.target_type))}</td>
      <td>${esc(l.base_amount)}</td>
      <td>${esc(l.source)}</td>
      <td>${esc(l.entry_description)}</td>
    </tr>`).join('')

  const html = `<!doctype html>
<html lang="${esc(lang)}" dir="${esc(dir)}">
<head>
  <meta charset="utf-8" />
  <title>${esc(t('Prepayment provenance & FX links'))}</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; color: #111827; margin: 24px; font-size: 12px; }
    h1 { font-size: 18px; margin: 0 0 6px; }
    h2 { font-size: 14px; margin: 20px 0 8px; }
    .meta { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 14px; color: #374151; }
    .cards { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 16px; }
    .card { border: 1px solid #d1d5db; border-radius: 6px; padding: 8px; }
    .card span { display: block; font-size: 11px; color: #4b5563; }
    .card strong { font-size: 15px; }
    table { width: 100%; border-collapse: collapse; margin-bottom: 14px; }
    th, td { border: 1px solid #d1d5db; padding: 5px 7px; text-align: start; }
    th { background: #f3f4f6; font-weight: 600; }
    @media print { body { margin: 12px; } }
  </style>
</head>
<body>
  <h1>${esc(t('Prepayment provenance & FX links'))} — ${esc(rep.status)}</h1>
  <div class="meta">
    <div><strong>${esc(t('Site'))}:</strong> ${esc(siteLabel)}</div>
    <div><strong>${esc(t('Financial period'))}:</strong> ${esc(periodLabel)}</div>
    <div><strong>${esc(t('From date'))} / ${esc(t('To date'))}:</strong> ${esc(rangeLabel)}</div>
    <div><strong>${esc(t('Total'))}:</strong> ${esc(rep.total_applications)}</div>
  </div>
  <div class="cards">
    <div class="card"><span>${esc(t('Direct GL line'))}</span><strong>${esc(rep.summary.direct_gl_line)}</strong></div>
    <div class="card"><span>${esc(t('Proportional allocation'))}</span><strong>${esc(rep.summary.proportional_allocation)}</strong></div>
    <div class="card"><span>${esc(t('Ambiguous GL lines'))}</span><strong>${esc(rep.summary.ambiguous_gl_lines)}</strong></div>
    <div class="card"><span>${esc(t('Recomputed fallback'))}</span><strong>${esc(rep.summary.recomputed_fallback)}</strong></div>
  </div>
  <h2>${esc(t('Carrying amount provenance'))} (${esc(rep.records.length)})</h2>
  <table>
    <thead>
      <tr>
        <th>${esc(t('Journal entry'))}</th>
        <th>${esc(t('Prepayment'))}</th>
        <th>${esc(t('Invoice'))}</th>
        <th>${esc(t('Currency'))}</th>
        <th>${esc(t('Amount'))}</th>
        <th>${esc(t('Carrying amount'))}</th>
        <th>${esc(t('Recomputed reference'))}</th>
        <th>${esc(t('Provenance source'))}</th>
        <th>${esc(t('GL lines'))}</th>
      </tr>
    </thead>
    <tbody>${provRowsHtml}</tbody>
  </table>
  <h2>${esc(t('FX adjustment links'))} (${esc(links.length)})</h2>
  <table>
    <thead>
      <tr>
        <th>${esc(t('Adjustment entry'))}</th>
        <th>${esc(t('Posting date'))}</th>
        <th>${esc(t('Prepayment'))}</th>
        <th>${esc(t('Target'))}</th>
        <th>${esc(t('Amount'))}</th>
        <th>${esc(t('Source'))}</th>
        <th>${esc(t('Description'))}</th>
      </tr>
    </thead>
    <tbody>${linkRowsHtml}</tbody>
  </table>
  <script>window.onload = function() { window.print(); };<\/script>
</body>
</html>`

  const win = window.open('', '_blank')
  if (!win) return
  win.document.open()
  win.document.write(html)
  win.document.close()
}

function onProvenancePeriodChange() {
  if (!provenancePeriodId.value) return
  const period = config.value?.periods.find(p => p.id === provenancePeriodId.value)
  if (period) {
    provenanceDateFrom.value = period.start
    provenanceDateTo.value = period.end
  }
}
function resetProvenanceFilters() {
  reportSiteId.value = ''
  provenancePeriodId.value = ''
  provenanceDateFrom.value = ''
  provenanceDateTo.value = ''
  provenanceSourceFilter.value = ''
  provenanceExceptionsOnly.value = false
  loadReport()
}
function openProvenanceFromRevaluation() {
  statement.value = 'prepayment_provenance'
  provenanceSourceFilter.value = ''
  provenanceExceptionsOnly.value = false
  provenancePeriodId.value = ''
  provenanceDateFrom.value = ''
  provenanceDateTo.value = fxRevalDate.value || ''
  if (fxRevalDate.value && config.value?.periods) {
    const matchingPeriod = config.value.periods.find(
      p => p.start <= fxRevalDate.value && fxRevalDate.value <= p.end
    )
    if (matchingPeriod) {
      provenancePeriodId.value = matchingPeriod.id
      provenanceDateFrom.value = matchingPeriod.start
    }
  }
  navigate('reports')
  loadReport()
}
function openRevaluationFromExposure(asOfDate: string) {
  fxRevalDate.value = asOfDate
  setupForm.value = 'revaluation'; void loadFxRevalRuns()
  navigate('setup')
  runFxRevaluation(true)
}
watch(() => route.fullPath, () => {
  void run(async () => {
    if (!config.value) await getSetup()
    entry.value = undefined
    draft.value = undefined
    if (tab.value === 'Journal entries') {
      await journals()
      const selected = Number(route.query.entry)
      if (Number.isSafeInteger(selected) && selected > 0) {
        entry.value = await api<Entry>('/accounting/journals/' + selected)
      }
    }
    if (tab.value === 'Posting queue') await postings()
    const sec = currentSection.value
    if (ifrsSectionIds.has(sec)) {
      ifrsSubTab.value = sec as IfrsStandardTab
      ifrsPreview.value = null
      ifrsRunResult.value = null
      await loadIfrsStandardsData()
    }
    if (sec === 'revaluation') void loadFxRevalRuns()
    if (sec === 'reconciliation' && !reconResult.value) await loadSubledgerReconciliation()
    if (sec === 'ias34' && !ias34Report.value) await loadIas34Report()
    if (sec === 'ifrs7' && !ifrs7Report.value) await loadIfrs7Report()
    if (sec === 'ifrs13' && !ifrs13Report.value) await loadIfrs13Report()
    if (form.value === 'periods' && config.value?.periods?.length) {
      const defaultPeriod = config.value.periods.find(p => !p.closed_at) ?? config.value.periods[0]
      if (defaultPeriod) await loadPeriodReadiness(defaultPeriod.id)
    }
  })
}, {immediate: true})
import DateInput from './DateInput.vue'
</script>

<template>
  <h1>{{ t('Accounting') }}</h1>
  <nav class="section-tabs" :aria-label="t('Accounting')">
    <button v-for="[section, page] in tabs" :key="section" class="tab-link" :aria-current="currentSection === section ? 'page' : undefined" :disabled="busy" @click="navigate(section)">{{ t(page) }}</button>
  </nav>
  <p v-if="error" class="alert" role="alert">{{ t(error) }}</p>
  <p v-if="notice" class="success" role="status">{{ t(notice) }}</p>
  <p v-if="config">{{ t('Ledger currency') }} · AED <span v-if="config.cutoff"> · {{ t('Cutover date') }} · {{ config.cutoff }}</span></p>

  <template v-if="tab === 'Journal entries'">
    <button v-if="permissions('manual') && !draft" class="primary" :disabled="busy" @click="newDraft()">{{ t('New journal entry') }}</button>
    <form v-validated-form v-if="draft" class="panel record-form purchase-form" @submit.prevent="saveDraft">
      <h2>{{ t(draft.reverse ? 'Reverse journal' : 'Manual journal') }}</h2>
      <DateInput data-field="date" :label="t('Posting date')" v-model="draft.date" type="date" required />
      <div class="field-wrap"><label>{{ t('Description / Reason') }}<textarea data-field="description" :placeholder="t('Describe the item or activity')" v-model="draft.description" required maxlength="1000"></textarea></label><FieldHint :label="t('Description / Reason')" required /></div>
      <fieldset v-for="(line, index) in draft.reverse ? [] : draft.lines" :key="index" class="purchase-line">
        <legend>{{ t('Line item') }} {{ index + 1 }}</legend>
        <EntityAutocomplete :data-field="'lines.' + index + '.account_id'" :label="t('Account')" lookup="accounts" :params="{ detail_only: 1 }" :choices="normalAccounts" :placeholder="t('Select')" :empty-value="undefined" required v-model="line.account_id" />
        <div class="field-wrap"><label>{{ t('Debit') }}<input :data-field="'lines.' + index + '.debit'" :placeholder="t('e.g., 125.50')" v-model="line.debit" required inputmode="decimal"></label><FieldHint :label="t('Debit')" required /></div>
        <div class="field-wrap"><label>{{ t('Credit') }}<input :data-field="'lines.' + index + '.credit'" :placeholder="t('e.g., 125.50')" v-model="line.credit" required inputmode="decimal"></label><FieldHint :label="t('Credit')" required /></div>
        <div class="field-wrap"><label>{{ t('Site') }}<select :data-field="'lines.' + index + '.site_id'" v-model="line.site_id" @change="line.cost_center_id=null"><option :value="null">{{ t('None') }}</option><option v-for="s in workspace.sites.filter(site=>site.active || site.id===line.site_id)" :key="s.id" :value="s.id">{{ s.name }}</option></select></label><FieldHint :label="t('Site')" /></div>
        <EntityAutocomplete :data-field="'lines.' + index + '.cost_center_id'" :label="t('Cost center')" lookup="cost_centers" :params="{ site_id: line.site_id }" :choices="(config?.references ?? []).filter(r => r.kind === 'cost_center' && (r.center_active && r.center_site_id === line.site_id))" :placeholder="t('None')" :empty-value="null" v-model="line.cost_center_id" />
        <button v-if="draft.lines.length > 2" type="button" class="secondary" @click="draft.lines.splice(index, 1)">{{ t('Remove item') }}</button>
      </fieldset>
      <div class="actions">
        <button v-if="!draft.reverse" type="button" class="secondary" :disabled="draft.lines.length >= 100" @click="draft.lines.push(blankLine())">{{ t('Add item') }}</button>
        <button class="primary" :disabled="busy">{{ t('Save draft') }}</button>
        <button type="button" class="secondary" @click="draft = undefined">{{ t('Cancel') }}</button>
      </div>
    </form>
    <section v-else-if="entry" class="panel record-form purchase-form">
      <h2>{{ entry.number }} · {{ t(entry.posted_at ? 'Posted' : 'Draft') }}</h2>
      <p>{{ entry.date }} · {{ entry.description }}</p>
      <p v-if="entry.source_date">{{ t('Source date') }} · {{ entry.source_date }}</p>
      <p v-if="entry.posting_note">{{ t('Reason') }} · {{ entry.posting_note }}</p>
      <p v-if="entry.posted_by">{{ t('Posted by') }} · {{ entry.posted_by }} · {{ new Date(entry.posted_at!).toLocaleString() }}</p>
      <p v-if="entry.rule_id">{{ t('Posting rule version') }} #{{ entry.rule_id }}</p>
      <div v-if="entry.source" class="actions">
        <RouterLink v-if="entry.source.work_order_id" :to="'/work-orders/' + entry.source.work_order_id">WO-{{ entry.source.work_order_id }}</RouterLink>
        <RouterLink v-for="id in entry.source.ap_invoice_ids ?? []" :key="id" :to="'/payables/invoices/' + id">{{ t('Supplier invoice') }} #{{ id }}</RouterLink>
        <span><template v-if="entry.source.movement_id">{{ t('Movement') }} #{{ entry.source.movement_id }}</template></span>
        <RouterLink v-if="entry.source.sale__document_id" :to="'/sales/' + entry.source.sale__document_id">{{ t('Sales document') }}</RouterLink>
        <RouterLink v-if="entry.source.movement__receipt_id" :to="'/inventory/receipts/' + entry.source.movement__receipt_id">GRN</RouterLink>
        <RouterLink v-if="entry.source.movement__receipt__order_id" :to="'/purchase-orders/' + entry.source.movement__receipt__order_id">PO</RouterLink>
      </div>
      <button v-if="entry.original_entry_id || entry.reversal_of_id" class="secondary" @click="openEntry((entry.original_entry_id || entry.reversal_of_id)!)">{{ t('Original journal') }}</button>
      <div class="table-panel"><table><thead><tr><th>{{ t('Account') }}</th><th>{{ t('Site') }}</th><th>{{ t('Cost center') }}</th><th>{{ t('Debit') }}</th><th>{{ t('Credit') }}</th></tr></thead>
        <tbody><tr v-for="(line, index) in entry.lines" :key="index"><td>{{ code(line.account_id) }}</td><td>{{ line.site_id ? siteName(line.site_id) : '—' }}</td>
          <td>{{ config?.references.find(r => r.id === line.cost_center_id)?.name ?? '—' }}</td><td>{{ line.debit }}</td><td>{{ line.credit }}</td></tr></tbody></table></div>
      <div v-if="entry.kind === 'manual'" class="actions">
        <button v-if="!entry.posted_at && !entry.reversal_of_id && permissions('manual')" class="secondary" :disabled="busy" @click="newDraft(entry)">{{ t('Edit') }}</button>
        <button v-if="!entry.posted_at && permissions('manual.post')" class="primary" :disabled="busy" @click="post">{{ t('Post journal') }}</button>
        <button v-if="entry.posted_at && permissions('manual')" class="secondary" :disabled="busy" @click="newDraft(entry, true)">{{ t('Reverse journal') }}</button>
      </div>
    </section>
    <section class="panel table-panel approval-section">
      <TableToolbar  :page="pg" :size="ps" :count="total" :query="term" @page="pg=$event" @size="ps=$event;pg=1" @search="term=$event;pg=1"/><table v-if="rows.length"><thead><tr><th>{{ t('Record number') }}</th><th>{{ t('Posting date') }}</th><th>{{ t('Description') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id"><td><button class="secondary" @click="openEntry(row.id)">{{ row.number }}</button></td>
          <td>{{ row.date }}</td><td>{{ row.description }}</td><td>{{ t(row.posted_at ? 'Posted' : 'Draft') }}</td></tr></tbody></table>
      <p v-else class="empty">{{ t('No journal entries yet.') }}</p>
    </section>
    <button v-if="nextBefore" class="secondary" :disabled="busy" @click="run(() => journals(nextBefore!))">{{ t('Load more') }}</button>
  </template>

  <template v-if="tab === 'Posting queue'">
    <div class="field-wrap"><label>{{ t('Status') }}<select data-field="filter" v-model="filter" :disabled="busy" @change="run(() => postings())">
      <option v-for="state in ['pending', 'posted', 'opening', 'zero', 'all']" :key="state" :value="state">{{ t(state) }}</option>
    </select></label><FieldHint :label="t('Status')" /></div>
    <form v-validated-form v-if="retryRow" class="panel record-form" @submit.prevent="retry">
      <h2>{{ t('Retry posting') }} · {{ retryRow.sale_number ?? ('#' + retryRow.movement_id) }}</h2>
      <DateInput data-field="retryDate" :label="t('Posting date')" v-model="retryDate" type="date" :min="retryRow.source_date" />
      <div class="field-wrap"><label>{{ t('Description / Reason') }}<textarea data-field="retryReason" :placeholder="t('Enter details')" v-model="retryReason" :required="!!retryDate" maxlength="1000"></textarea></label><FieldHint :label="t('Description / Reason')" :required="!!retryDate" /></div>
      <button class="primary" :disabled="busy">{{ t('Retry posting') }}</button>
    </form>
    <section class="panel table-panel">
      <TableToolbar  :page="pg" :size="ps" :count="total" :query="term" @page="pg=$event" @size="ps=$event;pg=1" @search="term=$event;pg=1"/><table v-if="queue.length"><thead><tr><th>{{ t('Movement') }}</th><th>{{ t('Source date') }}</th><th>{{ t('Status') }}</th><th>{{ t('Reason') }}</th><th>{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="row in queue" :key="row.id"><td>{{ row.sale_number ?? ('#' + row.movement_id) }} · {{ t(row.kind) }}</td><td>{{ row.source_date }}</td><td>{{ t(row.state) }}</td>
          <td>{{ row.state === 'pending' ? explain(row.error) : '—' }}</td><td>
            <button v-if="row.entry_id" class="secondary" @click="openEntry(row.entry_id)">{{ t('Journal entry') }}</button>
            <button v-else-if="row.state === 'pending' && permissions('post')" class="secondary" @click="retryRow = row; retryDate = ''; retryReason = ''">{{ t('Retry posting') }}</button>
          </td></tr></tbody></table>
      <p v-else class="empty">{{ t('No postings in this view.') }}</p>
    </section>
    <button v-if="queueBefore" class="secondary" :disabled="busy" @click="run(() => postings(queueBefore!))">{{ t('Load more') }}</button>
    <p v-if="queueCount > queue.length">{{ queue.length }} / {{ queueCount }}</p>
  </template>

  <template v-if="tab === 'Reports'">
    <form v-validated-form class="panel record-form" @submit.prevent="loadReport">
      <div class="field-wrap"><label>{{ t('Report') }}<select data-field="statement" v-model="statement" @change="report = undefined; fxExposure = undefined; assetRegisterReport = undefined; comparativeReport = null; cashFlowReport = null; vatReturnReport = null; consolidatedReport = null; fxCurrencyFilter = ''">
        <option value="trial">{{ t('Trial Balance') }}</option><option value="ledger">{{ t('General Ledger') }}</option><option value="grni">{{ t('GRNI reconciliation') }}</option><option value="fx_exposure">{{ t('FX exposure') }}</option><option value="prepayment_provenance">{{ t('Prepayment provenance & FX links') }}</option><option value="asset-register">{{ t('Fixed-Asset Register & Roll-Forward') }}</option><option value="comparative_income_statement">{{ t('Comparative Income Statement') }}</option><option value="comparative_balance_sheet">{{ t('Comparative Balance Sheet') }}</option><option value="cash_flow">{{ t('Cash Flow Statement (IAS 7)') }}</option><option value="vat_return">{{ t('VAT Return & Tax Audit Pack') }}</option><option value="consolidated_statements">{{ t('Consolidated Statements (IFRS 10)') }}</option>
      </select></label><FieldHint :label="t('Report')" /></div>
      <template v-if="statement === 'asset-register'">
        <DateInput data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('To date')" v-model="dateTo" type="date" required />
        <div class="field-wrap"><label>{{ t('Site') }}<select data-field="reportSiteId" v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label><FieldHint :label="t('Site')" /></div>
        <div class="field-wrap"><label>{{ t('Status') }}<select v-model="assetRegisterStatus">
          <option value="all">{{ t('All') }}</option>
          <option value="active">{{ t('Active') }}</option>
          <option value="disposed">{{ t('Disposed') }}</option>
          <option value="fully_depreciated">{{ t('Fully depreciated') }}</option>
        </select></label></div>
        <div class="field-wrap"><label>{{ t('Group by') }}<select v-model="assetRegisterGroupBy">
          <option value="none">{{ t('None') }}</option>
          <option value="site">{{ t('Site') }}</option>
          <option value="status">{{ t('Status') }}</option>
        </select></label></div>
      </template>
      <template v-if="statement === 'fx_exposure'">
        <DateInput data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" />
        <DateInput data-field="dateTo" :label="t('As of')" v-model="dateTo" type="date" required />
        <div class="field-wrap"><label>{{ t('Site') }}<select data-field="reportSiteId" v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label><FieldHint :label="t('Site')" /></div>
      </template>
      <template v-else-if="statement === 'prepayment_provenance'">
        <div class="field-wrap"><label>{{ t('Site') }}<select data-field="reportSiteId" v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label><FieldHint :label="t('Site')" /></div>
        <div class="field-wrap"><label>{{ t('Financial period') }}<select v-model="provenancePeriodId" @change="onProvenancePeriodChange">
          <option value="">{{ t('All') }}</option>
          <option v-for="p in (config?.periods ?? [])" :key="p.id" :value="p.id">{{ p.start }} → {{ p.end }}</option>
        </select></label></div>
        <DateInput data-field="provenanceDateFrom" :label="t('From date')" v-model="provenanceDateFrom" type="date" @update:modelValue="provenancePeriodId = ''" />
        <DateInput data-field="provenanceDateTo" :label="t('To date')" v-model="provenanceDateTo" type="date" @update:modelValue="provenancePeriodId = ''" />
        <div class="field-wrap"><label>{{ t('Provenance source') }}<select v-model="provenanceSourceFilter">
          <option value="">{{ t('All sources') }}</option>
          <option value="direct_gl_line">{{ t('Direct GL line') }}</option>
          <option value="proportional_allocation">{{ t('Proportional allocation') }}</option>
          <option value="ambiguous_gl_lines">{{ t('Ambiguous GL lines') }}</option>
          <option value="recomputed_fallback">{{ t('Recomputed fallback') }}</option>
        </select></label></div>
        <label style="display:inline-flex;align-items:center;gap:0.4rem;align-self:end;padding-block-end:0.5rem;">
          <input type="checkbox" v-model="provenanceExceptionsOnly" />
          <span>{{ t('Exceptions only') }}</span>
        </label>
        <button type="button" class="secondary" :disabled="busy" @click="resetProvenanceFilters">{{ t('Reset') }}</button>
      </template>
      <template v-else-if="statement === 'cash_flow'">
        <DateInput data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('To date')" v-model="dateTo" type="date" required />
        <div class="field-wrap"><label>{{ t('Site') }}<select v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label></div>
      </template>
      <template v-else-if="statement === 'vat_return'">
        <DateInput data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('To date')" v-model="dateTo" type="date" required />
        <div class="field-wrap"><label>{{ t('Site') }}<select v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label></div>
      </template>
      <template v-else-if="statement === 'consolidated_statements'">
        <div class="field-wrap"><label>{{ t('Statement') }}<select v-model="consolidatedStatementKind">
          <option value="income_statement">{{ t('Income Statement') }}</option>
          <option value="balance_sheet">{{ t('Balance Sheet') }}</option>
        </select></label></div>
        <DateInput v-if="consolidatedStatementKind === 'income_statement'" data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('As of / To date')" v-model="dateTo" type="date" required />
      </template>
      <template v-else-if="statement === 'comparative_income_statement' || statement === 'comparative_balance_sheet'">
        <DateInput data-field="dateFrom" :label="t('Current period start')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('Current period end')" v-model="dateTo" type="date" required />
        <DateInput data-field="priorDateFrom" :label="t('Prior period start')" v-model="priorDateFrom" type="date" required />
        <DateInput data-field="priorDateTo" :label="t('Prior period end')" v-model="priorDateTo" type="date" required />
        <div class="field-wrap"><label>{{ t('Site') }}<select data-field="reportSiteId" v-model="reportSiteId">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label><FieldHint :label="t('Site')" /></div>
        <div v-if="statement === 'comparative_income_statement'" class="field-wrap"><label>{{ t('Budget version ID (optional)') }}<input type="number" min="1" v-model="budgetVersionId" :placeholder="t('Optional')" /></label></div>
      </template>
      <template v-else-if="statement !== 'grni' && statement !== 'asset-register'">
        <DateInput data-field="dateFrom" :label="t('From date')" v-model="dateFrom" type="date" required />
        <DateInput data-field="dateTo" :label="t('To date')" v-model="dateTo" type="date" required />
      </template>
      <div class="field-wrap" v-if="statement === 'ledger'"><label>{{ t('Account') }}<EntityAutocomplete v-model="accountId" lookup="accounts" :local-items="(config?.accounts ?? []).filter(a => a.detail).map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" data-field="accountId" required /></label><FieldHint :label="t('Account')" required /></div>
      <button class="primary" :disabled="busy">{{ t('Run report') }}</button>
    </form>
    <template v-if="statement === 'asset-register' && assetRegisterReport">
      <section class="panel table-panel approval-section">
        <div class="actions" style="justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-block-end: 0.75rem;">
          <div>
            <strong>{{ t('Fixed-Asset Register & Roll-Forward') }} ({{ assetRegisterReport.date_from }} → {{ assetRegisterReport.date_to }})</strong>
            <span style="margin-inline-start: 0.75rem; padding: 2px 8px; border-radius: 4px; font-size: 0.85rem;" :style="{ background: assetRegisterReport.reconciliation.is_reconciled ? '#dcfce7' : '#fef3c7', color: assetRegisterReport.reconciliation.is_reconciled ? '#166534' : '#92400e' }">
              {{ assetRegisterReport.reconciliation.is_reconciled ? t('GL Reconciled') : t('GL Variance Detected') }}
            </span>
          </div>
          <div class="actions" style="align-items: center; gap: 0.5rem;">
            <span>{{ t('Assets') }}: {{ assetRegisterReport.summary.assets_count }}</span>
            <button type="button" class="secondary" :disabled="busy" @click="run(() => downloadAssetRegisterCsv())">{{ t('Export CSV') }}</button>
          </div>
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 0.75rem; margin-block-end: 1rem;">
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Opening cost') }}</div>
            <strong>{{ assetRegisterReport.summary.opening_cost }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Additions') }}</div>
            <strong>{{ assetRegisterReport.summary.additions }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Disposals cost') }}</div>
            <strong>{{ assetRegisterReport.summary.disposals_cost }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Closing cost') }}</div>
            <strong>{{ assetRegisterReport.summary.closing_cost }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Period depreciation') }}</div>
            <strong>{{ assetRegisterReport.summary.period_depreciation }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Closing accum. depr.') }}</div>
            <strong>{{ assetRegisterReport.summary.closing_accumulated_depreciation }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem; border-inline-start: 4px solid #2563eb;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Closing net book value') }}</div>
            <strong>{{ assetRegisterReport.summary.closing_net_book_value }} {{ assetRegisterReport.currency }}</strong>
          </div>
          <div class="panel" style="padding: 0.65rem;">
            <div style="font-size: 0.82rem; opacity: 0.85;">{{ t('Disposal gain / loss') }}</div>
            <strong>{{ assetRegisterReport.summary.period_disposal_gain_loss }} {{ assetRegisterReport.currency }}</strong>
          </div>
        </div>
        <p style="font-size: 0.85rem; opacity: 0.85; margin-block-end: 0.75rem;">
          {{ t('GL Reconciliation') }} ({{ assetRegisterReport.reconciliation.cost_account_code }}: {{ assetRegisterReport.reconciliation.gl_cost_balance }} vs {{ assetRegisterReport.reconciliation.register_closing_cost }} · {{ assetRegisterReport.reconciliation.accumulated_account_code }}: {{ assetRegisterReport.reconciliation.gl_accumulated_balance }} vs {{ assetRegisterReport.reconciliation.register_closing_accumulated }})
        </p>
        <div v-if="assetRegisterReport.groups.length" style="overflow-x: auto; margin-block-end: 1rem;">
          <table>
            <thead>
              <tr>
                <th>{{ t('Group') }}</th>
                <th>{{ t('Assets') }}</th>
                <th>{{ t('Opening cost') }}</th>
                <th>{{ t('Additions') }}</th>
                <th>{{ t('Disposals cost') }}</th>
                <th>{{ t('Closing cost') }}</th>
                <th>{{ t('Period depreciation') }}</th>
                <th>{{ t('Closing accum. depr.') }}</th>
                <th>{{ t('Closing net book value') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="g in assetRegisterReport.groups" :key="String(g.key)">
                <td>{{ g.label }}</td>
                <td>{{ g.assets_count }}</td>
                <td>{{ g.opening_cost }}</td>
                <td>{{ g.additions }}</td>
                <td>{{ g.disposals_cost }}</td>
                <td>{{ g.closing_cost }}</td>
                <td>{{ g.period_depreciation }}</td>
                <td>{{ g.closing_accumulated_depreciation }}</td>
                <td><strong>{{ g.closing_net_book_value }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div style="overflow-x: auto;">
          <table>
            <thead>
              <tr>
                <th>{{ t('Tag') }}</th>
                <th>{{ t('Name') }}</th>
                <th>{{ t('Site') }}</th>
                <th>{{ t('Status') }}</th>
                <th>{{ t('Opening cost') }}</th>
                <th>{{ t('Additions') }}</th>
                <th>{{ t('Disposals cost') }}</th>
                <th>{{ t('Closing cost') }}</th>
                <th>{{ t('Opening accum. depr.') }}</th>
                <th>{{ t('Period depreciation') }}</th>
                <th>{{ t('Disposals accum. depr.') }}</th>
                <th>{{ t('Closing accum. depr.') }}</th>
                <th>{{ t('Closing net book value') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in assetRegisterReport.rows" :key="r.asset_id">
                <td><bdi>{{ r.asset_tag }}</bdi></td>
                <td>{{ r.asset_name }}</td>
                <td>{{ r.site_name || '—' }}</td>
                <td>{{ r.status }}</td>
                <td>{{ r.opening_cost }}</td>
                <td>{{ r.additions }}</td>
                <td>{{ r.disposals_cost }}</td>
                <td>{{ r.closing_cost }}</td>
                <td>{{ r.opening_accumulated_depreciation }}</td>
                <td>{{ r.period_depreciation }}</td>
                <td>{{ r.disposals_accumulated_depreciation }}</td>
                <td>{{ r.closing_accumulated_depreciation }}</td>
                <td><strong>{{ r.closing_net_book_value }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
    <template v-if="statement === 'prepayment_provenance' && provenanceReport">
      <section class="panel table-panel approval-section">
        <div class="actions" style="justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-block-end: 0.75rem;">
          <strong>{{ t('Carrying amount provenance') }} ({{ provenanceReport.status }})</strong>
          <div class="actions" style="align-items: center; gap: 0.5rem; flex-wrap: wrap;">
            <span>{{ t('Total') }}: {{ provenanceReport.total_applications }}</span>
            <button type="button" class="secondary" :disabled="busy" @click="run(() => downloadProvenanceCsv('provenance'))">{{ t('Export CSV') }}</button>
            <button type="button" class="secondary" :disabled="busy" @click="exportProvenancePdf">{{ t('Export PDF') }}</button>
          </div>
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 0.75rem; margin-block-end: 1rem;">
          <div class="panel" style="padding: 0.75rem; border-inline-start: 4px solid #16a34a;">
            <div style="font-size: 0.85rem; opacity: 0.85;">{{ t('Direct GL line') }}</div>
            <strong style="font-size: 1.35rem;">{{ provenanceReport.summary.direct_gl_line }}</strong>
          </div>
          <div class="panel" style="padding: 0.75rem; border-inline-start: 4px solid #2563eb;">
            <div style="font-size: 0.85rem; opacity: 0.85;">{{ t('Proportional allocation') }}</div>
            <strong style="font-size: 1.35rem;">{{ provenanceReport.summary.proportional_allocation }}</strong>
          </div>
          <div class="panel" style="padding: 0.75rem; border-inline-start: 4px solid #d97706;">
            <div style="font-size: 0.85rem; opacity: 0.85;">{{ t('Ambiguous GL lines') }}</div>
            <strong style="font-size: 1.35rem;">{{ provenanceReport.summary.ambiguous_gl_lines }}</strong>
          </div>
          <div class="panel" style="padding: 0.75rem; border-inline-start: 4px solid #dc2626;">
            <div style="font-size: 0.85rem; opacity: 0.85;">{{ t('Recomputed fallback') }}</div>
            <strong style="font-size: 1.35rem;">{{ provenanceReport.summary.recomputed_fallback }}</strong>
          </div>
        </div>
        <table>
          <thead>
            <tr>
              <th>{{ t('Journal entry') }}</th>
              <th>{{ t('Prepayment') }}</th>
              <th>{{ t('Invoice') }}</th>
              <th>{{ t('Currency') }}</th>
              <th>{{ t('Amount') }}</th>
              <th>{{ t('Carrying amount') }}</th>
              <th>{{ t('Recomputed reference') }}</th>
              <th>{{ t('Provenance source') }}</th>
              <th>{{ t('GL lines') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in provenanceReport.records" :key="row.application_id">
              <td><button type="button" class="secondary" @click="openEntry(row.entry_id)">{{ row.entry_number }}</button></td>
              <td>{{ row.prepayment_number }}</td>
              <td>{{ row.invoice_number }}</td>
              <td>{{ row.currency }}</td>
              <td>{{ row.transaction_amount }}</td>
              <td>{{ row.carrying_amount }}</td>
              <td>{{ row.recomputed_reference }}</td>
              <td>
                <span :style="{
                  padding: '0.15rem 0.5rem',
                  borderRadius: '999px',
                  fontSize: '0.8rem',
                  fontWeight: 600,
                  background: row.source === 'direct_gl_line' ? '#dcfce7' : row.source === 'proportional_allocation' ? '#dbeafe' : row.source === 'ambiguous_gl_lines' ? '#fef3c7' : '#fee2e2',
                  color: row.source === 'direct_gl_line' ? '#166534' : row.source === 'proportional_allocation' ? '#1e40af' : row.source === 'ambiguous_gl_lines' ? '#92400e' : '#991b1b'
                }">
                  {{ row.source === 'direct_gl_line' ? t('Direct GL line') : row.source === 'proportional_allocation' ? t('Proportional allocation') : row.source === 'ambiguous_gl_lines' ? t('Ambiguous GL lines') : t('Recomputed fallback') }}
                </span>
              </td>
              <td>{{ row.candidate_line_ids.length ? row.candidate_line_ids.map(id => '#' + id).join(', ') : '—' }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="panel table-panel approval-section" style="margin-block-start: 1rem;">
        <div class="actions" style="justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem; margin-block-end: 0.75rem;">
          <strong>{{ t('FX adjustment links') }}</strong>
          <div class="actions" style="align-items: center; gap: 0.5rem; flex-wrap: wrap;">
            <span>{{ t('Total') }}: {{ fxAdjLinks.length }}</span>
            <button type="button" class="secondary" :disabled="busy" @click="run(() => downloadProvenanceCsv('links'))">{{ t('Export CSV') }}</button>
          </div>
        </div>
        <table>
          <thead>
            <tr>
              <th>{{ t('Adjustment entry') }}</th>
              <th>{{ t('Posting date') }}</th>
              <th>{{ t('Prepayment') }}</th>
              <th>{{ t('Target') }}</th>
              <th>{{ t('Amount') }}</th>
              <th>{{ t('Source') }}</th>
              <th>{{ t('Description') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="lnk in fxAdjLinks" :key="lnk.id">
              <td><button type="button" class="secondary" @click="openEntry(lnk.entry_id)">{{ lnk.entry_number }}</button></td>
              <td>{{ lnk.entry_date ?? '—' }}</td>
              <td>{{ lnk.prepayment_number }}</td>
              <td>{{ lnk.refund_number ? `${t('Refund')} (${lnk.refund_number})` : t('Prepayment') }}</td>
              <td>{{ lnk.base_amount }}</td>
              <td>{{ lnk.source }}</td>
              <td>{{ lnk.notes || lnk.entry_description || '—' }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
    <section v-if="statement === 'fx_exposure' && fxExposure" class="panel table-panel approval-section">
      <div class="actions" style="justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.75rem;">
        <div>
          <strong>{{ t('As of') }} · {{ fxExposure.as_of_date }}</strong>
          <span v-if="fxExposure.start_date"> ({{ t('From date') }} · {{ fxExposure.start_date }})</span>
          · {{ fxExposure.base_currency }}
        </div>
        <div class="actions">
          <label v-if="fxExposure.by_currency.length">
            <select data-field="fxCurrencyFilter" v-model="fxCurrencyFilter" :aria-label="t('Currency')">
              <option value="">{{ t('Currency') }} · {{ t('All') }}</option>
              <option v-for="row in fxExposure.by_currency" :key="row.currency" :value="row.currency">{{ row.currency }}</option>
            </select>
          </label>
          <button type="button" class="secondary" @click="showSetup('rates'); navigate('setup')">{{ t('Manage exchange rates') }}</button>
          <button v-if="permissions('manual')" type="button" class="primary" :disabled="busy" @click="openRevaluationFromExposure(fxExposure.as_of_date)">{{ t('Revalue at this date') }}</button>
        </div>
      </div>
      <table>
        <thead>
          <tr>
            <th>{{ t('Open receivables') }} ({{ fxExposure.base_currency }})</th>
            <th>{{ t('Open payables') }} ({{ fxExposure.base_currency }})</th>
            <th>{{ t('Net exposure') }} ({{ fxExposure.base_currency }})</th>
            <th>{{ t('Unrealized FX gain/loss') }}</th>
            <th>{{ t('Realized FX gain') }}</th>
            <th>{{ t('Realized FX loss') }}</th>
            <th>{{ t('Net realized FX') }}</th>
            <th>{{ t('Posted unrealized FX') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{{ fxExposure.totals.ar_carrying_base }} → <strong>{{ fxExposure.totals.ar_revalued_base }}</strong></td>
            <td>{{ fxExposure.totals.ap_carrying_base }} → <strong>{{ fxExposure.totals.ap_revalued_base }}</strong></td>
            <td>{{ fxExposure.totals.net_carrying_base }} → <strong>{{ fxExposure.totals.net_revalued_base }}</strong></td>
            <td><strong>{{ fxExposure.totals.unrealized_fx_gain_loss }}</strong></td>
            <td>{{ fxExposure.fx_summary.realized_gain }}</td>
            <td>{{ fxExposure.fx_summary.realized_loss }}</td>
            <td><strong>{{ fxExposure.fx_summary.net_realized_fx }}</strong></td>
            <td>{{ fxExposure.fx_summary.posted_unrealized_fx }}</td>
          </tr>
        </tbody>
      </table>
      <TableToolbar :page="tbl('fxExposure').page" :size="tbl('fxExposure').size" :count="fxExposurePaged.total" :query="tbl('fxExposure').query" @page="tbl('fxExposure').page=$event" @size="tbl('fxExposure').size=$event;tbl('fxExposure').page=1" @search="tbl('fxExposure').query=$event;tbl('fxExposure').page=1" />
      <table>
        <thead>
          <tr>
            <th>{{ t('Currency') }}</th>
            <th>{{ t('Spot rate') }}</th>
            <th>{{ t('Open receivables') }} (Tx)</th>
            <th>{{ t('Open receivables') }} ({{ t('Carrying amount') }} → {{ t('Revalued amount') }})</th>
            <th>{{ t('Open payables') }} (Tx)</th>
            <th>{{ t('Open payables') }} ({{ t('Carrying amount') }} → {{ t('Revalued amount') }})</th>
            <th>{{ t('Net exposure') }} ({{ t('Carrying amount') }} → {{ t('Revalued amount') }})</th>
            <th>{{ t('Unrealized FX gain/loss') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in fxExposurePaged.rows" :key="row.currency">
            <td><strong>{{ row.currency }}</strong></td>
            <td>
              <span v-if="!row.missing_rate && row.spot_rate">{{ row.spot_rate }}</span>
              <span v-else class="alert">{{ t('Missing exchange rate') }}</span>
            </td>
            <td>{{ row.ar_open_tx }}</td>
            <td>{{ row.ar_carrying_base }} → {{ row.ar_revalued_base }}</td>
            <td>{{ row.ap_open_tx }}</td>
            <td>{{ row.ap_carrying_base }} → {{ row.ap_revalued_base }}</td>
            <td>{{ row.net_carrying_base }} → {{ row.net_revalued_base }}</td>
            <td><strong>{{ row.unrealized_fx_gain_loss }}</strong></td>
          </tr>
        </tbody>
      </table>
      <p v-if="!fxExposurePaged.total" class="empty">{{ t('No report rows.') }}</p>
    </section>
    <section v-if="comparativeReport" class="panel table-panel approval-section">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-block-end:12px;">
        <div>
          <h3 style="margin:0;">{{ comparativeReport.statement === 'balance_sheet' ? t('Comparative Balance Sheet') : t('Comparative Income Statement') }}</h3>
          <p class="empty" style="margin:4px 0 0;">
            {{ comparativeReport.current_start }} → {{ comparativeReport.current_end }} · {{ t('vs.') }} {{ comparativeReport.prior_start }} → {{ comparativeReport.prior_end }}
          </p>
        </div>
        <button type="button" class="secondary" :disabled="busy" @click="run(downloadComparativeCsv)">{{ t('Export CSV') }}</button>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-block-end:14px;">
        <div v-for="(val, k) in comparativeReport.summary" :key="String(k)" class="panel" style="padding:10px;margin:0;background:var(--subtle);">
          <div style="font-size:0.82rem;opacity:0.8;">{{ t(String(k)) }}</div>
          <div style="font-weight:700;font-size:1.05rem;">{{ val ?? '—' }}</div>
        </div>
      </div>
      <table>
        <thead>
          <tr>
            <th>{{ t('Account') }}</th>
            <th>{{ t('Group') }}</th>
            <th>{{ t('Current period') }}</th>
            <th>{{ t('Prior period') }}</th>
            <th>{{ t('Variance') }}</th>
            <th>{{ t('Variance %') }}</th>
            <th v-if="comparativeReport.statement === 'income_statement'">{{ t('Budget') }}</th>
            <th v-if="comparativeReport.statement === 'income_statement'">{{ t('Budget variance') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ln in comparativeReport.lines" :key="ln.account_id">
            <td><strong>{{ ln.code }}</strong> · {{ ln.name }}</td>
            <td>{{ t(ln.group) }}</td>
            <td>{{ ln.current_amount }}</td>
            <td>{{ ln.prior_amount }}</td>
            <td>{{ ln.variance_amount }}</td>
            <td>{{ ln.variance_pct !== null ? ln.variance_pct + '%' : '—' }}</td>
            <td v-if="comparativeReport.statement === 'income_statement'">{{ ln.budget_amount ?? '—' }}</td>
            <td v-if="comparativeReport.statement === 'income_statement'">{{ ln.budget_variance ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!comparativeReport.lines.length" class="empty">{{ t('No report rows.') }}</p>
    </section>
    <section v-if="report" class="panel table-panel approval-section">
      <TableToolbar :page="tbl('report').page" :size="tbl('report').size" :count="reportPaged.total" :query="tbl('report').query" @page="tbl('report').page=$event" @size="tbl('report').size=$event;tbl('report').page=1" @search="tbl('report').query=$event;tbl('report').page=1" />
      <p v-if="report.opening" class="empty">{{ t('Opening balance') }} · {{ report.opening }} AED</p>
      <table v-if="statement === 'trial'"><thead><tr><th>{{ t('Account') }}</th><th>{{ t('Opening balance') }}</th><th>{{ t('Debit') }}</th><th>{{ t('Credit') }}</th><th>{{ t('Closing balance') }}</th></tr></thead>
        <tbody><tr v-for="row in reportPaged.rows" :key="Number(row.id)"><td>{{ row.code }} · {{ row.name }}</td><td>{{ row.opening }}</td><td>{{ row.debit }}</td><td>{{ row.credit }}</td><td>{{ row.closing }}</td></tr></tbody></table>
      <table v-else-if="statement === 'ledger'"><thead><tr><th>{{ t('Journal entry') }}</th><th>{{ t('Posting date') }}</th><th>{{ t('Description') }}</th><th>{{ t('Amount') }} AED</th></tr></thead>
        <tbody><tr v-for="(row, index) in reportPaged.rows" :key="index"><td><button class="secondary" @click="openEntry(Number(row.entry_id))">{{ row.number }}</button></td><td>{{ row.date }}</td><td>{{ row.description }}</td><td>{{ row.amount }}</td></tr></tbody></table>
      <table v-else><thead><tr><th>{{ t('Supplier') }}</th><th>GRN</th><th>PO</th><th>{{ t('Site') }}</th><th>{{ t('Movement') }}</th><th>{{ t('Original amount') }}</th><th>{{ t('Returned amount') }}</th><th>{{ t('Invoiced amount') }}</th><th>{{ t('Open balance') }}</th></tr></thead>
        <tbody><tr v-for="row in reportPaged.rows" :key="Number(row.movement_id)"><td>{{ row.supplier }}</td><td>{{ row.receipt }}</td><td>{{ row.order }}</td><td>{{ siteName(Number(row.site_id)) }}</td><td>#{{ row.movement_id }}</td><td>{{ row.original_value }}</td><td>{{ row.returned_value }}</td><td>{{ row.invoiced_value }}</td><td>{{ row.value }}</td></tr></tbody></table>
      <p v-if="!reportPaged.total" class="empty">{{ t('No report rows.') }}</p>
    </section>
  </template>
  <!-- Flat Top-Level Tab: 18-Invariant Subledger Reconciliation -->
  <template v-if="currentSection === 'reconciliation'">
    <form class="panel record-form" @submit.prevent="run(loadSubledgerReconciliation)">
      <h2>{{ t('Subledger reconciliation (18)') }}</h2>
      <div class="field-wrap"><label>{{ t('Domain') }}<select v-model="reconDomain">
        <option value="all">{{ t('All') }}</option>
        <option value="ar">AR</option>
        <option value="ap">AP</option>
        <option value="inventory">Inventory</option>
        <option value="assets">Fixed Assets</option>
        <option value="bank">Bank</option>
        <option value="payroll">Payroll</option>
        <option value="vat">VAT</option>
        <option value="revenue">Revenue</option>
      </select></label></div>
      <DateInput :label="t('As of')" v-model="reconAsOf" type="date" />
      <div class="field-wrap"><label>{{ t('Status') }}<select v-model="reconStatusFilter">
        <option value="all">{{ t('All') }}</option>
        <option value="CLEAN">CLEAN</option>
        <option value="VARIANCE">VARIANCE</option>
      </select></label></div>
      <div class="actions"><button type="submit" class="primary" :disabled="busy">{{ t('Refresh') }}</button></div>
    </form>
    <section v-if="reconResult" class="panel table-panel">
      <p><strong>{{ t('Status') }}:</strong> {{ reconResult.status }} · <strong>{{ t('Passed') }}:</strong> {{ reconResult.clean_count ?? reconResult.passed_count ?? '—' }} / {{ reconResult.total_invariants ?? 18 }}</p>
      <TableToolbar :page="tbl('recon18').page" :size="tbl('recon18').size" :count="reconPaged.total" :query="tbl('recon18').query" @page="tbl('recon18').page=$event" @size="tbl('recon18').size=$event;tbl('recon18').page=1" @search="tbl('recon18').query=$event;tbl('recon18').page=1" />
      <table>
        <thead><tr><th>#</th><th>{{ t('Invariant') }}</th><th class="num">{{ t('Subledger') }}</th><th class="num">{{ t('General Ledger') }}</th><th class="num">{{ t('Variance') }}</th><th>{{ t('Status') }}</th></tr></thead>
        <tbody>
          <tr v-for="(inv, idx) in reconPaged.rows" :key="inv.key ?? idx">
            <td>{{ inv.index ?? (idx + 1) }}</td>
            <td>{{ inv.name ?? inv.key }}</td>
            <td class="num">{{ inv.subledger_total ?? inv.subledger ?? '0.00' }}</td>
            <td class="num">{{ inv.gl_total ?? inv.gl ?? '0.00' }}</td>
            <td class="num"><strong>{{ inv.variance ?? '0.00' }}</strong></td>
            <td>{{ inv.status ?? (Number(inv.variance ?? 0) === 0 ? 'CLEAN' : 'VARIANCE') }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!reconPaged.total" class="empty">{{ t('No matching records.') }}</p>
    </section>
  </template>

  <!-- Flat Top-Level Tab: IAS 34 Interim Financial Reporting -->
  <template v-if="currentSection === 'ias34'">
    <form class="panel record-form" @submit.prevent="run(loadIas34Report)">
      <h2>{{ t('IAS 34 Interim') }}</h2>
      <DateInput :label="t('From date')" v-model="ias34Start" type="date" required />
      <DateInput :label="t('To date')" v-model="ias34End" type="date" required />
      <div class="field-wrap"><label>{{ t('Seasonality note') }}<input v-model="ias34Seasonality" maxlength="500"></label></div>
      <div class="field-wrap"><label>{{ t('Accounting policy changes') }}<input v-model="ias34PolicyChanges" maxlength="500"></label></div>
      <div class="actions"><button type="submit" class="primary" :disabled="busy">{{ t('Refresh') }}</button></div>
    </form>
    <section v-if="ias34Report" class="panel">
      <pre style="margin:0;white-space:pre-wrap;font-size:0.85rem;">{{ JSON.stringify(ias34Report, null, 2) }}</pre>
    </section>
  </template>

  <!-- Flat Top-Level Tab: IFRS 7 Financial Instruments Disclosures -->
  <template v-if="currentSection === 'ifrs7'">
    <form class="panel record-form" @submit.prevent="run(loadIfrs7Report)">
      <h2>{{ t('IFRS 7 Disclosures') }}</h2>
      <DateInput :label="t('As of')" v-model="ifrs7AsOf" type="date" required />
      <div class="actions"><button type="submit" class="primary" :disabled="busy">{{ t('Refresh') }}</button></div>
    </form>
    <section v-if="ifrs7Report" class="panel table-panel">
      <TableToolbar :page="tbl('ifrs7').page" :size="tbl('ifrs7').size" :count="ifrs7Paged.total" :query="tbl('ifrs7').query" @page="tbl('ifrs7').page=$event" @size="tbl('ifrs7').size=$event;tbl('ifrs7').page=1" @search="tbl('ifrs7').query=$event;tbl('ifrs7').page=1" />
      <table>
        <thead><tr><th>{{ t('Category') }}</th><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th class="num">{{ t('Carrying amount') }}</th></tr></thead>
        <tbody>
          <tr v-for="(row, idx) in ifrs7Paged.rows" :key="row.code ?? idx">
            <td>{{ row.category }}</td>
            <td>{{ row.code }}</td>
            <td>{{ row.name }}</td>
            <td class="num">{{ row.carrying_amount ?? row.balance ?? '0.00' }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!ifrs7Paged.total" class="empty">{{ t('No matching records.') }}</p>
    </section>
  </template>

  <!-- Flat Top-Level Tab: IFRS 13 Fair Value Hierarchy -->
  <template v-if="currentSection === 'ifrs13'">
    <form v-if="permissions('setup')" class="panel record-form" @submit.prevent="run(saveIfrs13Measurement)">
      <h2>{{ t('IFRS 13 Fair Value') }}</h2>
      <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs13Form.code" required maxlength="40"></label></div>
      <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs13Form.instrument_name" required maxlength="160"></label></div>
      <div class="field-wrap"><label>{{ t('Hierarchy level') }}<select v-model="ifrs13Form.hierarchy_level">
        <option value="level_1">Level 1 (Quoted prices)</option>
        <option value="level_2">Level 2 (Observable inputs)</option>
        <option value="level_3">Level 3 (Unobservable inputs)</option>
      </select></label></div>
      <DateInput :label="t('Effective date')" v-model="ifrs13Form.measurement_date" type="date" required />
      <div class="field-wrap"><label>{{ t('Opening balance') }}<input v-model="ifrs13Form.opening_fair_value_base" inputmode="decimal"></label></div>
      <div class="field-wrap"><label>{{ t('Closing balance') }}<input v-model="ifrs13Form.closing_fair_value_base" required inputmode="decimal"></label></div>
      <div class="actions"><button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button></div>
    </form>
    <section class="panel table-panel">
      <div class="row-actions" style="gap:10px;align-items:flex-end;margin-bottom:10px;">
        <DateInput :label="t('As of')" v-model="ifrs13AsOf" type="date" />
        <div class="field-wrap"><label>{{ t('Hierarchy level') }}<select v-model="ifrs13LevelFilter">
          <option value="all">{{ t('All') }}</option>
          <option value="level_1">Level 1</option>
          <option value="level_2">Level 2</option>
          <option value="level_3">Level 3</option>
        </select></label></div>
        <button type="button" class="secondary" :disabled="busy" @click="run(loadIfrs13Report)">{{ t('Refresh') }}</button>
      </div>
      <TableToolbar :page="tbl('ifrs13').page" :size="tbl('ifrs13').size" :count="ifrs13Paged.total" :query="tbl('ifrs13').query" @page="tbl('ifrs13').page=$event" @size="tbl('ifrs13').size=$event;tbl('ifrs13').page=1" @search="tbl('ifrs13').query=$event;tbl('ifrs13').page=1" />
      <table>
        <thead><tr><th>{{ t('Hierarchy level') }}</th><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Type') }}</th><th class="num">{{ t('Closing balance') }}</th></tr></thead>
        <tbody>
          <tr v-for="(it, idx) in ifrs13Paged.rows" :key="it.id ?? idx">
            <td>{{ it.level }}</td>
            <td>{{ it.code }}</td>
            <td>{{ it.instrument_name }}</td>
            <td>{{ it.valuation_technique }}</td>
            <td class="num">{{ it.closing_fair_value_base }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!ifrs13Paged.total" class="empty">{{ t('No matching records.') }}</p>
    </section>
  </template>

  <template v-if="(tab === 'Accounting setup' || tab === 'IFRS / IAS Standards') && config">
    <template v-if="form === 'accounts'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="saveConfig('accounts', acct, () => { acct = {kind: 'asset', detail: true, active: true} })">
        <h2>{{ t(acct.id ? 'Edit account' : 'New account') }}</h2>
        <div class="field-wrap"><label>{{ t('Code') }}<input data-field="code" :placeholder="t('e.g., CODE-001')" v-model="acct.code" required maxlength="24"></label><FieldHint :label="t('Code')" required /></div>
        <div class="field-wrap"><label>{{ t('Name') }}<input data-field="name" :placeholder="t('e.g., John Doe')" v-model="acct.name" required maxlength="120"></label><FieldHint :label="t('Name')" required /></div>
        <div class="field-wrap"><label>{{ t('Account type') }}<select data-field="kind" v-model="acct.kind"><option v-for="kind in kinds" :key="kind" :value="kind">{{ t(kind) }}</option></select></label><FieldHint :label="t('Account type')" /></div>
        <div class="field-wrap"><label>{{ t('Parent account') }}<EntityAutocomplete v-model="acct.parent_id" lookup="accounts" :local-items="config.accounts.filter(a => !a.detail && a.kind === acct.kind && a.id !== acct.id).map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" :empty-label="t('None')" data-field="parent_id" /></label><FieldHint :label="t('Parent account')" /></div>
        <div class="field-wrap"><label class="delegation-check"><input data-field="detail" v-model="acct.detail" type="checkbox">{{ t('Posting account') }}</label><FieldHint :label="t('Posting account')" /></div>
        <div class="field-wrap"><label class="delegation-check"><input data-field="active" v-model="acct.active" type="checkbox">{{ t('Active') }}</label><FieldHint :label="t('Active')" /></div>
        <div class="actions"><button class="primary" :disabled="busy">{{ t('Save') }}</button>
          <button v-if="acct.id" type="button" class="secondary" @click="acct = {kind: 'asset', detail: true, active: true}">{{ t('Cancel') }}</button>
          <button v-else type="button" class="secondary" @click="acct = {kind: 'asset', detail: true, active: true}">{{ t('New account') }}</button></div>
      </form>
      <section class="panel table-panel approval-section"><TableToolbar :page="tbl('accounts').page" :size="tbl('accounts').size" :count="accountsPaged.total" :query="tbl('accounts').query" @page="tbl('accounts').page=$event" @size="tbl('accounts').size=$event;tbl('accounts').page=1" @search="tbl('accounts').query=$event;tbl('accounts').page=1" /><table><thead><tr><th>{{ t('Account') }}</th><th>{{ t('Parent account') }}</th><th>{{ t('Account type') }}</th><th>{{ t('Status') }}</th><th v-if="permissions('setup')">{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="a in accountsPaged.rows" :key="a.id"><td>{{ a.code }} · {{ a.name }}</td><td>{{ code(a.parent_id) }}</td><td>{{ t(a.kind) }} · {{ t(a.control ? 'Control account' : a.detail ? 'Posting account' : 'Group') }}</td>
          <td>{{ t(a.active ? 'Active' : 'Inactive') }}</td>
          <td v-if="permissions('setup')" class="actions">
            <button type="button" class="secondary" :disabled="busy" @click="acct = {...a}">{{ t('Edit') }}</button>
            <button type="button" class="secondary" :disabled="busy" @click="toggleAccountActive(a)">{{ t(a.active ? 'Deactivate' : 'Activate') }}</button>
            <button v-if="!a.control" type="button" class="secondary" :disabled="busy" @click="removeSetupItem('accounts/' + a.id, () => { if (acct.id === a.id) acct = {kind: 'asset', detail: true, active: true} })">{{ t('Delete') }}</button>
          </td></tr></tbody></table></section>
    </template>
    <template v-if="form === 'periods'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="openPeriod">
        <div class="field-wrap"><label>{{ t('Financial month') }}
          <select data-field="periodMonth" v-model="periodMonth" required>
            <option disabled value="">{{ t('Choose a month') }}</option>
            <option v-for="month in monthChoices" :key="month.value" :value="month.value">{{ month.label }}</option>
          </select>
        </label><FieldHint :label="t('Financial month')" required /></div>
        <div class="field-wrap"><label>{{ t('Financial year') }}
          <input data-field="periodYear" v-model.number="periodYear" type="number" inputmode="numeric" min="1" max="9999" step="1" placeholder="2026" required>
        </label><FieldHint :label="t('Financial year')" required /></div>
        <button class="primary" :disabled="busy">{{ t('Open period') }}</button>
      </form>

      <section v-if="config" class="panel" style="margin-block: 14px;">
        <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-block-end: 10px;">
          <div>
            <h3 style="margin: 0;">{{ t('Period close governance policies') }}</h3>
            <p style="margin: 4px 0 0; opacity: 0.8;">{{ t('Configure mandatory override justification, reopen segregation of duties (SoD), and outbox escalation alerts.') }}</p>
          </div>
          <button
            v-if="permissions('setup')"
            type="button"
            class="primary"
            :disabled="governancePolicySaving"
            @click="saveGovernancePolicy()"
          >
            {{ governancePolicySaving ? t('Saving...') : t('Save governance policy') }}
          </button>
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 10px; align-items: center;">
          <label style="display: inline-flex; align-items: center; gap: 8px;">
            <input v-model="governancePolicy.require_override_reason" type="checkbox" :disabled="!permissions('setup')" />
            <span>{{ t('Require reason when overriding close warnings') }}</span>
          </label>
          <label style="display: inline-flex; align-items: center; gap: 8px;">
            <span>{{ t('Minimum justification length') }}</span>
            <input
              v-model.number="governancePolicy.min_governance_reason_length"
              type="number"
              min="3"
              max="200"
              style="width: 76px;"
              :disabled="!permissions('setup')"
            />
          </label>
          <label style="display: inline-flex; align-items: center; gap: 8px;">
            <input v-model="governancePolicy.enforce_reopen_sod" type="checkbox" :disabled="!permissions('setup')" />
            <span>{{ t('Enforce reopen Segregation of Duties (SoD)') }}</span>
          </label>
          <label style="display: inline-flex; align-items: center; gap: 8px;">
            <input v-model="governancePolicy.emit_governance_outbox_alerts" type="checkbox" :disabled="!permissions('setup')" />
            <span>{{ t('Emit outbox escalation alerts') }}</span>
          </label>
        </div>
      </section>

      <section v-if="config?.periods?.length" class="panel" style="margin-block: 14px;">
        <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-block-end: 12px;">
          <div>
            <h3 style="margin: 0;">{{ t('Period-close readiness') }}</h3>
            <p style="margin: 4px 0 0; opacity: 0.8;">{{ t('Pre-close audit across postings, draft journals, orphan FX, and prepayment carrying provenance.') }}</p>
          </div>
          <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 8px;">
            <select v-model="readinessPeriodId" @change="onReadinessPeriodChange()">
              <option v-for="p in config.periods" :key="p.id" :value="p.id">
                {{ p.start }} → {{ p.end }} ({{ t(p.closed_at ? 'Closed' : 'Open') }})
              </option>
            </select>
            <button type="button" class="secondary" :disabled="readinessLoading || !readinessPeriodId" @click="loadPeriodReadiness()">
              {{ readinessLoading ? t('Checking...') : t('Refresh audit') }}
            </button>
            <button
              v-if="periodReadiness && !periodReadiness.period.closed_at && permissions('close')"
              type="button"
              class="primary"
              :disabled="busy || readinessLoading || !periodReadiness.can_close"
              @click="closePeriodWithCheck(periodReadiness.period.id)"
            >
              {{ t('Close period') }}
            </button>
            <button
              v-else-if="periodReadiness && periodReadiness.period.closed_at && !nextOpenPeriodAfterSelected && permissions('setup')"
              type="button"
              class="primary"
              :disabled="busy || readinessLoading"
              @click="openNextPeriodFromReadiness()"
            >
              {{ t('Open next period') }}
            </button>
          </div>
        </div>

        <div v-if="periodReadiness" style="display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-block-end: 12px;">
          <span
            :style="{
              padding: '4px 10px',
              borderRadius: '999px',
              fontWeight: '600',
              fontSize: '0.85rem',
              background: periodReadiness.status === 'READY' ? '#dcfce7' : periodReadiness.status === 'WARNINGS' ? '#fef3c7' : '#fee2e2',
              color: periodReadiness.status === 'READY' ? '#166534' : periodReadiness.status === 'WARNINGS' ? '#92400e' : '#991b1b',
            }"
          >
            {{
              periodReadiness.status === 'READY'
                ? t('Ready to close')
                : periodReadiness.status === 'WARNINGS'
                  ? t('Warnings found')
                  : t('Blocked from closing')
            }}
          </span>
          <span>{{ t('Blocking issues') }}: <strong>{{ periodReadiness.blockers_count }}</strong></span>
          <span>·</span>
          <span>{{ t('Audit warnings') }}: <strong>{{ periodReadiness.warnings_count }}</strong></span>
        </div>

        <div
          v-if="periodReadiness"
          style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px;"
        >
          <div
            v-for="chk in periodReadiness.checks"
            :key="chk.key"
            style="border: 1px solid var(--border, #d1d5db); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; justify-content: space-between; gap: 8px;"
          >
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 6px;">
              <strong>{{ readinessCheckTitle(chk.key) }}</strong>
              <span
                :style="{
                  padding: '2px 8px',
                  borderRadius: '999px',
                  fontSize: '0.78rem',
                  fontWeight: '600',
                  background: chk.status === 'PASS' ? '#dcfce7' : chk.status === 'WARN' ? '#fef3c7' : '#fee2e2',
                  color: chk.status === 'PASS' ? '#166534' : chk.status === 'WARN' ? '#92400e' : '#991b1b',
                }"
              >
                {{ chk.status === 'PASS' ? t('Clean') : `${chk.count} ${chk.status === 'WARN' ? t('Warnings') : t('Blocking')}` }}
              </span>
            </div>
            <div v-if="chk.key === 'orphan_fx' && chk.count > 0" style="font-size: 0.85rem; opacity: 0.85;">
              {{ t('Critical FX errors') }}: {{ chk.critical_count ?? 0 }} · {{ t('Review warnings') }}: {{ chk.warning_count ?? 0 }}
            </div>
            <div v-if="chk.count > 0" style="display: flex; flex-wrap: wrap; gap: 6px;">
              <button
                v-if="chk.key === 'missing_fx_revaluation'"
                type="button"
                class="primary"
                style="font-size: 0.82rem; padding: 4px 10px;"
                @click="openInlineFxWizardForReadiness()"
              >
                {{ t('Preview FX revaluation') }}
              </button>
              <button
                v-if="chk.key === 'unposted_period_depreciation'"
                type="button"
                class="primary"
                style="font-size: 0.82rem; padding: 4px 10px;"
                @click="openInlineDepreciationWizardForReadiness()"
              >
                {{ t('Preview depreciation') }}
              </button>
              <button type="button" class="secondary" style="font-size: 0.82rem; padding: 4px 10px;" @click="navigateToAuditTarget(chk.target_section)">
                {{ t('Inspect & resolve') }}
              </button>
            </div>
          </div>
        </div>

        <div
          v-if="showInlineDepreciationWizard"
          style="margin-block-start: 14px; border: 1px solid var(--border, #cbd5e1); border-radius: 10px; padding: 14px; background: var(--surface-alt, #f8fafc);"
        >
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-block-end: 10px;">
            <h4 style="margin: 0;">{{ t('Period-end asset depreciation wizard') }}</h4>
            <button type="button" class="secondary" style="font-size: 0.82rem; padding: 4px 10px;" @click="showInlineDepreciationWizard = false">
              {{ t('Close') }}
            </button>
          </div>
          <div style="display: flex; flex-wrap: wrap; align-items: end; gap: 10px; margin-block-end: 10px;">
            <label style="display: flex; flex-direction: column; gap: 4px;">
              <span>{{ t('Depreciation expense account') }}</span>
              <input v-model="deprExpenseAccount" type="text" maxlength="24" placeholder="DEPR-EXP" />
            </label>
            <label style="display: flex; flex-direction: column; gap: 4px;">
              <span>{{ t('Accumulated depreciation account') }}</span>
              <input v-model="deprAccumulatedAccount" type="text" maxlength="24" placeholder="ACCUM-DEPR" />
            </label>
            <button type="button" class="secondary" :disabled="busy" @click="loadPeriodDepreciationPreview()">
              {{ t('Preview depreciation') }}
            </button>
            <button
              v-if="depreciationPreview && depreciationPreview.items.length > 0 && allows(workspace, 'accounting.post')"
              type="button"
              class="primary"
              :disabled="busy"
              @click="postPeriodDepreciation()"
            >
              {{ depreciationPreview.requires_supplementary_run ? t('Post supplementary depreciation') : t('Post monthly depreciation') }}
            </button>
          </div>

          <div v-if="depreciationPreview" style="display: flex; flex-direction: column; gap: 10px;">
            <p style="margin: 0; font-size: 0.92rem;">
              <strong>{{ t('Eligible assets') }}:</strong> {{ depreciationPreview.assets_count }}
              · <strong>{{ t('Total depreciation') }}:</strong> {{ depreciationPreview.total_amount }} {{ depreciationPreview.ledger_currency }}
              <template v-if="depreciationPreview.has_prior_runs && depreciationPreview.existing_run">
                · <strong>{{ t('Posted run') }}:</strong> {{ depreciationPreview.existing_run.number }} ({{ depreciationPreview.existing_run.entry_number }})
              </template>
            </p>
            <div v-if="depreciationPreview.items.length > 0" style="overflow-x: auto;">
              <table>
                <thead>
                  <tr>
                    <th>{{ t('Tag') }}</th>
                    <th>{{ t('Name') }}</th>
                    <th>{{ t('Base purchase cost') }}</th>
                    <th>{{ t('Salvage value') }}</th>
                    <th>{{ t('Useful life (months)') }}</th>
                    <th>{{ t('Monthly depreciation') }}</th>
                    <th>{{ t('Accumulated depreciation') }}</th>
                    <th>{{ t('Net book value') }}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="item in depreciationPreview.items" :key="item.asset_id">
                    <td><bdi>{{ item.asset_tag }}</bdi></td>
                    <td>{{ item.asset_name }}</td>
                    <td>{{ item.base_purchase_cost }}</td>
                    <td>{{ item.salvage_value }}</td>
                    <td>{{ item.useful_life_months }}</td>
                    <td><strong>{{ item.depreciation_amount }}</strong></td>
                    <td>{{ item.accumulated_after }}</td>
                    <td>{{ item.net_book_value_after }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div
          v-if="showInlineFxWizard"
          style="margin-block-start: 14px; border: 1px solid var(--border, #cbd5e1); border-radius: 10px; padding: 14px; background: var(--surface-alt, #f8fafc);"
        >
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-block-end: 10px;">
            <h4 style="margin: 0;">{{ t('Period-end FX revaluation wizard') }}</h4>
            <button type="button" class="secondary" style="font-size: 0.82rem; padding: 4px 10px;" @click="showInlineFxWizard = false">
              {{ t('Close') }}
            </button>
          </div>
          <div style="display: flex; flex-wrap: wrap; align-items: end; gap: 10px; margin-block-end: 10px;">
            <label style="display: flex; flex-direction: column; gap: 4px;">
              <span>{{ t('Valuation date') }}</span>
              <input v-model="fxRevalDate" type="date" />
            </label>
            <label style="display: flex; flex-direction: column; gap: 4px; min-width: 220px;">
              <span>{{ t('Notes') }}</span>
              <input v-model="fxRevalNotes" type="text" :placeholder="t('Optional period-end FX memo')" />
            </label>
            <label style="display: inline-flex; align-items: center; gap: 6px; padding-block-end: 6px;">
              <input v-model="fxRevalAutoReverse" type="checkbox" />
              <span>{{ t('Auto-reverse on first day of next period') }}</span>
            </label>
            <button type="button" class="secondary" :disabled="busy || !fxRevalDate" @click="runFxRevaluation(true)">
              {{ t('Refresh preview') }}
            </button>
            <button
              v-if="permissions('manual')"
              type="button"
              class="primary"
              :disabled="busy || !fxRevalDate || !fxRevalResult || !fxRevalResult.items.length || !!fxRevalResult.run_id"
              @click="runFxRevaluation(false)"
            >
              {{ t('Post revaluation') }}
            </button>
          </div>
          <div v-if="fxRevalResult">
            <div style="display: flex; flex-wrap: wrap; gap: 14px; font-size: 0.9rem; margin-block-end: 8px;">
              <span>{{ t('Unrealized gain') }}: <strong>{{ fxRevalResult.total_unrealized_gain }}</strong></span>
              <span>{{ t('Unrealized loss') }}: <strong>{{ fxRevalResult.total_unrealized_loss }}</strong></span>
              <span>{{ t('Net delta') }}: <strong>{{ fxRevalResult.net_unrealized_delta }}</strong></span>
            </div>
            <p v-if="!fxRevalResult.items.length" style="margin: 0; opacity: 0.8;">
              {{ t('No open foreign-currency balances require revaluation as of this date.') }}
            </p>
            <table v-else>
              <thead>
                <tr>
                  <th>{{ t('Reference') }}</th>
                  <th>{{ t('Type') }}</th>
                  <th>{{ t('Currency') }}</th>
                  <th>{{ t('Foreign balance') }}</th>
                  <th>{{ t('Carrying base') }}</th>
                  <th>{{ t('Closing rate') }}</th>
                  <th>{{ t('Revalued base') }}</th>
                  <th>{{ t('Unrealized delta') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(item, idx) in fxRevalResult.items" :key="idx">
                  <td>{{ item.number }}</td>
                  <td>{{ item.kind || '-' }}</td>
                  <td>{{ item.currency }}</td>
                  <td>{{ item.open_tx_amount }}</td>
                  <td>{{ item.carrying_base_amount }}</td>
                  <td>{{ item.closing_rate }}</td>
                  <td>{{ item.revalued_base_amount }}</td>
                  <td>{{ item.unrealized_fx_diff }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-if="periodReadiness && periodReadiness.details.draft_entries.length" style="margin-block-start: 12px;">
          <h4 style="margin: 0 0 6px;">{{ t('Unposted draft journal entries in period') }}</h4>
          <table>
            <thead><tr><th>{{ t('Journal entry') }}</th><th>{{ t('Date') }}</th><th>{{ t('Description') }}</th><th>{{ t('Actions') }}</th></tr></thead>
            <tbody>
              <tr v-for="de in periodReadiness.details.draft_entries" :key="de.id">
                <td>{{ de.number }}</td>
                <td>{{ de.date }}</td>
                <td>{{ de.description }}</td>
                <td><button type="button" class="secondary" @click="openEntry(de.id)">{{ t('Open') }}</button></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="periodReadiness && periodReadiness.details.provenance_exceptions.length" style="margin-block-start: 12px;">
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-block-end: 6px;">
            <h4 style="margin: 0;">{{ t('Prepayment carrying provenance exceptions') }}</h4>
            <a
              class="secondary"
              style="padding: 4px 10px; border-radius: 6px; text-decoration: none; font-size: 0.85rem;"
              :href="'/api/accounting/prepayment-provenance?period_id=' + periodReadiness.period.id + '&exceptions_only=1&export=csv'"
            >
              {{ t('Export exceptions CSV') }}
            </a>
          </div>
          <table>
            <thead>
              <tr>
                <th>{{ t('Journal entry') }}</th>
                <th>{{ t('Prepayment') }}</th>
                <th>{{ t('Supplier invoice') }}</th>
                <th>{{ t('Currency') }}</th>
                <th>{{ t('Carrying amount') }}</th>
                <th>{{ t('Source') }}</th>
                <th>{{ t('Actions') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ex in periodReadiness.details.provenance_exceptions" :key="ex.id">
                <td>{{ ex.entry_number }}</td>
                <td>{{ ex.prepayment_number }}</td>
                <td>{{ ex.invoice_number }}</td>
                <td>{{ ex.currency }}</td>
                <td>{{ ex.carrying_amount }}</td>
                <td>{{ ex.source }}</td>
                <td>
                  <button
                    v-if="ex.entry_id"
                    type="button"
                    class="secondary"
                    @click="openEntry(ex.entry_id)"
                  >
                    {{ t('Open') }}
                  </button>
                  <span v-else>—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-if="periodReadiness && periodAuditLogs.length" style="margin-block-start: 14px;">
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-block-end: 6px;">
            <strong>{{ t('Period governance audit trail') }} ({{ periodAuditLogs.length }})</strong>
            <a
              class="secondary"
              style="padding: 4px 10px; border-radius: 6px; text-decoration: none; font-size: 0.85rem;"
              :href="'/api/accounting/periods/' + periodReadiness.period.id + '/audit-log?export=csv'"
            >
              {{ t('Export audit log CSV') }}
            </a>
          </div>
          <table>
            <thead>
              <tr>
                <th>{{ t('Timestamp') }}</th>
                <th>{{ t('Action') }}</th>
                <th>{{ t('Actor') }}</th>
                <th>{{ t('Readiness snapshot') }}</th>
                <th>{{ t('Reason / Note') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="log in periodAuditLogs" :key="log.id">
                <td>{{ log.created_at }}</td>
                <td>{{ t(log.action === 'closed' ? 'Closed' : 'Reopened') }}</td>
                <td>{{ log.actor_username }}</td>
                <td>
                  <span v-if="log.readiness_status">
                    {{ log.readiness_status }} ({{ log.blocking_count }} / {{ log.warnings_count }})
                  </span>
                  <span v-else>—</span>
                </td>
                <td>{{ log.reason || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section v-if="config?.periods?.length" class="panel" style="margin-block: 14px;">
        <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-block-end: 12px;">
          <div>
            <h3 style="margin: 0;">{{ t('Period close governance & override KPIs') }}</h3>
            <p style="margin: 4px 0 0; opacity: 0.8;">{{ t('Cross-period close compliance, warning override rate, reopen exceptions, and actor audit trail.') }}</p>
          </div>
          <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 8px;">
            <input
              v-model="govYearFilter"
              type="text"
              inputmode="numeric"
              maxlength="4"
              :placeholder="t('Year (e.g. 2026)')"
              style="width: 130px;"
              @keyup.enter="loadGovernanceSummary()"
            />
            <select v-model="govActionFilter" @change="loadGovernanceSummary()">
              <option value="">{{ t('All actions') }}</option>
              <option value="closed">{{ t('Closed') }}</option>
              <option value="reopened">{{ t('Reopened') }}</option>
            </select>
            <input
              v-model="govActorFilter"
              type="text"
              :placeholder="t('Filter by actor')"
              style="width: 150px;"
              @keyup.enter="loadGovernanceSummary()"
            />
            <label style="display: inline-flex; align-items: center; gap: 6px; font-size: 0.9rem;">
              <input v-model="govOverridesOnly" type="checkbox" @change="loadGovernanceSummary()" />
              <span>{{ t('Overrides & exceptions only') }}</span>
            </label>
            <button type="button" class="secondary" :disabled="governanceLoading" @click="loadGovernanceSummary()">
              {{ governanceLoading ? t('Loading...') : t('Refresh KPIs') }}
            </button>
            <a
              class="secondary"
              style="padding: 6px 12px; border-radius: 6px; text-decoration: none; font-size: 0.9rem;"
              :href="governanceCsvUrl"
            >
              {{ t('Export governance CSV') }}
            </a>
          </div>
        </div>

        <div
          v-if="governanceSummary"
          style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-block-end: 14px;"
        >
          <div class="panel" style="padding: 10px 12px;">
            <div style="font-size: 0.8rem; opacity: 0.75;">{{ t('Total periods') }}</div>
            <div style="font-size: 1.35rem; font-weight: 700;">{{ governanceSummary.kpis.total_periods }}</div>
            <div style="font-size: 0.8rem; opacity: 0.8;">
              {{ t('Closed') }}: {{ governanceSummary.kpis.closed_periods }} · {{ t('Open') }}: {{ governanceSummary.kpis.open_periods }}
            </div>
          </div>
          <div class="panel" style="padding: 10px 12px;">
            <div style="font-size: 0.8rem; opacity: 0.75;">{{ t('Clean closes') }}</div>
            <div style="font-size: 1.35rem; font-weight: 700;">{{ governanceSummary.kpis.clean_closes }}</div>
            <div style="font-size: 0.8rem; opacity: 0.8;">
              {{ governanceSummary.kpis.clean_close_rate_pct }}% · {{ t('Total closes') }}: {{ governanceSummary.kpis.total_closes }}
            </div>
          </div>
          <div class="panel" style="padding: 10px 12px;">
            <div style="font-size: 0.8rem; opacity: 0.75;">{{ t('Warning override closes') }}</div>
            <div style="font-size: 1.35rem; font-weight: 700;">{{ governanceSummary.kpis.warning_override_closes }}</div>
            <div style="font-size: 0.8rem; opacity: 0.8;">
              {{ governanceSummary.kpis.warning_override_rate_pct }}% {{ t('of closes') }}
            </div>
          </div>
          <div class="panel" style="padding: 10px 12px;">
            <div style="font-size: 0.8rem; opacity: 0.75;">{{ t('Total reopens') }}</div>
            <div style="font-size: 1.35rem; font-weight: 700;">{{ governanceSummary.kpis.total_reopens }}</div>
            <div style="font-size: 0.8rem; opacity: 0.8;">
              {{ governanceSummary.kpis.reopen_rate_pct }}% {{ t('of events') }}
            </div>
          </div>
          <div class="panel" style="padding: 10px 12px;">
            <div style="font-size: 0.8rem; opacity: 0.75;">{{ t('Exception rate') }}</div>
            <div style="font-size: 1.35rem; font-weight: 700;">{{ governanceSummary.kpis.override_rate_pct }}%</div>
            <div style="font-size: 0.8rem; opacity: 0.8;">
              {{ governanceSummary.kpis.exception_events }} / {{ governanceSummary.count }}
            </div>
          </div>
        </div>

        <div v-if="governanceSummary?.top_actors?.length" style="display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-block-end: 12px;">
          <strong style="font-size: 0.9rem;">{{ t('Top governance actors') }}:</strong>
          <span
            v-for="act in governanceSummary.top_actors"
            :key="act.actor_username"
            style="padding: 3px 10px; border-radius: 999px; border: 1px solid currentColor; font-size: 0.85rem; opacity: 0.9;"
          >
            {{ act.actor_username }} ({{ act.closes }} {{ t('Closed') }} / {{ act.reopens }} {{ t('Reopened') }} / {{ act.overrides }} {{ t('Overrides') }})
          </span>
        </div>

        <div v-if="governanceSummary">
          <table v-if="governanceSummary.events.length">
            <thead>
              <tr>
                <th>{{ t('Period') }}</th>
                <th>{{ t('Timestamp') }}</th>
                <th>{{ t('Action') }}</th>
                <th>{{ t('Actor') }}</th>
                <th>{{ t('Readiness snapshot') }}</th>
                <th>{{ t('Override') }}</th>
                <th>{{ t('Reason / Note') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ev in governanceSummary.events" :key="ev.id">
                <td>{{ ev.period_start }} → {{ ev.period_end }}</td>
                <td>{{ ev.created_at }}</td>
                <td>{{ t(ev.action === 'closed' ? 'Closed' : 'Reopened') }}</td>
                <td>{{ ev.actor_username }}</td>
                <td>
                  <span v-if="ev.readiness_status">
                    {{ ev.readiness_status }} ({{ ev.blocking_count }} / {{ ev.warnings_count }})
                  </span>
                  <span v-else>—</span>
                </td>
                <td>{{ ev.warnings_acknowledged || ev.warnings_count > 0 ? t('Yes') : '—' }}</td>
                <td>{{ ev.reason || '—' }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else style="margin: 6px 0 0; opacity: 0.75;">{{ t('No governance events match the selected filters.') }}</p>
        </div>
      </section>

      <section class="panel table-panel"><TableToolbar :page="tbl('periods').page" :size="tbl('periods').size" :count="periodsPaged.total" :query="tbl('periods').query" @page="tbl('periods').page=$event" @size="tbl('periods').size=$event;tbl('periods').page=1" @search="tbl('periods').query=$event;tbl('periods').page=1" /><table><thead><tr><th>{{ t('From date') }}</th><th>{{ t('To date') }}</th><th>{{ t('Status') }}</th><th>{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="p in periodsPaged.rows" :key="p.id"><td>{{ p.start }}</td><td>{{ p.end }}</td><td>{{ t(p.closed_at ? 'Closed' : 'Open') }}</td>
          <td class="actions">
            <button type="button" class="secondary" :disabled="readinessLoading" @click="loadPeriodReadiness(p.id)">{{ t('Check readiness') }}</button>
            <button v-if="!p.closed_at && permissions('close')" type="button" class="secondary" :disabled="busy" @click="closePeriodWithCheck(p.id)">{{ t('Close period') }}</button>
            <button v-if="p.closed_at && permissions('close')" type="button" class="secondary" :disabled="busy" @click="reopenPeriodWithReason(p.id)">{{ t('Reopen') }}</button>
            <button v-if="!p.closed_at && permissions('setup')" type="button" class="secondary" :disabled="busy" @click="removeSetupItem('periods/' + p.id)">{{ t('Delete') }}</button>
          </td></tr></tbody></table></section>
    </template>
    <template v-if="form === 'rules'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="saveRule">
        <div class="field-wrap"><label>{{ t('Movement') }}<select data-field="kind" v-model="rule.kind" :disabled="!!rule.id" @change="rule = {kind: rule.kind}"><option v-for="kind in ['receipt', 'return', 'correction', 'opening', 'maint_issue', 'transfer_out', 'mfg_issue']" :key="kind" :value="kind">{{ t(kind) }}</option></select></label><FieldHint :label="t('Movement')" /></div>
        <DateInput data-field="starts" :label="t('Effective date')" v-model="rule.starts" type="date" required />
        <template v-if="['receipt','opening','maint_issue','transfer_out','mfg_issue'].includes(rule.kind ?? '')">
          <div class="field-wrap"><label>{{ t('Inventory account') }}<EntityAutocomplete v-model="rule.inventory_id" lookup="accounts" :local-items="config.accounts.filter(a => a.active && a.detail && a.kind === 'asset').map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" data-field="inventory_id" required /></label><FieldHint :label="t('Inventory account')" required /></div>
          <div class="field-wrap"><label>{{ t('Offset account') }}<EntityAutocomplete v-model="rule.offset_id" lookup="accounts" :local-items="config.accounts.filter(a => a.active && a.detail && a.kind === (rule.kind === 'opening' ? 'equity' : rule.kind === 'maint_issue' ? 'expense' : ['transfer_out','mfg_issue'].includes(rule.kind ?? '') ? 'asset' : 'liability')).map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" data-field="offset_id" required /></label><FieldHint :label="t('Offset account')" required /></div>
        </template>
        <div class="field-wrap" v-if="rule.kind === 'return' || rule.kind === 'transfer_out' || rule.kind === 'mfg_issue'"><label>{{ t('Variance account') }}<EntityAutocomplete v-model="rule.variance_id" lookup="accounts" :local-items="config.accounts.filter(a => a.active && a.detail && a.kind === 'expense').map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" data-field="variance_id" required /></label><FieldHint :label="t('Variance account')" required /></div>
        <div class="actions">
          <button class="primary" :disabled="busy">{{ t(rule.id ? 'Save' : 'Publish rule') }}</button>
          <button v-if="rule.id" type="button" class="secondary" @click="rule = {kind: 'receipt'}">{{ t('Cancel') }}</button>
        </div>
      </form>
      <section class="panel table-panel"><TableToolbar :page="tbl('rules').page" :size="tbl('rules').size" :count="rulesPaged.total" :query="tbl('rules').query" @page="tbl('rules').page=$event" @size="tbl('rules').size=$event;tbl('rules').page=1" @search="tbl('rules').query=$event;tbl('rules').page=1" /><table><thead><tr><th>{{ t('Movement') }}</th><th>{{ t('Effective date') }}</th><th>{{ t('Inventory account') }}</th><th>{{ t('Offset account') }}</th><th>{{ t('Variance account') }}</th><th v-if="permissions('setup')">{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="r in rulesPaged.rows" :key="r.id"><td>{{ t(r.kind) }} · #{{ r.id }}</td><td>{{ r.starts }}</td>
          <td>{{ ['return','correction'].includes(r.kind) ? t('Original receipt') : code(r.inventory_id) }}</td>
          <td>{{ ['return','correction'].includes(r.kind) ? t('Original receipt') : code(r.offset_id) }}</td><td>{{ code(r.variance_id) }}</td>
          <td v-if="permissions('setup')" class="actions">
            <button type="button" class="secondary" :disabled="busy" @click="rule = {...r}">{{ t('Edit') }}</button>
            <button type="button" class="secondary" :disabled="busy" @click="removeSetupItem('rules/' + r.id, () => { if (rule.id === r.id) rule = {kind: 'receipt'} })">{{ t('Delete') }}</button>
          </td></tr></tbody></table></section>
    </template>
    <template v-if="form === 'cutover'">
      <form v-validated-form v-if="!config.activated_at && permissions('setup')" class="panel record-form" @submit.prevent="cutover()">
        <DateInput data-field="cutoff" :label="t('Cutover date')" v-model="cutoff" type="date" required @change="opening = undefined" />
        <button class="primary" :disabled="busy">{{ t('Preview opening balances') }}</button>
      </form>
      <div v-if="config.activated_at" class="panel record-form">
        <p><strong>{{ t('Accounting activated.') }}</strong> · {{ t('Cutover date') }}: {{ config.cutoff }}</p>
      </div>
      <section v-if="opening" class="panel record-form purchase-form">
        <h2>{{ t('Opening balance review') }} · {{ opening.cutoff }}</h2>
        <p>{{ t('Historical movements') }} · {{ opening.movement_count }}</p>
        <div class="table-panel"><TableToolbar :page="tbl('cutoverInv').page" :size="tbl('cutoverInv').size" :count="cutoverInvPaged.total" :query="tbl('cutoverInv').query" @page="tbl('cutoverInv').page=$event" @size="tbl('cutoverInv').size=$event;tbl('cutoverInv').page=1" @search="tbl('cutoverInv').query=$event;tbl('cutoverInv').page=1" /><table><thead><tr><th>{{ t('Site') }}</th><th>{{ t('Inventory value') }} AED</th></tr></thead>
          <tbody><tr v-for="row in cutoverInvPaged.rows" :key="row.site_id"><td>{{ siteName(row.site_id) }}</td><td>{{ row.value }}</td></tr></tbody></table></div>
        <div class="table-panel"><TableToolbar :page="tbl('cutoverGrni').page" :size="tbl('cutoverGrni').size" :count="cutoverGrniPaged.total" :query="tbl('cutoverGrni').query" @page="tbl('cutoverGrni').page=$event" @size="tbl('cutoverGrni').size=$event;tbl('cutoverGrni').page=1" @search="tbl('cutoverGrni').query=$event;tbl('cutoverGrni').page=1" /><table><thead><tr><th>{{ t('Site') }}</th><th>{{ t('Movement') }}</th><th>{{ t('Supplier') }}</th><th>GRN</th><th>GRNI · AED</th></tr></thead>
          <tbody><tr v-for="row in cutoverGrniPaged.rows" :key="row.movement_id"><td>{{ siteName(row.site_id) }}</td><td>#{{ row.movement_id }}</td><td>{{ row.supplier }}</td><td>{{ row.receipt }}</td><td>{{ row.value }}</td></tr></tbody></table></div>
        <div v-if="opening.in_transit?.length" class="table-panel"><TableToolbar :page="tbl('cutoverTransit').page" :size="tbl('cutoverTransit').size" :count="cutoverTransitPaged.total" :query="tbl('cutoverTransit').query" @page="tbl('cutoverTransit').page=$event" @size="tbl('cutoverTransit').size=$event;tbl('cutoverTransit').page=1" @search="tbl('cutoverTransit').query=$event;tbl('cutoverTransit').page=1" /><table><thead><tr><th>{{ t('Site') }}</th><th>{{ t('Movement') }}</th><th>{{ t('In transit') }} · AED</th></tr></thead>
          <tbody><tr v-for="row in cutoverTransitPaged.rows" :key="row.movement_id"><td>{{ siteName(row.site_id) }}</td><td>#{{ row.movement_id }}</td><td>{{ row.value }}</td></tr></tbody></table></div>
        <div class="field-wrap"><label class="delegation-check"><input data-field="accept" v-model="accept" type="checkbox">{{ t('I reviewed inventory and open GRNI.') }}</label><FieldHint :label="t('I reviewed inventory and open GRNI.')" /></div>
        <button class="primary" :disabled="busy || !accept" @click="cutover(true)">{{ t('Approve cutover') }}</button>
      </section>
    </template>
    <template v-if="form === 'references'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="saveReference">
        <div class="field-wrap"><label>{{ t('Type') }}<select data-field="kind" v-model="refForm.kind"><option value="tax">{{ t('Tax code') }}</option></select></label><FieldHint :label="t('Type')" /></div>
        <div class="field-wrap"><label>{{ t('Code') }}<input data-field="code" :placeholder="t('e.g., CODE-001')" v-model="refForm.code" maxlength="24" required></label><FieldHint :label="t('Code')" required /></div>
        <div class="field-wrap"><label>{{ t('Name') }}<input data-field="name" :placeholder="t('e.g., John Doe')" v-model="refForm.name" maxlength="120" required></label><FieldHint :label="t('Name')" required /></div>
        <div class="field-wrap" v-if="refForm.kind === 'tax'"><label>{{ t('Tax rate (%)') }}<input data-field="rate" :placeholder="t('e.g., 125.50')" v-model="refForm.rate" required inputmode="decimal"></label><FieldHint :label="t('Tax rate (%)')" required /></div>
        <DateInput data-field="starts" :label="t('Effective date')" v-if="refForm.kind === 'tax'" v-model="refForm.starts" required type="date" />
        <div class="actions">
          <button class="primary" :disabled="busy">{{ t('Save') }}</button>
          <button v-if="refForm.id" type="button" class="secondary" @click="refForm = {kind: 'tax'}">{{ t('Cancel') }}</button>
        </div>
      </form>
      <section class="panel table-panel"><TableToolbar :page="tbl('refs').page" :size="tbl('refs').size" :count="refsPaged.total" :query="tbl('refs').query" @page="tbl('refs').page=$event" @size="tbl('refs').size=$event;tbl('refs').page=1" @search="tbl('refs').query=$event;tbl('refs').page=1" /><table><thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Type') }}</th><th>{{ t('Effective date') }}</th><th>{{ t('Tax rate (%)') }}</th><th v-if="permissions('setup')">{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="r in refsPaged.rows" :key="r.id"><td>{{ r.code }}</td><td>{{ r.name }}</td><td>{{ t(r.kind === 'tax' ? 'Tax code' : 'Cost center') }}</td><td>{{ r.starts ?? '—' }}</td><td>{{ r.rate ?? '—' }}</td>
          <td v-if="permissions('setup')" class="actions">
            <template v-if="r.kind === 'tax'">
              <button type="button" class="secondary" :disabled="busy" @click="refForm = {id: r.id, kind: r.kind, code: r.code, name: r.name, rate: r.rate ?? '', starts: r.starts ?? ''}">{{ t('Edit') }}</button>
              <button type="button" class="secondary" :disabled="busy" @click="removeSetupItem('references/' + r.id, () => { if (refForm.id === r.id) refForm = {kind: 'tax'} })">{{ t('Delete') }}</button>
            </template>
            <RouterLink v-else class="secondary" to="/budgeting/centers">{{ t('Cost centers') }}</RouterLink>
          </td></tr></tbody></table></section>
    </template>
    <template v-if="form === 'rates'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="saveFxRate()">
        <div class="field-wrap"><label>{{ t('Currency') }}<input data-field="from_currency" placeholder="USD" v-model="fxForm.from_currency" maxlength="8" required></label><FieldHint :label="t('Currency')" required /></div>
        <div class="field-wrap"><label>{{ t('Exchange rate') }} (→ AED)<input data-field="rate" placeholder="3.67250000" v-model="fxForm.rate" inputmode="decimal" required></label><FieldHint :label="t('Exchange rate')" required /></div>
        <div class="field-wrap"><label>{{ t('Type') }}<select data-field="rate_type" v-model="fxForm.rate_type"><option value="spot">spot</option><option value="closing">closing</option></select></label><FieldHint :label="t('Type')" /></div>
        <DateInput data-field="effective_date" :label="t('Effective date')" v-model="fxForm.effective_date" required type="date" />
        <div class="actions">
          <button class="primary" :disabled="busy">{{ t('Save') }}</button>
          <button v-if="fxForm.id" type="button" class="secondary" @click="fxForm = {from_currency: 'USD', to_currency: 'AED', rate: '', effective_date: '', rate_type: 'spot'}">{{ t('Cancel') }}</button>
        </div>
      </form>
      <section class="panel table-panel"><TableToolbar :page="tbl('rates').page" :size="tbl('rates').size" :count="ratesPaged.total" :query="tbl('rates').query" @page="tbl('rates').page=$event" @size="tbl('rates').size=$event;tbl('rates').page=1" @search="tbl('rates').query=$event;tbl('rates').page=1" /><table><thead><tr><th>{{ t('Currency') }}</th><th>{{ t('Exchange rate') }}</th><th>{{ t('Type') }}</th><th>{{ t('Effective date') }}</th><th v-if="permissions('setup')">{{ t('Actions') }}</th></tr></thead>
        <tbody><tr v-for="r in ratesPaged.rows" :key="r.id"><td>{{ r.from_currency }} → {{ r.to_currency }}</td><td>{{ r.rate }}</td><td>{{ r.rate_type }}</td><td>{{ r.effective_date }}</td>
          <td v-if="permissions('setup')" class="actions">
            <button type="button" class="secondary" :disabled="busy" @click="fxForm = {id: r.id, from_currency: r.from_currency, to_currency: r.to_currency, rate: r.rate, effective_date: r.effective_date, rate_type: r.rate_type}">{{ t('Edit') }}</button>
            <button type="button" class="secondary" :disabled="busy" @click="removeSetupItem('exchange-rates/' + r.id, () => { if (fxForm.id === r.id) fxForm = {from_currency: 'USD', to_currency: 'AED', rate: '', effective_date: '', rate_type: 'spot'} })">{{ t('Delete') }}</button>
          </td></tr></tbody></table>
        <p v-if="!ratesPaged.total" class="empty">{{ t('No report rows.') }}</p>
      </section>
    </template>
    <template v-if="form === 'revaluation'">
      <form v-validated-form class="panel record-form" @submit.prevent="runFxRevaluation(true)">
        <h2>{{ t('FX revaluation') }} (IAS 21.23)</h2>
        <DateInput data-field="as_of_date" :label="t('As of')" v-model="fxRevalDate" required type="date" />
        <div class="field-wrap"><label>{{ t('Notes') }}<input v-model="fxRevalNotes" maxlength="500" :placeholder="t('Period-end closing revaluation')"></label></div>
        <label class="checkbox-row"><input type="checkbox" v-model="fxRevalAutoReverse"> {{ t('Auto-reverse on first day of next period') }}</label>
        <div class="actions">
          <button type="submit" class="secondary" :disabled="busy || !fxRevalDate">{{ t('Preview') }}</button>
          <button v-if="permissions('manual')" type="button" class="primary" :disabled="busy || !fxRevalDate || !fxRevalResult || !fxRevalResult.items.length || !!fxRevalResult.run_id" @click="runFxRevaluation(false)">{{ t('Post revaluation') }}</button>
        </div>
        <p v-if="fxRevalResult">
          <template v-if="fxRevalResult.run_number"><strong>{{ fxRevalResult.run_number }}</strong> · </template>
          {{ t('Unrealized gain') }}: <strong>{{ fxRevalResult.total_unrealized_gain ?? '0.00' }}</strong> ·
          {{ t('Unrealized loss') }}: <strong>{{ fxRevalResult.total_unrealized_loss ?? '0.00' }}</strong> ·
          {{ t('Net delta') }}: <strong>{{ fxRevalResult.net_unrealized_delta ?? fxRevalResult.total_unrealized_fx_diff }}</strong>
          <template v-if="fxRevalResult.entry_id"> · <button type="button" class="secondary" @click="openEntry(fxRevalResult.entry_id!)">{{ t('Journal entry') }} · {{ fxRevalResult.entry_number }}</button></template>
          <template v-if="fxRevalResult.reversal_entry_id"> · <button type="button" class="secondary" @click="openEntry(fxRevalResult.reversal_entry_id!)">{{ t('Auto-reversal entry') }} · {{ fxRevalResult.reversal_entry_number }}</button></template>
        </p>
      </form>
      <section v-if="fxRevalResult" class="panel table-panel">
        <TableToolbar :page="tbl('revaluation').page" :size="tbl('revaluation').size" :count="revalPaged.total" :query="tbl('revaluation').query" @page="tbl('revaluation').page=$event" @size="tbl('revaluation').size=$event;tbl('revaluation').page=1" @search="tbl('revaluation').query=$event;tbl('revaluation').page=1" />
        <table>
          <thead>
            <tr>
              <th>{{ t('Type') }}</th>
              <th>{{ t('Record number') }}</th>
              <th>{{ t('Site') }}</th>
              <th>{{ t('Currency') }}</th>
              <th>{{ t('Open balance') }}</th>
              <th>{{ t('Carrying amount') }}</th>
              <th>{{ t('Closing rate') }}</th>
              <th>{{ t('Revalued amount') }}</th>
              <th>{{ t('Unrealized FX gain/loss') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in revalPaged.rows" :key="(r.kind ?? 'ap') + '-' + (r.invoice_id ?? r.profile_id ?? r.run_id ?? r.claim_id)">
              <td>{{ r.kind === 'ar' ? t('Receivables') : (r.kind === 'bank' ? t('Bank accounts') : (r.kind === 'payroll' ? t('Payroll liabilities') : (r.kind === 'expense' ? t('Expense claims') : t('Payables')))) }}</td>
              <td>{{ r.number }}</td>
              <td>{{ siteName(r.site_id) }}</td>
              <td>{{ r.currency }}</td>
              <td>{{ r.open_tx_amount }}</td>
              <td>{{ r.carrying_base_amount }}</td>
              <td>{{ r.closing_rate }}</td>
              <td>{{ r.revalued_base_amount }}</td>
              <td>{{ r.unrealized_fx_diff }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!revalPaged.total" class="empty">{{ t('No report rows.') }}</p>
      </section>
      <section class="panel table-panel" style="margin-block-start: 16px;">
        <div class="page-heading">
          <h3>{{ t('FX revaluation run history') }}</h3>
          <button type="button" class="secondary" :disabled="busy" @click="run(loadFxRevalRuns)">{{ t('Refresh') }}</button>
        </div>
        <table>
          <thead>
            <tr>
              <th>{{ t('Run number') }}</th>
              <th>{{ t('Period') }}</th>
              <th>{{ t('As-of date') }}</th>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Unrealized gain') }}</th>
              <th>{{ t('Unrealized loss') }}</th>
              <th>{{ t('Net delta') }}</th>
              <th>{{ t('Journal entry') }}</th>
              <th>{{ t('Details') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="runRow in fxRevalRuns" :key="runRow.id">
              <td><strong>{{ runRow.number }}</strong></td>
              <td>{{ runRow.period }}</td>
              <td>{{ runRow.as_of_date }}</td>
              <td>{{ runRow.status }}</td>
              <td>{{ runRow.total_unrealized_gain }}</td>
              <td>{{ runRow.total_unrealized_loss }}</td>
              <td><strong>{{ runRow.net_unrealized_delta }}</strong></td>
              <td>
                <button v-if="runRow.entry_id" type="button" class="secondary" @click="openEntry(runRow.entry_id)">#{{ runRow.entry_id }}</button>
                <span v-else>—</span>
              </td>
              <td>
                <button type="button" class="secondary" @click="selectedRevalRun = selectedRevalRun?.id === runRow.id ? null : runRow">
                  {{ selectedRevalRun?.id === runRow.id ? t('Hide lines') : `${t('Lines')} (${runRow.lines_count})` }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!fxRevalRuns.length" class="empty">{{ t('No revaluation runs recorded yet.') }}</p>
        <div v-if="selectedRevalRun" class="panel" style="margin-block-start: 12px; background: var(--subtle);">
          <h4>{{ selectedRevalRun.number }} · {{ selectedRevalRun.as_of_date }}</h4>
          <table>
            <thead>
              <tr>
                <th>{{ t('Source') }}</th>
                <th>{{ t('Reference') }}</th>
                <th>{{ t('Account') }}</th>
                <th>{{ t('Currency') }}</th>
                <th>{{ t('Open balance') }}</th>
                <th>{{ t('Book rate') }}</th>
                <th>{{ t('Closing rate') }}</th>
                <th>{{ t('Carrying amount') }}</th>
                <th>{{ t('Revalued amount') }}</th>
                <th>{{ t('Unrealized FX gain/loss') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ln in selectedRevalRun.lines" :key="ln.id">
                <td>{{ ln.source_kind }}</td>
                <td>{{ ln.source_reference }}</td>
                <td>{{ ln.account_code }} · {{ ln.account_name }}</td>
                <td>{{ ln.currency }}</td>
                <td>{{ ln.foreign_balance }}</td>
                <td>{{ ln.book_rate }}</td>
                <td>{{ ln.closing_rate }}</td>
                <td>{{ ln.carrying_base_amount }}</td>
                <td>{{ ln.revalued_base_amount }}</td>
                <td><strong>{{ ln.unrealized_delta }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
    <template v-if="form === 'amortization'">
      <form v-validated-form v-if="permissions('setup')" class="panel record-form" @submit.prevent="createAmortizationSchedule">
        <h2>{{ t('New amortization schedule') }}</h2>
        <div class="field-wrap"><label>{{ t('Name') }}<input v-model="amortForm.name" required maxlength="160" :placeholder="t('e.g., Annual cloud subscription')" /></label></div>
        <div class="field-wrap"><label>{{ t('Schedule type') }}<select v-model="amortForm.kind">
          <option value="prepaid_expense">{{ t('Prepaid expense (IAS 38 / Prepaid)') }}</option>
          <option value="deferred_revenue">{{ t('Deferred revenue (IFRS 15 Contract Liability)') }}</option>
        </select></label></div>
        <div class="field-wrap"><label>{{ t('Method') }}<select v-model="amortForm.method">
          <option value="straight_line">{{ t('Straight-line (monthly)') }}</option>
          <option value="actual_days">{{ t('Actual days pro-rata') }}</option>
        </select></label></div>
        <div class="field-wrap"><label>{{ t('Total amount') }}<input v-model="amortForm.total_amount" type="number" step="0.01" min="0.01" required /></label></div>
        <DateInput data-field="amort_start_date" :label="t('Start date')" v-model="amortForm.start_date" type="date" required />
        <div class="field-wrap"><label>{{ t('Duration (months)') }}<input v-model.number="amortForm.duration_months" type="number" min="1" max="360" required /></label></div>
        <div class="field-wrap"><label>{{ t('Deferral / Prepaid account') }}<EntityAutocomplete v-model="amortForm.asset_or_liability_account_id" lookup="accounts" :local-items="normalAccounts.map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" required /></label></div>
        <div class="field-wrap"><label>{{ t('Expense / Revenue recognition account') }}<EntityAutocomplete v-model="amortForm.recognition_account_id" lookup="accounts" :local-items="normalAccounts.map(a => ({ id: a.id, label: a.code + ' · ' + a.name }))" required /></label></div>
        <div class="field-wrap"><label>{{ t('Site') }}<select v-model="amortForm.site_id">
          <option value="">{{ t('All sites') }}</option>
          <option v-for="s in workspace.sites" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select></label></div>
        <div class="field-wrap"><label>{{ t('Notes') }}<input v-model="amortForm.notes" maxlength="255" /></label></div>
        <div class="actions"><button class="primary" :disabled="busy">{{ t('Create schedule') }}</button></div>
      </form>

      <section class="panel record-form">
        <h3>{{ t('Period-end amortization batch run') }}</h3>
        <div class="field-wrap"><label>{{ t('Financial period') }}<select v-model="amortRunPeriodId">
          <option value="">{{ t('Select period') }}</option>
          <option v-for="p in (config?.periods ?? []).filter(x => !x.closed_at)" :key="p.id" :value="p.id">{{ p.start }} → {{ p.end }}</option>
        </select></label></div>
        <div class="actions">
          <button type="button" class="primary" :disabled="busy || !amortRunPeriodId" @click="runPeriodAmortization">{{ t('Post period amortization') }}</button>
          <button type="button" class="secondary" :disabled="busy" @click="run(loadAmortizationSchedules)">{{ t('Refresh schedules') }}</button>
          <a class="secondary" href="/api/accounting/amortization-schedules?export=csv" download="amortization_schedules.csv">{{ t('Export CSV') }}</a>
        </div>
      </section>

      <section class="panel table-panel approval-section">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;margin-block-end:10px;">
          <h3 style="margin:0;">{{ t('Amortization schedules') }}</h3>
          <select v-model="amortStatusFilter" @change="run(loadAmortizationSchedules)">
            <option value="all">{{ t('All') }}</option>
            <option value="active">{{ t('Active') }}</option>
            <option value="completed">{{ t('Completed') }}</option>
            <option value="cancelled">{{ t('Cancelled') }}</option>
          </select>
        </div>
        <table>
          <thead>
            <tr>
              <th>{{ t('Number') }}</th>
              <th>{{ t('Name') }}</th>
              <th>{{ t('Schedule type') }}</th>
              <th>{{ t('Method') }}</th>
              <th>{{ t('Start date') }}</th>
              <th>{{ t('Duration (months)') }}</th>
              <th>{{ t('Total amount') }}</th>
              <th>{{ t('Recognized') }}</th>
              <th>{{ t('Remaining') }}</th>
              <th>{{ t('Status') }}</th>
              <th>{{ t('Actions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="sch in amortizationSchedules" :key="sch.id">
              <td><strong>{{ sch.number }}</strong></td>
              <td>{{ sch.name }}</td>
              <td>{{ t(sch.kind) }}</td>
              <td>{{ t(sch.method) }}</td>
              <td>{{ sch.start_date }}</td>
              <td>{{ sch.duration_months }}</td>
              <td>{{ sch.total_amount }}</td>
              <td>{{ sch.recognized_amount }}</td>
              <td><strong>{{ sch.remaining_amount }}</strong></td>
              <td>{{ t(sch.status) }}</td>
              <td style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="secondary" @click="run(() => inspectAmortizationSchedule(sch.id))">{{ t('Schedule lines') }}</button>
                <button v-if="sch.status === 'active' && permissions('setup')" type="button" class="secondary" @click="cancelAmortizationSchedule(sch.id)">{{ t('Cancel') }}</button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-if="!amortizationSchedules.length" class="empty">{{ t('No amortization schedules recorded yet.') }}</p>

        <div v-if="selectedAmortSchedule" class="panel" style="margin-block-start:12px;background:var(--subtle);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-block-end:8px;">
            <h4 style="margin:0;">{{ selectedAmortSchedule.number }} · {{ selectedAmortSchedule.name }}</h4>
            <button type="button" class="secondary" @click="selectedAmortSchedule = null">{{ t('Close') }}</button>
          </div>
          <table>
            <thead>
              <tr>
                <th>{{ t('Period start') }}</th>
                <th>{{ t('Period end') }}</th>
                <th>{{ t('Amount') }}</th>
                <th>{{ t('Status') }}</th>
                <th>{{ t('Journal entry') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="ln in (selectedAmortSchedule.lines ?? [])" :key="ln.id">
                <td>{{ ln.period_start }}</td>
                <td>{{ ln.period_end }}</td>
                <td>{{ ln.amount }}</td>
                <td>{{ t(ln.status) }}</td>
                <td>
                  <button v-if="ln.entry_id" type="button" class="secondary" @click="openEntry(ln.entry_id)">{{ ln.entry_number || ('#' + ln.entry_id) }}</button>
                  <span v-else>—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
    <template v-if="form === 'standards'">
      <section class="panel" style="margin-block-end: 14px;">
        <div class="row-actions" style="justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
          <div>
            <h2 style="margin: 0;">{{ t('IFRS / IAS Accounting Standards') }}</h2>
            <p class="muted" style="margin: 2px 0 0;">IAS 20 · IAS 40 · IFRS 5 · IFRS 9 · IFRS 2 · IAS 33 · IAS 28 · IFRS 3 · IFRS 8 · IAS 19 · IAS 24 · IAS 10 · IAS 41 · IFRS 18</p>
          </div>
          <div class="row-actions" style="gap: 8px; align-items: flex-end; flex-wrap: wrap;">
            <div class="field-wrap">
              <label>{{ t('Financial periods') }}
                <select v-model="ifrsPeriodId" @change="ifrsPreview = null; ifrsRunResult = null; void loadIfrsStandardsData()">
                  <option v-for="p in (config?.periods ?? [])" :key="p.id" :value="p.id">{{ p.start }} → {{ p.end }}</option>
                </select>
              </label>
            </div>
            <button type="button" class="secondary" :disabled="busy" @click="run(loadIfrsStandardsData)">{{ t('Refresh') }}</button>
          </div>
        </div>

      </section>

      <!-- IAS 20 Government Grants -->
      <template v-if="ifrsSubTab === 'ias20'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias20')">
          <h3>{{ t('New Government Grant (IAS 20)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias20Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Title') }}<input v-model="ias20Form.title" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Grant type') }}<select v-model="ias20Form.grant_type"><option value="asset">{{ t('Asset-related') }}</option><option value="income">{{ t('Income-related') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Grant amount') }}<input v-model="ias20Form.grant_amount_base" required inputmode="decimal"></label></div>
          <DateInput :label="t('Grant date')" v-model="ias20Form.grant_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Useful life (months)') }}<input v-model.number="ias20Form.useful_life_months" type="number" min="1"></label></div>
          <label class="checkbox-row"><input type="checkbox" v-model="ias20Form.conditions_met"> {{ t('Grant conditions satisfied') }}</label>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias20')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias20')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias20').page" :size="tbl('ias20').size" :count="ias20Paged.total" :query="tbl('ias20').query" @page="tbl('ias20').page=$event" @size="tbl('ias20').size=$event;tbl('ias20').page=1" @search="tbl('ias20').query=$event;tbl('ias20').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Title') }}</th><th>{{ t('Type') }}</th><th>{{ t('Grant date') }}</th><th class="num">{{ t('Grant amount') }}</th><th class="num">{{ t('Recognized') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="g in ias20Paged.rows" :key="String(g.id)">
                <td>{{ g.code }}</td><td>{{ g.title }}</td><td>{{ g.grant_type }}</td><td>{{ g.grant_date }}</td><td class="num">{{ g.grant_amount_base }}</td><td class="num">{{ g.recognized_to_date_base }}</td><td>{{ g.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias20Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 40 Investment Property -->
      <template v-if="ifrsSubTab === 'ias40'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias40')">
          <h3>{{ t('Investment Property (IAS 40)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias40Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ias40Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Measurement model') }}<select v-model="ias40Form.measurement_model"><option value="fair_value">{{ t('Fair value model') }}</option><option value="cost">{{ t('Cost model') }}</option></select></label></div>
          <DateInput :label="t('Acquisition date')" v-model="ias40Form.acquisition_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Initial cost') }}<input v-model="ias40Form.initial_cost_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Latest fair value') }}<input v-model="ias40Form.latest_fair_value_base" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias40')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias40')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias40').page" :size="tbl('ias40').size" :count="ias40Paged.total" :query="tbl('ias40').query" @page="tbl('ias40').page=$event" @size="tbl('ias40').size=$event;tbl('ias40').page=1" @search="tbl('ias40').query=$event;tbl('ias40').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Measurement model') }}</th><th class="num">{{ t('Initial cost') }}</th><th class="num">{{ t('Carrying amount') }}</th><th class="num">{{ t('Latest fair value') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="p in ias40Paged.rows" :key="String(p.id)">
                <td>{{ p.code }}</td><td>{{ p.name }}</td><td>{{ p.measurement_model }}</td><td class="num">{{ p.initial_cost_base }}</td><td class="num">{{ p.carrying_amount_base }}</td><td class="num">{{ p.latest_fair_value_base }}</td><td>{{ p.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias40Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 5 Held-for-Sale Assets -->
      <template v-if="ifrsSubTab === 'ifrs5'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs5')">
          <h3>{{ t('Non-Current Asset Held for Sale (IFRS 5)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs5Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs5Form.name" required maxlength="160"></label></div>
          <DateInput :label="t('Classification date')" v-model="ifrs5Form.classification_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Carrying amount') }}<input v-model="ifrs5Form.initial_carrying_amount_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Fair value less costs to sell') }}<input v-model="ifrs5Form.fair_value_less_costs_to_sell_base" required inputmode="decimal"></label></div>
          <label class="checkbox-row"><input type="checkbox" v-model="ifrs5Form.is_discontinued_operation"> {{ t('Discontinued operation') }}</label>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ifrs5')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ifrs5')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs5').page" :size="tbl('ifrs5').size" :count="ifrs5Paged.total" :query="tbl('ifrs5').query" @page="tbl('ifrs5').page=$event" @size="tbl('ifrs5').size=$event;tbl('ifrs5').page=1" @search="tbl('ifrs5').query=$event;tbl('ifrs5').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Classification date') }}</th><th class="num">{{ t('Carrying amount') }}</th><th class="num">{{ t('Fair value less costs to sell') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="a in ifrs5Paged.rows" :key="String(a.id)">
                <td>{{ a.code }}</td><td>{{ a.name }}</td><td>{{ a.classification_date }}</td><td class="num">{{ a.carrying_amount_base }}</td><td class="num">{{ a.fair_value_less_costs_to_sell_base }}</td><td>{{ a.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs5Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 9 Hedge Accounting -->
      <template v-if="ifrsSubTab === 'ifrs9'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs9')">
          <h3>{{ t('Hedging Instrument (IFRS 9)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs9Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs9Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Hedge type') }}<select v-model="ifrs9Form.hedge_type"><option value="cash_flow">{{ t('Cash flow hedge') }}</option><option value="fair_value">{{ t('Fair value hedge') }}</option><option value="net_investment">{{ t('Net investment hedge') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Hedged item') }}<input v-model="ifrs9Form.hedged_item_description" required maxlength="200"></label></div>
          <div class="field-wrap"><label>{{ t('Notional amount') }}<input v-model="ifrs9Form.notional_amount_base" required inputmode="decimal"></label></div>
          <DateInput :label="t('Designation date')" v-model="ifrs9Form.designation_date" required type="date" />
          <DateInput :label="t('Maturity date')" v-model="ifrs9Form.maturity_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Instrument FV change') }}<input v-model="ifrs9Form.instrument_fv_change_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Hedged item FV change') }}<input v-model="ifrs9Form.hedged_item_fv_change_base" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ifrs9')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ifrs9')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs9').page" :size="tbl('ifrs9').size" :count="ifrs9Paged.total" :query="tbl('ifrs9').query" @page="tbl('ifrs9').page=$event" @size="tbl('ifrs9').size=$event;tbl('ifrs9').page=1" @search="tbl('ifrs9').query=$event;tbl('ifrs9').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Hedge type') }}</th><th>{{ t('Hedged item') }}</th><th class="num">{{ t('Notional amount') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="h in ifrs9Paged.rows" :key="String(h.id)">
                <td>{{ h.code }}</td><td>{{ h.name }}</td><td>{{ h.hedge_type }}</td><td>{{ h.hedged_item_description }}</td><td class="num">{{ h.notional_amount_base }}</td><td>{{ h.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs9Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 2 Share-based Payment -->
      <template v-if="ifrsSubTab === 'ifrs2'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs2')">
          <h3>{{ t('Share-based Payment Plan (IFRS 2)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs2Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs2Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Settlement type') }}<select v-model="ifrs2Form.settlement_type"><option value="equity">{{ t('Equity-settled') }}</option><option value="cash">{{ t('Cash-settled') }}</option></select></label></div>
          <DateInput :label="t('Grant date')" v-model="ifrs2Form.grant_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Granted units') }}<input v-model="ifrs2Form.granted_units" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Grant-date fair value') }}<input v-model="ifrs2Form.grant_date_fair_value_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Vesting months') }}<input v-model.number="ifrs2Form.vesting_months" type="number" min="1"></label></div>
          <div class="field-wrap"><label>{{ t('Elapsed months') }}<input v-model.number="ifrs2Form.elapsed_months" type="number" min="0"></label></div>
          <div class="field-wrap"><label>{{ t('Expected forfeiture (%)') }}<input v-model="ifrs2Form.expected_forfeiture_rate_pct" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ifrs2')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ifrs2')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs2').page" :size="tbl('ifrs2').size" :count="ifrs2Paged.total" :query="tbl('ifrs2').query" @page="tbl('ifrs2').page=$event" @size="tbl('ifrs2').size=$event;tbl('ifrs2').page=1" @search="tbl('ifrs2').query=$event;tbl('ifrs2').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Settlement type') }}</th><th>{{ t('Grant date') }}</th><th class="num">{{ t('Granted units') }}</th><th class="num">{{ t('Recognized') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="p in ifrs2Paged.rows" :key="String(p.id)">
                <td>{{ p.code }}</td><td>{{ p.name }}</td><td>{{ p.settlement_type }}</td><td>{{ p.grant_date }}</td><td class="num">{{ p.granted_units }}</td><td class="num">{{ p.cumulative_expense_recognized_base }}</td><td>{{ p.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs2Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 33 Earnings Per Share -->
      <template v-if="ifrsSubTab === 'ias33'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias33')">
          <h3>{{ t('Equity Share Capital Tranche (IAS 33)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias33Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ias33Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Share class') }}<select v-model="ias33Form.share_class"><option value="ordinary">{{ t('Ordinary shares') }}</option><option value="preference">{{ t('Preference shares') }}</option><option value="dilutive_potential">{{ t('Dilutive potential shares') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Shares count') }}<input v-model="ias33Form.shares_count" required inputmode="decimal"></label></div>
          <DateInput :label="t('Effective date')" v-model="ias33Form.effective_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Weighting factor') }}<input v-model="ias33Form.weighting_factor" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Preference dividend') }}<input v-model="ias33Form.preference_dividend_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Net profit override (optional)') }}<input v-model="epsProfitOverride" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias33')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias33')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias33').page" :size="tbl('ias33').size" :count="ias33Paged.total" :query="tbl('ias33').query" @page="tbl('ias33').page=$event" @size="tbl('ias33').size=$event;tbl('ias33').page=1" @search="tbl('ias33').query=$event;tbl('ias33').page=1" />
          <TableToolbar :page="tbl('ias28').page" :size="tbl('ias28').size" :count="ias28Paged.total" :query="tbl('ias28').query" @page="tbl('ias28').page=$event" @size="tbl('ias28').size=$event;tbl('ias28').page=1" @search="tbl('ias28').query=$event;tbl('ias28').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Share class') }}</th><th class="num">{{ t('Shares count') }}</th><th class="num">{{ t('Weighting factor') }}</th><th>{{ t('Effective date') }}</th></tr></thead>
            <tbody>
              <tr v-for="c in ias33Paged.rows" :key="String(c.id)">
                <td>{{ c.code }}</td><td>{{ c.name }}</td><td>{{ c.share_class }}</td><td class="num">{{ c.shares_count }}</td><td class="num">{{ c.weighting_factor }}</td><td>{{ c.effective_date }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias33Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 28 Associates & Joint Ventures -->
      <template v-if="ifrsSubTab === 'ias28'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias28')">
          <h3>{{ t('Associate Investment (IAS 28)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias28Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Associate name') }}<input v-model="ias28Form.associate_name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Ownership (%)') }}<input v-model="ias28Form.ownership_pct" required inputmode="decimal"></label></div>
          <DateInput :label="t('Acquisition date')" v-model="ias28Form.acquisition_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Initial cost') }}<input v-model="ias28Form.initial_cost_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Period share of profit') }}<input v-model="ias28ShareProfit" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Period dividends received') }}<input v-model="ias28Dividends" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Audit reason (zero-impact runs)') }}<input v-model="ias28AuditReason" maxlength="240"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias28')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias28')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <form v-if="permissions('post') && ias28Associates.length" class="panel record-form" @submit.prevent="receiveAssociateDividendAction">
          <h3>{{ t('Receive Associate Dividend (IAS 28)') }}</h3>
          <div class="field-wrap"><label>{{ t('Associate') }}<select v-model="ias28ReceiptForm.associate_id" required><option v-for="a in ias28Paged.rows" :key="String(a.id)" :value="String(a.id)">{{ a.code }} · {{ a.associate_name }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Received amount') }}<input v-model="ias28ReceiptForm.amount" required inputmode="decimal"></label></div>
          <DateInput :label="t('Receipt date')" v-model="ias28ReceiptForm.receipt_date" type="date" />
          <div class="field-wrap"><label>{{ t('Declaration ID (optional)') }}<input v-model="ias28ReceiptForm.declaration_id" inputmode="numeric"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy || !ias28ReceiptForm.associate_id || !ias28ReceiptForm.amount">{{ t('Record dividend receipt') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Associate name') }}</th><th class="num">{{ t('Ownership (%)') }}</th><th class="num">{{ t('Initial cost') }}</th><th class="num">{{ t('Cumulative dividends') }}</th><th class="num">{{ t('Carrying amount') }}</th><th>{{ t('Status') }}</th></tr></thead>
            <tbody>
              <tr v-for="a in ias28Associates" :key="String(a.id)">
                <td>{{ a.code }}</td><td>{{ a.associate_name }}</td><td class="num">{{ a.ownership_pct }}</td><td class="num">{{ a.initial_cost_base }}</td><td class="num">{{ a.cumulative_dividends_base }}</td><td class="num">{{ a.carrying_amount_base }}</td><td>{{ a.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias28Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 3 Business Combinations -->
      <template v-if="ifrsSubTab === 'ifrs3'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs3')">
          <h3>{{ t('Business Combination (IFRS 3)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs3Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Acquiree name') }}<input v-model="ifrs3Form.acquiree_name" required maxlength="160"></label></div>
          <DateInput :label="t('Acquisition date')" v-model="ifrs3Form.acquisition_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Ownership (%)') }}<input v-model="ifrs3Form.ownership_acquired_pct" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Consideration transferred') }}<input v-model="ifrs3Form.consideration_transferred_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Non-controlling interest') }}<input v-model="ifrs3Form.non_controlling_interest_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Identifiable net assets (FV)') }}<input v-model="ifrs3Form.identifiable_net_assets_fv_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Audit reason (zero-impact runs)') }}<input v-model="ifrs3AuditReason" maxlength="240"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs3').page" :size="tbl('ifrs3').size" :count="ifrs3Paged.total" :query="tbl('ifrs3').query" @page="tbl('ifrs3').page=$event" @size="tbl('ifrs3').size=$event;tbl('ifrs3').page=1" @search="tbl('ifrs3').query=$event;tbl('ifrs3').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Acquiree name') }}</th><th>{{ t('Acquisition date') }}</th><th class="num">{{ t('Consideration transferred') }}</th><th class="num">{{ t('Goodwill') }}</th><th class="num">{{ t('Bargain purchase gain') }}</th><th>{{ t('Status') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="b in ifrs3Paged.rows" :key="String(b.id)">
                <td>{{ b.code }}</td><td>{{ b.acquiree_name }}</td><td>{{ b.acquisition_date }}</td><td class="num">{{ b.consideration_transferred_base }}</td><td class="num">{{ b.goodwill_base }}</td><td class="num">{{ b.bargain_purchase_gain_base }}</td><td>{{ b.status }}</td>
                <td><button v-if="b.status !== 'posted' && permissions('post')" type="button" class="secondary" :disabled="busy" @click="postBusinessCombinationAction(b.id)">{{ t('Post acquisition') }}</button></td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs3Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 8 Operating Segments -->
      <template v-if="ifrsSubTab === 'ifrs8'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs8')">
          <h3>{{ t('Operating Segment (IFRS 8)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs8Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs8Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Segment type') }}<select v-model="ifrs8Form.segment_type"><option value="operating">{{ t('Operating segment') }}</option><option value="geographical">{{ t('Geographical segment') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Cost center prefix') }}<input v-model="ifrs8Form.cost_center_prefix" maxlength="40"></label></div>
          <div class="field-wrap"><label>{{ t('Allocated assets') }}<input v-model="ifrs8Form.allocated_assets_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Allocated liabilities') }}<input v-model="ifrs8Form.allocated_liabilities_base" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ifrs8')">{{ t('Generate segment report') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs8').page" :size="tbl('ifrs8').size" :count="ifrs8Paged.total" :query="tbl('ifrs8').query" @page="tbl('ifrs8').page=$event" @size="tbl('ifrs8').size=$event;tbl('ifrs8').page=1" @search="tbl('ifrs8').query=$event;tbl('ifrs8').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Type') }}</th><th>{{ t('Cost center prefix') }}</th><th class="num">{{ t('Allocated assets') }}</th><th class="num">{{ t('Allocated liabilities') }}</th></tr></thead>
            <tbody>
              <tr v-for="s in ifrs8Paged.rows" :key="String(s.id)">
                <td>{{ s.code }}</td><td>{{ s.name }}</td><td>{{ s.segment_type }}</td><td>{{ s.cost_center_prefix || '—' }}</td><td class="num">{{ s.allocated_assets_base }}</td><td class="num">{{ s.allocated_liabilities_base }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs8Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 19 Employee Benefits -->
      <template v-if="ifrsSubTab === 'ias19'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias19')">
          <h3>{{ t('Employee Benefit Plan (IAS 19)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias19Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ias19Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Plan type') }}<select v-model="ias19Form.plan_type"><option value="eosb">{{ t('End of Service Benefit (EOSB)') }}</option><option value="pension">{{ t('Defined benefit pension') }}</option><option value="long_term">{{ t('Other long-term benefit') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Discount rate (%)') }}<input v-model="ias19Form.discount_rate_pct" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Present value obligation') }}<input v-model="ias19Form.present_value_obligation_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Plan assets fair value') }}<input v-model="ias19Form.plan_assets_fv_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Current service cost') }}<input v-model="ias19Form.current_service_cost_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Actuarial gain / loss (OCI)') }}<input v-model="ias19Form.actuarial_gain_loss_oci_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Audit reason (zero-impact runs)') }}<input v-model="ias19AuditReason" maxlength="240"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias19')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias19')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias19').page" :size="tbl('ias19').size" :count="ias19Paged.total" :query="tbl('ias19').query" @page="tbl('ias19').page=$event" @size="tbl('ias19').size=$event;tbl('ias19').page=1" @search="tbl('ias19').query=$event;tbl('ias19').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Type') }}</th><th class="num">{{ t('Discount rate (%)') }}</th><th class="num">{{ t('Present value obligation') }}</th><th class="num">{{ t('Current service cost') }}</th></tr></thead>
            <tbody>
              <tr v-for="p in ias19Paged.rows" :key="String(p.id)">
                <td>{{ p.code }}</td><td>{{ p.name }}</td><td>{{ p.plan_type }}</td><td class="num">{{ p.discount_rate_pct }}</td><td class="num">{{ p.present_value_obligation_base }}</td><td class="num">{{ p.current_service_cost_base }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias19Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 24 Related Party Disclosures -->
      <template v-if="ifrsSubTab === 'ias24'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias24')">
          <h3>{{ t('Related Party Register (IAS 24)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias24PartyForm.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ias24PartyForm.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Relationship type') }}<select v-model="ias24PartyForm.relationship_type"><option value="kmp">{{ t('Key Management Personnel (KMP)') }}</option><option value="parent">{{ t('Parent entity') }}</option><option value="subsidiary">{{ t('Subsidiary') }}</option><option value="associate">{{ t('Associate / JV') }}</option><option value="shareholder">{{ t('Major shareholder') }}</option></select></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias24')">{{ t('Generate disclosure report') }}</button>
          </div>
        </form>
        <form v-if="permissions('post') && ias24Parties.length" class="panel record-form" @submit.prevent="submitIfrsEntity('ias24_tx')">
          <h3>{{ t('Record Related Party Transaction') }}</h3>
          <div class="field-wrap"><label>{{ t('Related party') }}<select v-model="ias24TxForm.related_party_id" required><option v-for="rp in ias24Parties" :key="String(rp.id)" :value="rp.id">{{ rp.code }} · {{ rp.name }}</option></select></label></div>
          <DateInput :label="t('Date')" v-model="ias24TxForm.transaction_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Nature') }}<select v-model="ias24TxForm.nature"><option value="goods_services">{{ t('Goods & services') }}</option><option value="kmp_compensation">{{ t('KMP compensation') }}</option><option value="loan_financing">{{ t('Loan / financing') }}</option><option value="dividend">{{ t('Dividend distribution') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Description') }}<input v-model="ias24TxForm.description" required maxlength="240"></label></div>
          <div class="field-wrap"><label>{{ t('Transaction volume') }}<input v-model="ias24TxForm.transaction_amount_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Outstanding balance') }}<input v-model="ias24TxForm.outstanding_balance_base" inputmode="decimal"></label></div>
          <div class="actions"><button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button></div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias24').page" :size="tbl('ias24').size" :count="ias24Paged.total" :query="tbl('ias24').query" @page="tbl('ias24').page=$event" @size="tbl('ias24').size=$event;tbl('ias24').page=1" @search="tbl('ias24').query=$event;tbl('ias24').page=1" />
          <table>
            <thead><tr><th>{{ t('Date') }}</th><th>{{ t('Related party') }}</th><th>{{ t('Nature') }}</th><th>{{ t('Description') }}</th><th class="num">{{ t('Transaction volume') }}</th><th class="num">{{ t('Outstanding balance') }}</th></tr></thead>
            <tbody>
              <tr v-for="tx in ias24Paged.rows" :key="String(tx.id)">
                <td>{{ tx.transaction_date }}</td><td>{{ tx.related_party_name }}</td><td>{{ tx.nature }}</td><td>{{ tx.description }}</td><td class="num">{{ tx.transaction_amount_base }}</td><td class="num">{{ tx.outstanding_balance_base }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias24Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 10 Events After the Reporting Period -->
      <template v-if="ifrsSubTab === 'ias10'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias10')">
          <h3>{{ t('Subsequent Event (IAS 10)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias10Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Title') }}<input v-model="ias10Form.title" required maxlength="160"></label></div>
          <DateInput :label="t('Event date')" v-model="ias10Form.event_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Event classification') }}<select v-model="ias10Form.event_type"><option value="adjusting">{{ t('Adjusting event') }}</option><option value="non_adjusting">{{ t('Non-adjusting event') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Financial impact') }}<input v-model="ias10Form.financial_impact_base" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy || !ifrsPeriodId">{{ t('Save') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias10').page" :size="tbl('ias10').size" :count="ias10Paged.total" :query="tbl('ias10').query" @page="tbl('ias10').page=$event" @size="tbl('ias10').size=$event;tbl('ias10').page=1" @search="tbl('ias10').query=$event;tbl('ias10').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Title') }}</th><th>{{ t('Event date') }}</th><th>{{ t('Event classification') }}</th><th class="num">{{ t('Financial impact') }}</th><th>{{ t('Status') }}</th><th></th></tr></thead>
            <tbody>
              <tr v-for="ev in ias10Paged.rows" :key="String(ev.id)">
                <td>{{ ev.code }}</td><td>{{ ev.title }}</td><td>{{ ev.event_date }}</td><td>{{ ev.event_type }}</td><td class="num">{{ ev.financial_impact_base }}</td><td>{{ ev.status }}</td>
                <td><button v-if="ev.status !== 'resolved' && permissions('post')" type="button" class="secondary" :disabled="busy" @click="resolveSubsequentEventAction(ev.id)">{{ t('Resolve event') }}</button></td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias10Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IAS 41 Agriculture & Biological Assets -->
      <template v-if="ifrsSubTab === 'ias41'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ias41')">
          <h3>{{ t('Biological Asset (IAS 41)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ias41Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ias41Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Category') }}<select v-model="ias41Form.category"><option value="consumable_crops">{{ t('Consumable crops / plantations') }}</option><option value="livestock">{{ t('Livestock / herd') }}</option><option value="agricultural_produce">{{ t('Agricultural produce at harvest') }}</option></select></label></div>
          <DateInput :label="t('Acquisition date')" v-model="ias41Form.acquisition_date" required type="date" />
          <div class="field-wrap"><label>{{ t('Quantity') }}<input v-model="ias41Form.quantity" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Carrying amount') }}<input v-model="ias41Form.carrying_amount_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Fair value less costs to sell') }}<input v-model="ias41Form.fair_value_less_costs_to_sell_base" required inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Audit reason (zero-impact runs)') }}<input v-model="ias41AuditReason" maxlength="240"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ias41')">{{ t('Preview') }}</button>
            <button type="button" class="primary" :disabled="busy || !ifrsPeriodId" @click="executeIfrsPeriod('ias41')">{{ t('Execute period run') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ias41').page" :size="tbl('ias41').size" :count="ias41Paged.total" :query="tbl('ias41').query" @page="tbl('ias41').page=$event" @size="tbl('ias41').size=$event;tbl('ias41').page=1" @search="tbl('ias41').query=$event;tbl('ias41').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Category') }}</th><th class="num">{{ t('Quantity') }}</th><th class="num">{{ t('Carrying amount') }}</th><th class="num">{{ t('Fair value less costs to sell') }}</th></tr></thead>
            <tbody>
              <tr v-for="bio in ias41Paged.rows" :key="String(bio.id)">
                <td>{{ bio.code }}</td><td>{{ bio.name }}</td><td>{{ bio.category }}</td><td class="num">{{ bio.quantity }}</td><td class="num">{{ bio.carrying_amount_base }}</td><td class="num">{{ bio.fair_value_less_costs_to_sell_base }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ias41Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- IFRS 18 Presentation & Disclosure in Financial Statements -->
      <template v-if="ifrsSubTab === 'ifrs18'">
        <form v-if="permissions('post')" class="panel record-form" @submit.prevent="submitIfrsEntity('ifrs18')">
          <h3>{{ t('Management Performance Measure (IFRS 18)') }}</h3>
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="ifrs18Form.code" required maxlength="32"></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="ifrs18Form.name" required maxlength="160"></label></div>
          <div class="field-wrap"><label>{{ t('Subtotal category') }}<select v-model="ifrs18Form.subtotal_category"><option value="operating">{{ t('Operating') }}</option><option value="investing">{{ t('Investing') }}</option><option value="financing">{{ t('Financing') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('MPM adjustment') }}<input v-model="ifrs18Form.adjustment_amount_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('Tax effect') }}<input v-model="ifrs18Form.tax_effect_base" inputmode="decimal"></label></div>
          <div class="field-wrap"><label>{{ t('NCI effect') }}<input v-model="ifrs18Form.nci_effect_base" inputmode="decimal"></label></div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">{{ t('Save') }}</button>
            <button type="button" class="secondary" :disabled="busy || !ifrsPeriodId" @click="previewIfrsPeriod('ifrs18')">{{ t('Generate IFRS 18 statement') }}</button>
          </div>
        </form>
        <section class="panel table-panel">
          <TableToolbar :page="tbl('ifrs18').page" :size="tbl('ifrs18').size" :count="ifrs18Paged.total" :query="tbl('ifrs18').query" @page="tbl('ifrs18').page=$event" @size="tbl('ifrs18').size=$event;tbl('ifrs18').page=1" @search="tbl('ifrs18').query=$event;tbl('ifrs18').page=1" />
          <table>
            <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Subtotal category') }}</th><th class="num">{{ t('MPM adjustment') }}</th><th class="num">{{ t('Tax effect') }}</th><th class="num">{{ t('NCI effect') }}</th></tr></thead>
            <tbody>
              <tr v-for="m in ifrs18Paged.rows" :key="String(m.id)">
                <td>{{ m.code }}</td><td>{{ m.name }}</td><td>{{ m.subtotal_category }}</td><td class="num">{{ m.adjustment_amount_base }}</td><td class="num">{{ m.tax_effect_base }}</td><td class="num">{{ m.nci_effect_base }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!ifrs18Paged.total" class="empty">{{ t('No report rows.') }}</p>
        </section>
      </template>

      <!-- Preview & Execution Output Panel -->
      <section v-if="ifrsPreview || ifrsRunResult" class="panel" style="margin-block-start: 14px; background: var(--subtle);">
        <h3 style="margin: 0 0 8px;">{{ ifrsRunResult ? t('Execution summary') : t('Period preview') }}</h3>
        <pre style="margin: 0; white-space: pre-wrap; font-size: 0.85rem;">{{ JSON.stringify(ifrsRunResult || ifrsPreview, null, 2) }}</pre>
      </section>
    </template>
    <section v-if="cashFlowReport" class="panel table-panel approval-section">
      <div class="row-actions" style="justify-content:space-between;align-items:center;margin-bottom:10px;">
        <div>
          <h3 style="margin:0;">{{ t('Cash Flow Statement (IAS 7)') }}</h3>
          <p class="muted" style="margin:2px 0 0;">{{ cashFlowReport.current?.start }} → {{ cashFlowReport.current?.end }}</p>
        </div>
        <button type="button" class="secondary" @click="downloadV224Csv('/api/accounting/reports/cash-flow', `cash_flow_${dateFrom}_${dateTo}.csv`)">{{ t('Export CSV') }}</button>
      </div>
      <div class="stats" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:12px;">
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Operating cash flow') }}</div><strong>{{ cashFlowReport.current?.summary?.operating_cash_flow }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Investing cash flow') }}</div><strong>{{ cashFlowReport.current?.summary?.investing_cash_flow }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Financing cash flow') }}</div><strong>{{ cashFlowReport.current?.summary?.financing_cash_flow }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Net change in cash') }}</div><strong>{{ cashFlowReport.current?.summary?.net_cash_change }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Closing cash') }}</div><strong>{{ cashFlowReport.current?.summary?.closing_cash }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Cash reconciliation') }}</div><strong>{{ cashFlowReport.current?.summary?.is_reconciled ? t('Reconciled') : (t('Variance') + ': ' + cashFlowReport.current?.summary?.reconciliation_variance) }}</strong></div>
      </div>
      <table>
        <thead><tr><th>{{ t('Section') }}</th><th>{{ t('Code') }}</th><th>{{ t('Description') }}</th><th class="num">{{ t('Amount') }}</th></tr></thead>
        <tbody>
          <tr v-for="(ln, idx) in (cashFlowReport.current?.operating?.lines ?? [])" :key="'op-'+idx"><td>{{ t('Operating') }}</td><td>{{ ln.code }}</td><td>{{ ln.label }}</td><td class="num">{{ ln.amount }}</td></tr>
          <tr v-for="(ln, idx) in (cashFlowReport.current?.investing?.lines ?? [])" :key="'inv-'+idx"><td>{{ t('Investing') }}</td><td>{{ ln.code }}</td><td>{{ ln.label }}</td><td class="num">{{ ln.amount }}</td></tr>
          <tr v-for="(ln, idx) in (cashFlowReport.current?.financing?.lines ?? [])" :key="'fin-'+idx"><td>{{ t('Financing') }}</td><td>{{ ln.code }}</td><td>{{ ln.label }}</td><td class="num">{{ ln.amount }}</td></tr>
        </tbody>
      </table>
    </section>

    <section v-if="vatReturnReport" class="panel table-panel approval-section">
      <div class="row-actions" style="justify-content:space-between;align-items:center;margin-bottom:10px;">
        <div>
          <h3 style="margin:0;">{{ t('VAT Return & Tax Audit Pack') }}</h3>
          <p class="muted" style="margin:2px 0 0;">{{ vatReturnReport.start }} → {{ vatReturnReport.end }}</p>
        </div>
        <button type="button" class="secondary" @click="downloadV224Csv('/api/accounting/reports/vat-return', `vat_return_${dateFrom}_${dateTo}.csv`)">{{ t('Export CSV') }}</button>
      </div>
      <div class="stats" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:12px;">
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Output VAT') }}</div><strong>{{ vatReturnReport.summary?.output_vat }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Input VAT') }}</div><strong>{{ vatReturnReport.summary?.input_vat }}</strong></div>
        <div class="panel" style="padding:10px;margin:0;background:var(--subtle);"><div class="muted">{{ t('Net VAT payable') }}</div><strong>{{ vatReturnReport.summary?.net_vat_payable }}</strong></div>
      </div>
      <table>
        <thead><tr><th>{{ t('Box') }}</th><th>{{ t('Description') }}</th><th class="num">{{ t('Taxable base') }}</th><th class="num">{{ t('VAT amount') }}</th></tr></thead>
        <tbody>
          <tr v-for="b in (vatReturnReport.boxes ?? [])" :key="b.box"><td>{{ b.box }}</td><td>{{ b.label }}</td><td class="num">{{ b.taxable_base }}</td><td class="num">{{ b.vat_amount }}</td></tr>
        </tbody>
      </table>
      <div class="panel" style="margin-top:14px;background:var(--subtle);">
        <h4 style="margin:0 0 8px;">{{ t('File VAT Return') }}</h4>
        <div class="row-actions" style="gap:8px;flex-wrap:wrap;align-items:flex-end;">
          <div class="field-wrap"><label>{{ t('Filing reference') }}<input v-model="vatFilingRef" type="text" /></label></div>
          <div class="field-wrap"><label>{{ t('Notes') }}<input v-model="vatFilingNotes" type="text" /></label></div>
          <button type="button" class="secondary" :disabled="busy" @click="submitVatFiling(false)">{{ t('Save draft filing') }}</button>
          <button type="button" :disabled="busy" @click="submitVatFiling(true)">{{ t('Mark as filed') }}</button>
        </div>
      </div>
      <table v-if="vatFilings.length" style="margin-top:12px;">
        <thead><tr><th>{{ t('Period') }}</th><th>{{ t('Status') }}</th><th>{{ t('Reference') }}</th><th class="num">{{ t('Output VAT') }}</th><th class="num">{{ t('Input VAT') }}</th><th class="num">{{ t('Net VAT') }}</th><th></th></tr></thead>
        <tbody>
          <tr v-for="f in vatFilings" :key="f.id">
            <td>{{ f.date_from }} → {{ f.date_to }}</td>
            <td>{{ t(f.status) }}</td>
            <td>{{ f.reference || '—' }}</td>
            <td class="num">{{ f.output_vat }}</td>
            <td class="num">{{ f.input_vat }}</td>
            <td class="num">{{ f.net_vat_payable }}</td>
            <td><button v-if="f.status !== 'filed'" type="button" class="secondary" :disabled="busy" @click="finalizeVatFiling(f.id)">{{ t('Mark as filed') }}</button></td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="consolidatedReport" class="panel table-panel approval-section">
      <div class="row-actions" style="justify-content:space-between;align-items:center;margin-bottom:10px;">
        <div>
          <h3 style="margin:0;">{{ t('Consolidated Statements (IFRS 10)') }}</h3>
          <p class="muted" style="margin:2px 0 0;">{{ consolidatedReport.is_intercompany_reconciled ? t('Intercompany balances reconciled') : t('Intercompany variance detected') }}</p>
        </div>
        <button type="button" class="secondary" @click="downloadV224Csv('/api/accounting/reports/consolidated-statements', `consolidated_${consolidatedStatementKind}_${dateTo}.csv`, { statement: consolidatedStatementKind })">{{ t('Export CSV') }}</button>
      </div>
      <template v-for="(rows, secName) in (consolidatedReport.sections ?? {})" :key="String(secName)">
        <h4 style="margin:12px 0 6px;text-transform:capitalize;">{{ t(String(secName)) }}</h4>
        <table>
          <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Account') }}</th><th class="num">{{ t('Combined') }}</th><th class="num">{{ t('Eliminations') }}</th><th class="num">{{ t('Consolidated') }}</th></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.code"><td>{{ r.code }}</td><td>{{ r.name }}</td><td class="num">{{ r.combined }}</td><td class="num">{{ r.eliminations }}</td><td class="num"><strong>{{ r.consolidated }}</strong></td></tr>
          </tbody>
        </table>
      </template>
      <div class="panel" style="margin-top:14px;background:var(--subtle);">
        <h4 style="margin:0 0 8px;">{{ t('Intercompany Elimination Rules') }}</h4>
        <div class="row-actions" style="gap:8px;flex-wrap:wrap;align-items:flex-end;">
          <div class="field-wrap"><label>{{ t('Code') }}<input v-model="newIcRule.code" type="text" /></label></div>
          <div class="field-wrap"><label>{{ t('Name') }}<input v-model="newIcRule.name" type="text" /></label></div>
          <div class="field-wrap"><label>{{ t('Kind') }}<select v-model="newIcRule.elimination_kind"><option value="income_statement">{{ t('Income Statement') }}</option><option value="balance_sheet">{{ t('Balance Sheet') }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Source account') }}<select v-model="newIcRule.source_account_id"><option v-for="a in (config?.accounts ?? [])" :key="a.id" :value="a.id">{{ a.code }} · {{ a.name }}</option></select></label></div>
          <div class="field-wrap"><label>{{ t('Reciprocal account') }}<select v-model="newIcRule.reciprocal_account_id"><option v-for="a in (config?.accounts ?? [])" :key="a.id" :value="a.id">{{ a.code }} · {{ a.name }}</option></select></label></div>
          <button type="button" :disabled="busy || !newIcRule.code || !newIcRule.source_account_id || !newIcRule.reciprocal_account_id" @click="createIntercompanyRule">{{ t('Add rule') }}</button>
        </div>
        <table v-if="intercompanyRules.length" style="margin-top:10px;">
          <thead><tr><th>{{ t('Code') }}</th><th>{{ t('Name') }}</th><th>{{ t('Kind') }}</th><th>{{ t('Source account') }}</th><th>{{ t('Reciprocal account') }}</th><th></th></tr></thead>
          <tbody>
            <tr v-for="rl in intercompanyRules" :key="rl.id">
              <td>{{ rl.code }}</td><td>{{ rl.name }}</td><td>{{ rl.elimination_kind }}</td><td>{{ rl.source_account_code }}</td><td>{{ rl.reciprocal_account_code }}</td>
              <td><button type="button" class="secondary" :disabled="busy" @click="deleteIntercompanyRule(rl.id)">{{ t('Delete') }}</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </template>
</template>
