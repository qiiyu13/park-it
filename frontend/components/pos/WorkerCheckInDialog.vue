<template>
  <PosDialog open blocking aria-labelledby="pos-checkin-title" class="max-w-3xl" @keydown="onKey">
    <h2 id="pos-checkin-title" class="text-3xl font-semibold" tabindex="-1" autofocus>Belum ada petugas</h2>
    <p class="pos-body text-sm text-muted-foreground mt-2">Pilih nama Anda untuk memulai shift. Check-in diperlukan sebelum memproses kendaraan.</p>
    <div class="pos-divider my-4"/>

    <!-- Worker tiles -->
    <div class="text-[11px]  tracking-widest pos-label text-muted-foreground mb-2">Petugas</div>
    <div class="grid grid-cols-2 gap-2 sm:grid-cols-5 mb-5">
      <button
        v-for="worker in workers"
        :key="worker.id"
        type="button"
        :aria-pressed="selectedWorker?.id === worker.id"
        class="pos-choice px-3 py-3 text-left"
        :class="{ 'is-active': selectedWorker?.id === worker.id }"
        @click="pickWorker(worker)"
      >
        <div class="pos-display text-xl leading-none truncate">{{ worker.full_name || worker.username }}</div>
        <div class="text-xs pos-label text-muted-foreground truncate">{{ workerSub(worker) }}</div>
      </button>
      <div v-if="!workers.length" class="col-span-full py-6 text-center pos-body text-sm text-muted-foreground">
        Tidak ada petugas aktif — tambahkan di menu Personil.
      </div>
    </div>

    <div v-if="errorMsg" role="alert" class="pos-body text-sm text-destructive mb-4">{{ errorMsg }}</div>

    <!-- Substitute toggle -->
    <div class="flex items-center gap-3 mb-4">
      <label class="flex items-center gap-2 cursor-pointer pos-body text-sm">
        <input v-model="isSubstitute" type="checkbox" class="accent-[color:var(--color-foreground)]" >
        Saya menggantikan petugas lain
      </label>
      <select
        v-if="isSubstitute"
        v-model="originalWorkerId"
        aria-label="Petugas yang digantikan"
        class="pos-input px-3 py-1 pos-body text-sm"
      >
        <option :value="null">— pilih petugas asli —</option>
        <option v-for="w in workers.filter(w => w.id !== selectedWorker?.id)" :key="w.id" :value="w.id">
          {{ w.full_name || w.username }}
        </option>
      </select>
    </div>

    <!-- Action -->
    <div class="flex items-center justify-end gap-2">
      <button
        ref="submitButton"
        type="button"
        class="pos-btn is-go"
        :disabled="!selectedWorker || isLoading"
        @click="submit"
      >
        <span class="pos-key mr-1 px-1.5 py-0">Enter</span>
        <span v-if="isLoading">Memproses...</span>
        <span v-else>Mulai shift</span>
      </button>
    </div>

    <p v-if="workers.length" class="mt-4 border-t border-border pt-3 text-xs text-muted-foreground">
      <kbd class="pos-key">{{ workers.length === 1 ? '1' : '1–' + Math.min(workers.length, 9) }}</kbd> Pilih petugas
    </p>
  </PosDialog>
</template>

<script setup>
import { nextTick, ref } from 'vue'
import PosDialog from './PosDialog.vue'

const props = defineProps({
  gateId: { type: Number, required: true },
  workers: { type: Array, default: () => [] },
  isLoading: { type: Boolean, default: false },
})
const emit = defineEmits(['check-in'])

const selectedWorker = ref(null)
const submitButton = ref(null)
const errorMsg = ref('')
const isSubstitute = ref(false)
const originalWorkerId = ref(null)

function workerSub(w) {
  return w.shift_name || w.role || ''
}
function pickWorker(w) {
  selectedWorker.value = w
  errorMsg.value = ''
  nextTick(() => submitButton.value?.focus())
}

function onKey(e) {
  if (e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.target.matches('input, select, textarea')) return
  if (/^[1-9]$/.test(e.key)) {
    const idx = parseInt(e.key, 10) - 1
    if (props.workers[idx]) {
      pickWorker(props.workers[idx])
      e.preventDefault()
    }
  }
}

async function submit() {
  if (!selectedWorker.value || props.isLoading) return
  errorMsg.value = ''
  emit('check-in', {
    gateId: props.gateId,
    workerId: selectedWorker.value.id,
    isSubstitute: isSubstitute.value,
    originalWorkerId: isSubstitute.value ? originalWorkerId.value : null,
  })
}

defineExpose({ setError: (m) => { errorMsg.value = m } })
</script>
