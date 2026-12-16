<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../../../frontend/src/api'
import { t } from '../../../frontend/src/i18n'

type Kpis = Record<string, any>
type Breach = {
  threshold_id: number
  metric_key: string
  comparator: string
  threshold_value: string
  actual_value: string
  site_id: number | null
}
type Bucket = {
  bucket: string
  from_date: string
  to_date: string
  projected_inflow: string
  projected_outflow: string
  net_cashflow: string
  projected_closing_cash: string
}

const loading = ref(false)
const error = ref('')
const kpis = ref<Kpis>({})
const breaches = ref<Breach[]>([])
const buckets = ref<Bucket[]>([])
const sites = ref<any[]>([])
const thresholds = ref<any[]>([])

const metricKey = ref('operating_margin_pct')
const comparator = ref('lt')
const thresholdValue = ref('15.00')
const saving = ref(false)
const alertMsg = ref('')

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const [sumRes, fcRes, cmpRes, thrRes] = await Promise.all([
      api<{ kpis: Kpis; breaches: Breach[] }>('/api/bi/executive-summary'),
      api<{ buckets: Bucket[] }>('/api/bi/cashflow-forecast?horizon_days=90'),
      api<{ sites: any[] }>('/api/bi/site-comparison'),
      api<{ items: any[] }>('/api/bi/thresholds'),
    ])
    kpis.value = sumRes.kpis || {}
    breaches.value = sumRes.breaches || []
    buckets.value = fcRes.buckets || []
    sites.value = cmpRes.sites || []
    thresholds.value = thrRes.items || []
  } catch (e: any) {
    error.value = e?.message || t('Failed to load executive analytics.')
  } finally {
    loading.value = false
  }
}

async function evaluateAndDispatchAlerts() {
  saving.value = true
  try {
    const res = await api<{ breach_count: number; dispatched_events: number }>('/api/bi/thresholds/evaluate', 'POST', {})
    alertMsg.value = `${t('Breaches detected')}: ${res.breach_count} | ${t('Dispatched events')}: ${res.dispatched_events}`
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function createSnapshot() {
  saving.value = true
  try {
    await api('/api/bi/snapshots', 'POST', {})
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function saveThreshold() {
  saving.value = true
  try {
    await api('/api/bi/thresholds', 'POST', {
      metric_key: metricKey.value,
      comparator: comparator.value,
      threshold_value: thresholdValue.value,
    })
    await loadAll()
  } finally {
    saving.value = false
  }
}

onMounted(loadAll)
</script>

<template>
  <section class="erp-page">
    <header class="erp-page-header">
      <div>
        <h1>{{ t('Executive BI & Forecasting') }}</h1>
        <p class="erp-muted">{{ t('Real-time liquidity KPIs, 30/60/90-day cash flow forecast, and site benchmarking.') }}</p>
      </div>
      <div class="erp-actions">
        <button class="erp-btn" :disabled="saving" @click="createSnapshot">{{ t('Capture Snapshot') }}</button>
        <a class="erp-btn erp-btn-secondary" href="/api/bi/export.csv">{{ t('Export CSV') }}</a>
      </div>
    </header>

    <p v-if="error" class="erp-alert erp-alert-danger">{{ error }}</p>
    <p v-if="alertMsg" class="erp-alert erp-alert-info">{{ alertMsg }}</p>
    <p v-else-if="loading" class="erp-muted">{{ t('Loading...') }}</p>

    <div v-if="breaches.length" class="erp-alert erp-alert-warning">
      <strong>{{ t('Active KPI Threshold Alerts') }}:</strong>
      <ul>
        <li v-for="b in breaches" :key="b.threshold_id">
          {{ b.metric_key }} ({{ b.actual_value }} {{ b.comparator === 'lt' ? '<' : '>' }} {{ b.threshold_value }})
        </li>
      </ul>
    </div>

    <div class="erp-kpi-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:1rem;margin-bottom:1.5rem;">
      <div class="erp-card">
        <span class="erp-muted">{{ t('Cash & Bank Balance') }}</span>
        <h2>{{ kpis.cash_balance ?? '0.00' }}</h2>
      </div>
      <div class="erp-card">
        <span class="erp-muted">{{ t('Accounts Receivable') }}</span>
        <h2>{{ kpis.ar_balance ?? '0.00' }}</h2>
      </div>
      <div class="erp-card">
        <span class="erp-muted">{{ t('Accounts Payable') }}</span>
        <h2>{{ kpis.ap_balance ?? '0.00' }}</h2>
      </div>
      <div class="erp-card">
        <span class="erp-muted">{{ t('Revenue (MTD)') }}</span>
        <h2>{{ kpis.revenue_mtd ?? '0.00' }}</h2>
      </div>
      <div class="erp-card">
        <span class="erp-muted">{{ t('Operating Profit (MTD)') }}</span>
        <h2>{{ kpis.operating_profit_mtd ?? '0.00' }}</h2>
      </div>
      <div class="erp-card">
        <span class="erp-muted">{{ t('Quick Ratio') }}</span>
        <h2>{{ kpis.quick_ratio ?? '0.00' }}</h2>
      </div>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <h3>{{ t('90-Day Cash Flow Forecast') }}</h3>
      <table class="erp-table">
        <thead>
          <tr>
            <th>{{ t('Horizon') }}</th>
            <th>{{ t('From') }}</th>
            <th>{{ t('To') }}</th>
            <th>{{ t('Projected Inflow') }}</th>
            <th>{{ t('Projected Outflow') }}</th>
            <th>{{ t('Net Cash Flow') }}</th>
            <th>{{ t('Projected Closing Cash') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="b in buckets" :key="b.bucket">
            <td><strong>{{ b.bucket }}</strong></td>
            <td>{{ b.from_date }}</td>
            <td>{{ b.to_date }}</td>
            <td>{{ b.projected_inflow }}</td>
            <td>{{ b.projected_outflow }}</td>
            <td>{{ b.net_cashflow }}</td>
            <td><strong>{{ b.projected_closing_cash }}</strong></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <h3>{{ t('Site Benchmarking') }}</h3>
      <table class="erp-table">
        <thead>
          <tr>
            <th>{{ t('Site') }}</th>
            <th>{{ t('Cash & Bank Balance') }}</th>
            <th>{{ t('Accounts Receivable') }}</th>
            <th>{{ t('Accounts Payable') }}</th>
            <th>{{ t('Revenue (MTD)') }}</th>
            <th>{{ t('Operating Margin %') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in sites" :key="s.site_id">
            <td>{{ s.site_name }}</td>
            <td>{{ s.cash_balance }}</td>
            <td>{{ s.ar_balance }}</td>
            <td>{{ s.ap_balance }}</td>
            <td>{{ s.revenue_mtd }}</td>
            <td>{{ s.operating_margin_pct }}%</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="erp-card">
      <h3>{{ t('KPI Threshold Alerts') }}</h3>
      <form style="display:flex;gap:0.75rem;flex-wrap:wrap;margin-bottom:1rem;" @submit.prevent="saveThreshold">
        <select v-model="metricKey" class="erp-input">
          <option value="cash_balance">cash_balance</option>
          <option value="quick_ratio">quick_ratio</option>
          <option value="operating_margin_pct">operating_margin_pct</option>
          <option value="dso_days">dso_days</option>
          <option value="cash_runway_days">cash_runway_days</option>
        </select>
        <select v-model="comparator" class="erp-input">
          <option value="lt">&lt; (Less than)</option>
          <option value="gt">&gt; (Greater than)</option>
        </select>
        <input v-model="thresholdValue" class="erp-input" type="text" required />
        <button class="erp-btn" type="submit" :disabled="saving">{{ t('Save Threshold') }}</button>
      </form>
      <ul>
        <li v-for="thr in thresholds" :key="thr.id">
          {{ thr.metric_key }} {{ thr.comparator === 'lt' ? '<' : '>' }} {{ thr.threshold_value }}
        </li>
      </ul>
    </div>
  </section>
</template>
