<template>
  <div lang="id" class="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
    <!-- Status Bar -->
    <header class="flex min-h-14 shrink-0 items-center gap-3 border-b border-white/10 bg-sidebar px-4 py-2 text-sidebar-foreground">
      <div class="flex-1 min-w-0">
        <slot name="status-bar" />
      </div>
      <button
        type="button"
        class="flex shrink-0 items-center gap-1.5 rounded-md border border-white/20 px-3 py-1.5 text-xs font-semibold text-sidebar-foreground transition-colors hover:bg-white/10"
        title="Keluar dari sesi POS — lalu login sebagai admin"
        @click="switchUser"
      >
        Keluar
      </button>
    </header>

    <!-- Main Content -->
    <main class="flex-1 overflow-hidden">
      <slot />
    </main>

    <!-- Action Bar -->
    <footer class="flex min-h-14 shrink-0 items-center border-t border-border bg-surface px-4 py-2">
      <slot name="action-bar" />
    </footer>
  </div>
</template>

<script setup>
const authStore = useAuthStore()
const router = useRouter()

// The POS registers this in per-worker login mode: Keluar first closes the
// shift (slip printed) through its own dialog, which then logs out.
const beforeLogout = useState('kioskBeforeLogout', () => null)

async function switchUser() {
  if (beforeLogout.value?.()) return
  await authStore.logout()
  // `switch=1` lets the auth middleware show /login even if a cookie survived.
  await router.push('/login?switch=1')
}
</script>
