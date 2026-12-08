<template>
  <div>
    <PageHeader title="Pengaturan" subtitle="Kelola konfigurasi sistem parkir." />

    <TabStrip v-model="activeTab" :tabs="tabs" />

    <!-- Site Info -->
    <div v-if="activeTab === 'site-info'" class="max-w-xl space-y-4">
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">Site Name</label>
        <Input v-model="siteConfig.name" placeholder="Parking Mall ABC" />
      </div>
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">Address</label>
        <textarea v-model="siteConfig.address" rows="2" class="form-control w-full" />
      </div>
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">City</label>
        <Input v-model="siteConfig.city" />
      </div>
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">Phone</label>
        <Input v-model="siteConfig.phone" />
      </div>
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">Email</label>
        <Input v-model="siteConfig.email" />
      </div>
      <div class="space-y-2">
        <label class="text-sm font-semibold text-foreground">Tax ID (NPWP)</label>
        <Input v-model="siteConfig.tax_id" />
      </div>
      <Button @click="saveSiteConfig">Save</Button>

      <div class="border-t border-border pt-4">
        <h3 class="mb-2 text-sm font-semibold text-foreground">Receipt Preview</h3>
        <div class="rounded-lg border border-border bg-surface p-4 text-center shadow-brutal-sm">
          <div class="text-base font-semibold  text-foreground">{{ siteConfig.name || 'E-Parking' }}</div>
          <div class="text-xs font-medium text-muted-foreground">{{ siteConfig.address }}</div>
          <div class="text-xs font-medium text-muted-foreground">{{ siteConfig.city }} | {{ siteConfig.phone }}</div>
        </div>
      </div>
    </div>

    <!-- General Settings -->
    <div v-if="activeTab === 'general'">
      <div class="overflow-hidden rounded-lg border border-border bg-surface shadow-brutal-sm">
        <div class="grid grid-cols-[200px_1fr_250px_120px] gap-px border-b border-border bg-muted/60 text-[11px] font-semibold text-muted-foreground">
          <div class="px-3 py-2">Key</div>
          <div class="px-3 py-2">Label</div>
          <div class="px-3 py-2">Nilai</div>
          <div class="px-3 py-2">Grup</div>
        </div>
        <div v-for="row in settings" :key="row.key" class="grid grid-cols-[200px_1fr_250px_120px] gap-px border-b border-border last:border-0">
          <div class="px-3 py-2 font-mono text-sm font-medium text-foreground">{{ row.key }}</div>
          <div class="px-3 py-2 text-sm font-medium text-foreground">{{ row.label }}</div>
          <div class="px-3 py-2">
            <input
              v-if="row.value_type === 'bool'"
              type="checkbox"
              class="h-5 w-5 accent-primary"
              :checked="row.value === 'true'"
              @change="onToggleSetting(row, $event.target.checked)"
            >
            <input v-else v-model="row.value" class="form-control w-full" @blur="saveSetting(row)" >
            <p v-if="row.description" class="mt-1 text-[11px] text-muted-foreground">{{ row.description }}</p>
          </div>
          <div class="px-3 py-2">
            <span class="rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground">{{ row.group }}</span>
          </div>
        </div>
      </div>
    </div>

    <!-- Vehicle Types -->
    <div v-if="activeTab === 'vehicle-types'">
      <DataTable :data="vehicleTypes" :columns="vehicleTypeColumns" :loading="loadingVehicleTypes" @add="openVehicleTypeModal()" @edit="openVehicleTypeModal" @delete="confirmDeleteVehicleType" />
    </div>

    <!-- Shifts -->
    <div v-if="activeTab === 'shifts'">
      <DataTable :data="shifts" :columns="shiftColumns" :loading="loadingShifts" @add="openShiftModal()" @edit="openShiftModal" @delete="confirmDeleteShift" />
    </div>

    <!-- Areas -->
    <div v-if="activeTab === 'areas'">
      <DataTable :data="areas" :columns="areaColumns" :loading="loadingAreas" @add="openAreaModal()" @edit="openAreaModal" @delete="confirmDeleteArea" />
    </div>

    <!-- Gates Lane Config -->
    <div v-if="activeTab === 'gates'" class="space-y-4">
      <div class="flex items-center justify-between">
        <p class="text-sm font-medium text-muted-foreground">Konfigurasi jenis lajur untuk setiap gate keluar (POS).</p>
      </div>
      <div class="overflow-hidden rounded-lg border border-border bg-surface shadow-brutal-sm">
        <table class="w-full text-sm">
          <thead class="bg-muted/60 text-muted-foreground">
            <tr>
              <th class="px-3 py-2 text-left text-[11px] font-semibold tracking-wider">Nama</th>
              <th class="px-3 py-2 text-left text-[11px] font-semibold tracking-wider w-24">Kode</th>
              <th class="px-3 py-2 text-left text-[11px] font-semibold tracking-wider w-32">Jenis Lajur</th>
              <th class="px-3 py-2 text-left text-[11px] font-semibold tracking-wider">Kendaraan Default</th>
              <th class="px-3 py-2 w-20" />
            </tr>
          </thead>
          <tbody>
            <tr v-if="loadingGates" class="border-t border-border">
              <td colspan="5" class="px-3 py-4 text-center text-muted-foreground text-xs font-medium">Memuat...</td>
            </tr>
            <tr v-else-if="gateOutList.length === 0" class="border-t border-border">
              <td colspan="5" class="px-3 py-4 text-center text-muted-foreground text-xs font-medium">Tidak ada gate keluar</td>
            </tr>
            <tr v-for="gate in gateOutList" :key="gate.id" class="border-t border-border hover:bg-surface-hover">
              <td class="px-3 py-2 font-semibold text-foreground">{{ gate.name }}</td>
              <td class="px-3 py-2 font-mono text-xs text-muted-foreground">{{ gate.code }}</td>
              <td class="px-3 py-2">
                <Badge :variant="gate.hardware_config?.lane_type === 'SINGLE' ? 'secondary' : 'warning'">
                  {{ gate.hardware_config?.lane_type === 'SINGLE' ? 'Single' : 'Campuran' }}
                </Badge>
              </td>
              <td class="px-3 py-2 font-medium text-muted-foreground">
                {{ getVehicleTypeName(gate.hardware_config?.default_vehicle_type_id) || '—' }}
              </td>
              <td class="px-3 py-2 text-right">
                <Button variant="outline" size="sm" @click="openGateLaneModal(gate)">Edit</Button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- Gate Lane Config Modal -->
      <Dialog :open="gateLaneModalVisible" @update:open="(v) => { if (!v) gateLaneModalVisible = false }">
        <DialogContent class="max-w-sm">
          <DialogHeader>
            <DialogTitle>Konfigurasi Lajur — {{ editingGate?.name }}</DialogTitle>
          </DialogHeader>

          <div class="space-y-2">
            <label class="text-sm font-semibold text-foreground">Jenis Lajur</label>
            <div class="flex gap-3">
              <label v-for="opt in laneTypeOptions" :key="opt.value" class="flex items-center gap-2 cursor-pointer">
                <input v-model="gateLaneForm.lane_type" type="radio" :value="opt.value" class="accent-primary" >
                <span class="text-sm font-medium text-foreground">{{ opt.label }}</span>
              </label>
            </div>
            <p class="text-xs font-medium text-muted-foreground">
              <span v-if="gateLaneForm.lane_type === 'SINGLE'">Tipe kendaraan otomatis — operator tidak perlu memilih.</span>
              <span v-else>Campuran — operator harus memilih tipe sebelum bayar.</span>
            </p>
          </div>

          <div v-if="gateLaneForm.lane_type === 'SINGLE'" class="space-y-2">
            <label class="text-sm font-semibold text-foreground">Jenis Kendaraan Default</label>
            <select v-model.number="gateLaneForm.default_vehicle_type_id" class="form-control w-full">
              <option :value="null">— Pilih jenis —</option>
              <option v-for="vt in vehicleTypes" :key="vt.id" :value="vt.id">{{ vt.name }} ({{ vt.code }})</option>
            </select>
          </div>

          <DialogFooter>
            <Button variant="outline" @click="gateLaneModalVisible = false">Batal</Button>
            <Button :disabled="submitting" @click="saveGateLaneConfig">
              {{ submitting ? 'Menyimpan...' : 'Simpan' }}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>

    <!-- Modals -->
    <CrudModal v-model="vehicleTypeModalVisible" :title="vehicleTypeEditing ? 'Edit Jenis Kendaraan' : 'Tambah Jenis Kendaraan'" :fields="vehicleTypeFields" :initial-data="vehicleTypeForm" :submitting="submitting" @submit="saveVehicleType" />
    <CrudModal v-model="shiftModalVisible" :title="shiftEditing ? 'Edit Shift' : 'Tambah Shift'" :fields="shiftFields" :initial-data="shiftForm" :submitting="submitting" @submit="saveShift" />
    <CrudModal v-model="areaModalVisible" :title="areaEditing ? 'Edit Area Parkir' : 'Tambah Area Parkir'" :fields="areaFields" :initial-data="areaForm" :submitting="submitting" @submit="saveArea" />
    <ConfirmDialog v-model="deleteDialogVisible" :title="`Hapus ${deleteTargetName}`" :message="`Apakah Anda yakin ingin menghapus ${deleteTargetName}?`" :loading="submitting" @confirm="executeDelete" />
  </div>
</template>

<script setup>
import { toast } from 'vue-sonner'
import { Badge } from '~/components/ui/badge'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '~/components/ui/dialog'

definePageMeta({ middleware: 'auth' })

const { fetchApi } = useApi()
const { formatCurrency } = useFormatters()
const vtCrud = useCrud('/api/vehicle-types', { label: 'Jenis Kendaraan' })
const shiftCrud = useCrud('/api/shifts', { label: 'Shift' })
const areaCrud = useCrud('/api/areas', { label: 'Area Parkir' })

const tabs = [
  { key: 'site-info', label: 'Site Info' },
  { key: 'general', label: 'Umum' },
  { key: 'vehicle-types', label: 'Jenis Kendaraan' },
  { key: 'shifts', label: 'Shift' },
  { key: 'areas', label: 'Area Parkir' },
  { key: 'gates', label: 'Konfigurasi Gate' },
]

const activeTab = ref('general')
const submitting = ref(false)

const siteConfig = ref({ name: '', address: '', city: '', phone: '', email: '', tax_id: '' })
const settings = ref([])

const vehicleTypes = ref([])
const loadingVehicleTypes = ref(false)
const vehicleTypeModalVisible = ref(false)
const vehicleTypeEditing = ref(false)
const vehicleTypeForm = ref({})
const TARIFF_MODES = [
  { label: 'Flat', value: 'flat' },
  { label: 'Progresif', value: 'progressive' },
]
// Legacy "hourly" rows are migrated to progressive; label them the same.
const TARIFF_MODE_LABEL = { flat: 'Flat', progressive: 'Progresif', hourly: 'Progresif' }
const isProgressive = (f) => f.tariff_mode !== 'flat'
const vehicleTypeColumns = [
  { prop: 'name', label: 'Nama', sortable: true },
  { prop: 'code', label: 'Kode', width: 100, sortable: true },
  { prop: 'tariff_mode', label: 'Mode Tarif', width: 110, formatter: (v) => TARIFF_MODE_LABEL[v] || v },
  { prop: 'grace_period_minutes', label: 'Gratis (menit)', width: 110 },
  {
    prop: 'base_tariff', label: 'Tarif', width: 150,
    formatter: (v, row) => row.tariff_mode === 'flat'
      ? formatCurrency(v)
      : `${formatCurrency(v)} / ${row.first_block_hours || 1} jam`,
  },
  {
    prop: 'hourly_rate', label: 'Berikutnya', width: 150,
    formatter: (v, row) => row.tariff_mode === 'flat' ? '-' : `+${formatCurrency(v)} / ${row.step_hours || 1} jam`,
  },
  { prop: 'max_daily_cap', label: 'Maks 24 jam', width: 120, formatter: (v, row) => row.tariff_mode === 'flat' || !v ? '-' : formatCurrency(v) },
  { prop: 'lost_ticket_penalty', label: 'Denda Hilang', width: 120, formatter: (v) => v ? formatCurrency(v) : '-' },
  { prop: 'member_monthly_fee', label: 'Iuran Member', width: 120, formatter: (v) => v ? formatCurrency(v) : '-' },
]
// Mode and free minutes first (Romi, 2026-12-03); flat only needs one price,
// the per-hour, daily max and overnight fields belong to progresif.
const vehicleTypeFields = [
  { prop: 'name', label: 'Nama', type: 'text', required: true },
  { prop: 'code', label: 'Kode', type: 'text', required: true },
  { prop: 'tariff_mode', label: 'Mode Tarif', type: 'select', options: TARIFF_MODES, required: true, default: 'flat' },
  { prop: 'grace_period_minutes', label: 'Gratis menit pertama (0 = bayar dari awal)', type: 'number', default: 15 },
  { prop: 'base_tariff', label: (f) => isProgressive(f) ? 'Tarif awal (IDR)' : 'Tarif (IDR)', type: 'number', required: true, default: 0 },
  { prop: 'first_block_hours', label: 'Tarif awal berlaku sampai (jam)', type: 'number', default: 1, showIf: isProgressive },
  { prop: 'hourly_rate', label: 'Tarif berikutnya (IDR)', type: 'number', default: 0, showIf: isProgressive },
  { prop: 'step_hours', label: 'Tarif berikutnya dihitung per (jam)', type: 'number', default: 1, showIf: isProgressive },
  { prop: 'max_daily_cap', label: 'Maksimal per 24 jam (IDR, 0 = tanpa batas)', type: 'number', default: 0, showIf: isProgressive },
  {
    prop: 'overnight_mode', label: 'Tarif inap', type: 'select', default: 'none', showIf: isProgressive,
    options: [
      { label: 'Tidak ada', value: 'none' },
      { label: 'Tiap lewat tengah malam', value: 'midnight' },
      { label: 'Tiap 24 jam', value: '24h' },
    ],
  },
  { prop: 'overnight_tariff', label: 'Tarif inap (IDR)', type: 'number', default: 0, showIf: (f) => isProgressive(f) && f.overnight_mode && f.overnight_mode !== 'none' },
  { prop: 'lost_ticket_penalty', label: 'Denda Tiket Hilang (IDR)', type: 'number', default: 0 },
  { prop: 'member_monthly_fee', label: 'Iuran member per bulan (IDR)', type: 'number', default: 0 },
]

const shifts = ref([])
const loadingShifts = ref(false)
const shiftModalVisible = ref(false)
const shiftEditing = ref(false)
const shiftForm = ref({})
const shiftColumns = [
  { prop: 'name', label: 'Nama', sortable: true },
  { prop: 'code', label: 'Kode', width: 120, sortable: true },
  { prop: 'start_time', label: 'Mulai', width: 120 },
  { prop: 'end_time', label: 'Selesai', width: 120 },
  { prop: 'is_active', label: 'Aktif', type: 'boolean', width: 80 },
]
const shiftFields = [
  { prop: 'name', label: 'Nama', type: 'text', required: true },
  { prop: 'code', label: 'Kode', type: 'text', required: true },
  { prop: 'start_time', label: 'Waktu Mulai', type: 'time', required: true },
  { prop: 'end_time', label: 'Waktu Selesai', type: 'time', required: true },
  // On by default: a new shift that silently saved inactive left the site on "Tanpa shift".
  { prop: 'is_active', label: 'Aktif', type: 'boolean', default: true },
  { prop: 'description', label: 'Keterangan', type: 'textarea' },
]

const areas = ref([])
const loadingAreas = ref(false)
const areaModalVisible = ref(false)
const areaEditing = ref(false)
const areaForm = ref({})
const areaColumns = [
  { prop: 'name', label: 'Nama', sortable: true },
  { prop: 'code', label: 'Kode', width: 120, sortable: true },
  { prop: 'capacity', label: 'Kapasitas', width: 120, sortable: true },
  { prop: 'current', label: 'Terisi', width: 100, sortable: true },
  { prop: 'description', label: 'Keterangan' },
]
const areaFields = [
  { prop: 'name', label: 'Nama', type: 'text', required: true },
  { prop: 'code', label: 'Kode', type: 'text', required: true },
  { prop: 'capacity', label: 'Kapasitas', type: 'number', required: true },
  { prop: 'current', label: 'Terisi', type: 'number' },
  { prop: 'description', label: 'Keterangan', type: 'textarea' },
]

const deleteDialogVisible = ref(false)
const deleteTargetName = ref('')
const deleteAction = ref(null)

const gateOutList = ref([])
const loadingGates = ref(false)
const gateLaneModalVisible = ref(false)
const editingGate = ref(null)
const gateLaneForm = ref({ lane_type: 'MIXED', default_vehicle_type_id: null })
const laneTypeOptions = [
  { value: 'MIXED', label: 'Campuran' },
  { value: 'SINGLE', label: 'Single' },
]

function getVehicleTypeName(id) {
  if (!id) return null
  return vehicleTypes.value.find((v) => v.id === id)?.name || null
}

function openGateLaneModal(gate) {
  editingGate.value = gate
  gateLaneForm.value = {
    lane_type: gate.hardware_config?.lane_type || 'MIXED',
    default_vehicle_type_id: gate.hardware_config?.default_vehicle_type_id || null,
  }
  gateLaneModalVisible.value = true
}

async function saveGateLaneConfig() {
  submitting.value = true
  try {
    await fetchApi(`/api/gates/${editingGate.value.id}/lane-config`, {
      method: 'PATCH',
      body: JSON.stringify(gateLaneForm.value),
    })
    gateLaneModalVisible.value = false
    await loadGates()
    toast.success('Konfigurasi lajur tersimpan')
  } catch (e) {
    toast.error(`Gagal menyimpan konfigurasi lajur: ${e.message}`)
  } finally {
    submitting.value = false
  }
}

async function loadGates() {
  loadingGates.value = true
  try {
    gateOutList.value = await fetchApi('/api/gates?direction=OUT&is_active=true')
  } catch (e) {
    console.error(e)
  } finally {
    loadingGates.value = false
  }
}

onMounted(() => { loadSiteConfig(); loadSettings(); loadVehicleTypes(); loadShifts(); loadAreas(); loadGates() })

async function loadSiteConfig() { try { const res = await fetchApi('/api/site-config'); siteConfig.value = res?.data ?? res } catch { /* ok */ } }
async function saveSiteConfig() {
  try {
    await fetchApi('/api/site-config', { method: 'PUT', body: JSON.stringify(siteConfig.value) })
    toast.success('Info site tersimpan')
  } catch (e) {
    toast.error(`Gagal menyimpan info site: ${e.message}`)
  }
}
// Snapshot of last-saved values so an invalid edit or failed save can revert.
const _settingOriginals = {}
async function loadSettings() {
  try {
    settings.value = await fetchApi('/api/settings')
    for (const row of settings.value) _settingOriginals[row.key] = row.value
  } catch (e) { console.error(e) }
}
async function onToggleSetting(row, checked) {
  row.value = checked ? 'true' : 'false'
  await saveSetting(row)
}
async function saveSetting(row) {
  const original = _settingOriginals[row.key]
  // No change — skip the round-trip.
  if (row.value === original) return
  // If the setting was previously numeric, the new value must be a
  // non-negative number. Reject silently-bad input before it reaches the API.
  const wasNumeric = original !== '' && original != null && !Number.isNaN(Number(original))
  if (wasNumeric) {
    const n = Number(row.value)
    if (Number.isNaN(n) || n < 0) {
      toast.error(`Nilai "${row.label || row.key}" harus angka ≥ 0`)
      row.value = original
      return
    }
  }
  try {
    await fetchApi(`/api/settings/${row.key}`, { method: 'PATCH', body: JSON.stringify({ value: row.value }) })
    _settingOriginals[row.key] = row.value
    toast.success(`"${row.label || row.key}" tersimpan`)
  } catch (e) {
    console.error(e)
    toast.error(`Gagal menyimpan "${row.label || row.key}"`)
    row.value = original
  }
}

async function loadVehicleTypes() { loadingVehicleTypes.value = true; try { vehicleTypes.value = await vtCrud.list() } catch (e) { console.error(e) } finally { loadingVehicleTypes.value = false } }
function openVehicleTypeModal(row = null) { vehicleTypeEditing.value = !!row; vehicleTypeForm.value = row ? { ...row } : {}; vehicleTypeModalVisible.value = true }
async function saveVehicleType(data) { submitting.value = true; try { if (vehicleTypeEditing.value) await vtCrud.update(data.id, data); else await vtCrud.create(data); vehicleTypeModalVisible.value = false; await loadVehicleTypes() } catch (e) { console.error(e) } finally { submitting.value = false } }
function confirmDeleteVehicleType(row) { deleteTargetName.value = row.name; deleteAction.value = () => deleteVehicleType(row.id); deleteDialogVisible.value = true }
async function deleteVehicleType(id) { submitting.value = true; try { await vtCrud.remove(id); deleteDialogVisible.value = false; await loadVehicleTypes() } catch (e) { console.error(e) } finally { submitting.value = false } }

async function loadShifts() { loadingShifts.value = true; try { shifts.value = await shiftCrud.list() } catch (e) { console.error(e) } finally { loadingShifts.value = false } }
function openShiftModal(row = null) { shiftEditing.value = !!row; shiftForm.value = row ? { ...row } : {}; shiftModalVisible.value = true }
async function saveShift(data) { submitting.value = true; try { if (shiftEditing.value) await shiftCrud.update(data.id, data); else await shiftCrud.create(data); shiftModalVisible.value = false; await loadShifts() } catch (e) { console.error(e) } finally { submitting.value = false } }
function confirmDeleteShift(row) { deleteTargetName.value = row.name; deleteAction.value = () => deleteShift(row.id); deleteDialogVisible.value = true }
async function deleteShift(id) { submitting.value = true; try { await shiftCrud.remove(id); deleteDialogVisible.value = false; await loadShifts() } catch (e) { console.error(e) } finally { submitting.value = false } }

async function loadAreas() { loadingAreas.value = true; try { areas.value = await areaCrud.list() } catch (e) { console.error(e) } finally { loadingAreas.value = false } }
function openAreaModal(row = null) { areaEditing.value = !!row; areaForm.value = row ? { ...row } : {}; areaModalVisible.value = true }
async function saveArea(data) { submitting.value = true; try { if (areaEditing.value) await areaCrud.update(data.id, data); else await areaCrud.create(data); areaModalVisible.value = false; await loadAreas() } catch (e) { console.error(e) } finally { submitting.value = false } }
function confirmDeleteArea(row) { deleteTargetName.value = row.name; deleteAction.value = () => deleteArea(row.id); deleteDialogVisible.value = true }
async function deleteArea(id) { submitting.value = true; try { await areaCrud.remove(id); deleteDialogVisible.value = false; await loadAreas() } catch (e) { console.error(e) } finally { submitting.value = false } }

function executeDelete() { if (deleteAction.value) deleteAction.value() }
</script>
