<template>
  <PosDialog :open="open" aria-labelledby="pos-rfid-title" class="max-w-md" @close="close">
    <form v-if="open" @submit.prevent="onConfirm">
      <h2 id="pos-rfid-title" class="text-2xl font-semibold">Kartu member</h2>
      <p class="mt-2 text-sm text-muted-foreground">Pindai kartu RFID atau ketik nomornya.</p>
      <label for="pos-rfid-number" class="mt-4 block text-sm font-semibold">Nomor kartu</label>
      <Input id="pos-rfid-number" v-model="cardNumber" autocomplete="off" autofocus class="mt-2 h-12 font-mono" />
      <div class="mt-6 flex justify-end gap-2">
        <button type="button" class="pos-btn" @click="close"><kbd class="pos-key">Esc</kbd> Batal</button>
        <button type="submit" class="pos-btn is-primary" :disabled="!cardNumber.trim()">
          <kbd class="pos-key">Enter</kbd> Proses kartu
        </button>
      </div>
    </form>
  </PosDialog>
</template>

<script setup>
import { ref, watch } from 'vue'
import { Input } from '~/components/ui/input'
import PosDialog from './PosDialog.vue'

const props = defineProps({ open: { type: Boolean, default: false } })
const emit = defineEmits(['update:open', 'confirm'])
const cardNumber = ref('')

watch(() => props.open, (open) => {
  if (open) cardNumber.value = ''
})

function close() {
  emit('update:open', false)
}

function onConfirm() {
  const number = cardNumber.value.trim()
  if (!number) return
  emit('confirm', number)
  close()
}
</script>
