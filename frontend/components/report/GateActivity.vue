<template>
  <div>
    <div class="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
      <div v-for="c in cards" :key="c.label" class="rounded-lg border border-border bg-surface p-3 shadow-brutal-sm">
        <p class="text-xs font-semibold text-muted-foreground">{{ c.label }}</p>
        <p class="text-xl font-semibold text-foreground">{{ c.value.toLocaleString('id-ID') }}</p>
      </div>
    </div>
    <DataTable
      :data="items"
      :columns="columns"
      :loading="loading"
      :show-add="false"
      :show-edit="false"
      :show-delete="false"
      :show-pagination="false"
    />
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { toast } from 'vue-sonner'

const props = defineProps({
  dateFrom: { type: String, required: true },
  dateTo: { type: String, required: true },
  reloadKey: { type: Number, default: 0 },
})
const { fetchApi } = useApi()
const items = ref([])
const loading = ref(false)
const columns = [
  { prop: 'direction', label: 'Arah', width: 90, formatter: (v) => (v === 'IN' ? 'Masuk' : 'Keluar') },
  { prop: 'gate_name', label: 'Gate', width: 200 },
  { prop: 'gate_code', label: 'Kode', width: 110 },
  { prop: 'guest', label: 'Umum', width: 110 },
  { prop: 'member', label: 'Member', width: 110 },
  { prop: 'total', label: 'Total', width: 110 },
]
const sum = (dir, key) => items.value.filter((i) => i.direction === dir).reduce((s, i) => s + i[key], 0)
const cards = computed(() => [
  { label: 'Masuk · Umum', value: sum('IN', 'guest') },
  { label: 'Masuk · Member', value: sum('IN', 'member') },
  { label: 'Keluar · Umum', value: sum('OUT', 'guest') },
  { label: 'Keluar · Member', value: sum('OUT', 'member') },
])

async function load() {
  loading.value = true
  try {
    const qs = new URLSearchParams({ date_from: props.dateFrom, date_to: props.dateTo })
    items.value = (await fetchApi(`/api/reports/gate-activity?${qs}`)).items
  } catch (e) {
    toast.error(`Gagal memuat aktivitas pintu: ${e.message}`)
  } finally {
    loading.value = false
  }
}
watch(() => props.reloadKey, load)
onMounted(load)
</script>
