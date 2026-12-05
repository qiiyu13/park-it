<template>
  <section class="rounded-xl border border-warning/50 bg-surface p-4 lg:p-6" aria-labelledby="pos-recovery-title">
    <div role="status">
      <h2 id="pos-recovery-title" class="text-xl font-semibold">{{ recovery.title }}</h2>
      <p class="mt-1 text-sm text-muted-foreground">{{ recovery.description }}</p>
    </div>

    <div class="mt-4 flex flex-wrap gap-2">
      <Button
        v-for="action in actions"
        :key="action.event"
        type="button"
        :variant="action.primary ? 'default' : 'outline'"
        :disabled="isProcessing"
        @click="$emit(action.event)"
      >
        {{ action.label }}
        <kbd v-if="action.shortcut" class="ml-1 rounded border border-current px-1 font-mono text-xs">{{ action.shortcut }}</kbd>
      </Button>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { Button } from '~/components/ui/button'

const props = defineProps({
  paymentState: { type: String, default: 'IDLE' },
  emoneyState: { type: String, default: 'IDLE' },
  waitingSeconds: { type: Number, default: 0 },
  canPayRfid: { type: Boolean, default: false },
  isProcessing: { type: Boolean, default: false },
})

defineEmits(['manual-open', 'vehicle-left', 'pay-cash', 'pay-rfid', 'retry-emoney', 'cancel-correction'])

const cash = { event: 'pay-cash', label: 'Bayar tunai' }
const member = { event: 'pay-rfid', label: 'Gunakan kartu member' }
const retry = { event: 'retry-emoney', label: 'Coba lagi' }
const recovery = computed(() => {
  if (props.emoneyState === 'LOST_CONTACT') {
    return {
      title: 'Kartu terlepas saat pembayaran',
      description: 'Tempelkan kembali kartu yang sama dan tahan di pembaca.',
      actions: [{ ...retry, label: 'Tap kartu yang sama', shortcut: 'F2' }, { event: 'cancel-correction', label: 'Batalkan koreksi' }],
    }
  }
  if (props.paymentState === 'TIMEOUT_ALERT') {
    return {
      title: 'Waktu tunggu pembayaran habis',
      description: `Kendaraan sudah menunggu ${props.waitingSeconds} detik. Pilih tindakan sesuai kondisi di jalur.`,
      actions: [cash, member, { event: 'manual-open', label: 'Buka palang' }, { event: 'vehicle-left', label: 'Kendaraan sudah pergi' }],
    }
  }
  if (props.emoneyState === 'INSUFFICIENT') {
    return { title: 'Saldo tidak cukup', description: 'Pilih metode pembayaran lain atau coba kartu lagi.', actions: [cash, member, retry] }
  }
  if (props.emoneyState === 'WRONG_CARD') {
    return { title: 'Kartu tidak sesuai', description: 'Gunakan kartu yang dipakai saat masuk.', actions: [{ ...retry, label: 'Tap kartu yang benar' }, cash, member] }
  }
  return {
    title: 'Pembayaran e-money gagal',
    description: 'Coba lagi atau pilih metode pembayaran lain.',
    actions: [retry, cash, member],
  }
})

const actions = computed(() => recovery.value.actions
  .filter((action) => action.event !== 'pay-rfid' || props.canPayRfid)
  .map((action, index) => ({ ...action, primary: index === 0 })))
</script>
