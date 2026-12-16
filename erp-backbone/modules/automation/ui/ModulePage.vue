<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../../../frontend/src/api'
import { t } from '../../../frontend/src/i18n'

const rules = ref<any[]>([])
const logs = ref<any[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')

const name = ref('')
const eventTopic = ref('sales.document.posted')
const condField = ref('amount')
const condOp = ref('gte')
const condValue = ref('50000')
const actionType = ref('notice')
const simPayload = ref('{"amount": 65000}')
const simResults = ref<any[]>([])

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const [rRes, lRes] = await Promise.all([
      api<{ items: any[] }>('/api/automation/rules'),
      api<{ items: any[] }>('/api/automation/logs'),
    ])
    rules.value = rRes.items || []
    logs.value = lRes.items || []
  } catch (e: any) {
    error.value = e?.message || t('Failed to load automation rules.')
  } finally {
    loading.value = false
  }
}

async function createRule() {
  if (!name.value.trim()) return
  saving.value = true
  try {
    const numVal = Number(condValue.value)
    await api('/api/automation/rules', {
      method: 'POST',
      body: JSON.stringify({
        name: name.value.trim(),
        event_topic: eventTopic.value.trim(),
        conditions: {
          field: condField.value.trim(),
          op: condOp.value,
          value: Number.isFinite(numVal) && condValue.value.trim() !== '' ? numVal : condValue.value,
        },
        actions: [{ type: actionType.value }],
      }),
    })
    name.value = ''
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function toggleRule(rule: any) {
  await api(`/api/automation/rules/${rule.id}`, {
    method: 'PATCH',
    body: JSON.stringify({ is_active: !rule.is_active }),
  })
  await loadAll()
}

async function runSimulation(dryRun: boolean) {
  saving.value = true
  try {
    const parsed = JSON.parse(simPayload.value || '{}')
    const res = await api<any>('/api/automation/trigger', {
      method: 'POST',
      body: JSON.stringify({
        event_topic: eventTopic.value.trim(),
        payload: parsed,
        dry_run: dryRun,
      }),
    })
    simResults.value = res.results || res.executions || []
    if (!dryRun) await loadAll()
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
        <h1>{{ t('Workflow Automation & Smart Rules') }}</h1>
        <p class="erp-muted">{{ t('Event-driven rules engine with safe predicate evaluation, idempotency, and loop prevention.') }}</p>
      </div>
    </header>

    <p v-if="error" class="erp-alert erp-alert-danger">{{ error }}</p>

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
        </select>
        <button class="erp-btn" type="submit" :disabled="saving">{{ t('Save Rule') }}</button>
      </form>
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
