<template>
  <section class="viz space-y-4">
    <header class="flex items-center justify-between">
      <h2 class="text-base font-semibold text-foreground">Grafik</h2>
      <button type="button" class="text-xs font-medium text-primary hover:underline" @click="showTable = !showTable">
        {{ showTable ? 'Lihat grafik' : 'Lihat tabel' }}
      </button>
    </header>

    <p v-if="loading" class="text-sm text-muted-foreground">Memuat grafik…</p>
    <p v-else-if="error" class="text-sm text-destructive">{{ error }}</p>

    <template v-else-if="series && !showTable">
      <div class="grid gap-4 xl:grid-cols-2">
        <!-- 1. Revenue per day: one series, bars (magnitude per discrete day) -->
        <figure ref="revBox" class="viz-card xl:col-span-2">
          <figcaption class="viz-title">Pendapatan per hari</figcaption>
          <svg :viewBox="`0 0 ${wRev} ${H}`" class="w-full" role="img" :aria-label="`Pendapatan per hari, total ${rp(totalRevenue)}`" @mouseleave="tip = null">
            <g v-for="t in revenueTicks" :key="'rt' + t.v">
              <line :x1="PL" :x2="wRev - PR" :y1="t.y" :y2="t.y" class="viz-grid" />
              <text :x="PL - 6" :y="t.y + 3" text-anchor="end" class="viz-axis">{{ rpShort(t.v) }}</text>
            </g>
            <g v-for="(d, i) in series.daily" :key="d.date">
              <path :d="barPath(dayX(i), dayBarW, yRev(d.revenue), H - PB)" class="viz-s1" />
              <rect
                :x="dayX(i) - dayGap / 2" :y="PT" :width="dayBarW + dayGap" :height="H - PT - PB" fill="transparent"
                @mouseenter="tip = { x: dayX(i) + dayBarW / 2, y: yRev(d.revenue), lines: [dayLabel(d.date, true), rp(d.revenue), `${d.exits} kendaraan keluar`] }"
              />
              <text v-if="showDayLabel(i)" :x="dayX(i) + dayBarW / 2" :y="H - PB + 14" text-anchor="middle" class="viz-axis">{{ dayLabel(d.date) }}</text>
            </g>
            <line :x1="PL" :x2="wRev - PR" :y1="H - PB" :y2="H - PB" class="viz-baseline" />
            <VizTip v-if="tip" :tip="tip" :w="wRev" />
          </svg>
        </figure>

        <!-- 2. Entries vs exits by hour of day: two series, lines -->
        <figure ref="hourBox" class="viz-card">
          <figcaption class="viz-title">Kendaraan per jam</figcaption>
          <ul class="mb-1 flex gap-4 text-xs text-muted-foreground" aria-label="Legenda">
            <li class="flex items-center gap-1.5"><span class="viz-key viz-bg-s1" />Masuk</li>
            <li class="flex items-center gap-1.5"><span class="viz-key viz-bg-s2" />Keluar</li>
          </ul>
          <svg :viewBox="`0 0 ${wHour} ${H}`" class="w-full" role="img" aria-label="Kendaraan masuk dan keluar per jam" @mouseleave="hourTip = null">
            <g v-for="t in hourTicks" :key="'ht' + t.v">
              <line :x1="PL" :x2="wHour - PR2" :y1="t.y" :y2="t.y" class="viz-grid" />
              <text :x="PL - 6" :y="t.y + 3" text-anchor="end" class="viz-axis">{{ t.v }}</text>
            </g>
            <text v-for="h in [0, 6, 12, 18, 23]" :key="'hx' + h" :x="hourX(h)" :y="H - PB + 14" text-anchor="middle" class="viz-axis">{{ String(h).padStart(2, '0') }}:00</text>
            <line :x1="PL" :x2="wHour - PR2" :y1="H - PB" :y2="H - PB" class="viz-baseline" />
            <line v-if="hourTip" :x1="hourX(hourTip.hour)" :x2="hourX(hourTip.hour)" :y1="PT" :y2="H - PB" class="viz-crosshair" />
            <polyline :points="hourPoints('entries')" class="viz-line viz-stroke-s1" />
            <polyline :points="hourPoints('exits')" class="viz-line viz-stroke-s2" />
            <!-- direct labels at the line ends (relief for the low-contrast orange) -->
            <text :x="wHour - PR2 + 6" :y="yHour(series.hourly[23].entries) + 3" class="viz-label">Masuk</text>
            <text :x="wHour - PR2 + 6" :y="yHour(series.hourly[23].exits) + (series.hourly[23].exits === series.hourly[23].entries ? 15 : 3)" class="viz-label">Keluar</text>
            <template v-if="hourTip">
              <circle :cx="hourX(hourTip.hour)" :cy="yHour(hourTip.entries)" r="4" class="viz-dot viz-fill-s1" />
              <circle :cx="hourX(hourTip.hour)" :cy="yHour(hourTip.exits)" r="4" class="viz-dot viz-fill-s2" />
            </template>
            <rect
              v-for="h in series.hourly" :key="'hh' + h.hour"
              :x="hourX(h.hour) - hourStep / 2" :y="PT" :width="hourStep" :height="H - PT - PB" fill="transparent"
              @mouseenter="hourTip = h"
            />
            <VizTip
              v-if="hourTip"
              :tip="{ x: hourX(hourTip.hour), y: PT + 4, lines: [`${String(hourTip.hour).padStart(2, '0')}:00–${String(hourTip.hour).padStart(2, '0')}:59`, `Masuk: ${hourTip.entries}`, `Keluar: ${hourTip.exits}`] }"
              :w="wHour"
            />
          </svg>
        </figure>

        <!-- 3. Paid exits per vehicle type: one series, horizontal bars -->
        <figure ref="typeBox" class="viz-card">
          <figcaption class="viz-title">Kendaraan keluar per jenis</figcaption>
          <p v-if="!series.by_vehicle_type.length" class="py-8 text-center text-sm text-muted-foreground">Belum ada kendaraan keluar.</p>
          <svg v-else :viewBox="`0 0 ${wType} ${typeH}`" class="w-full" role="img" aria-label="Kendaraan keluar per jenis">
            <g v-for="(t, i) in series.by_vehicle_type" :key="t.name">
              <text :x="TL - 8" :y="typeY(i) + TB / 2 + 4" text-anchor="end" class="viz-label">{{ t.name }}</text>
              <path :d="hbarPath(TL, typeY(i), typeW(t.count), TB)" class="viz-s1">
                <title>{{ t.name }}: {{ t.count }} kendaraan, {{ rp(t.revenue) }}</title>
              </path>
              <text :x="TL + typeW(t.count) + 6" :y="typeY(i) + TB / 2 + 4" class="viz-value">{{ t.count }} · {{ rp(t.revenue) }}</text>
            </g>
          </svg>
        </figure>
      </div>
    </template>

    <!-- Table view: same numbers, for reading exact values / printing -->
    <div v-else-if="series" class="grid gap-4 xl:grid-cols-2">
      <table class="viz-table xl:col-span-2">
        <caption>Per hari</caption>
        <thead><tr><th>Tanggal</th><th>Masuk</th><th>Keluar</th><th>Pendapatan</th></tr></thead>
        <tbody>
          <tr v-for="d in series.daily" :key="d.date"><td>{{ dayLabel(d.date, true) }}</td><td>{{ d.entries }}</td><td>{{ d.exits }}</td><td>{{ rp(d.revenue) }}</td></tr>
        </tbody>
      </table>
      <table class="viz-table">
        <caption>Per jam</caption>
        <thead><tr><th>Jam</th><th>Masuk</th><th>Keluar</th></tr></thead>
        <tbody>
          <tr v-for="h in series.hourly" :key="h.hour"><td>{{ String(h.hour).padStart(2, '0') }}:00</td><td>{{ h.entries }}</td><td>{{ h.exits }}</td></tr>
        </tbody>
      </table>
      <table class="viz-table self-start">
        <caption>Per jenis kendaraan</caption>
        <thead><tr><th>Jenis</th><th>Keluar</th><th>Pendapatan</th></tr></thead>
        <tbody>
          <tr v-for="t in series.by_vehicle_type" :key="t.name"><td>{{ t.name }}</td><td>{{ t.count }}</td><td>{{ rp(t.revenue) }}</td></tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<script setup>
import { computed, h as render, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  dateFrom: { type: String, required: true },
  dateTo: { type: String, required: true },
})

const { fetchApi } = useApi()
const series = ref(null)
const loading = ref(false)
const error = ref('')
const showTable = ref(false)
const tip = ref(null)
const hourTip = ref(null)

async function load() {
  if (!props.dateFrom || !props.dateTo) return
  loading.value = true
  try {
    series.value = await fetchApi(`/api/reports/summary/series?date_from=${props.dateFrom}&date_to=${props.dateTo}`)
    error.value = ''
  } catch (e) {
    error.value = e?.message || 'Gagal memuat grafik'
  } finally {
    loading.value = false
  }
}
// Loads once per mount; the report page remounts it (key) on Tampilkan.
onMounted(load)

// Each chart draws at its card's real pixel width (1:1), so text stays at
// its real size instead of scaling with the SVG.
const revBox = ref(null)
const hourBox = ref(null)
const typeBox = ref(null)
const wRev = ref(720)
const wHour = ref(720)
const wType = ref(720)
let ro = null
onMounted(() => {
  ro = new ResizeObserver(() => {
    const inner = (el) => Math.max(280, (el?.clientWidth || 720) - 32) // minus card padding
    wRev.value = inner(revBox.value)
    wHour.value = inner(hourBox.value)
    wType.value = inner(typeBox.value)
  })
  watch([revBox, hourBox, typeBox], (els) => els.forEach((el) => el && ro.observe(el)), { immediate: true })
})
onBeforeUnmount(() => ro?.disconnect())
const H = 220
const PT = 12
const PB = 22
const PL = 56
const PR = 8
const PR2 = 56 // room for the line end labels

const rp = (v) => `Rp ${Number(v || 0).toLocaleString('id-ID')}`
function rpShort(v) {
  if (v >= 1e6) return `${(v / 1e6).toLocaleString('id-ID', { maximumFractionDigits: 1 })} jt`
  if (v >= 1e3) return `${(v / 1e3).toLocaleString('id-ID', { maximumFractionDigits: 0 })} rb`
  return String(v)
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
function dayLabel(iso, long = false) {
  const [y, m, d] = iso.split('-').map(Number)
  return long ? `${d} ${MONTHS[m - 1]} ${y}` : `${d} ${MONTHS[m - 1]}`
}

// "Nice" axis maximum and 3-4 ticks.
function niceTicks(max, toY) {
  if (max <= 0) return [{ v: 0, y: toY(0) }]
  const raw = max / 3
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw)
  const top = Math.ceil(max / step) * step
  const out = []
  for (let v = 0; v <= top + 1e-9; v += step) out.push({ v, y: toY(v, top) })
  return out
}

// --- daily revenue bars
const totalRevenue = computed(() => (series.value?.daily || []).reduce((s, d) => s + d.revenue, 0))
const revTop = computed(() => {
  const t = niceTicks(Math.max(...(series.value?.daily || []).map((d) => d.revenue), 0), () => 0)
  return t[t.length - 1].v || 1
})
const yRev = (v) => H - PB - (v / revTop.value) * (H - PT - PB)
const revenueTicks = computed(() => niceTicks(revTop.value, (v) => yRev(v)))
const dayCount = computed(() => series.value?.daily.length || 1)
const daySlot = computed(() => (wRev.value - PL - PR) / dayCount.value)
const dayGap = computed(() => Math.max(2, daySlot.value * 0.25))
const dayBarW = computed(() => Math.max(2, Math.min(28, daySlot.value - dayGap.value)))
const dayX = (i) => PL + i * daySlot.value + (daySlot.value - dayBarW.value) / 2
const showDayLabel = (i) => {
  const every = Math.ceil(dayCount.value / 10)
  return i % every === 0 || i === dayCount.value - 1
}
// Bar with 4px rounded top, square at the baseline.
function barPath(x, w, yTop, yBase) {
  const hgt = yBase - yTop
  if (hgt <= 0) return ''
  const r = Math.min(4, w / 2, hgt)
  return `M${x},${yBase}V${yTop + r}Q${x},${yTop} ${x + r},${yTop}H${x + w - r}Q${x + w},${yTop} ${x + w},${yTop + r}V${yBase}Z`
}

// --- hourly lines
const hourTop = computed(() => {
  const m = Math.max(...(series.value?.hourly || []).flatMap((h) => [h.entries, h.exits]), 0)
  const t = niceTicks(m, () => 0)
  return t[t.length - 1].v || 1
})
const yHour = (v) => H - PB - (v / hourTop.value) * (H - PT - PB)
const hourTicks = computed(() => niceTicks(hourTop.value, (v) => yHour(v)))
const hourStep = computed(() => (wHour.value - PL - PR2) / 23)
const hourX = (hr) => PL + hr * hourStep.value
const hourPoints = (key) => (series.value?.hourly || []).map((h) => `${hourX(h.hour)},${yHour(h[key])}`).join(' ')

// --- per-type horizontal bars
const TL = 120 // label column
const TB = 18 // bar thickness
const typeH = computed(() => Math.max(60, (series.value?.by_vehicle_type.length || 0) * (TB + 14) + 10))
const typeY = (i) => 6 + i * (TB + 14)
const typeMax = computed(() => Math.max(...(series.value?.by_vehicle_type || []).map((t) => t.count), 1))
const typeW = (n) => (n / typeMax.value) * Math.max(40, wType.value - TL - 170)
function hbarPath(x, y, w, hgt) {
  if (w <= 0) return ''
  const r = Math.min(4, hgt / 2, w)
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt - r}Q${x + w},${y + hgt} ${x + w - r},${y + hgt}H${x}Z`
}

// Tooltip drawn inside the SVG, flipped to stay within the plot. Styled
// inline: scoped CSS does not reach nodes created by this render function.
const VizTip = (p) => {
  const lines = p.tip.lines
  const w = Math.max(...lines.map((l) => l.length)) * 7 + 20
  const hgt = lines.length * 16 + 10
  const x = p.tip.x + 12 + w > p.w ? p.tip.x - 12 - w : p.tip.x + 12
  const y = Math.max(2, Math.min(p.tip.y - hgt / 2, H - hgt - 2))
  const text = (l, i) => render('text', {
    x: x + 10,
    y: y + 18 + i * 16,
    style: `fill: var(--color-background); font-size: 11px; font-weight: ${i ? 400 : 600};`,
  }, l)
  return render('g', { 'pointer-events': 'none' }, [
    render('rect', { x, y, width: w, height: hgt, rx: 6, style: 'fill: var(--color-foreground); opacity: 0.92;' }),
    ...lines.map(text),
  ])
}
VizTip.props = ['tip', 'w']
</script>

<style scoped>
/* Reference palette slots 1-2 (dataviz skill), validated light + dark. */
.viz {
  --s1: #257de0;
  --s2: #f47230;
}
:global(.dark) .viz {
  --s1: #338ced;
  --s2: #e76624;
}
.viz-card { border: 1px solid var(--color-border); background: var(--color-surface); border-radius: 0.5rem; padding: 1rem; }
.viz-title { margin-bottom: 0.5rem; font-size: 0.875rem; font-weight: 600; color: var(--color-foreground); }
.viz-s1, .viz-fill-s1 { fill: var(--s1); }
.viz-fill-s2 { fill: var(--s2); }
.viz-bg-s1 { background: var(--s1); }
.viz-bg-s2 { background: var(--s2); }
.viz-stroke-s1 { stroke: var(--s1); }
.viz-stroke-s2 { stroke: var(--s2); }
.viz-key { display: inline-block; width: 0.75rem; height: 0.5rem; border-radius: 2px; }
.viz-line { fill: none; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.viz-dot { stroke: var(--color-surface); stroke-width: 2; }
.viz-grid { stroke: var(--color-foreground); opacity: 0.08; }
.viz-baseline { stroke: var(--color-foreground); opacity: 0.25; }
.viz-crosshair { stroke: var(--color-foreground); opacity: 0.3; stroke-dasharray: 3 3; }
.viz-axis { fill: var(--color-muted-foreground); font-size: 10px; }
.viz-label { fill: var(--color-foreground); font-size: 11px; font-weight: 600; }
.viz-value { fill: var(--color-muted-foreground); font-size: 11px; }
.viz-table { width: 100%; font-size: 0.875rem; }
.viz-table caption { margin-bottom: 0.25rem; text-align: left; font-weight: 600; color: var(--color-foreground); }
.viz-table th { border-bottom: 1px solid var(--color-border); padding: 0.25rem 0.5rem; text-align: left; font-size: 0.75rem; font-weight: 500; color: var(--color-muted-foreground); }
.viz-table td { border-bottom: 1px solid var(--color-border); padding: 0.25rem 0.5rem; font-family: ui-monospace, monospace; font-size: 0.75rem; color: var(--color-foreground); }
</style>
