<template>
  <div>
    <DataTable
      :data="data?.items ?? []"
      :columns="columns"
      :loading="loading"
      :show-add="false"
      :show-edit="false"
      :show-delete="false"
      :show-pagination="false"
    />
    <div v-if="data?.total > LIMIT" class="mt-3 flex items-center justify-end gap-2 text-sm">
      <Button size="sm" variant="outline" :disabled="page === 0" @click="page--; load()">‹ Sebelumnya</Button>
      <span class="text-muted-foreground">Halaman {{ page + 1 }} / {{ Math.ceil(data.total / LIMIT) }}</span>
      <Button size="sm" variant="outline" :disabled="(page + 1) * LIMIT >= data.total" @click="page++; load()">Berikutnya ›</Button>
    </div>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'

// Compass "Laporan General Log": every recorded action (payments, manual
// opens, lost tickets, setting changes) from the audit log.
const props = defineProps({
  dateFrom: { type: String, required: true },
  dateTo: { type: String, required: true },
  reloadKey: { type: Number, default: 0 },
})
const { fetchApi } = useApi()
const LIMIT = 50
const page = ref(0)
const data = ref(null)
const loading = ref(false)
const ACTIONS = {
  CASH_PAYMENT: 'Bayar tunai', EMONEY_PAYMENT: 'Bayar e-money', RFID_PAYMENT: 'Bayar member',
  LOST_TICKET: 'Karcis hilang', GATE_MANUAL_OPEN: 'Buka palang manual', GATE_OPEN: 'Buka palang',
  GATE_CLOSE: 'Tutup palang', LOGIN: 'Login', LOGIN_FAILED: 'Login gagal',
  SETTING_UPDATE: 'Ubah pengaturan',
}
const details = (v) => {
  if (!v || typeof v !== 'object') return '-'
  return Object.entries(v).slice(0, 4).map(([k, x]) => `${k}: ${typeof x === 'object' ? JSON.stringify(x) : x}`).join(' · ')
}
const columns = [
  { prop: 'created_at', label: 'Waktu', width: 170, formatter: (v) => (v ? new Date(v).toLocaleString('id-ID') : '-') },
  { prop: 'username', label: 'User', width: 130, formatter: (v) => v || '-' },
  { prop: 'action', label: 'Aksi', width: 170, formatter: (v) => ACTIONS[v] || v },
  { prop: 'entity_id', label: 'Data', width: 90, formatter: (v) => v || '-' },
  { prop: 'details', label: 'Keterangan', formatter: details },
]

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({ date_from: props.dateFrom, date_to: props.dateTo, skip: page.value * LIMIT, limit: LIMIT })
    data.value = await fetchApi(`/api/audit-logs?${qs}`)
  } catch (e) {
    toast.error(`Gagal memuat general log: ${e.message}`)
  } finally {
    loading.value = false
  }
}
watch(() => props.reloadKey, () => { page.value = 0; load() })
onMounted(load)
</script>
