<template>
  <div>
    <PageHeader
      title="Monitoring Gerbang"
      subtitle="Satu kartu per gerbang, diperbarui otomatis. Hijau = normal, kuning = perangkat bermasalah (controller atau relay palang), merah = tidak melapor lebih dari 60 detik."
    />

    <GateMonitorPanel />
  </div>
</template>

<script setup>
definePageMeta({
  middleware: ['auth'],
})
</script>
