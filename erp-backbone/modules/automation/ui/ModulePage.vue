<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../../../frontend/src/api'
import { t } from '../../../frontend/src/i18n'

const rules = ref<any[]>([])
const logs = ref<any[]>([])
const jobs = ref<any[]>([])
const webhooks = ref<any[]>([])
const webhookLogs = ref<any[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const statusMsg = ref('')

// Rule form
const name = ref('')
const eventTopic = ref('sales.document.posted')
const condField = ref('amount')
const condOp = ref('gte')
const condValue = ref('50000')
const actionType = ref('notice')
const simPayload = ref('{"amount": 65000}')
const simResults = ref<any[]>([])

// Scheduled job form
const jobName = ref('')
const jobTopic = ref('bi.threshold.breached')
const jobSchedule = ref('daily')

// Webhook form
const whName = ref('')
const whTopic = ref('*')
const whUrl = ref('https://example.com/webhooks/erpi')

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const [rRes, lRes, jRes, wRes, wlRes] = await Promise.all([
      api<{ items: any[] }>('/api/automation/rules'),
      api<{ items: any[] }>('/api/automation/logs'),
      api<{ items: any[] }>('/api/automation/schedules'),
      api<{ items: any[] }>('/api/automation/webhooks'),
      api<{ items: any[] }>('/api/automation/webhooks/deliveries'),
    ])
    rules.value = rRes.items || []
    logs.value = lRes.items || []
    jobs.value = jRes.items || []
    webhooks.value = wRes.items || []
    webhookLogs.value = wlRes.items || []
  } catch (e: any) {
    error.value = e?.message || t('Failed to load automation data.')
  } finally {
    loading.value = false
  }
}

async function createRule() {
  if (!name.value.trim()) return
  saving.value = true
  try {
    const numVal = Number(condValue.value)
    await api('/api/automation/rules', 'POST', {
      name: name.value.trim(),
      event_topic: eventTopic.value.trim(),
      conditions: {
        field: condField.value.trim(),
        op: condOp.value,
        value: Number.isFinite(numVal) && condValue.value.trim() !== '' ? numVal : condValue.value,
      },
      actions: [{ type: actionType.value }],
    })
    name.value = ''
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function toggleRule(rule: any) {
  await api(`/api/automation/rules/${rule.id}`, 'PATCH', { is_active: !rule.is_active })
  await loadAll()
}

async function runSimulation(dryRun: boolean) {
  saving.value = true
  try {
    const parsed = JSON.parse(simPayload.value || '{}')
    const res = await api<any>('/api/automation/trigger', 'POST', {
      event_topic: eventTopic.value.trim(),
      payload: parsed,
      dry_run: dryRun,
    })
    simResults.value = res.results || res.executions || []
    if (!dryRun) await loadAll()
  } finally {
    saving.value = false
  }
}

async function createJob() {
  if (!jobName.value.trim()) return
  saving.value = true
  try {
    await api('/api/automation/schedules', 'POST', {
      name: jobName.value.trim(),
      job_type: 'rule_trigger',
      event_topic: jobTopic.value.trim(),
      frequency: jobSchedule.value,
      payload: { source: 'scheduler' },
    })
    jobName.value = ''
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function runDueJobs() {
  saving.value = true
  try {
    const res = await api<{ executed_count: number }>('/api/automation/schedules/run-due', 'POST', {})
    statusMsg.value = `${t('Executed scheduled jobs')}: ${res.executed_count}`
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function createWebhook() {
  if (!whName.value.trim() || !whUrl.value.trim()) return
  saving.value = true
  try {
    await api('/api/automation/webhooks', 'POST', {
      name: whName.value.trim(),
      event_topic: whTopic.value.trim() || '*',
      target_url: whUrl.value.trim(),
    })
    whName.value = ''
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function retryWebhooks() {
  saving.value = true
  try {
    const pending = webhookLogs.value.filter((dl: any) => dl.status !== 'delivered')
    for (const dl of pending) {
      await api(`/api/automation/webhooks/deliveries/${dl.id}/retry`, 'POST', {})
    }
    statusMsg.value = `${t('Retried webhook deliveries')}: ${pending.length}`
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
        <h1>{{ t('Workflow Automation, Scheduler & Webhooks') }}</h1>
        <p class="erp-muted">{{ t('Event-driven rules engine, cron-like scheduled triggers, and HMAC-SHA256 outbound webhooks.') }}</p>
      </div>
    </header>

    <p v-if="error" class="erp-alert erp-alert-danger">{{ error }}</p>
    <p v-if="statusMsg" class="erp-alert erp-alert-info">{{ statusMsg }}</p>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <h3>{{ t('Create Automation Rule') }}</h3>
      <form style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:0.75rem;" @submit.prevent="createRule">
        <input v-model="name" class="erp-input" :placeholder="t('Rule Name')" required />
        <input v-model="eventTopic" class="erp-input" :placeholder="t('Event Topic')" required />
        <input v-model="condField" class="erp-input" :placeholder="t('Condition Field')" required />
        <select v-model="condOp" class="erp-input">
          <option value="eq">eq (=)</option>
          <option value="ne">ne (!=)</option>
          <option value="gt">gt (&gt;)</option>
          <option value="gte">gte (&gt;=)</option>
          <option value="lt">lt (&lt;)</option>
          <option value="lte">lte (&lt;=)</option>
          <option value="contains">contains</option>
        </select>
        <input v-model="condValue" class="erp-input" :placeholder="t('Condition Value')" required />
        <select v-model="actionType" class="erp-input">
          <option value="notice">notice</option>
          <option value="task">task</option>
          <option value="emit_event">emit_event</option>
          <option value="webhook">webhook</option>
        </select>
        <button class="erp-btn" type="submit" :disabled="saving">{{ t('Save Rule') }}</button>
      </form>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;">
        <h3 style="margin:0;">{{ t('Scheduled Automation Jobs') }}</h3>
        <button class="erp-btn erp-btn-secondary" :disabled="saving" @click="runDueJobs">{{ t('Run Due Jobs Now') }}</button>
      </div>
      <form style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0.75rem;margin-bottom:1rem;" @submit.prevent="createJob">
        <input v-model="jobName" class="erp-input" :placeholder="t('Job Name')" required />
        <input v-model="jobTopic" class="erp-input" :placeholder="t('Event Topic')" required />
        <select v-model="jobSchedule" class="erp-input">
          <option value="hourly">hourly</option>
          <option value="daily">daily</option>
          <option value="weekly">weekly</option>
          <option value="monthly">monthly</option>
        </select>
        <button class="erp-btn" type="submit" :disabled="saving">{{ t('Schedule Job') }}</button>
      </form>
      <table class="erp-table" v-if="jobs.length">
        <thead>
          <tr>
            <th>{{ t('Job Name') }}</th>
            <th>{{ t('Event Topic') }}</th>
            <th>{{ t('Schedule') }}</th>
            <th>{{ t('Next Run') }}</th>
            <th>{{ t('Status') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="j in jobs" :key="j.id">
            <td><strong>{{ j.name }}</strong></td>
            <td><code>{{ j.event_topic }}</code></td>
            <td>{{ j.frequency }}</td>
            <td>{{ j.next_run_at }}</td>
            <td>{{ j.is_active ? t('Active') : t('Paused') }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.75rem;">
        <h3 style="margin:0;">{{ t('Outbound Webhooks (HMAC-SHA256)') }}</h3>
        <button class="erp-btn erp-btn-secondary" :disabled="saving" @click="retryWebhooks">{{ t('Retry Failed Deliveries') }}</button>
      </div>
      <form style="display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:0.75rem;margin-bottom:1rem;" @submit.prevent="createWebhook">
        <input v-model="whName" class="erp-input" :placeholder="t('Subscriber Name')" required />
        <input v-model="whTopic" class="erp-input" :placeholder="t('Event Topic (* for all)')" required />
        <input v-model="whUrl" class="erp-input" :placeholder="t('Target HTTPS URL')" required />
        <button class="erp-btn" type="submit" :disabled="saving">{{ t('Register Webhook') }}</button>
      </form>
      <table class="erp-table" v-if="webhooks.length">
        <thead>
          <tr>
            <th>{{ t('Subscriber Name') }}</th>
            <th>{{ t('Event Topic') }}</th>
            <th>{{ t('Target URL') }}</th>
            <th>{{ t('Signing Secret') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="w in webhooks" :key="w.id">
            <td><strong>{{ w.name }}</strong></td>
            <td><code>{{ w.event_topic }}</code></td>
            <td><code>{{ w.target_url }}</code></td>
            <td><code>{{ w.secret_preview }}</code></td>
          </tr>
        </tbody>
      </table>
      <table class="erp-table" v-if="webhookLogs.length" style="margin-top:1rem;">
        <thead>
          <tr>
            <th>{{ t('Subscriber Name') }}</th>
            <th>{{ t('Event Topic') }}</th>
            <th>{{ t('Status') }}</th>
            <th>{{ t('HTTP Status') }}</th>
            <th>{{ t('Attempts') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="dl in webhookLogs" :key="dl.id">
            <td>{{ dl.subscription_name }}</td>
            <td><code>{{ dl.event_topic }}</code></td>
            <td>{{ dl.status }}</td>
            <td>{{ dl.response_status || '-' }}</td>
            <td>{{ dl.attempts }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <h3>{{ t('Rule Simulator & Trigger') }}</h3>
      <div style="display:flex;gap:0.75rem;flex-wrap:wrap;align-items:center;">
        <input v-model="eventTopic" class="erp-input" style="min-width:220px;" />
        <input v-model="simPayload" class="erp-input" style="min-width:260px;" />
        <button class="erp-btn erp-btn-secondary" :disabled="saving" @click="runSimulation(true)">{{ t('Dry Run') }}</button>
        <button class="erp-btn" :disabled="saving" @click="runSimulation(false)">{{ t('Execute Now') }}</button>
      </div>
      <pre v-if="simResults.length" style="margin-top:0.75rem;">{{ JSON.stringify(simResults, null, 2) }}</pre>
    </div>

    <div class="erp-card" style="margin-bottom:1.5rem;">
      <h3>{{ t('Configured Rules') }}</h3>
      <table class="erp-table">
        <thead>
          <tr>
            <th>{{ t('Rule Name') }}</th>
            <th>{{ t('Event Topic') }}</th>
            <th>{{ t('Conditions') }}</th>
            <th>{{ t('Actions') }}</th>
            <th>{{ t('Status') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rules" :key="r.id">
            <td><strong>{{ r.name }}</strong></td>
            <td><code>{{ r.event_topic }}</code></td>
            <td><code>{{ JSON.stringify(r.conditions) }}</code></td>
            <td><code>{{ JSON.stringify(r.actions) }}</code></td>
            <td>
              <button class="erp-btn erp-btn-secondary" @click="toggleRule(r)">
                {{ r.is_active ? t('Active') : t('Paused') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="erp-card">
      <h3>{{ t('Execution Audit Logs') }}</h3>
      <table class="erp-table">
        <thead>
          <tr>
            <th>{{ t('Rule Name') }}</th>
            <th>{{ t('Event Topic') }}</th>
            <th>{{ t('Status') }}</th>
            <th>{{ t('Duration (ms)') }}</th>
            <th>{{ t('Executed At') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="l in logs" :key="l.id">
            <td>{{ l.rule_name }}</td>
            <td><code>{{ l.event_topic }}</code></td>
            <td>{{ l.status }}</td>
            <td>{{ l.duration_ms }}</td>
            <td>{{ l.executed_at }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
