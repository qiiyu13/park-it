<template>
  <div>
    <PageHeader title="Transaksi" subtitle="Riwayat transaksi parkir dan log peristiwa." />

    <TabStrip v-model="activeTab" :tabs="tabs" />

    <!-- Transactions tab -->
    <div v-if="activeTab === 'transactions'">
      <div class="mb-4 flex items-center gap-3">
        <input
          v-model="dateFrom"
          type="date"
          class="form-control"
        >
        <span class="text-sm text-muted-foreground">s/d</span>
        <input
          v-model="dateTo"
          type="date"
          class="form-control"
        >
        <select
          v-model="statusFilter"
          class="form-control"
        >
          <option value="">Semua Status</option>
          <option value="ACTIVE">Aktif</option>
          <option value="COMPLETED">Selesai</option>
          <option value="LOST_CONTACT">Lost Contact</option>
          <option value="VOID">Void (Batal)</option>
        </select>
        <Button size="sm" @click="applyTransactionFilter">Filter</Button>
        <Button v-if="authStore.isAdmin" size="sm" variant="outline" class="ml-auto" @click="openBulk">
          Pembersihan Tiket
        </Button>
      </div>
      <DataTable
        :data="transactions"
        :columns="transactionColumns"
        :loading="loadingTransactions"
        :show-add="false"
        :show-edit="false"
        :show-delete="false"
        server-pagination
        :page-size="transactionPageSize"
        :total-items="transactionTotal"
        @page-change="handleTransactionPageChange"
        @size-change="handleTransactionSizeChange"
      >
        <template #row-actions="{ row }">
          <Button
            variant="ghost"
            size="icon-sm"
            class="size-8 text-muted-foreground"
            title="Detail transaksi"
            aria-label="Detail transaksi"
            @click="detail = row"
          >
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              <circle cx="12" cy="5" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="12" cy="19" r="2" />
            </svg>
          </Button>
        </template>
      </DataTable>
    </div>

    <!-- Transaction detail: everything about one ticket, with entry/exit photos -->
    <Dialog :open="!!detail" @update:open="(v) => { if (!v) detail = null }">
      <DialogContent class="max-w-3xl">
        <DialogHeader>
          <DialogTitle>
            Detail transaksi
            <span class="font-mono">{{ detail?.barcode || detail?.card_number || '' }}</span>
          </DialogTitle>
        </DialogHeader>

        <div v-if="detail" class="grid gap-3 sm:grid-cols-2">
          <figure v-for="side in detailPhotos" :key="side.label" class="space-y-1">
            <figcaption class="text-xs font-semibold text-muted-foreground">
              {{ side.label }} · {{ side.gate || '-' }} · {{ fmtTime(side.time) }}
            </figcaption>
            <a v-if="side.id && !brokenPhoto[side.id]" :href="`/api/snapshots/${side.id}/image`" target="_blank" rel="noopener">
              <img
                :src="`/api/snapshots/${side.id}/image`"
                :alt="`Foto ${side.label.toLowerCase()}`"
                class="aspect-video w-full rounded-md bg-muted object-cover"
                @error="brokenPhoto[side.id] = true"
              >
            </a>
            <div v-else class="flex aspect-video w-full items-center justify-center rounded-md bg-muted text-xs text-muted-foreground">
              {{ side.id ? 'Foto tidak tersedia' : 'Tidak ada foto' }}
            </div>
          </figure>
        </div>

        <dl v-if="detail" class="grid grid-cols-2 gap-x-6 gap-y-1.5 text-sm sm:grid-cols-4">
          <template v-for="f in detailFields" :key="f.label">
            <dt class="text-muted-foreground">{{ f.label }}</dt>
            <dd class="font-medium text-foreground">{{ f.value }}</dd>
          </template>
        </dl>
        <p v-if="detail?.notes" class="rounded-md bg-muted px-3 py-2 text-xs text-muted-foreground">{{ detail.notes }}</p>

        <DialogFooter>
          <Button
            v-if="authStore.isAdmin && detail?.status === 'ACTIVE'"
            variant="ghost"
            class="mr-auto text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
            @click="openVoid(detail); detail = null"
          >
            Batalkan tiket
          </Button>
          <Button variant="outline" @click="detail = null">Tutup</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog :open="!!voidTarget" @update:open="(v) => { if (!v) voidTarget = null }">
      <DialogContent class="max-w-sm">
        <DialogHeader>
          <DialogTitle>Batalkan tiket {{ voidTarget?.barcode || voidTarget?.plate_number || '' }}</DialogTitle>
        </DialogHeader>
        <p class="text-sm text-muted-foreground">
          Untuk tiket aktif yang tidak akan dibayar (tiket tidak tercetak, kendaraan sudah keluar).
          Tiket ditutup tanpa tarif dan tidak masuk pendapatan. Tercatat di log audit.
        </p>
        <label for="void-reason" class="mt-3 block text-xs font-medium text-muted-foreground">Alasan</label>
        <textarea
          id="void-reason"
          v-model="voidReason"
          rows="3"
          maxlength="200"
          class="form-control mt-1 w-full"
          placeholder="Contoh: printer macet, tiket tidak keluar"
        />
        <DialogFooter>
          <Button variant="outline" @click="voidTarget = null">Kembali</Button>
          <Button variant="destructive" :disabled="voidReason.trim().length < 3 || voiding" @click="submitVoid">
            {{ voiding ? 'Membatalkan...' : 'Batalkan tiket' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Owner/admin: Batal hanging tickets of a los-palang window in one go -->
    <Dialog :open="bulk.open" @update:open="(v) => { bulk.open = v }">
      <DialogContent class="max-w-md">
        <DialogHeader>
          <DialogTitle>Pembersihan Tiket (Batal massal)</DialogTitle>
        </DialogHeader>
        <p class="text-sm text-muted-foreground">
          Batalkan semua tiket <b>Aktif</b> yang masuk pada rentang jam ini (mis. saat los palang).
          Tiket ditutup tanpa tarif, tidak masuk pendapatan, dan tercatat di log audit per tiket.
          Pastikan sudah dicek dengan CCTV / Form Kejadian.
        </p>
        <div class="mt-3 grid grid-cols-2 gap-3">
          <label class="text-xs font-medium text-muted-foreground">Masuk dari
            <input v-model="bulk.from" type="datetime-local" class="form-control mt-1 w-full" @change="bulkReset">
          </label>
          <label class="text-xs font-medium text-muted-foreground">Sampai
            <input v-model="bulk.to" type="datetime-local" class="form-control mt-1 w-full" @change="bulkReset">
          </label>
        </div>
        <label for="bulk-reason" class="mt-3 block text-xs font-medium text-muted-foreground">Keterangan</label>
        <input id="bulk-reason" v-model="bulk.reason" maxlength="200" class="form-control mt-1 w-full">
        <p v-if="bulk.count !== null" class="mt-3 rounded-md bg-muted px-3 py-2 text-sm">
          <b>{{ bulk.count }}</b> tiket aktif pada rentang ini.
        </p>
        <DialogFooter>
          <Button variant="outline" @click="bulk.open = false">Kembali</Button>
          <Button v-if="bulk.count === null" :disabled="!bulkValid || bulk.busy" @click="bulkRun(true)">
            {{ bulk.busy ? 'Menghitung...' : 'Hitung tiket' }}
          </Button>
          <Button v-else variant="destructive" :disabled="!bulk.count || bulk.busy" @click="bulkRun(false)">
            {{ bulk.busy ? 'Membatalkan...' : `Batalkan ${bulk.count} tiket` }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Manual Opens tab -->
    <div v-if="activeTab === 'manual-opens'">
      <DataTable
        :data="manualOpens"
        :columns="manualOpenColumns"
        :loading="loadingManualOpens"
        :show-add="false"
        :show-edit="false"
        :show-delete="false"
      >
        <template #row-actions="{ row }">
          <Button
            v-if="row.snapshot_id"
            variant="ghost"
            size="icon-sm"
            class="size-8 text-muted-foreground"
            title="Foto saat buka manual"
            aria-label="Foto saat buka manual"
            @click="manualPhoto = row"
          >
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" /><circle cx="12" cy="13" r="4" />
            </svg>
          </Button>
          <span v-else class="whitespace-nowrap px-2 text-xs text-muted-foreground">Tanpa foto</span>
        </template>
      </DataTable>
    </div>

    <Dialog :open="!!manualPhoto" @update:open="(v) => { if (!v) manualPhoto = null }">
      <DialogContent class="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Buka manual · {{ gateLabel(manualPhoto?.gate_id) }}</DialogTitle>
        </DialogHeader>
        <p class="text-sm text-muted-foreground">
          {{ fmtTime(manualPhoto?.created_at) }} · oleh {{ manualPhoto?.opened_by_name || '-' }} · alasan: {{ manualPhoto?.reason }}
        </p>
        <a v-if="manualPhoto && !brokenPhoto[manualPhoto.snapshot_id]" :href="`/api/snapshots/${manualPhoto.snapshot_id}/image`" target="_blank" rel="noopener">
          <img
            :src="`/api/snapshots/${manualPhoto.snapshot_id}/image`"
            alt="Foto kamera saat buka manual"
            class="aspect-video w-full rounded-md bg-muted object-cover"
            @error="brokenPhoto[manualPhoto.snapshot_id] = true"
          >
        </a>
        <div v-else class="flex aspect-video w-full items-center justify-center rounded-md bg-muted text-xs text-muted-foreground">
          Foto tidak tersedia
        </div>
        <DialogFooter>
          <Button variant="outline" @click="manualPhoto = null">Tutup</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Abandoned tab -->
    <div v-if="activeTab === 'abandoned'">
      <DataTable
        :data="abandonedVehicles"
        :columns="abandonedColumns"
        :loading="loadingAbandoned"
        :show-add="false"
        :show-edit="false"
        :show-delete="false"
      />
    </div>
  </div>
</template>

<script setup>
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '~/components/ui/dialog'

definePageMeta({ middleware: 'auth' })

const { fetchApi } = useApi()
const authStore = useAuthStore()

// Admin void for orphan ACTIVE tickets (POST /api/transactions/{id}/void).
const voidTarget = ref(null)
const voidReason = ref('')
const voiding = ref(false)
function openVoid(row) {
  voidReason.value = ''
  voidTarget.value = row
}
async function submitVoid() {
  if (!voidTarget.value) return
  voiding.value = true
  try {
    await fetchApi(`/api/transactions/${voidTarget.value.id}/void`, {
      method: 'POST',
      body: JSON.stringify({ reason: voidReason.value.trim() }),
    })
    toast.success('Tiket dibatalkan')
    voidTarget.value = null
    loadTransactions()
  } catch (err) {
    toast.error(`Gagal membatalkan: ${err.message}`)
  } finally {
    voiding.value = false
  }
}
const { formatCurrency } = useFormatters()

// Owner/admin bulk Batal (POST /api/transactions/bulk-void): count first, then confirm.
const bulk = reactive({ open: false, from: '', to: '', reason: '', count: null, busy: false })
const hhmm = (v) => (v ? v.slice(11, 16).replace(':', '.') : '')
const bulkValid = computed(() => bulk.from && bulk.to && bulk.to > bulk.from && bulk.reason.trim().length >= 3)
function openBulk() {
  Object.assign(bulk, { open: true, from: '', to: '', reason: '', count: null, busy: false })
}
function bulkReset() {
  bulk.count = null
  // SOP wording: "Los Palang (Jam XX.XX–XX.XX)"; stays editable.
  if (bulk.from && bulk.to && (!bulk.reason || bulk.reason.startsWith('Los Palang (Jam'))) {
    bulk.reason = `Los Palang (Jam ${hhmm(bulk.from)}–${hhmm(bulk.to)})`
  }
}
async function bulkRun(dryRun) {
  bulk.busy = true
  try {
    const res = await fetchApi('/api/transactions/bulk-void', {
      method: 'POST',
      body: JSON.stringify({
        entry_from: new Date(bulk.from).toISOString(),
        entry_to: new Date(bulk.to).toISOString(),
        reason: bulk.reason.trim(),
        dry_run: dryRun,
      }),
    })
    if (dryRun) {
      bulk.count = res.count
    } else {
      toast.success(`${res.voided} tiket dibatalkan`)
      bulk.open = false
      loadTransactions()
    }
  } catch (err) {
    toast.error(`Gagal: ${err.message}`)
  } finally {
    bulk.busy = false
  }
}

// Detail dialog ("⋮" on each row).
const detail = ref(null)
const brokenPhoto = reactive({})
const STATUS_LABEL = { ACTIVE: 'Aktif', COMPLETED: 'Selesai', VOID: 'Void (Batal)', LOST_CONTACT: 'Lost contact' }
const METHOD_LABEL = { CASH: 'Tunai', RFID_MEMBER: 'Member', EMONEY: 'E-Money' }
function fmtTime(v) {
  return v ? new Date(v).toLocaleString('id-ID') : '-'
}
function fmtDuration(min) {
  if (min == null) return '-'
  return min >= 60 ? `${Math.floor(min / 60)} jam ${min % 60} mnt` : `${min} mnt`
}
const detailPhotos = computed(() => [
  { label: 'Masuk', id: detail.value?.entry_snapshot_id, gate: detail.value?.gate_in_name, time: detail.value?.entry_time },
  { label: 'Keluar', id: detail.value?.exit_snapshot_id, gate: detail.value?.gate_out_name, time: detail.value?.exit_time },
])
const detailFields = computed(() => {
  const d = detail.value
  if (!d) return []
  return [
    { label: 'Status', value: STATUS_LABEL[d.status] || d.status },
    { label: 'Jenis', value: d.vehicle_type_name || '-' },
    { label: 'Plat', value: d.plate_number || '-' },
    { label: 'Kartu', value: d.card_number || '-' },
    { label: 'Durasi', value: fmtDuration(d.duration_minutes) },
    { label: 'Metode', value: METHOD_LABEL[d.payment_method] || d.payment_method || '-' },
    { label: 'Tarif', value: d.fee != null ? formatCurrency(d.fee) : '-' },
    { label: 'Dibayar', value: d.paid_amount != null ? formatCurrency(d.paid_amount) : '-' },
    { label: 'Shift', value: d.shift_name || '-' },
    { label: 'Petugas', value: d.operator_name || '-' },
    { label: 'Tiket hilang', value: d.is_lost_ticket ? 'Ya' : 'Tidak' },
  ]
})

// Gate id/code → name lookup so log tables show "Gate Keluar 1" not "5"/"GOUT-01".
const gateNameMap = ref({})
function gateLabel(v) {
  return gateNameMap.value[v] ?? (v ?? '-')
}
async function loadGateNames() {
  try {
    const res = await fetchApi('/api/gates')
    const rows = Array.isArray(res) ? res : (res?.items ?? [])
    const map = {}
    for (const g of rows) {
      map[g.id] = g.name
      if (g.code) map[g.code] = g.name
    }
    gateNameMap.value = map
  } catch { /* non-fatal; columns fall back to raw value */ }
}
onMounted(loadGateNames)

const tabs = [
  { key: 'transactions', label: 'Transaksi Parkir' },
  { key: 'manual-opens', label: 'Buka Manual' },
  { key: 'abandoned', label: 'Kendaraan Ditinggal' },
]

const activeTab = ref('transactions')
const loadingTransactions = ref(false)
const loadingManualOpens = ref(false)
const loadingAbandoned = ref(false)

const dateFrom = ref('')
const dateTo = ref('')
const statusFilter = ref('')

// Local YYYY-MM-DD. NEVER use toISOString() here: it converts to UTC, so in
// positive-offset zones (e.g. WIB UTC+7) midnight-local rolls back a day and
// the picker shows the previous day (the "stuck on April" bug).
function localDate(d = new Date()) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

// Default range = today only (00:00 → end of today). Recomputed every page
// load, so it always tracks the current date.
dateFrom.value = localDate()
dateTo.value = localDate()

const transactions = ref([])
const transactionTotal = ref(0)
const transactionPage = ref(1)
const transactionPageSize = ref(20)
const transactionColumns = [
  { prop: 'barcode', label: 'Barcode', width: 140, sortable: true },
  { prop: 'vehicle_type_name', label: 'Jenis', width: 100 },
  { prop: 'entry_time', label: 'Masuk', width: 160, formatter: (v) => v ? new Date(v).toLocaleString('id-ID') : '-' },
  { prop: 'exit_time', label: 'Keluar', width: 160, formatter: (v) => v ? new Date(v).toLocaleString('id-ID') : '-' },
  { prop: 'duration_minutes', label: 'Durasi (menit)', width: 120 },
  { prop: 'payment_method', label: 'Metode', width: 110 },
  { prop: 'fee', label: 'Tarif', width: 120, formatter: (v) => v ? formatCurrency(v) : '-' },
  { prop: 'status', label: 'Status', width: 120, type: 'enum' },
]

const manualOpens = ref([])
const manualPhoto = ref(null)
const manualOpenColumns = [
  { prop: 'created_at', label: 'Waktu', width: 170, formatter: (v) => fmtTime(v) },
  { prop: 'gate_id', label: 'Gate', width: 140, formatter: (v) => gateLabel(v) },
  { prop: 'opened_by_name', label: 'Oleh', width: 140, formatter: (v) => v || '-' },
  { prop: 'gate_type', label: 'Arah', width: 100, formatter: (v) => ({ in: 'Masuk', out: 'Keluar' }[v] || v) },
  { prop: 'reason', label: 'Alasan' },
  { prop: 'notes', label: 'Catatan' },
]

const abandonedVehicles = ref([])
const abandonedColumns = [
  { prop: 'gate_out_id', label: 'Gate Keluar', width: 140, formatter: (v) => gateLabel(v) },
  { prop: 'waiting_seconds', label: 'Tunggu (detik)', width: 130, sortable: true },
  { prop: 'resolution_type', label: 'Resolusi', width: 150, type: 'enum' },
  { prop: 'notes', label: 'Catatan' },
]

// Lazy-load tabs: fetch only on first activation, cache thereafter.
const _loaded = reactive({ transactions: false, 'manual-opens': false, abandoned: false })

watch(
  activeTab,
  (tab) => {
    if (_loaded[tab]) return
    if (tab === 'transactions') loadTransactions()
    else if (tab === 'manual-opens') loadManualOpens()
    else if (tab === 'abandoned') loadAbandoned()
    _loaded[tab] = true
  },
  { immediate: true },
)

async function loadTransactions() {
  loadingTransactions.value = true
  try {
    const params = {
      skip: (transactionPage.value - 1) * transactionPageSize.value,
      limit: transactionPageSize.value,
    }
    if (dateFrom.value) params.date_from = dateFrom.value
    if (dateTo.value) params.date_to = dateTo.value
    if (statusFilter.value) params.status = statusFilter.value
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== '') qs.append(k, v)
    }
    // Backend returns {items, total, skip, limit} — see
    // api/app/routes/transactions.py::TransactionListResponse.
    const result = await fetchApi(`/api/transactions?${qs.toString()}`)
    transactions.value = result.items ?? []
    transactionTotal.value = typeof result.total === 'number' ? result.total : transactions.value.length
  } catch (err) {
    toast.error(`Gagal memuat transaksi: ${err.message}`)
  } finally {
    loadingTransactions.value = false
  }
}

// Applying a new filter must reset to page 1, otherwise a narrower result set
// can leave the operator stranded on an out-of-range (empty) page.
function applyTransactionFilter() {
  transactionPage.value = 1
  loadTransactions()
}

function handleTransactionPageChange(page, size) {
  transactionPage.value = page
  transactionPageSize.value = size
  loadTransactions()
}

function handleTransactionSizeChange(page, size) {
  transactionPage.value = page
  transactionPageSize.value = size
  loadTransactions()
}

async function loadManualOpens() {
  loadingManualOpens.value = true
  try {
    const result = await fetchApi('/api/manual-open-logs')
    manualOpens.value = result.items || []
  } catch (err) {
    toast.error(`Gagal memuat log buka manual: ${err.message}`)
  } finally {
    loadingManualOpens.value = false
  }
}

async function loadAbandoned() {
  loadingAbandoned.value = true
  try {
    const result = await fetchApi('/api/abandoned-vehicle-logs')
    abandonedVehicles.value = result.items || []
  } catch (err) {
    toast.error(`Gagal memuat kendaraan ditinggal: ${err.message}`)
  } finally {
    loadingAbandoned.value = false
  }
}
</script>
