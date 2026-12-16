<template>
  <div class="grid h-full min-h-0 grid-cols-[minmax(0,3fr)_minmax(0,2fr)] gap-4 p-4 lg:gap-6 lg:p-6">
    <PosIdleAmbient
      v-if="!hasTransaction"
      :transaction-count="transactionCount"
      :cash-collected="cashCollected"
      :show-plate="showPlate"
      :plate-prefix="platePrefix"
      :vehicle-type-name="resolvedLaneVehicleTypeName"
      :no-open-mode="noOpenMode"
      @barcode-lookup="(v) => $emit('barcode-lookup', v)"
      @plate-entered="$emit('plate-entered', $event)"
      @lost-ticket="$emit('lost-ticket')"
      @toggle-no-open="$emit('toggle-no-open')"
    >
      <template v-if="$slots.actions" #actions><slot name="actions" /></template>
    </PosIdleAmbient>

    <section v-else class="flex min-h-0 min-w-0 flex-col overflow-y-auto" aria-labelledby="pos-active-heading">
      <header class="mb-4">
        <h1 id="pos-active-heading" class="text-lg font-semibold">Transaksi parkir</h1>
        <p class="text-sm text-muted-foreground" role="status">{{ stageLabel }}</p>
      </header>

      <dl class="grid gap-4 rounded-xl border border-border bg-surface p-4 sm:grid-cols-2 lg:p-6">
        <div v-if="showPlate" class="min-w-0">
          <dt class="text-sm font-medium text-muted-foreground">Nomor plat</dt>
          <dd class="mt-2 break-words font-mono text-[clamp(1.5rem,3.2vw,3.5rem)] font-semibold leading-none">
            {{ transaction.plate_number || fallbackPlate || '—' }}
          </dd>
        </div>
        <div>
          <dt class="text-sm font-medium text-muted-foreground">Tarif parkir</dt>
          <dd class="mt-2 break-words font-mono text-[clamp(1.5rem,3.2vw,3.5rem)] font-semibold leading-none tabular-nums text-foreground">
            {{ formattedTariff }}
          </dd>
        </div>
      </dl>

      <dl class="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl border border-border px-4 py-3 sm:grid-cols-3">
        <div>
          <dt class="text-xs text-muted-foreground">Tiket / kartu</dt>
          <dd class="break-all font-mono text-sm font-semibold">{{ transaction.barcode || maskedCardNumber || '—' }}</dd>
        </div>
        <div class="sm:col-span-2">
          <dt class="text-xs text-muted-foreground">
            <label v-if="isMixedLane || laneVehicleTypeOptions.length > 1" for="pos-active-vehicle">Jenis kendaraan</label>
            <span v-else>Jenis kendaraan</span>
          </dt>
          <dd>
            <select
              v-if="!isMixedLane && laneVehicleTypeOptions.length > 1"
              id="pos-active-vehicle"
              :value="activeVehicleTypeId || ''"
              :disabled="awaitingGateOpen || isProcessing || emoneyState === 'PROCESSING'"
              class="rounded-md border border-border bg-surface px-2 py-1 text-sm"
              @change="$emit('update:vehicle-type-id', Number($event.target.value))"
            >
              <option v-for="option in laneVehicleTypeOptions" :key="option.id" :value="option.id">{{ option.label }}</option>
            </select>
            <select
              v-else-if="isMixedLane"
              id="pos-active-vehicle"
              :value="activeVehicleTypeId || ''"
              :disabled="awaitingGateOpen || isProcessing || emoneyState === 'PROCESSING'"
              class="rounded-md border border-border bg-surface px-2 py-1 text-sm"
              @change="$emit('update:vehicle-type-id', $event.target.value ? Number($event.target.value) : null)"
            >
              <option value="">Pilih jenis…</option>
              <option v-for="vehicle in vehicleTypes" :key="vehicle.id" :value="vehicle.id">{{ vehicle.name }}</option>
            </select>
            <span v-else class="text-sm font-semibold">{{ vehicleTypeName || '—' }}</span>
          </dd>
        </div>
        <div>
          <dt class="text-xs text-muted-foreground">Jam masuk</dt>
          <dd class="font-mono text-sm tabular-nums">{{ formattedEntryTime || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-muted-foreground">Jam keluar</dt>
          <dd class="font-mono text-sm tabular-nums">{{ formattedExitTime || '—' }}</dd>
        </div>
        <div>
          <dt class="text-xs text-muted-foreground">Durasi parkir</dt>
          <dd class="font-mono text-sm tabular-nums">{{ formattedDuration || '—' }}</dd>
        </div>
      </dl>

      <div v-if="$slots.actions" class="mt-4">
        <slot name="actions" />
      </div>

      <!-- Payment method choice: operator asks driver cash or e-money -->
      <div
        v-else-if="showPaymentChoice"
        :class="['mt-4 grid w-full gap-3', emoneyEnabled ? 'grid-cols-2' : 'grid-cols-1']"
      >
        <PaymentButton
          icon="cash"
          :label="emoneyEnabled ? 'Bayar tunai' : cashAutoOpen ? 'Terima & buka palang' : 'Terima pembayaran'"
          :shortcut="emoneyEnabled ? 'F1' : 'Enter'"
          :disabled="!canPayCash"
          :processing="isProcessing"
          @click="$emit('pay-cash')"
        />
        <PaymentButton
          v-if="emoneyEnabled"
          icon="emoney"
          label="E-Money"
          shortcut="F2"
          :disabled="!canPayEmoney"
          :processing="isProcessing"
          @click="$emit('pay-emoney')"
        />
        <button
          v-if="canPayRfid"
          type="button"
          class="col-span-full w-fit rounded-md px-2 py-1 text-sm font-semibold hover:bg-surface"
          :disabled="isProcessing"
          @click="$emit('pay-rfid')"
        >
          <kbd class="pos-key mr-2">F3</kbd> Kartu member
        </button>
      </div>

      <!-- E-money inline status (when active) -->
      <EmoneyInlineStatus
        v-else-if="showEmoneyStatus && emoneyEnabled"
        class="mt-4 w-full"
        :emoney-state="emoneyState"
        :card-info="cardInfo"
        :balance="balance"
        :has-card-number="!!transaction?.card_number"
        @retry="$emit('retry-emoney')"
        @cancel="$emit('cancel-emoney')"
      />

      <div v-if="showTimeout" class="mt-4 space-y-2">
        <div class="flex justify-between text-xs text-muted-foreground">
          <span id="pos-wait-label">Waktu tunggu pembayaran</span>
          <span :class="timeoutTextColor" class="font-mono tabular-nums">{{ waitingSeconds }} / {{ timeoutSeconds }} dtk</span>
        </div>
        <progress
          aria-labelledby="pos-wait-label"
          :value="waitingSeconds"
          :max="timeoutSeconds"
          :class="timeoutTextColor"
          class="pos-wait-progress block h-1.5 w-full"
        />
      </div>
    </section>

    <PosCameraRail
      :cameras="cameras"
      :snapshot-url="hasTransaction ? entrySnapshotUrl : lastEntry?.snapshotUrl"
      :snapshot-plate="hasTransaction ? transaction.plate_number || fallbackPlate : lastEntry?.plateNumber"
      :snapshot-gate="hasTransaction ? undefined : lastEntry?.gateLabel"
      :idle="!hasTransaction"
    />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useFormatters } from '~/composables/useFormatters'
import EmoneyInlineStatus from './EmoneyInlineStatus.vue'
import PosCameraRail from './PosCameraRail.vue'
import PosIdleAmbient from './PosIdleAmbient.vue'
import PaymentButton from './PaymentButton.vue'

const props = defineProps({
  transaction: { type: Object, default: null },
  cameras: { type: Array, default: () => [] },
  durationSeconds: { type: Number, default: 0 },
  waitingSeconds: { type: Number, default: 0 },
  paymentState: { type: String, default: 'IDLE' },
  emoneyState: { type: String, default: 'IDLE' },
  vehicleTypes: { type: Array, default: () => [] },
  laneVehicleTypeOptions: { type: Array, default: () => [] },
  timeoutSeconds: { type: Number, default: 120 },
  canPayCash: { type: Boolean, default: false },
  canPayEmoney: { type: Boolean, default: false },
  canPayRfid: { type: Boolean, default: false },
  cashAutoOpen: { type: Boolean, default: true },
  stageLabel: { type: String, default: 'Menunggu pembayaran' },
  cardInfo: { type: Object, default: null },
  balance: { type: Number, default: null },
  awaitingGateOpen: { type: Boolean, default: false },
  isProcessing: { type: Boolean, default: false },
  isMixedLane: { type: Boolean, default: false },
  entrySnapshotUrl: { type: String, default: null },
  emoneyEnabled: { type: Boolean, default: true },
  activeVehicleTypeId: { type: Number, default: null },
  activeTariff: { type: Number, default: null },
  transactionCount: { type: Number, default: 0 },
  cashCollected: { type: Number, default: 0 },
  lastEntry: { type: Object, default: null },
  showPlate: { type: Boolean, default: true },
  platePrefix: { type: String, default: '' },
  fallbackPlate: { type: String, default: '' },
  noOpenMode: { type: Boolean, default: false },
})

defineEmits([
  'pay-cash',
  'pay-emoney',
  'retry-emoney',
  'cancel-emoney',
  'update:vehicle-type-id',
  'barcode-lookup',
  'plate-entered',
  'lost-ticket',
  'pay-rfid',
  'toggle-no-open',
])

const { formatCurrency, formatDuration, formatTime, maskCardNumber } = useFormatters()

const hasTransaction = computed(() => props.transaction !== null)

const resolvedLaneVehicleTypeName = computed(() => {
  const id = props.activeVehicleTypeId || props.transaction?.vehicle_type_id
  if (!id) return ''
  return props.vehicleTypes.find((t) => t.id === id)?.name || ''
})

const maskedCardNumber = computed(() =>
  props.transaction?.card_number ? maskCardNumber(props.transaction.card_number) : '',
)

const formattedTariff = computed(() => {
  if (!hasTransaction.value) return 'Rp -----'
  const tariff = props.activeTariff ?? (props.transaction?.tariff || props.transaction?.fee || 0)
  return formatCurrency(tariff)
})

const formattedDuration = computed(() => {
  if (!hasTransaction.value) return null
  return formatDuration(props.durationSeconds)
})

const formattedEntryTime = computed(() => {
  if (!hasTransaction.value) return null
  return formatTime(props.transaction?.entry_time)
})

// Exit time is "now" until the transaction is completed.
const now = ref(new Date())
let clockTimer = null
onMounted(() => {
  clockTimer = setInterval(() => { now.value = new Date() }, 1000)
})
onBeforeUnmount(() => {
  if (clockTimer) clearInterval(clockTimer)
})

const formattedExitTime = computed(() => {
  if (!hasTransaction.value) return null
  if (props.transaction?.exit_time) return formatTime(props.transaction.exit_time)
  const d = now.value
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
})

const vehicleTypeName = computed(() => {
  if (!hasTransaction.value) return null
  const vtId = props.activeVehicleTypeId || props.transaction?.vehicle_type_id
  if (!vtId) return null
  const vt = props.vehicleTypes.find((t) => t.id === vtId)
  return vt?.name || props.transaction?.vehicle_type || null
})

const timeoutPercent = computed(() => {
  if (props.timeoutSeconds <= 0) return 0
  return Math.min(100, (props.waitingSeconds / props.timeoutSeconds) * 100)
})

const timeoutTextColor = computed(() => {
  if (timeoutPercent.value >= 90) return 'text-destructive'
  if (timeoutPercent.value >= 70) return 'text-warning'
  return 'text-success'
})

const showTimeout = computed(() =>
  hasTransaction.value &&
  props.timeoutSeconds > 0 && !props.awaitingGateOpen && props.paymentState === 'WAITING_PAYMENT',
)

const showEmoneyStatus = computed(() =>
  hasTransaction.value && props.emoneyState !== 'IDLE',
)

// Operator chooses cash or e-money once tariff is shown, before driver pays.
// Hidden once an e-money attempt is underway or the gate is awaiting open.
const showPaymentChoice = computed(() =>
  hasTransaction.value &&
  props.emoneyState === 'IDLE' &&
  !props.awaitingGateOpen &&
  (props.paymentState === 'WAITING_PAYMENT' || props.paymentState === 'TIMEOUT_ALERT'),
)

</script>

<style scoped>
.pos-wait-progress {
  appearance: none;
  border: 0;
  border-radius: 9999px;
  background: var(--bg-muted);
  overflow: hidden;
}
.pos-wait-progress::-webkit-progress-bar { background: var(--bg-muted); }
.pos-wait-progress::-webkit-progress-value { background: currentColor; }
.pos-wait-progress::-moz-progress-bar { background: currentColor; }
</style>
