<template>
  <div>
    <div class="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface p-4 shadow-brutal-sm">
      <div class="flex gap-1">
        <Button size="sm" :variant="mode === 'daily' ? 'default' : 'outline'" @click="mode = 'daily'">Harian (per bulan)</Button>
        <Button size="sm" :variant="mode === 'yearly' ? 'default' : 'outline'" @click="mode = 'yearly'">Rekap Tahunan</Button>
      </div>
      <template v-if="mode === 'daily'">
        <input v-model="month" type="month" class="form-control w-auto" @change="load">
        <select v-model="gateId" class="form-control w-auto">
          <option v-for="g in daily?.gates || []" :key="g.id" :value="g.id">{{ g.name }}</option>
        </select>
      </template>
      <input v-else v-model.number="year" type="number" min="2000" max="2100" class="form-control w-28" @change="load">
      <Button size="sm" variant="outline" :disabled="loading" @click="exportXlsx">Export Excel</Button>
      <span v-if="loading" class="text-xs text-muted-foreground">Memuat…</span>
    </div>

    <!-- Daily: date x shift rows, units and Rp per vehicle type -->
    <div v-if="mode === 'daily' && gate" class="overflow-x-auto rounded-lg border border-border">
      <table class="w-full text-sm tabular-nums">
        <thead class="bg-muted/50 text-xs text-muted-foreground">
          <tr>
            <th :class="th" rowspan="2">Tanggal</th>
            <th :class="th" rowspan="2">Shift</th>
            <th :class="th" rowspan="2">Petugas</th>
            <th :class="th" class="text-center" :colspan="types.length">Jumlah unit</th>
            <th :class="th" class="text-center" :colspan="types.length">Pendapatan</th>
            <th :class="th" class="text-right" rowspan="2">Jumlah</th>
            <th :class="th" class="text-right" rowspan="2">Total harian</th>
          </tr>
          <tr>
            <th v-for="t in types" :key="`c${t.id}`" :class="th" class="text-right">{{ t.name }}</th>
            <th v-for="t in types" :key="`a${t.id}`" :class="th" class="text-right">{{ t.name }}</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="day in gate.days" :key="day.date">
            <tr v-for="(s, i) in day.shifts" :key="`${day.date}-${s.shift_id}`" :class="i === day.shifts.length - 1 ? 'border-b border-border' : ''">
              <td :class="td" class="whitespace-nowrap">{{ i === 0 ? dayLabel(day.date) : '' }}</td>
              <td :class="td">{{ s.shift_name }}</td>
              <td :class="td" class="text-muted-foreground">{{ s.workers.join(', ') || '-' }}</td>
              <td v-for="t in types" :key="`c${t.id}`" :class="td" class="text-right">{{ s.counts[t.id] || '' }}</td>
              <td v-for="t in types" :key="`a${t.id}`" :class="td" class="text-right">{{ s.amounts[t.id] ? rp(s.amounts[t.id]) : '' }}</td>
              <td :class="td" class="text-right">{{ s.total ? rp(s.total) : '' }}</td>
              <td :class="td" class="text-right font-semibold">{{ i === day.shifts.length - 1 && day.total ? rp(day.total) : '' }}</td>
            </tr>
          </template>
        </tbody>
        <tfoot class="bg-muted/50 font-semibold">
          <tr>
            <td :class="td" colspan="3">JUMLAH</td>
            <td v-for="t in types" :key="`c${t.id}`" :class="td" class="text-right">{{ gate.counts[t.id] || 0 }}</td>
            <td v-for="t in types" :key="`a${t.id}`" :class="td" class="text-right">{{ rp(gate.amounts[t.id]) }}</td>
            <td :class="td" class="text-right" colspan="2">{{ rp(gate.total) }}</td>
          </tr>
        </tfoot>
      </table>
    </div>
    <p v-else-if="mode === 'daily' && daily" class="text-sm text-muted-foreground">Belum ada pos keluar.</p>

    <!-- Member fees: site-wide, kept apart from parking takings and the parking tax -->
    <div v-if="mode === 'daily' && daily?.membership" class="mt-6">
      <h3 class="mb-2 text-sm font-semibold text-foreground">
        Iuran member: {{ rp(daily.membership.total) }} ({{ daily.membership.count }} pembayaran, di luar pendapatan parkir)
      </h3>
      <div v-if="memberDays.length" class="overflow-x-auto rounded-lg border border-border">
        <table class="w-full text-sm tabular-nums">
          <thead class="bg-muted/50 text-xs text-muted-foreground">
            <tr>
              <th :class="th">Tanggal</th>
              <th :class="th" class="text-right">Jumlah bayar</th>
              <th :class="th" class="text-right">Iuran member</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="d in memberDays" :key="d.date" class="border-b border-border">
              <td :class="td">{{ dayLabel(d.date) }}</td>
              <td :class="td" class="text-right">{{ d.count }}</td>
              <td :class="td" class="text-right">{{ rp(d.total) }}</td>
            </tr>
          </tbody>
          <tfoot class="bg-muted/50 font-semibold">
            <tr>
              <td :class="td">JUMLAH</td>
              <td :class="td" class="text-right">{{ daily.membership.count }}</td>
              <td :class="td" class="text-right">{{ rp(daily.membership.total) }}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>

    <!-- Yearly: months x exit booths, tax, then month-on-month visits -->
    <template v-if="mode === 'yearly' && yearly">
      <div class="overflow-x-auto rounded-lg border border-border">
        <table class="w-full text-sm tabular-nums">
          <thead class="bg-muted/50 text-xs text-muted-foreground">
            <tr>
              <th :class="th">Bulan</th>
              <th v-for="g in yearly.gates" :key="g.id" :class="th" class="text-right">{{ g.name }}</th>
              <th :class="th" class="text-right">Total Pendapatan</th>
              <th :class="th" class="text-right">Pajak ({{ yearly.tax_percent }}%)</th>
              <th :class="th" class="text-right">Setelah Pajak</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in yearly.months" :key="m.month" class="border-b border-border">
              <td :class="td">{{ MONTHS[m.month - 1] }}</td>
              <td v-for="g in yearly.gates" :key="g.id" :class="td" class="text-right">{{ rp(m.by_gate[g.id]?.total) }}</td>
              <td :class="td" class="text-right font-semibold">{{ rp(m.total) }}</td>
              <td :class="td" class="text-right">{{ rp(m.tax) }}</td>
              <td :class="td" class="text-right">{{ rp(m.total - m.tax) }}</td>
            </tr>
          </tbody>
          <tfoot class="bg-muted/50 font-semibold">
            <tr>
              <td :class="td">JUMLAH</td>
              <td v-for="g in yearly.gates" :key="g.id" :class="td" class="text-right">{{ rp(gateYearTotal(g.id)) }}</td>
              <td :class="td" class="text-right">{{ rp(yearly.total) }}</td>
              <td :class="td" class="text-right">{{ rp(yearly.tax) }}</td>
              <td :class="td" class="text-right">{{ rp(yearly.total - yearly.tax) }}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p v-if="!yearly.tax_percent" class="mt-2 text-xs text-muted-foreground">
        Pajak 0% — atur "Pajak parkir (%)" di Pengaturan → Umum.
      </p>

      <div class="mt-6 mb-2 flex items-center gap-3">
        <h3 class="text-sm font-semibold text-foreground">Kunjungan (unit) dibanding bulan sebelumnya</h3>
        <select v-model.number="compareMonth" class="form-control w-auto">
          <option v-for="(name, i) in MONTHS.slice(1)" :key="i" :value="i + 2">{{ name }} vs {{ MONTHS[i] }}</option>
        </select>
      </div>
      <div class="overflow-x-auto rounded-lg border border-border">
        <table class="w-full text-sm tabular-nums">
          <thead class="bg-muted/50 text-xs text-muted-foreground">
            <tr>
              <th :class="th" rowspan="2">Pos Keluar</th>
              <th v-for="t in yearly.vehicle_types" :key="t.id" :class="th" class="text-center" colspan="3">{{ t.name }}</th>
            </tr>
            <tr>
              <template v-for="t in yearly.vehicle_types" :key="t.id">
                <th :class="th" class="text-right">{{ MONTHS[compareMonth - 2].slice(0, 3) }}</th>
                <th :class="th" class="text-right">{{ MONTHS[compareMonth - 1].slice(0, 3) }}</th>
                <th :class="th" class="text-right">Naik</th>
              </template>
            </tr>
          </thead>
          <tbody>
            <tr v-for="g in yearly.gates" :key="g.id" class="border-b border-border">
              <td :class="td">{{ g.name }}</td>
              <template v-for="t in yearly.vehicle_types" :key="t.id">
                <td :class="td" class="text-right">{{ visits(compareMonth - 1, g.id, t.id) }}</td>
                <td :class="td" class="text-right">{{ visits(compareMonth, g.id, t.id) }}</td>
                <td :class="td" class="text-right" :style="{ color: growthColor(g.id, t.id) }">{{ growth(g.id, t.id) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'

const { fetchApi } = useApi()

const MONTHS = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
const th = 'px-3 py-2 text-left font-medium'
const td = 'px-3 py-1.5'

const now = new Date()
const mode = ref('daily')
const month = ref(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`)
const year = ref(now.getFullYear())
const compareMonth = ref(Math.max(2, now.getMonth() + 1))
const gateId = ref(null)
const daily = ref(null)
const yearly = ref(null)
const loading = ref(false)

const types = computed(() => daily.value?.vehicle_types || [])
// Only days with payments here; the Excel sheet lists every day.
const memberDays = computed(() => daily.value?.membership?.days.filter((d) => d.count) || [])
const gate = computed(() => daily.value?.gates.find((g) => g.id === gateId.value) || null)

const rp = (v) => (v ?? 0).toLocaleString('id-ID')
function dayLabel(iso) {
  const [y, m, d] = iso.split('-')
  return `${d}/${m}/${y}`
}
function gateYearTotal(id) {
  return yearly.value.months.reduce((sum, m) => sum + (m.by_gate[id]?.total || 0), 0)
}
function visits(monthNo, gid, tid) {
  return yearly.value.months[monthNo - 1]?.by_gate[gid]?.counts[tid] || 0
}
function growthValue(gid, tid) {
  const before = visits(compareMonth.value - 1, gid, tid)
  const after = visits(compareMonth.value, gid, tid)
  return before ? (after - before) / before : null
}
function growth(gid, tid) {
  const g = growthValue(gid, tid)
  return g === null ? '-' : `${g >= 0 ? '+' : ''}${(g * 100).toFixed(1)}%`
}
function growthColor(gid, tid) {
  const g = growthValue(gid, tid)
  return g === null || g === 0 ? '' : g > 0 ? 'var(--color-success)' : 'var(--color-destructive)'
}

async function load() {
  loading.value = true
  try {
    if (mode.value === 'daily') {
      daily.value = await fetchApi(`/api/reports/revenue/daily?month=${month.value}`)
      if (!daily.value.gates.some((g) => g.id === gateId.value)) gateId.value = daily.value.gates[0]?.id ?? null
    } else {
      yearly.value = await fetchApi(`/api/reports/revenue/yearly?year=${year.value}`)
    }
  } catch (e) {
    toast.error(`Gagal memuat laporan pendapatan: ${e.message}`)
  } finally {
    loading.value = false
  }
}

async function exportXlsx() {
  const url = mode.value === 'daily'
    ? `/api/reports/revenue/daily/export?month=${month.value}`
    : `/api/reports/revenue/yearly/export?year=${year.value}`
  try {
    const blob = await fetchApi(url, { responseType: 'blob' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = mode.value === 'daily' ? `Pendapatan_Harian_${month.value}.xlsx` : `Pendapatan_Tahunan_${year.value}.xlsx`
    link.click()
    URL.revokeObjectURL(link.href)
  } catch (e) {
    toast.error(`Gagal export: ${e.message}`)
  }
}

watch(mode, load)
onMounted(load)
</script>
