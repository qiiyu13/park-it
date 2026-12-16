<template>
  <PosDialog :open="open" :blocking="loading" aria-labelledby="pos-manual-title" class="max-w-md" @close="close">
    <form v-if="open" @submit.prevent="onSubmit">
      <h2 id="pos-manual-title" class="text-2xl font-semibold">Buka Palang Tanpa Karcis</h2>
      <p class="mt-2 text-sm text-muted-foreground">
        {{ gateName || 'Jalur keluar' }} — dengan izin supervisor/admin. Tercatat di audit beserta foto.
        Karcis hilang lewat menu <b>Karcis Hilang</b> (denda tercatat), bukan di sini.
      </p>

      <label for="pos-manual-username" class="mt-5 block text-xs font-semibold text-muted-foreground">Username supervisor/admin</label>
      <input
        id="pos-manual-username"
        v-model="username"
        autofocus
        autocomplete="username"
        class="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-base text-foreground outline-none focus:border-primary"
      >

      <label for="pos-manual-password" class="mt-4 block text-xs font-semibold text-muted-foreground">Password</label>
      <input
        id="pos-manual-password"
        v-model="password"
        type="password"
        autocomplete="current-password"
        class="mt-1 w-full rounded-md border border-border bg-background px-3 py-2 text-base text-foreground outline-none focus:border-primary"
      >

      <fieldset class="mt-4">
        <legend class="text-xs font-semibold text-muted-foreground">Alasan (pilih satu)</legend>
        <div id="pos-manual-reason" class="mt-1 grid gap-1.5" role="radiogroup">
          <button
            v-for="r in MANUAL_OPEN_REASONS" :key="r" type="button" role="radio" :aria-checked="reason === r"
            class="rounded-md border px-3 py-2 text-left text-sm"
            :class="reason === r ? 'border-primary bg-primary/10 font-semibold text-foreground' : 'border-border text-muted-foreground hover:border-primary hover:text-foreground'"
            @click="reason = r"
          >{{ r }}</button>
        </div>
      </fieldset>

      <p v-if="error" role="alert" class="mt-3 text-sm font-medium text-destructive">{{ error }}</p>

      <div class="mt-6 flex items-center justify-end gap-2">
        <button type="button" class="pos-btn" :disabled="loading" @click="close"><kbd class="pos-key">Esc</kbd> Batal</button>
        <button type="submit" class="pos-btn is-primary" :disabled="loading || !canSubmit">
          {{ loading ? 'Memproses…' : 'Buka Palang' }}
        </button>
      </div>
    </form>
  </PosDialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import PosDialog from './PosDialog.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  gateName: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['update:open', 'confirm'])

const username = ref('')
const password = ref('')
const reason = ref('')
// Fixed list (Romi 16-12-2026), no free text; the API accepts only these.
const MANUAL_OPEN_REASONS = [
  'Los Palang (Kondisi Ramai)',
  'Tamu Manajemen / VIP / Dinas',
  'Kendaraan Darurat',
  'Uji Palang (Teknisi)',
]
const canSubmit = computed(() => username.value && password.value && MANUAL_OPEN_REASONS.includes(reason.value))

watch(() => props.open, (open) => {
  if (!open) return
  username.value = ''
  password.value = ''
  reason.value = ''
})

function close() {
  emit('update:open', false)
}

function onSubmit() {
  if (props.loading || !canSubmit.value) return
  emit('confirm', {
    username: username.value.trim(),
    password: password.value,
    reason: reason.value,
  })
}
</script>
