<template>
  <section class="rounded-xl border border-success/40 bg-surface p-4 lg:p-6" aria-labelledby="pos-change-label">
    <h2 id="pos-change-label" class="text-sm font-medium text-muted-foreground">Kembalian</h2>
    <p class="mt-1 font-mono text-4xl font-semibold tabular-nums">{{ formatCurrency(changeAmount) }}</p>
    <button
      type="button"
      class="mt-4 flex min-h-14 w-full items-center justify-between gap-4 rounded-lg bg-success px-4 text-lg font-semibold text-on-solid hover:brightness-95"
      @click="$emit('open-gate')"
    >
      Buka palang
      <kbd class="rounded-md border border-current px-2 py-1 font-mono text-sm">Space</kbd>
    </button>
    <!-- Close-of-day SOP: scanning tickets collected during "los palang" (car already gone). -->
    <button
      type="button"
      class="mt-2 w-full rounded-lg border border-border px-4 py-2 text-sm font-medium text-muted-foreground hover:bg-surface hover:text-foreground"
      @click="$emit('finish-no-open')"
    >
      Lunas tanpa buka palang (kendaraan sudah keluar)
    </button>
  </section>
</template>

<script setup>
import { useFormatters } from '~/composables/useFormatters'

defineProps({ changeAmount: { type: Number, default: 0 } })
defineEmits(['open-gate', 'finish-no-open'])
const { formatCurrency } = useFormatters()
</script>
