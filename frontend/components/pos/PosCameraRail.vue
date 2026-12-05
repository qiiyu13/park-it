<template>
  <aside class="grid min-h-0 min-w-0 grid-rows-2 gap-4" aria-label="Verifikasi kendaraan">
    <section class="flex min-h-0 flex-col gap-2" aria-labelledby="pos-exit-camera">
      <h2 id="pos-exit-camera" class="text-sm font-semibold">Kamera keluar</h2>
      <CameraColumn class="min-h-0 flex-1" :cameras="exitCameras" :placeholder-count="1" fill />
    </section>

    <section class="flex min-h-0 flex-col gap-2" aria-labelledby="pos-entry-photo">
      <div class="flex flex-wrap items-baseline justify-between gap-x-2">
        <h2 id="pos-entry-photo" class="text-sm font-semibold">{{ idle ? 'Foto masuk terakhir' : 'Foto masuk' }}</h2>
        <span class="text-xs text-muted-foreground">{{ snapshotGate }}</span>
      </div>
      <div class="min-h-0 flex-1 overflow-hidden rounded-lg border border-border bg-surface">
        <img
          v-if="snapshotUrl && !snapshotFailed"
          :key="snapshotUrl"
          :src="snapshotUrl"
          :alt="snapshotPlate ? 'Foto masuk ' + snapshotPlate : 'Foto kendaraan saat masuk'"
          class="h-full w-full object-contain"
          @error="snapshotFailed = true"
        >
        <p v-else class="grid h-full place-items-center p-4 text-center text-sm text-muted-foreground">
          {{ snapshotFailed ? 'Foto gagal dimuat' : 'Foto masuk belum tersedia' }}
        </p>
      </div>
      <p v-if="idle && snapshotPlate" class="font-mono text-sm font-semibold">{{ snapshotPlate }}</p>
    </section>
  </aside>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import CameraColumn from './CameraColumn.vue'

const props = defineProps({
  cameras: { type: Array, default: () => [] },
  snapshotUrl: { type: String, default: '' },
  snapshotPlate: { type: String, default: '' },
  snapshotGate: { type: String, default: '' },
  idle: { type: Boolean, default: false },
})

const exitCameras = computed(() => {
  const exit = props.cameras.find((camera) => /exit|out|keluar/i.test(camera.label || ''))
  return exit ? [exit] : props.cameras.slice(0, 1)
})
const snapshotFailed = ref(false)
watch(() => props.snapshotUrl, () => { snapshotFailed.value = false })
</script>
