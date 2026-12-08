<template>
  <div>
    <PageHeader title="Member" subtitle="Manajemen member RFID." />

    <div class="mb-4 flex flex-wrap justify-end gap-2">
      <Button variant="outline" @click="download('/api/members/excel/template', 'Template_Member.xlsx')">Unduh template</Button>
      <Button variant="outline" @click="download('/api/members/excel/export', `Member_${new Date().toLocaleDateString('sv-SE')}.xlsx`)">Export Excel</Button>
      <Button @click="openImport">Import Excel</Button>
    </div>

    <Dialog :open="importOpen" @update:open="(v) => { if (!v && !importBusy) importOpen = false }">
      <DialogContent class="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Import Member dari Excel</DialogTitle>
        </DialogHeader>
        <input
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          aria-label="File Excel member"
          class="text-sm"
          :disabled="importBusy"
          @click="$event.target.value = ''"
          @change="checkImport"
        >
        <p v-if="importBusy" class="text-sm text-muted-foreground">Memproses…</p>
        <p v-if="importError" class="text-sm font-medium text-destructive">{{ importError }}</p>
        <template v-if="preview">
          <p class="text-sm">
            Akan dibuat <b>{{ preview.created }}</b>, diperbarui <b>{{ preview.updated }}</b>,
            <b :class="preview.errors.length ? 'text-destructive' : ''">{{ preview.errors.length }}</b> baris error.
          </p>
          <div v-if="preview.errors.length" class="max-h-64 overflow-y-auto rounded-md border border-border">
            <table class="w-full text-sm">
              <thead class="sticky top-0 bg-muted">
                <tr><th class="px-2 py-1 text-left">Baris</th><th class="px-2 py-1 text-left">No. Kartu</th><th class="px-2 py-1 text-left">Pesan</th></tr>
              </thead>
              <tbody>
                <tr v-for="e in preview.errors" :key="e.row" class="border-t border-border">
                  <td class="px-2 py-1">{{ e.row }}</td>
                  <td class="px-2 py-1 font-mono">{{ e.card_number || '-' }}</td>
                  <td class="px-2 py-1">{{ e.message }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <DialogFooter>
          <Button variant="outline" :disabled="importBusy" @click="importOpen = false">Batal</Button>
          <Button :disabled="importBusy || !preview || preview.errors.length > 0 || preview.total === 0" @click="runImport">Simpan</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <CrudTab :page="memberPage">
      <template #row-actions="{ row }">
        <Button size="sm" variant="outline" @click="payments.openPay(row)">Bayar</Button>
        <Button size="sm" variant="ghost" @click="payments.openHistory(row)">Riwayat</Button>
      </template>
    </CrudTab>
    <MemberPayments ref="payments" :vehicle-types="vehicleTypes" @paid="memberPage.load({ force: true })" />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import CrudTab from '~/components/admin/CrudTab.vue'
import MemberPayments from '~/components/admin/MemberPayments.vue'
import { Button } from '~/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '~/components/ui/dialog'

definePageMeta({ middleware: 'auth' })

const { formatDate } = useFormatters()
const vehicleTypes = ref([])
const payments = ref(null)

// is_active alone hides expired members, who the entry gate rejects.
function memberStatus(isActive, row) {
  if (!isActive) return { variant: 'secondary', label: 'Nonaktif' }
  if (row.valid_until && new Date(`${row.valid_until}T23:59:59`) < new Date()) {
    return { variant: 'destructive', label: 'Kedaluwarsa' }
  }
  return { variant: 'success', label: 'Aktif' }
}

const memberColumns = [
  { prop: 'name', label: 'Nama', sortable: true },
  { prop: 'card_number', label: 'No. Kartu', width: 150, sortable: true },
  { prop: 'plate_number', label: 'Plat', width: 120 },
  { prop: 'vehicle_type_name', label: 'Jenis', width: 120 },
  { prop: 'is_active', label: 'Status', type: 'enum', width: 120, badge: memberStatus },
  { prop: 'valid_until', label: 'Berlaku Sampai', width: 140, formatter: formatDate },
]
const memberFields = computed(() => [
  { prop: 'name', label: 'Nama', type: 'text', required: true },
  { prop: 'card_number', label: 'Nomor Kartu', type: 'text', required: true },
  { prop: 'phone', label: 'Telepon', type: 'text' },
  { prop: 'email', label: 'Email', type: 'text' },
  { prop: 'address', label: 'Alamat', type: 'textarea' },
  { prop: 'plate_number', label: 'Nomor Plat', type: 'text' },
  {
    prop: 'vehicle_type_id',
    label: 'Jenis Kendaraan',
    type: 'select',
    options: vehicleTypes.value.map((vt) => ({ label: vt.name, value: vt.id })),
  },
  { prop: 'is_active', label: 'Aktif', type: 'boolean', default: true },
  { prop: 'valid_from', label: 'Berlaku Dari', type: 'date' },
  { prop: 'valid_until', label: 'Berlaku Sampai', type: 'date' },
  { prop: 'notes', label: 'Catatan', type: 'textarea' },
])

const memberPage = useCrudPage('/api/members', {
  label: 'Member',
  columns: memberColumns,
  fields: memberFields.value,
})

watch(memberFields, (next) => {
  memberPage.fields.splice(0, memberPage.fields.length, ...next)
})

const { fetchApi } = useApi()

async function download(url, filename) {
  try {
    const blob = await fetchApi(url, { responseType: 'blob' })
    const objectUrl = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = objectUrl
    link.download = filename
    link.click()
    URL.revokeObjectURL(objectUrl)
  } catch (e) {
    toast.error(`Gagal mengunduh: ${e.message}`)
  }
}

const importOpen = ref(false)
const importBusy = ref(false)
const importFile = ref(null)
const importError = ref('')
const preview = ref(null)

function openImport() {
  importFile.value = null
  importError.value = ''
  preview.value = null
  importOpen.value = true
}

async function postImport(dryRun) {
  const body = new FormData()
  body.append('file', importFile.value)
  return fetchApi(`/api/members/excel/import?dry_run=${dryRun}`, { method: 'POST', body })
}

function importMessage(e) {
  const detail = e.data?.detail
  return typeof detail === 'string' ? detail : e.message
}

async function checkImport(event) {
  importFile.value = event.target.files?.[0] ?? null
  preview.value = null
  importError.value = ''
  if (!importFile.value) return
  importBusy.value = true
  try {
    preview.value = await postImport(true)
  } catch (e) {
    importError.value = importMessage(e)
  } finally {
    importBusy.value = false
  }
}

async function runImport() {
  importBusy.value = true
  try {
    const res = await postImport(false)
    importOpen.value = false
    toast.success(`Import selesai: ${res.created} dibuat, ${res.updated} diperbarui`)
    await memberPage.load()
  } catch (e) {
    if (e.data?.detail?.errors) preview.value = e.data.detail
    else importError.value = importMessage(e)
  } finally {
    importBusy.value = false
  }
}

onMounted(async () => {
  await memberPage.load()
  const vtCrud = useCrud('/api/vehicle-types', { label: 'Jenis Kendaraan' })
  try {
    const result = await vtCrud.list()
    vehicleTypes.value = Array.isArray(result) ? result : (result?.items ?? [])
  } catch {
    /* error toasts emitted by useCrud */
  }
})
</script>
