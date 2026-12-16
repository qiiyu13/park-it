<template>
  <section class="min-h-0 min-w-0 overflow-y-auto" aria-labelledby="pos-idle-heading">
    <header class="mb-4">
      <h1 id="pos-idle-heading" class="text-lg font-semibold">Menunggu kendaraan</h1>
      <p v-if="vehicleTypeName" class="text-sm text-muted-foreground">Jalur {{ vehicleTypeName }}</p>
    </header>

    <slot name="actions" />
    <div v-if="!$slots.actions" class="rounded-xl border border-border bg-surface p-4 lg:p-6">
      <form aria-labelledby="pos-ticket-label" @submit.prevent="onBarcodeSubmit">
        <label id="pos-ticket-label" for="pos-ticket-input" class="block text-2xl font-semibold">Pindai tiket</label>
        <p id="pos-scan-help" class="mt-1 text-sm text-muted-foreground">Pindai tiket atau kartu member. Jika mengetik nomor, tekan Enter.</p>
        <Input
          id="pos-ticket-input"
          ref="barcodeInput"
          v-model="barcodeValue"
          data-barcode-input
          autocomplete="off"
          aria-describedby="pos-scan-help"
          placeholder="Nomor tiket / kartu"
          class="mt-4 h-14 border-border bg-background font-mono text-lg focus-visible:ring-2 focus-visible:ring-primary"
        />
        <button
          type="button"
          class="mt-2 rounded-md border border-border px-3 py-1.5 text-sm font-medium text-muted-foreground hover:bg-surface hover:text-foreground"
          title="Kosongkan isian sebelum Enter (tidak mengubah data, tidak membuka palang)"
          @click="resetInput"
        >
          Reset
        </button>
      </form>

      <form v-if="showPlate" aria-labelledby="pos-plate-label" class="mt-6 border-t border-border pt-4" @submit.prevent="onPlateSubmit">
        <label id="pos-plate-label" for="pos-plate-input" class="text-sm font-semibold">Nomor plat</label>
        <Input
          id="pos-plate-input"
          ref="plateInput"
          v-model="plateValue"
          data-plate-input
          autocomplete="off"
          :placeholder="platePlaceholder"
          class="mt-2 h-11 w-full max-w-sm border-border bg-background font-mono uppercase focus-visible:ring-2 focus-visible:ring-primary"
          @input="onPlateInput"
        />
      </form>
    </div>

    <div v-if="!$slots.actions" class="mt-3 flex flex-wrap items-center gap-2">
      <button type="button" class="rounded-md px-3 py-2 text-sm font-semibold hover:bg-surface" @click="$emit('lost-ticket')">
        Tiket hilang
      </button>
      <!-- Close-of-day SOP: scan tickets collected during "los palang" without opening the barrier. -->
      <button
        type="button"
        class="rounded-md border px-3 py-2 text-sm font-medium"
        :class="noOpenMode ? 'border-warning bg-warning/15 text-foreground' : 'border-border text-muted-foreground hover:bg-surface'"
        :aria-pressed="noOpenMode"
        @click="$emit('toggle-no-open')"
      >
        Mode setor karcis: {{ noOpenMode ? 'AKTIF' : 'mati' }}
      </button>
    </div>
    <p v-if="noOpenMode" role="status" class="mt-2 rounded-md border border-warning bg-warning/15 px-3 py-2 text-sm font-semibold">
      Mode setor karcis aktif: pembayaran dicatat, palang TIDAK dibuka. Matikan setelah selesai.
    </p>

    <dl class="mt-4 grid grid-cols-2 gap-4 border-t border-border px-3 pt-4">
      <div>
        <dt class="text-xs text-muted-foreground">Transaksi shift</dt>
        <dd class="font-mono text-lg font-semibold tabular-nums">{{ transactionCount }}</dd>
      </div>
      <div>
        <dt class="text-xs text-muted-foreground">Tunai tercatat</dt>
        <dd class="font-mono text-lg font-semibold tabular-nums">{{ formatCurrency(cashCollected) }}</dd>
      </div>
    </dl>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Input } from '~/components/ui/input'
import { useFormatters } from '~/composables/useFormatters'

const props = defineProps({
  transactionCount: { type: Number, default: 0 },
  cashCollected: { type: Number, default: 0 },
  showPlate: { type: Boolean, default: true },
  platePrefix: { type: String, default: '' },
  vehicleTypeName: { type: String, default: '' },
  noOpenMode: { type: Boolean, default: false },
})

const emit = defineEmits(['barcode-lookup', 'plate-entered', 'lost-ticket', 'toggle-no-open'])
const { formatCurrency } = useFormatters()
const barcodeInput = ref(null)
const barcodeValue = ref('')
const plateValue = ref('')
const platePlaceholder = computed(() => props.platePrefix ? `${props.platePrefix} 1234 XX` : 'H 1234 XX')

watch([() => props.platePrefix, () => props.showPlate], () => {
  plateValue.value = props.platePrefix ? `${props.platePrefix} ` : ''
}, { immediate: true })

function onBarcodeSubmit() {
  const ticket = barcodeValue.value.trim().toUpperCase()
  if (!ticket) return
  emit('barcode-lookup', ticket)
  barcodeValue.value = ''
}

// Clears what was typed/scanned before Enter only: no API call, no barrier.
function resetInput() {
  barcodeValue.value = ''
  plateValue.value = props.platePrefix ? `${props.platePrefix} ` : ''
  emit('plate-entered', '')
  focusBarcode()
}

function onPlateInput(event) {
  const plate = event.target.value.trim().toUpperCase()
  emit('plate-entered', plate === props.platePrefix || /^\d{6,}$/.test(plate) ? '' : plate)
}

function onPlateSubmit() {
  const plate = plateValue.value.trim().toUpperCase()
  if (/^\d{6,}$/.test(plate)) {
    emit('barcode-lookup', plate)
    plateValue.value = ''
  }
  focusBarcode()
}

function focusBarcode() {
  nextTick(() => {
    if (!document.querySelector('dialog[open]')) {
      barcodeInput.value?.$el?.focus()
    }
  })
}

onMounted(focusBarcode)
</script>
