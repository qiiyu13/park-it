<template>
  <button
    type="button"
    class="flex min-h-14 w-full items-center justify-between gap-3 rounded-lg border px-4 text-base font-semibold hover:enabled:brightness-95 disabled:cursor-not-allowed disabled:opacity-50"
    :class="icon === 'cash' ? 'border-transparent bg-primary text-primary-foreground' : 'border-border bg-surface text-foreground'"
    :disabled="disabled || processing"
    @click="$emit('click')"
  >
    <span class="flex items-center gap-3">
      <component :is="iconComponent" class="size-5 shrink-0" aria-hidden="true" />
      {{ label }}
    </span>
    <span v-if="processing" class="text-xs">Memproses…</span>
    <kbd v-else class="rounded-md border border-current px-2 py-1 font-mono text-xs">{{ shortcut }}</kbd>
  </button>
</template>

<script setup>
import { computed } from 'vue'
import { Banknote, CreditCard, Smartphone } from 'lucide-vue-next'

const props = defineProps({
  icon: { type: String, required: true },
  label: { type: String, required: true },
  shortcut: { type: String, required: true },
  disabled: { type: Boolean, default: false },
  processing: { type: Boolean, default: false },
})

defineEmits(['click'])
const icons = { cash: Banknote, emoney: Smartphone, rfid: CreditCard }
const iconComponent = computed(() => icons[props.icon])
</script>
