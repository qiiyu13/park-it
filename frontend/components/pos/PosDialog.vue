<template>
  <dialog
    ref="dialog"
    class="pos-modal fixed inset-0 m-auto max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto overscroll-contain p-4 backdrop:bg-black/60 sm:p-6"
    @cancel.prevent="requestClose"
    @keydown.stop
  >
    <slot />
  </dialog>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  blocking: { type: Boolean, default: false },
})
const emit = defineEmits(['close'])
const dialog = ref(null)

function syncOpen() {
  if (props.open && !dialog.value.open) dialog.value.showModal()
  else if (!props.open && dialog.value.open) dialog.value.close()
}

function requestClose() {
  if (!props.blocking) emit('close')
}

onMounted(syncOpen)
watch(() => props.open, syncOpen, { flush: 'post' })
onBeforeUnmount(() => dialog.value?.close())
</script>
