<template>
  <div class="flex w-full flex-wrap items-center justify-between gap-x-6 gap-y-2">
    <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
      <span v-if="gateName" class="font-semibold">{{ gateName }}</span>
      <span v-if="shiftName" class="text-muted-foreground">{{ shiftName }}</span>
    </div>

    <ul class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs" aria-label="Pintasan POS">
      <li v-for="shortcut in shortcuts" :key="shortcut.key">
        <button
          v-if="shortcut.action"
          type="button"
          class="inline-flex min-h-8 items-center gap-2 rounded-md px-2 font-semibold hover:bg-muted"
          @click="shortcut.action()"
        >
          <kbd class="pos-key">{{ shortcut.key }}</kbd> {{ shortcut.label }}
        </button>
        <span v-else class="inline-flex min-h-8 items-center gap-2 text-muted-foreground">
          <kbd class="pos-key">{{ shortcut.key }}</kbd> {{ shortcut.label }}
        </span>
      </li>
    </ul>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  awaitingGateOpen: { type: Boolean, default: false },
  canPayCash: { type: Boolean, default: false },
  canPayEmoney: { type: Boolean, default: false },
  canPayRfid: { type: Boolean, default: false },
  vehicleShortcut: { type: String, default: '' },
  cashAutoOpen: { type: Boolean, default: true },
  gateName: { type: String, default: '' },
  shiftName: { type: String, default: '' },
  emoneyEnabled: { type: Boolean, default: true },
})
const emit = defineEmits(['manual-open', 'reprint-receipt'])
const shortcuts = computed(() => [
  ...(props.vehicleShortcut ? [{ key: props.vehicleShortcut, label: 'Jenis kendaraan' }] : []),
  ...(props.canPayCash
    ? [props.emoneyEnabled
      ? { key: 'F1', label: 'Tunai' }
      : { key: 'Enter', label: props.cashAutoOpen ? 'Terima & buka' : 'Terima pembayaran' }]
    : []),
  ...(props.emoneyEnabled && props.canPayEmoney ? [{ key: 'F2', label: 'E-money' }] : []),
  ...(props.canPayRfid ? [{ key: 'F3', label: 'Kartu member' }] : []),
  ...(props.awaitingGateOpen
    ? [{ key: 'Space', label: 'Buka palang' }]
    : [{ key: 'F11', label: 'Buka tanpa karcis', action: () => emit('manual-open') }]),
  { key: 'F12', label: 'Cetak ulang struk', action: () => emit('reprint-receipt') },
])
</script>
