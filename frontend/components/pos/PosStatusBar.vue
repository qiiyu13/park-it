<template>
  <div class="flex items-center justify-between w-full">
    <div class="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      <span class="text-sidebar-muted">Perangkat</span>
      <span v-if="healthyDevices.length" class="flex items-center gap-2 text-sidebar-muted">
        <span class="size-2 rounded-full bg-success" aria-hidden="true" />
        {{ healthyDevices.map((item) => item.label).join(' · ') }} siap
      </span>
      <span
        v-for="item in deviceIssues"
        :key="item.label"
        class="font-semibold text-sidebar-foreground"
        role="status"
      >
        {{ item.label }} {{ item.warn ? 'perlu diperiksa' : 'tidak siap' }}
      </span>
      <span
        v-for="code in downEntryGates"
        :key="code"
        class="font-semibold text-sidebar-foreground"
        role="status"
      >
        {{ code }} putus · Periksa pengendali
      </span>
    </div>

    <!-- Right: Clock -->
    <div class="ml-4 flex shrink-0 items-center gap-2">
      <ThemeToggle class="text-sidebar-muted hover:bg-white/10 hover:text-sidebar-foreground" />
      <div class="font-mono text-lg font-medium tabular-nums text-sidebar-foreground">{{ clock }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'

const props = defineProps({
  boothConnected: { type: Boolean, default: false },
  emoneyEnabled: { type: Boolean, default: true },
  hardwareStatus: { type: Object, default: () => ({}) },
  downEntryGates: { type: Array, default: () => [] },
})

const clock = ref('')
let clockTimer = null

const indicators = computed(() => [
  {
    label: 'Pos',
    ok: props.boothConnected,
    warn: false,
  },
  {
    label: 'Pembaca kartu',
    ok: props.hardwareStatus?.rfid?.status === 'connected',
    warn: false,
  },
  {
    label: 'E-money',
    ok: props.hardwareStatus?.emoney?.status === 'ready',
    warn: props.hardwareStatus?.emoney?.status === 'stale',
  },
  {
    label: 'Printer struk',
    ok: props.hardwareStatus?.printer?.status === 'online',
    warn: props.hardwareStatus?.printer?.status === 'stale',
  },
].filter((item) => item.label !== 'E-money' || props.emoneyEnabled))
const healthyDevices = computed(() => indicators.value.filter((item) => item.ok))
const deviceIssues = computed(() => indicators.value.filter((item) => !item.ok))

function updateClock() {
  clock.value = new Date().toLocaleTimeString('id-ID', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

onMounted(() => {
  updateClock()
  clockTimer = setInterval(updateClock, 1000)
})

onUnmounted(() => {
  if (clockTimer) clearInterval(clockTimer)
})
</script>
