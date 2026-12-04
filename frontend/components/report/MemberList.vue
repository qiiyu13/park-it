<template>
  <div>
    <div class="mb-4 flex items-center gap-3">
      <Button size="sm" variant="outline" :disabled="!members.length" @click="print">Cetak</Button>
      <span class="text-xs text-muted-foreground">{{ members.length }} member · {{ activeCount }} aktif</span>
    </div>
    <DataTable
      :data="members"
      :columns="columns"
      :loading="loading"
      :show-add="false"
      :show-edit="false"
      :show-delete="false"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'

const { fetchApi } = useApi()
const members = ref([])
const loading = ref(false)
const today = new Date().toLocaleDateString('en-CA')
const valid = (m) => m.is_active && (!m.valid_until || m.valid_until >= today)
const fmtDate = (v) => (v ? new Date(v).toLocaleDateString('id-ID') : '-')
const activeCount = computed(() => members.value.filter(valid).length)
const columns = [
  { prop: 'name', label: 'Nama', sortable: true },
  { prop: 'card_number', label: 'No. Kartu', width: 150 },
  { prop: 'plate_number', label: 'Plat', width: 110, formatter: (v) => v || '-' },
  { prop: 'vehicle_type_name', label: 'Kendaraan', width: 110, formatter: (v) => v || '-' },
  { prop: 'phone', label: 'Telepon', width: 130, formatter: (v) => v || '-' },
  { prop: 'valid_until', label: 'Berlaku Sampai', width: 130, formatter: fmtDate },
  { prop: 'is_active', label: 'Status', width: 110, formatter: (v, m) => (valid(m) ? 'Aktif' : 'Tidak aktif') },
]

function print() {
  const esc = (v) => String(v ?? '-').replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))
  const rows = members.value.map((m, i) => `<tr><td>${i + 1}</td><td>${esc(m.name)}</td><td>${esc(m.card_number)}</td><td>${esc(m.plate_number)}</td><td>${esc(m.vehicle_type_name)}</td><td>${esc(m.phone)}</td><td>${esc(fmtDate(m.valid_until))}</td><td>${valid(m) ? 'Aktif' : 'Tidak aktif'}</td></tr>`).join('')
  const w = window.open('', '_blank')
  if (!w) { toast.error('Popup diblokir browser — izinkan popup untuk mencetak'); return }
  w.document.write(`<!doctype html><title>Daftar Member</title><style>body{font:12px sans-serif;margin:24px}table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #ccc;padding:4px;text-align:left}</style>
<h2>DAFTAR MEMBER</h2><p>Dicetak ${esc(new Date().toLocaleString('id-ID'))} · ${members.value.length} member, ${activeCount.value} aktif</p>
<table><thead><tr><th>No</th><th>Nama</th><th>No. Kartu</th><th>Plat</th><th>Kendaraan</th><th>Telepon</th><th>Berlaku Sampai</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table>`)
  w.document.close()
  w.focus()
  w.print()
}

onMounted(async () => {
  loading.value = true
  try {
    members.value = await fetchApi('/api/members?limit=5000')
  } catch (e) {
    toast.error(`Gagal memuat member: ${e.message}`)
  } finally {
    loading.value = false
  }
})
</script>
