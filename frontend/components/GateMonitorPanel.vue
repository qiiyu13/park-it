<template>
  <section class="space-y-3">
    <header class="flex items-baseline justify-between">
      <h2 class="text-base font-semibold text-foreground">Status Gerbang</h2>
      <span class="text-xs text-muted-foreground">
        <template v-if="lastFetch">Diperbarui {{ ago(lastFetch) }}</template>
      </span>
    </header>

    <div v-if="error" class="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
      {{ error }}
    </div>
    <div v-else-if="loading && gates.length === 0" class="text-sm text-muted-foreground">Memuat…</div>
    <p v-else-if="gates.length === 0" class="text-sm text-muted-foreground">Belum ada gerbang aktif.</p>

    <div v-else :class="['grid gap-3', compact ? 'sm:grid-cols-2 lg:grid-cols-4' : 'sm:grid-cols-2 xl:grid-cols-3']">
      <article
        v-for="g in gates"
        :key="g.code"
        :class="['rounded-lg border bg-surface p-4', tone(g).border]"
      >
        <header class="flex items-start justify-between gap-2">
          <div class="min-w-0">
            <p class="font-mono text-xs text-muted-foreground">
              {{ g.code }} · {{ g.direction === 'IN' ? 'Masuk' : 'Keluar' }}
            </p>
            <h3 class="truncate font-semibold text-foreground">{{ g.name || g.code }}</h3>
          </div>
          <span :class="['shrink-0 rounded-full px-2 py-0.5 text-xs font-medium', tone(g).pill]">
            {{ tone(g).label }}
          </span>
        </header>

        <p v-if="g.direction === 'IN' && g.online" class="mt-3 text-lg font-semibold text-foreground">
          {{ laneLabel(g) }}
        </p>

        <dl class="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
          <template v-if="g.direction === 'IN'">
            <dt class="text-muted-foreground">Controller</dt>
            <dd class="text-right font-medium text-foreground" :title="controllerHint(g)">
              {{ controllerLabel(g) }}
            </dd>
            <dd v-if="controllerHint(g)" class="col-span-2 text-right text-[11px] text-muted-foreground">
              {{ controllerHint(g) }}
            </dd>
            <dt class="text-muted-foreground">Masuk hari ini</dt>
          </template>
          <template v-else>
            <dt class="text-muted-foreground">Relay palang</dt>
            <dd class="text-right font-medium text-foreground">{{ presence(g, g.relay_present, 'Ada', 'Tidak ada') }}</dd>
            <dt class="text-muted-foreground">RFID</dt>
            <dd class="text-right font-medium text-foreground">{{ presence(g, g.rfid_connected, 'Terhubung', 'Tidak aktif') }}</dd>
            <dt class="text-muted-foreground">Keluar hari ini</dt>
          </template>
          <dd class="text-right font-mono font-medium text-foreground">{{ g.today_count ?? 0 }}</dd>

          <template v-if="!compact">
            <dt class="text-muted-foreground">Terakhir lapor</dt>
            <dd class="text-right font-mono text-foreground">{{ g.last_seen ? ago(new Date(g.last_seen).getTime()) : '—' }}</dd>
            <template v-if="live[g.code]?.card">
              <dt class="text-muted-foreground">Kartu terakhir</dt>
              <dd class="text-right font-mono text-foreground">{{ live[g.code].card }}</dd>
            </template>
          </template>
        </dl>
      </article>
    </div>
  </section>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'

const props = defineProps({
  // Dashboard: fewer rows per card.
  compact: { type: Boolean, default: false },
  pollIntervalMs: { type: Number, default: 5000 },
})

const { fetchApi } = useApi()
const { $ws } = useNuxtApp()

const gates = ref([])
const loading = ref(false)
const error = ref('')
const lastFetch = ref(null)
const now = ref(Date.now())
// Entry-lane state pushed over the gate websocket; fresher than the 5 s poll.
const live = reactive({})

// The entry daemon's state machine (daemons/gate_in.py).
const LANE = {
  IDLE: 'Siap',
  WAITING_INPUT: 'Kendaraan di lajur',
  VALIDATING: 'Cek kartu',
  PROCESSING: 'Mencetak tiket',
  OPENING: 'Palang terbuka',
}
const EVENT_STATE = {
  vehicle_detected: 'WAITING_INPUT',
  rfid_card_read: 'VALIDATING',
  ticket_button_pressed: 'PROCESSING',
  gate_opened: 'OPENING',
  vehicle_passed: 'IDLE',
  vehicle_left: 'IDLE',
}

// Heartbeats land every 30 s; a websocket event newer than the last one wins.
function laneLabel(g) {
  const l = live[g.code]
  const beatAt = g.last_seen ? Date.parse(g.last_seen) : 0
  const s = l?.state && l.at > beatAt ? l.state : g.state
  return LANE[s] || s || '—'
}

function tone(g) {
  if (!g.online) return { label: 'Offline', border: 'border-destructive/40', pill: 'bg-destructive/10 text-destructive' }
  const faulty = g.direction === 'IN' ? !g.controller_ok : g.relay_present === false
  if (faulty) return { label: 'Bermasalah', border: 'border-warning/50', pill: 'bg-warning/15 text-warning' }
  return { label: 'Online', border: 'border-success/40', pill: 'bg-success/10 text-success' }
}

// Why the PC Less link is down (daemon link_problem): what the technician should check.
const PROBLEM = {
  offline: ['Mati / kabel lepas', 'Tidak ada jawaban sama sekali (ping gagal): cek listrik, kabel LAN, port switch, IP.'],
  no_answer: ['Tidak menjawab', 'Tidak ada balasan: baru mati, atau koneksi LAN putus-sambung.'],
  refused: ['Sibuk / menolak', 'PC Less hidup (ping jalan) tapi menolak koneksi: dipakai program lain atau perlu restart.'],
  hung: ['Macet, sambung ulang', 'Terhubung tapi tidak mengirim data; sistem sedang menyambung ulang.'],
  error: ['Gagal terhubung', 'Lihat log gate untuk detail.'],
}
function controllerLabel(g) {
  if (!g.online) return '—'
  if (g.controller_ok) return 'OK'
  return (PROBLEM[g.controller_problem] || PROBLEM.error)[0]
}
function controllerHint(g) {
  if (!g.online || g.controller_ok) return ''
  return (PROBLEM[g.controller_problem] || PROBLEM.error)[1]
}

// Booth-reported devices mean nothing while the booth itself is offline.
function presence(g, value, yes, no) {
  if (!g.online || value == null) return '—'
  return value ? yes : no
}

function ago(ms) {
  const sec = Math.max(0, Math.floor((now.value - ms) / 1000))
  return sec < 60 ? `${sec} dtk lalu` : `${Math.floor(sec / 60)} mnt lalu`
}

const unsubscribers = []
function watchLane(code) {
  if (live[code]) return
  live[code] = {}
  unsubscribers.push($ws.on(code, (event) => {
    const type = event.event_type || event.type
    const state = type === 'heartbeat_state' ? event.state : EVENT_STATE[type]
    if (state) Object.assign(live[code], { state, at: Date.now() })
    if (type === 'rfid_card_read') live[code].card = event.card_number
  }))
}

async function refresh() {
  loading.value = true
  try {
    const data = await fetchApi('/api/gates/status/heartbeat')
    // Entry lanes first, then exits; each by code.
    gates.value = (data?.gates || []).sort((a, b) =>
      (a.direction === b.direction ? 0 : a.direction === 'IN' ? -1 : 1) || a.code.localeCompare(b.code))
    for (const g of gates.value) if (g.direction === 'IN') watchLane(g.code)
    error.value = ''
    lastFetch.value = Date.now()
  } catch (e) {
    error.value = e?.message || 'Gagal memuat status'
  } finally {
    loading.value = false
  }
}

let pollTimer = null
let clockTimer = null
onMounted(() => {
  refresh()
  pollTimer = setInterval(refresh, props.pollIntervalMs)
  clockTimer = setInterval(() => { now.value = Date.now() }, 1000)
})
onBeforeUnmount(() => {
  clearInterval(pollTimer)
  clearInterval(clockTimer)
  unsubscribers.forEach((fn) => fn())
})
</script>
