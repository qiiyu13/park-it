<template>
  <div>
    <!-- Bayar / Perpanjang -->
    <Dialog v-model:open="payOpen">
      <DialogContent class="max-w-md">
        <DialogHeader>
          <DialogTitle>{{ receipt ? 'Nota Pembayaran Member' : 'Bayar / Perpanjang Member' }}</DialogTitle>
        </DialogHeader>

        <template v-if="receipt">
          <iframe :srcdoc="memberReceiptDoc(receipt)" title="Nota" class="h-[26rem] w-full rounded-md border border-border bg-white" />
          <DialogFooter>
            <Button variant="outline" @click="payOpen = false">Tutup</Button>
            <Button @click="printMemberReceipt(receipt)">Cetak ulang</Button>
          </DialogFooter>
        </template>

        <form v-else-if="member" class="space-y-4" @submit.prevent="pay">
          <div class="rounded-md border border-border p-3 text-sm">
            <div class="font-semibold text-foreground">{{ member.name }}</div>
            <div class="text-muted-foreground">{{ member.card_number }} · {{ member.plate_number || '-' }} · {{ member.vehicle_type_name || 'Tanpa jenis' }}</div>
            <div class="mt-1 text-muted-foreground">
              Berlaku sampai: <span class="font-medium text-foreground">{{ formatDate(member.valid_until) }}</span>
              · Iuran: <span class="font-medium text-foreground">{{ fee ? `${formatCurrency(fee)} / bulan` : 'belum diatur' }}</span>
            </div>
          </div>

          <div class="space-y-2">
            <label class="text-sm font-medium text-foreground">Lama (bulan)</label>
            <div class="flex flex-wrap items-center gap-2">
              <Button v-for="n in [1, 3, 6, 12]" :key="n" type="button" size="sm" :variant="months === n ? 'default' : 'outline'" @click="months = n">{{ n }}</Button>
              <input v-model.number="months" type="number" min="1" max="24" class="form-control w-20" aria-label="Jumlah bulan lain">
            </div>
          </div>

          <div class="space-y-2">
            <label class="text-sm font-medium text-foreground" for="mp-amount">Jumlah bayar (IDR)</label>
            <input id="mp-amount" v-model.number="amount" type="number" min="0" class="form-control w-full" :readonly="!authStore.isAdmin">
            <p v-if="!authStore.isAdmin && !fee" class="text-xs text-destructive">Iuran belum diatur — minta admin mengatur di Pengaturan → Jenis Kendaraan.</p>
            <p v-else-if="authStore.isAdmin && amount !== defaultAmount" class="text-xs text-muted-foreground">Iuran standar {{ formatCurrency(defaultAmount) }}.</p>
          </div>

          <div class="space-y-2">
            <label class="text-sm font-medium text-foreground" for="mp-notes">Catatan</label>
            <textarea id="mp-notes" v-model="notes" rows="2" maxlength="500" class="form-control w-full" />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" @click="payOpen = false">Batal</Button>
            <Button type="submit" :disabled="!canPay">{{ saving ? 'Menyimpan…' : 'Simpan & cetak nota' }}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <!-- Riwayat bayar -->
    <Dialog v-model:open="historyOpen">
      <DialogContent class="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Riwayat Bayar — {{ member?.name }}</DialogTitle>
        </DialogHeader>
        <div class="max-h-[60vh] overflow-auto rounded-md border border-border">
          <table class="w-full text-sm tabular-nums">
            <thead class="bg-muted/50 text-xs text-muted-foreground">
              <tr>
                <th class="px-3 py-2 text-left">No. Nota</th>
                <th class="px-3 py-2 text-left">Tanggal</th>
                <th class="px-3 py-2 text-left">Periode</th>
                <th class="px-3 py-2 text-right">Jumlah</th>
                <th class="px-3 py-2 text-left">Aksi</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!history.length">
                <td colspan="5" class="px-3 py-6 text-center text-muted-foreground">{{ historyLoading ? 'Memuat…' : 'Belum ada pembayaran' }}</td>
              </tr>
              <template v-for="p in history" :key="p.id">
                <tr class="border-t border-border" :class="p.is_void ? 'text-muted-foreground line-through' : ''">
                  <td class="px-3 py-1.5 font-mono">{{ p.receipt_no }}</td>
                  <td class="px-3 py-1.5">{{ new Date(p.paid_at).toLocaleString('id-ID') }}</td>
                  <td class="px-3 py-1.5">{{ formatDate(p.period_from) }} – {{ formatDate(p.period_to) }} ({{ p.months }} bln)</td>
                  <td class="px-3 py-1.5 text-right">{{ formatCurrency(p.amount) }}</td>
                  <td class="px-3 py-1 no-underline">
                    <div class="flex gap-1">
                      <Button size="sm" variant="outline" @click="printMemberReceipt(p)">Cetak</Button>
                      <Button v-if="authStore.isAdmin && !p.is_void" size="sm" variant="ghost" class="text-destructive" @click="startVoid(p)">Batalkan</Button>
                    </div>
                  </td>
                </tr>
                <tr v-if="p.is_void" class="text-xs text-muted-foreground">
                  <td colspan="5" class="px-3 pb-1.5">Dibatalkan: {{ p.void_reason }}</td>
                </tr>
                <tr v-if="voiding?.id === p.id">
                  <td colspan="5" class="px-3 pb-2">
                    <form class="flex items-center gap-2" @submit.prevent="confirmVoid">
                      <input v-model="voidReason" class="form-control flex-1" placeholder="Alasan pembatalan" maxlength="500" aria-label="Alasan pembatalan">
                      <Button type="submit" size="sm" variant="destructive" :disabled="!voidReason.trim() || saving">Batalkan pembayaran</Button>
                      <Button type="button" size="sm" variant="outline" @click="voiding = null">Tutup</Button>
                    </form>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </DialogContent>
    </Dialog>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { toast } from 'vue-sonner'
import { Button } from '~/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '~/components/ui/dialog'
import { memberReceiptDoc, printMemberReceipt } from '~/composables/useMemberReceipt'

const props = defineProps({
  vehicleTypes: { type: Array, default: () => [] },
})
const emit = defineEmits(['paid'])

const { fetchApi } = useApi()
const { formatCurrency, formatDate } = useFormatters()
const authStore = useAuthStore()

const member = ref(null)
const payOpen = ref(false)
const months = ref(1)
const amount = ref(0)
const notes = ref('')
const saving = ref(false)
const receipt = ref(null)

const fee = computed(() => props.vehicleTypes.find((v) => v.id === member.value?.vehicle_type_id)?.member_monthly_fee || 0)
const defaultAmount = computed(() => fee.value * (months.value || 0))
const canPay = computed(() =>
  !saving.value && months.value >= 1 && months.value <= 24
  && (authStore.isAdmin ? amount.value >= 0 && amount.value !== '' : fee.value > 0),
)
// Amount follows the fee until an admin types their own.
watch(defaultAmount, (v) => { amount.value = v })

function openPay(row) {
  member.value = row
  months.value = 1
  amount.value = defaultAmount.value
  notes.value = ''
  receipt.value = null
  payOpen.value = true
}

async function pay() {
  if (!canPay.value) return
  saving.value = true
  try {
    receipt.value = await fetchApi(`/api/members/${member.value.id}/payments`, {
      method: 'POST',
      body: JSON.stringify({
        months: months.value,
        amount: authStore.isAdmin ? amount.value : undefined,
        notes: notes.value || null,
      }),
    })
    toast.success(`Pembayaran tersimpan, berlaku sampai ${formatDate(receipt.value.period_to)}`)
    printMemberReceipt(receipt.value)
    emit('paid')
  } catch (e) {
    toast.error(`Gagal menyimpan pembayaran: ${e.message}`)
  } finally {
    saving.value = false
  }
}

const historyOpen = ref(false)
const historyLoading = ref(false)
const history = ref([])
const voiding = ref(null)
const voidReason = ref('')

async function loadHistory() {
  historyLoading.value = true
  try {
    history.value = await fetchApi(`/api/members/${member.value.id}/payments`)
  } catch (e) {
    toast.error(`Gagal memuat riwayat: ${e.message}`)
  } finally {
    historyLoading.value = false
  }
}

function openHistory(row) {
  member.value = row
  history.value = []
  voiding.value = null
  historyOpen.value = true
  loadHistory()
}

function startVoid(p) {
  voiding.value = p
  voidReason.value = ''
}

async function confirmVoid() {
  saving.value = true
  try {
    const res = await fetchApi(`/api/member-payments/${voiding.value.id}/void`, {
      method: 'POST',
      body: JSON.stringify({ reason: voidReason.value.trim() }),
    })
    if (res.validity_adjusted) toast.success(`Dibatalkan. Berlaku sampai kembali ke ${formatDate(res.member_valid_until)}`)
    else toast.warning('Dibatalkan. Masa berlaku member tidak diubah — koreksi manual bila perlu (Edit member).')
    voiding.value = null
    await loadHistory()
    emit('paid')
  } catch (e) {
    toast.error(`Gagal membatalkan: ${e.message}`)
  } finally {
    saving.value = false
  }
}

defineExpose({ openPay, openHistory })
</script>
