<template>
  <button
    :class="[
      'flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-semibold transition-colors duration-150',
      uncovered
        ? 'bg-destructive text-on-solid hover:brightness-95'
        : pendingHandover
          ? 'bg-warning text-on-solid hover:brightness-95'
          : 'bg-surface text-foreground hover:bg-surface-hover',
    ]"
    type="button"
    @click="$emit('click')"
  >
    <UserRound class="size-4 shrink-0" aria-hidden="true" />
    <span class="truncate max-w-[120px]">{{ displayName }}</span>
    <span v-if="!uncovered && !pendingHandover" class="border-l border-border pl-2 text-xs text-muted-foreground">
      {{ actionLabel }}
    </span>
  </button>
</template>

<script setup>
import { computed } from 'vue'
import { UserRound } from 'lucide-vue-next'

const props = defineProps({
  worker: { type: Object, default: null },
  sessionStatus: { type: String, default: null },
  actionLabel: { type: String, default: 'Serah terima' },
})

defineEmits(['click'])

const uncovered = computed(() => !props.worker && !props.sessionStatus)
const pendingHandover = computed(() => props.sessionStatus === 'PENDING_HANDOVER')

const displayName = computed(() => {
  if (uncovered.value) return 'Tidak ada petugas'
  if (pendingHandover.value) return 'Menunggu pengganti...'
  return props.worker?.full_name || props.worker?.username || '—'
})

</script>
