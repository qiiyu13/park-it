<template>
  <div>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <select v-model="gateId" class="form-control w-auto" @change="reload">
        <option :value="null">Semua gate</option>
        <option v-for="g in gates" :key="g.id" :value="g.id">{{ g.direction === 'IN' ? 'Masuk' : 'Keluar' }} · {{ g.name }}</option>
      </select>
      <div class="flex gap-1">
        <Button v-for="k in KINDS" :key="k.value" size="sm" :variant="kind === k.value ? 'default' : 'outline'" @click="kind = k.value; reload()">{{ k.label }}</Button>
      </div>
      <label class="flex items-center gap-2 text-sm text-foreground">
        <input v-model="photos" type="checkbox" class="accent-[color:var(--color-primary)]"> Tampilkan foto
      </label>
      <Button size="sm" variant="outline" :disabled="!data?.total" @click="exportXlsx">Export Excel</Button>
      <span class="text-xs text-muted-foreground">{{ (data?.total ?? 0).toLocaleString('id-ID') }} kendaraan</span>
    </div>

    <!-- Photo view: entry and exit snapshot side by side (Compass Foto Akses Kendaraan) -->
    <div v-if="photos" class="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
      <div v-for="r in data?.items || []" :key="r.id" class="rounded-lg border border-border bg-surface p-3 shadow-brutal-sm">
        <div class="mb-2 flex items-center justify-between text-sm">
          <span class="font-mono font-semibold text-foreground">{{ r.plate_number || r.ticket || '-' }}</span>
          <span :class="r.is_member ? 'bg-primary/15 text-foreground' : 'bg-muted text-muted-foreground'" class="rounded-full px-2 py-0.5 text-xs font-medium">
            {{ r.is_member ? r.member_name || 'Member' : 'Tamu' }}
          </span>
        </div>
        <div class="grid grid-cols-2 gap-2">
          <figure v-for="side in sides(r)" :key="side.label">
            <img v-if="side.id && !broken[side.id]" :src="`/api/snapshots/${side.id}/image`" loading="lazy" class="aspect-video w-full rounded object-cover bg-muted" :alt="side.label" @error="broken[side.id] = true">
            <div v-else class="flex aspect-video w-full items-center justify-center rounded bg-muted text-xs text-muted-foreground">Tidak ada foto</div>
            <figcaption class="mt-1 text-xs text-muted-foreground">{{ side.label }} · {{ side.gate || '-' }}<br>{{ dt(side.time) }}</figcaption>
          </figure>
        </div>
      </div>
    </div>

    <DataTable
      v-else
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
import { onMounted, reactive, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'

const props = defineProps({
  dateFrom: { type: String, required: true },
  dateTo: { type: String, required: true },
  reloadKey: { type: Number, default: 0 },
})

const { fetchApi } = useApi()
const KINDS = [
  { value: 'all', label: 'Semua' },
  { value: 'guest', label: 'Tamu' },
  { value: 'member', label: 'Member' },
]
const LIMIT = 50
const gates = ref([])
const gateId = ref(null)
const kind = ref('all')
const photos = ref(false)
const page = ref(0)
const data = ref(null)
const loading = ref(false)
const broken = reactive({})

const dt = (v) => (v ? new Date(v).toLocaleString('id-ID') : '-')
const rp = (v) => (v ? `Rp ${v.toLocaleString('id-ID')}` : '-')
const columns = [
  { prop: 'ticket', label: 'Tiket/Kartu', width: 150 },
  { prop: 'is_member', label: 'Jenis', width: 150, formatter: (v, r) => (v ? `Member · ${r.member_name || '-'}` : 'Tamu') },
  { prop: 'plate_number', label: 'Plat', width: 110, formatter: (v) => v || '-' },
  { prop: 'vehicle_type', label: 'Kendaraan', width: 100, formatter: (v) => v || '-' },
  { prop: 'gate_in', label: 'Gate Masuk', width: 130, formatter: (v) => v || '-' },
  { prop: 'entry_time', label: 'Jam Masuk', width: 160, formatter: dt },
  { prop: 'gate_out', label: 'Gate Keluar', width: 130, formatter: (v) => v || '-' },
  { prop: 'exit_time', label: 'Jam Keluar', width: 160, formatter: (v, r) => (r.status === 'ACTIVE' ? 'masih di dalam' : dt(v)) },
  { prop: 'fee', label: 'Tarif', width: 100, formatter: rp },
]

function sides(r) {
  return [
    { label: 'Masuk', id: r.entry_snapshot_id, gate: r.gate_in, time: r.entry_time },
    { label: 'Keluar', id: r.exit_snapshot_id, gate: r.gate_out, time: r.exit_time },
  ]
}

function query(extra = {}) {
  const qs = new URLSearchParams({ date_from: props.dateFrom, date_to: props.dateTo, kind: kind.value, ...extra })
  if (gateId.value) qs.set('gate_id', gateId.value)
  return qs
}

async function load() {
  loading.value = true
  try {
    data.value = await fetchApi(`/api/reports/access-log?${query({ skip: page.value * LIMIT, limit: LIMIT })}`)
  } catch (e) {
    toast.error(`Gagal memuat log akses: ${e.message}`)
  } finally {
    loading.value = false
  }
}
function reload() {
  page.value = 0
  load()
}

async function exportXlsx() {
  try {
    const blob = await fetchApi(`/api/reports/access-log/export?${query()}`, { responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `Log_Akses_${props.dateFrom}_${props.dateTo}.xlsx`
    link.click()
    URL.revokeObjectURL(link.href)
  } catch (e) {
    toast.error(`Gagal export: ${e.message}`)
  }
}

watch(() => props.reloadKey, reload)
onMounted(async () => {
  try { gates.value = await fetchApi('/api/gates') } catch { gates.value = [] }
  load()
})
</script>
