<template>
  <PosDialog :open="open" :blocking="saving" aria-labelledby="pos-lost-title" class="max-w-4xl" @close="close" @keydown="onKey">
    <form v-if="open" @submit.prevent="onSubmit">
      <h2 id="pos-lost-title" class="text-2xl font-semibold">Tiket hilang</h2>
      <p class="mt-1 text-sm text-muted-foreground">
        Periksa STNK dan identitas pengemudi, isi sesuai kartu identitas. Tercatat di audit.
      </p>

      <div class="mt-5 grid gap-6 md:grid-cols-2">
        <!-- Vehicle + fare (Compass karcis-hilang screen) -->
        <fieldset class="min-w-0 space-y-2">
          <legend class="mb-3 text-sm font-semibold">Kendaraan</legend>
          <div :class="row">
            <label for="pos-lost-plate" :class="lbl">Nomor plat</label>
            <input :autofocus="!initialPlate.trim()" id="pos-lost-plate" v-model="plate" :class="inp" class="font-mono uppercase" maxlength="20" @input="requote">
          </div>
          <div :class="row">
            <label for="pos-lost-vehicle" :class="lbl">Jenis kendaraan</label>
            <select :autofocus="!!initialPlate.trim()" id="pos-lost-vehicle" v-model="vehicleTypeId" :class="inp" @change="requote">
              <option :value="null" disabled>Pilih jenis…</option>
              <option v-for="vt in vehicleTypes" :key="vt.id" :value="vt.id">{{ vt.name }}</option>
            </select>
          </div>
          <div :class="row">
            <label for="pos-lost-time" :class="lbl">Jam masuk</label>
            <input id="pos-lost-time" v-model="entryLocal" type="datetime-local" :class="inp" :disabled="matched" @change="requote">
          </div>
          <div v-if="gateIns.length > 1" :class="row">
            <label for="pos-lost-gate" :class="lbl">Gerbang masuk</label>
            <select id="pos-lost-gate" v-model="gateInId" :class="inp" :disabled="matched">
              <option :value="null">—</option>
              <option v-for="g in gateIns" :key="g.id" :value="g.id">{{ g.name }}</option>
            </select>
          </div>
          <p v-if="matched" class="text-xs font-medium text-success">
            Plat ini tercatat masih di dalam — jam masuk asli dipakai.
          </p>
        </fieldset>
        <fieldset class="min-w-0 space-y-2 md:col-start-1">
          <legend class="mb-3 text-sm font-semibold">Tarif dan denda</legend>
          <div :class="row">
            <span :class="lbl">Tarif parkir</span>
            <div :class="fare">{{ vehicleTypeId ? rp(quote?.tariff) : '—' }}</div>
          </div>
          <div :class="row">
            <span :class="lbl">Total dengan denda</span>
            <div :class="fare" class="text-xl">{{ vehicleTypeId ? rp(quote?.total) : '—' }}</div>
          </div>
        </fieldset>

        <fieldset class="min-w-0 space-y-2 md:col-start-2 md:row-span-2 md:row-start-1">
          <legend class="mb-3 text-sm font-semibold">Identitas pengemudi</legend>
          <div :class="row">
            <label for="pos-lost-driver" :class="lbl">Nama pengemudi *</label>
            <input id="pos-lost-driver" v-model="form.driver_name" :class="inp" maxlength="100" required>
          </div>
          <div :class="row">
            <label for="pos-lost-id" :class="lbl">Nomor identitas *</label>
            <input id="pos-lost-id" v-model="form.id_number" :class="inp" class="font-mono" maxlength="50" required>
          </div>
          <div :class="row">
            <label for="pos-lost-address" :class="lbl">Alamat</label>
            <input id="pos-lost-address" v-model="form.address" :class="inp" maxlength="200">
          </div>
          <div :class="row">
            <label for="pos-lost-rt" :class="lbl">RT / RW</label>
            <input id="pos-lost-rt" v-model="form.rt_rw" :class="inp" maxlength="20" placeholder="001/003">
          </div>
          <div :class="row">
            <label for="pos-lost-ward" :class="lbl">Kelurahan / desa</label>
            <input id="pos-lost-ward" v-model="form.kelurahan" :class="inp" maxlength="100">
          </div>
          <div :class="row">
            <label for="pos-lost-district" :class="lbl">Kecamatan</label>
            <input id="pos-lost-district" v-model="form.kecamatan" :class="inp" maxlength="100">
          </div>
          <div :class="row">
            <label for="pos-lost-city" :class="lbl">Kabupaten / kota</label>
            <input id="pos-lost-city" v-model="form.city" :class="inp" maxlength="100">
          </div>
          <div :class="row">
            <label for="pos-lost-notes" :class="lbl">Keterangan</label>
            <input id="pos-lost-notes" v-model="form.notes" :class="inp" maxlength="255">
          </div>
        </fieldset>
      </div>

      <p v-if="error" role="alert" class="mt-3 text-sm font-medium text-destructive">{{ error }}</p>

      <div class="mt-6 flex items-center justify-end gap-2">
        <button type="button" class="pos-btn" :disabled="saving" @click="close"><span class="pos-key mr-1 px-1.5 py-0">Esc</span> Batal</button>
        <button type="submit" class="pos-btn is-primary" :disabled="!canSubmit">
          <span class="pos-key mr-1 px-1.5 py-0">Enter</span> {{ saving ? 'Menyimpan…' : 'Lanjut ke Pembayaran' }}
        </button>
      </div>
    </form>
  </PosDialog>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import PosDialog from './PosDialog.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  initialPlate: { type: String, default: '' },
  vehicleTypes: { type: Array, default: () => [] },
  gateIns: { type: Array, default: () => [] },
  defaultVehicleTypeId: { type: Number, default: null },
  gateOutId: { type: Number, default: null },
})
const emit = defineEmits(['update:open', 'created'])

const row = 'grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-center gap-3'
const lbl = 'text-xs font-semibold tracking-wide text-foreground'
const inp = 'h-9 w-full rounded-md border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-primary disabled:opacity-60'
const fare = 'flex h-10 items-center justify-center rounded-md border border-border bg-muted font-mono text-lg font-semibold tabular-nums'

const { fetchApi } = useApi()
const plate = ref('')
const vehicleTypeId = ref(null)
const entryLocal = ref('')
const gateInId = ref(null)
const form = ref({})
const quote = ref(null)
const error = ref('')
const saving = ref(false)

const matched = computed(() => !!quote.value?.matched)
const canSubmit = computed(() =>
  !saving.value && plate.value.trim() && vehicleTypeId.value
  && form.value.driver_name?.trim() && form.value.id_number?.trim(),
)

function rp(v) {
  return v == null ? '—' : `Rp ${Number(v).toLocaleString('id-ID')}`
}
// datetime-local works in the booth PC's local time.
function toLocalInput(iso) {
  const d = new Date(iso)
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}

let quoteTimer = null
function requote() {
  clearTimeout(quoteTimer)
  quoteTimer = setTimeout(loadQuote, 250)
}
async function loadQuote() {
  try {
    const res = await fetchApi('/api/lost-tickets/quote', {
      method: 'POST',
      body: JSON.stringify({
        plate_number: plate.value || null,
        vehicle_type_id: vehicleTypeId.value,
        entry_time: entryLocal.value ? new Date(entryLocal.value).toISOString() : null,
        gate_out_id: props.gateOutId,
      }),
    })
    quote.value = res
    if (res.matched) {
      entryLocal.value = toLocalInput(res.entry_time)
      gateInId.value = res.gate_in_id
    } else if (!entryLocal.value) {
      entryLocal.value = toLocalInput(res.default_entry_time)
    }
    error.value = ''
  } catch (e) {
    error.value = e?.data?.detail || e.message || 'Tarif tidak dapat dihitung'
  }
}

watch(() => props.open, (open) => {
  if (!open) return
  plate.value = (props.initialPlate || '').toUpperCase()
  // Mixed lane has no default: the operator must pick, like Compass.
  vehicleTypeId.value = props.defaultVehicleTypeId || null
  entryLocal.value = ''
  gateInId.value = props.gateIns.length === 1 ? props.gateIns[0].id : null
  form.value = { driver_name: '', id_number: '', address: '', rt_rw: '', kelurahan: '', kecamatan: '', city: '', notes: '' }
  quote.value = null
  error.value = ''
  loadQuote()
}, { immediate: true })

// 1/2/3 pick Motor/Mobil/Box like the POS, but never while typing in a field.
function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.target.matches('input, select, textarea')) return
  const pattern = { 1: /motor/i, 2: /mobil|car/i, 3: /box|bus|truk/i }[e.key]
  const vt = pattern && props.vehicleTypes.find((t) => pattern.test(t.name))
  if (vt) {
    vehicleTypeId.value = vt.id
    requote()
    e.preventDefault()
  }
}
onBeforeUnmount(() => clearTimeout(quoteTimer))

function close() {
  emit('update:open', false)
}

async function onSubmit() {
  if (!canSubmit.value) return
  saving.value = true
  error.value = ''
  try {
    const res = await fetchApi('/api/lost-tickets', {
      method: 'POST',
      body: JSON.stringify({
        ...form.value,
        plate_number: plate.value,
        vehicle_type_id: vehicleTypeId.value,
        entry_time: entryLocal.value ? new Date(entryLocal.value).toISOString() : null,
        gate_in_id: gateInId.value,
        gate_out_id: props.gateOutId,
      }),
    })
    emit('created', { ...res, vehicleTypeId: vehicleTypeId.value, plate: plate.value.toUpperCase() })
    close()
  } catch (e) {
    error.value = e?.data?.detail || e.message || 'Gagal menyimpan karcis hilang'
  } finally {
    saving.value = false
  }
}
</script>
