<template>
  <div>
    <div class="mb-4 flex flex-wrap items-center gap-3">
      <div class="rounded-lg border border-border bg-surface p-3 shadow-brutal-sm">
        <p class="text-xs font-semibold text-muted-foreground">Pendapatan Member</p>
        <p class="text-xl font-semibold text-foreground">{{ formatCurrency(data?.total_amount) }}</p>
      </div>
      <div class="rounded-lg border border-border bg-surface p-3 shadow-brutal-sm">
        <p class="text-xs font-semibold text-muted-foreground">Jumlah Pembayaran</p>
        <p class="text-xl font-semibold text-foreground">{{ (data?.total_count ?? 0).toLocaleString('id-ID') }}</p>
      </div>
      <Button size="sm" variant="outline" :disabled="!data?.items?.length" @click="exportXlsx">Export Excel</Button>
    </div>
    <DataTable
      :data="data?.items ?? []"
      :columns="columns"
      :loading="loading"
      :show-add="false"
      :show-edit="false"
      :show-delete="false"
    >
      <template #row-actions="{ row }">
        <Button size="sm" variant="outline" @click="printMemberReceipt(row)">Cetak</Button>
      </template>
    </DataTable>
  </div>
</template>

<script setup>
import { onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'
import { printMemberReceipt } from '~/composables/useMemberReceipt'

// Member fees in the range: separate revenue from parking. Void rows stay
// listed but are not counted in the totals.
const props = defineProps({
  dateFrom: { type: String, required: true },
  dateTo: { type: String, required: true },
  reloadKey: { type: Number, default: 0 },
})
const { fetchApi } = useApi()
const { formatCurrency, formatDate } = useFormatters()
const data = ref(null)
const loading = ref(false)
const columns = [
  { prop: 'receipt_no', label: 'No. Nota', width: 150 },
  { prop: 'paid_at', label: 'Tanggal', width: 170, formatter: (v) => new Date(v).toLocaleString('id-ID') },
  { prop: 'member_name', label: 'Nama', sortable: true },
  { prop: 'card_number', label: 'No. Kartu', width: 130 },
  { prop: 'vehicle_type', label: 'Jenis', width: 100, formatter: (v) => v || '-' },
  { prop: 'period_to', label: 'Periode', width: 210, formatter: (v, r) => `${formatDate(r.period_from)} – ${formatDate(v)}` },
  { prop: 'operator_name', label: 'Petugas', width: 120, formatter: (v) => v || '-' },
  { prop: 'amount', label: 'Jumlah', width: 140, sortable: true, formatter: (v, r) => (r.is_void ? `Batal (${formatCurrency(v)})` : formatCurrency(v)) },
]

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({ date_from: props.dateFrom, date_to: props.dateTo })
    data.value = await fetchApi(`/api/member-payments?${qs}`)
  } catch (e) {
    toast.error(`Gagal memuat pembayaran member: ${e.message}`)
  } finally {
    loading.value = false
  }
}

async function exportXlsx() {
  try {
    const qs = new URLSearchParams({ date_from: props.dateFrom, date_to: props.dateTo })
    const blob = await fetchApi(`/api/member-payments/export?${qs}`, { responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `Pembayaran_Member_${props.dateFrom}_${props.dateTo}.xlsx`
    link.click()
    URL.revokeObjectURL(link.href)
  } catch (e) {
    toast.error(`Gagal export: ${e.message}`)
  }
}

watch(() => props.reloadKey, load)
onMounted(load)
</script>
