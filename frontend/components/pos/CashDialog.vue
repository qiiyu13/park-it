<template>
  <PosDialog :open="open" aria-labelledby="pos-cash-title" class="max-w-3xl" @close="close" @keydown="onKey">
    <form v-if="open" @submit.prevent="onConfirm">
      <h2 id="pos-cash-title" class="mb-5 text-2xl font-semibold">Bayar tunai</h2>
      <!-- Three tiles: Tagihan / Diterima / Kembali -->
      <div class="grid grid-cols-3 gap-4 mb-6">
        <div class="rounded-lg border border-border bg-background p-4">
          <div class="text-xs font-semibold text-muted-foreground mb-1">Tagihan</div>
          <div class="text-2xl font-semibold tabular-nums text-foreground">{{ formatRp(tariff) }}</div>
        </div>
        <div class="rounded-lg border border-primary/40 bg-primary/15 p-4">
          <label for="pos-cash-amount" class="mb-1 block text-xs font-semibold">Diterima</label>
          <input
            id="pos-cash-amount"
            autofocus
            v-model.number="paidAmount"
            type="number"
            min="0"
            required
            class="w-full rounded-sm bg-transparent text-2xl font-semibold tabular-nums text-foreground"
            placeholder="0"
          >
          <div class="text-xs font-medium text-foreground/70 mt-1">Ketik nominal, lalu tekan Enter</div>
        </div>
        <div class="rounded-lg border border-border bg-background p-4" :class="{ 'opacity-50': paidAmount < tariff }">
          <div class="text-xs font-semibold text-muted-foreground mb-1">Kembalian</div>
          <div class="text-2xl font-semibold tabular-nums text-foreground">{{ formatRp(Math.max(0, paidAmount - tariff)) }}</div>
        </div>
      </div>

      <!-- Denomination shortcuts -->
      <div class="text-xs font-semibold text-muted-foreground mb-2">Pecahan uang</div>
      <div class="mb-2 grid grid-cols-4 gap-2 sm:grid-cols-7">
        <button
          v-for="(denom, idx) in denominations"
          :key="denom"
          type="button"
          :aria-pressed="paidAmount === denom"
          class="rounded-md border border-border bg-background px-2 py-3 text-center transition-colors duration-150 hover:bg-surface-hover"
          :class="{ 'border-primary bg-primary/15': paidAmount === denom }"
          @click="setDenom(denom)"
        >
          <div class="text-xl font-semibold leading-none text-foreground">{{ shortLabel(denom) }}</div>
          <div class="text-xs font-medium text-muted-foreground"><kbd class="pos-key">{{ idx + 1 }}</kbd></div>
        </button>
      </div>

      <p class="mb-4 text-xs text-muted-foreground">Di luar kolom nominal, tekan 1–7 untuk memilih pecahan.</p>

      <!-- Footer hint + actions -->
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="text-xs font-medium text-muted-foreground max-w-md">
          <div v-if="paidAmount < tariff" role="status">Uang diterima kurang {{ formatRp(tariff - paidAmount) }}.</div>
          <div v-else>{{ cashAutoOpen ? 'Palang dibuka setelah pembayaran diterima.' : 'Setelah pembayaran, tekan Space untuk buka palang.' }}</div>
        </div>
        <div class="flex gap-2">
          <button type="button" class="pos-btn" @click="close">
            <kbd class="pos-key">Esc</kbd> Batal
          </button>
          <button type="submit" class="pos-btn is-go" :disabled="paidAmount === '' || paidAmount < tariff">
            <kbd class="pos-key">Enter</kbd> Terima pembayaran
          </button>
        </div>
      </div>
    </form>
  </PosDialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import PosDialog from './PosDialog.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  tariff: { type: Number, default: 0 },
  cashAutoOpen: { type: Boolean, default: true },
})
const emit = defineEmits(['update:open', 'confirm'])

const paidAmount = ref(0)

const denominations = [1000, 2000, 5000, 10000, 20000, 50000, 100000]

function formatRp(v) {
  return 'Rp ' + Number(v || 0).toLocaleString('id-ID')
}
function shortLabel(v) {
  if (v >= 1000) return (v / 1000) + 'rb'
  return String(v)
}
function setDenom(v) { paidAmount.value = v }
function close() { emit('update:open', false) }
function onConfirm() {
  if (paidAmount.value === '' || paidAmount.value < props.tariff) return
  emit('confirm', paidAmount.value)
  emit('update:open', false)
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.target.matches("input, select, textarea")) return
  const idx = parseInt(e.key, 10)
  if (idx >= 1 && idx <= denominations.length) {
    paidAmount.value = denominations[idx - 1]
    e.preventDefault()
  }
}

watch(() => props.open, (open) => {
  if (open) paidAmount.value = props.tariff
})
</script>
