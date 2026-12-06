<script setup lang="ts">
import HistoryTable from "./HistoryTable.vue"
import {computed, ref, watch} from 'vue'
import {useRoute} from 'vue-router'
import {allows,api,requestKey,type Workspace} from './api'
import {message,t} from './i18n'
type Money={
  purchased_on:string|null
  purchase_cost:string
  purchase_currency:string
  exchange_rate:string
  base_purchase_cost:string
  ledger_currency:string
  purchase_reference:string
  depreciation_method:'none'|'straight_line'|string
  useful_life_months:number|null
  salvage_value:string
  available_for_use_date:string|null
  depreciation_start_date:string|null
  estimate_effective_date:string|null
  remaining_useful_life_months:number|null
  accumulated_depreciation:string
  net_book_value:string
  last_depreciated_on:string|null
}
type History={source_site__name:string|null;destination_site__name:string;transferred_on:string;recorded_at:string;reason:string;actor_id:number}
type RecordData={id:number;name:string;tag:string;site_id:number|null;revision:number;financial?:Money;transfers:History[]}
const {workspace}=defineProps<{workspace:Workspace}>()
const route=useRoute(), row=ref<RecordData>(), error=ref(''), notice=ref(''), busy=ref(false)
const target=ref<number>(), reason=ref(''), day=ref('')
const destination=computed(()=>workspace.sites.filter(s=>s.active && s.id!==row.value?.site_id && allows(workspace,'assets.view',s.id) && allows(workspace,'assets.transfer',s.id)))
const canEdit=computed(()=>row.value && allows(workspace,'assets.edit',row.value.site_id))
const canCost=computed(()=>canEdit.value && row.value?.financial && allows(workspace,'assets.cost.edit',row.value.site_id))
let seq=0
let transferKey='', transferPayload=''
async function load(){
  const token=++seq
  try{const record=await api<RecordData>('/assets/'+route.params.id+'?history=paged'); if(token===seq)row.value=record}
  catch(e){if(token===seq)error.value=message(e)}
}
watch(()=>route.params.id,()=>{row.value=undefined; error.value=''; notice.value=''; target.value=undefined; void load()},{immediate:true})
async function submit(transfer:boolean){
  const current=row.value
  if(!current || busy.value)return
  busy.value=true;error.value='';notice.value=''
  try{
    if(transfer){
      const data={destination_site_id:target.value,transferred_on:day.value,reason:reason.value,revision:current.revision}
      const keyPayload=JSON.stringify([current.id,data])
      if(keyPayload!==transferPayload){transferPayload=keyPayload;transferKey=requestKey()}
      await api('/assets/'+current.id+'/transfer','POST',data,transferKey)
      reason.value='';target.value=undefined
      await load()
    }else{
      row.value=await api<RecordData>('/assets/'+current.id,'PATCH',{name:current.name,revision:current.revision,...(canCost.value?{financial:current.financial}:{})})
    }
    notice.value='Changes saved.'
  }catch(e){error.value=message(e)}finally{busy.value=false}
}
import DateInput from './DateInput.vue'
</script>

<template>
  <RouterLink class="back-link" to="/assets">{{t('Assets')}}</RouterLink>
  <p v-if="error" class="alert" role="alert">{{t(error)}}</p><p v-if="notice" class="success">{{t(notice)}}</p>
  <template v-if="row">
    <h1><bdi>{{row.tag}}</bdi> · {{row.name}}</h1>
    <form v-validated-form class="panel record-form" @submit.prevent="submit(false)">
      <div class="field-wrap"><label>{{t('Name')}}<input data-field="name" :placeholder="t('e.g., John Doe')" v-model="row.name" required maxlength="120" :readonly="!canEdit"></label><FieldHint :label="t('Name')" required :readonly="!canEdit" /></div>
      <p>{{t('Site')}} · {{workspace.sites.find(s=>s.id===row?.site_id)?.name ?? '—'}}</p>
      <template v-if="row.financial">
        <DateInput :label="t('Purchase date')" v-model="row.financial.purchased_on" type="date" :readonly="!canCost" />
        <div class="field-wrap"><label>{{t('Purchase cost')}}<input :placeholder="t('e.g., 125.50')" v-model="row.financial.purchase_cost" inputmode="decimal" :readonly="!canCost"></label><FieldHint :label="t('Purchase cost')" :readonly="!canCost" /></div>
        <div class="field-wrap"><label>{{t('Currency')}}<input :placeholder="t('Enter {field}').replace('{field}', t('Currency'))" v-model="row.financial.purchase_currency" maxlength="3" :readonly="!canCost"></label><FieldHint :label="t('Currency')" :readonly="!canCost" /></div>
        <div class="field-wrap"><label>{{t('Exchange rate')}}<input placeholder="1.00000000" v-model="row.financial.exchange_rate" inputmode="decimal" :readonly="!canCost"></label><FieldHint :label="t('Exchange rate')" :readonly="!canCost" /></div>
        <div class="field-wrap"><label>{{t('Base purchase cost')}}{{row.financial.ledger_currency ? ` (${row.financial.ledger_currency})` : ''}}<input :value="row.financial.base_purchase_cost" readonly></label><FieldHint :label="t('Base purchase cost')" readonly /></div>
        <div class="field-wrap"><label>{{t('Purchase reference')}}<input :placeholder="t('Enter {field}').replace('{field}', t('Purchase reference'))" v-model="row.financial.purchase_reference" maxlength="120" :readonly="!canCost"></label><FieldHint :label="t('Purchase reference')" :readonly="!canCost" /></div>
        <h3>{{t('Depreciation schedule')}}</h3>
        <div class="field-wrap">
          <label>{{t('Depreciation method')}}
            <select v-model="row.financial.depreciation_method" :disabled="!canCost">
              <option value="none">{{t('None')}}</option>
              <option value="straight_line">{{t('Straight-line')}}</option>
            </select>
          </label>
        </div>
        <template v-if="row.financial.depreciation_method === 'straight_line'">
          <div class="field-wrap"><label>{{t('Useful life (months)')}}<input type="number" min="1" max="1200" step="1" placeholder="60" v-model.number="row.financial.useful_life_months" :required="row.financial.depreciation_method === 'straight_line'" :readonly="!canCost"></label><FieldHint :label="t('Useful life (months)')" required :readonly="!canCost" /></div>
          <div class="field-wrap"><label>{{t('Salvage value')}}{{row.financial.ledger_currency ? ` (${row.financial.ledger_currency})` : ''}}<input placeholder="0.00" v-model="row.financial.salvage_value" inputmode="decimal" :readonly="!canCost"></label><FieldHint :label="t('Salvage value')" :readonly="!canCost" /></div>
          <DateInput :label="t('Available for use date')" v-model="row.financial.available_for_use_date" type="date" :readonly="!canCost" />
          <DateInput :label="t('Depreciation start date')" v-model="row.financial.depreciation_start_date" type="date" :readonly="!canCost" />
          <DateInput v-if="Number(row.financial.accumulated_depreciation || 0) > 0" :label="t('Estimate effective date')" v-model="row.financial.estimate_effective_date" type="date" :readonly="!canCost" />
        </template>
        <div class="field-wrap"><label>{{t('Accumulated depreciation')}}{{row.financial.ledger_currency ? ` (${row.financial.ledger_currency})` : ''}}<input :value="row.financial.accumulated_depreciation" readonly></label><FieldHint :label="t('Accumulated depreciation')" readonly /></div>
        <div class="field-wrap"><label>{{t('Net book value')}}{{row.financial.ledger_currency ? ` (${row.financial.ledger_currency})` : ''}}<input :value="row.financial.net_book_value" readonly></label><FieldHint :label="t('Net book value')" readonly /></div>
        <div v-if="row.financial.last_depreciated_on" class="field-wrap"><label>{{t('Last depreciated on')}}<input :value="row.financial.last_depreciated_on" readonly></label></div>
      </template>
      <button v-if="canEdit" class="primary" :disabled="busy">{{t('Save')}}</button>
      <RouterLink v-if="row.site_id && allows(workspace,'maintenance.view',row.site_id) && allows(workspace,'workorders.view',row.site_id) && workspace.modules.some(m=>m.id==='workorders' && m.enabled)" :to="'/maintenance/assets/'+row.id">{{t('Maintenance')}}</RouterLink>
    </form>
    <form v-validated-form v-if="allows(workspace,'assets.transfer',row.site_id) && destination.length" class="panel record-form" @submit.prevent="submit(true)">
      <h2>{{t('Transfer asset')}}</h2>
      <div class="field-wrap"><label>{{t('Destination site')}}<select data-field="target" v-model="target" required><option v-for="site in destination" :key="site.id" :value="site.id">{{site.name}}</option></select></label><FieldHint :label="t('Destination site')" required /></div>
      <DateInput data-field="day" :label="t('Transfer date')" v-model="day" type="date" required />
      <div class="field-wrap"><label>{{t('Reason')}}<input data-field="reason" :placeholder="t('Explain the reason')" v-model="reason" maxlength="500" required></label><FieldHint :label="t('Reason')" required /></div>
      <button class="primary" :disabled="busy">{{t('Transfer asset')}}</button>
    </form>
    <h2>{{t('Transfer history')}}</h2>
    <HistoryTable :url="'/assets/'+row.id+'/transfers'" :version="row.revision" v-slot="{rows}" class="panel table-panel">
      <table><thead><tr><th>{{t('Transfer date')}}</th><th>{{t('Source site')}}</th><th>{{t('Destination site')}}</th><th>{{t('Reason')}}</th><th>{{t('Actor')}}</th></tr></thead>
        <tbody><tr v-for="h in rows" :key="h.recorded_at"><td>{{h.transferred_on}}</td><td>{{h.source_site__name ?? '—'}}</td><td>{{h.destination_site__name}}</td><td>{{h.reason}}</td><td>#{{h.actor_id}}</td></tr></tbody>
      </table>
    </HistoryTable>
  </template>
</template>
