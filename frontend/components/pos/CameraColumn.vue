<template>
  <div :class="['flex flex-col gap-2', fill ? 'h-full' : '']">
    <!-- Skeleton slots when no cameras configured -->
    <template v-if="slots.length === 0">
      <div
        v-for="n in placeholderCount"
        :key="`skeleton-${n}`"
        :class="['w-full overflow-hidden rounded-lg border border-border bg-surface', fill ? 'h-full' : 'aspect-video']"
      >
        <div class="w-full h-full flex flex-col items-center justify-center gap-2">
          <Camera class="h-8 w-8 text-muted-foreground/60" />
          <span class="text-xs text-muted-foreground">Kamera belum tersedia</span>
        </div>
      </div>
    </template>

    <!-- Live camera slots -->
    <template v-else>
      <div
        v-for="(cam, i) in slots"
        :key="i"
        :class="[
          'w-full relative overflow-hidden rounded-lg bg-black border border-border/40',
          fill ? 'h-full' : 'aspect-video',
        ]"
      >
        <img
          v-if="cam.url"
          :src="imgSrcs[i]"
          :alt="cam.label || `Kamera ${i + 1}`"
          class="h-full w-full object-contain"
          :class="{ invisible: imgErrors[i] }"
          @load="imgErrors[i] = false"
          @error="imgErrors[i] = true"
        >
        <div
          v-if="!cam.url || imgErrors[i]"
          class="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-surface text-muted-foreground"
        >
          <CameraOff class="h-8 w-8" />
          <span class="text-xs">Tidak ada sinyal</span>
        </div>
        <div
          v-if="cam.label"
          class="absolute bottom-1.5 left-1.5 bg-black/60 text-white text-xs px-1.5 py-0.5 rounded"
        >
          {{ cam.label }}
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { Camera, CameraOff } from 'lucide-vue-next'

const props = defineProps({
  cameras: { type: Array, default: () => [] },
  placeholderCount: { type: Number, default: 2 },
  refreshIntervalMs: { type: Number, default: 2000 },
  // Live view fills the available height (CCTV wall) instead of a 16:9 box.
  fill: { type: Boolean, default: false },
})

const slots = computed(() => props.cameras)

const imgSrcs = ref([])
const imgErrors = ref([])
let refreshTimer = null

function isStream(url) {
  // MJPEG live stream: browser keeps the connection open, no cache-buster.
  return typeof url === 'string' && url.includes('/stream')
}

function buildSrc(url) {
  if (isStream(url)) return url
  return `${url}${url.includes('?') ? '&' : '?'}t=${Date.now()}`
}

function refreshImages() {
  props.cameras.forEach((cam, i) => {
    if (!cam.url) return
    if (isStream(cam.url) && !imgErrors.value[i]) return
    imgSrcs.value[i] = isStream(cam.url)
      ? `${cam.url}${cam.url.includes('?') ? '&' : '?'}retry=${Date.now()}`
      : buildSrc(cam.url)
  })
}

watch(
  () => props.cameras,
  (cams) => {
    imgErrors.value = cams.map(() => false)
    imgSrcs.value = cams.map((c) => (c.url ? buildSrc(c.url) : null))
  },
  { immediate: true },
)

onMounted(() => {
  refreshTimer = setInterval(refreshImages, props.refreshIntervalMs)
})

onUnmounted(() => {
  if (refreshTimer) clearInterval(refreshTimer)
})
</script>
