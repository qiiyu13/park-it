<template>
  <Dialog :open="modelValue" @update:open="$emit('update:modelValue', $event)">
    <DialogContent class="max-w-lg">
      <DialogHeader>
        <DialogTitle>{{ title }}</DialogTitle>
      </DialogHeader>

      <form class="space-y-6 max-h-[60vh] overflow-y-auto pr-1" @submit.prevent="handleSubmit">
        <fieldset
          v-for="(group, gIdx) in groups"
          :key="group.title || gIdx"
          class="space-y-4"
          :class="group.title ? 'rounded-lg border border-border p-4' : ''"
        >
          <legend
            v-if="group.title"
            class="px-1.5 text-xs font-semibold text-muted-foreground"
          >
            {{ group.title }}
          </legend>

          <div v-for="field in group.items.filter(isVisible)" :key="field.prop" class="space-y-2">
            <label class="text-sm font-medium text-foreground">
              {{ typeof field.label === 'function' ? field.label(formData) : field.label }}
              <span v-if="field.required" class="text-destructive">*</span>
            </label>

            <!-- Text / Number / Password -->
            <Input
              v-if="field.type === 'text' || field.type === 'number' || field.type === 'password'"
              v-model="formData[field.prop]"
              :type="field.type === 'password' ? 'password' : (field.inputType || 'text')"
              :placeholder="field.placeholder || ''"
              :disabled="field.disabled"
            />

            <!-- Textarea -->
            <textarea
              v-else-if="field.type === 'textarea'"
              v-model="formData[field.prop]"
              :rows="field.rows || 3"
              :placeholder="field.placeholder || ''"
              :disabled="field.disabled"
              class="form-control w-full"
            />

            <!-- Select -->
            <select
              v-else-if="field.type === 'select'"
              v-model="formData[field.prop]"
              :disabled="field.disabled"
              class="form-control w-full"
            >
              <option value="" disabled>{{ field.placeholder || 'Pilih...' }}</option>
              <option v-for="opt in field.options" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </option>
            </select>

            <!-- Boolean / Switch -->
            <div v-else-if="field.type === 'boolean'" class="flex items-center gap-3">
              <button
                type="button"
                :class="[
                  'relative inline-flex h-7 w-12 shrink-0 cursor-pointer items-center rounded-full border border-border px-0.5 transition-colors duration-150',
                  formData[field.prop] ? 'bg-primary' : 'bg-muted',
                ]"
                @click="formData[field.prop] = !formData[field.prop]"
              >
                <span
                  :class="[
                    'pointer-events-none inline-block h-5 w-5 rounded-full border border-border bg-surface transition-transform',
                    formData[field.prop] ? 'translate-x-5' : 'translate-x-0',
                  ]"
                />
              </button>
              <span class="text-sm text-foreground">
                {{ formData[field.prop] ? 'Ya' : 'Tidak' }}
              </span>
            </div>

            <!-- IP scan (TCP host with LAN discovery button) -->
            <div v-else-if="field.type === 'ip-scan'" class="space-y-1">
              <div class="flex gap-2">
                <select
                  v-if="ipScanResults[field.prop]?.length"
                  class="form-control w-40 text-xs font-mono"
                  @change="(e) => { formData[field.prop] = e.target.value }"
                >
                  <option value="">— hasil scan —</option>
                  <option v-for="c in ipScanResults[field.prop]" :key="c.host" :value="c.host">
                    {{ c.host }}{{ c.confirmed ? ' ✓' : '' }} · {{ Math.round(c.latency_ms) }}ms
                  </option>
                </select>
                <Input
                  v-model="formData[field.prop]"
                  :placeholder="field.placeholder || ''"
                  :disabled="field.disabled"
                  class="flex-1"
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  :disabled="ipScanning[field.prop]"
                  @click="scanIpField(field)"
                >
                  {{ ipScanning[field.prop] ? 'Memindai…' : 'Scan LAN' }}
                </Button>
              </div>
              <p v-if="ipScanError[field.prop]" class="text-xs text-destructive">
                {{ ipScanError[field.prop] }}
              </p>
            </div>

            <!-- Time: 24-hour jam/menit dropdowns. The native time input
                 follows the PC locale (AM/PM on an English Windows/Ubuntu). -->
            <div v-else-if="field.type === 'time'" class="flex items-center gap-2">
              <select
                :value="timePart(field.prop, 0)"
                :disabled="field.disabled"
                class="form-control w-24 font-mono"
                :aria-label="`${field.label} jam`"
                @change="setTimePart(field.prop, 0, $event.target.value)"
              >
                <option value="" disabled>Jam</option>
                <option v-for="h in HOURS" :key="h" :value="h">{{ h }}</option>
              </select>
              <span class="font-mono text-lg">:</span>
              <select
                :value="timePart(field.prop, 1)"
                :disabled="field.disabled"
                class="form-control w-24 font-mono"
                :aria-label="`${field.label} menit`"
                @change="setTimePart(field.prop, 1, $event.target.value)"
              >
                <option value="" disabled>Menit</option>
                <option v-for="m in MINUTES" :key="m" :value="m">{{ m }}</option>
              </select>
              <span class="text-xs text-muted-foreground">(24 jam)</span>
            </div>

            <!-- Date -->
            <Input
              v-else-if="field.type === 'date'"
              v-model="formData[field.prop]"
              type="date"
              :disabled="field.disabled"
            />

            <!-- Validation error -->
            <p v-if="errors[field.prop]" class="text-xs text-destructive">
              {{ errors[field.prop] }}
            </p>
          </div>
        </fieldset>
      </form>

      <DialogFooter>
        <Button variant="outline" @click="handleClose">Batal</Button>
        <Button :disabled="submitting" @click="handleSubmit">
          {{ submitting ? 'Menyimpan...' : 'Simpan' }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>

<script setup>
import { computed, nextTick, reactive, watch } from 'vue'
import { Button } from '~/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '~/components/ui/dialog'
import { Input } from '~/components/ui/input'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: 'Form' },
  /**
   * Either a flat field array (legacy):
   *   [{prop, label, type, ...}, ...]
   *
   * or a grouped form for entities with many fields:
   *   [
   *     { group: 'Identitas', items: [{prop, label, ...}, ...] },
   *     { group: 'Kontak',    items: [...] },
   *   ]
   */
  fields: { type: Array, required: true },
  initialData: { type: Object, default: () => ({}) },
  submitting: { type: Boolean, default: false },
})

const emit = defineEmits(['update:modelValue', 'submit'])

// Normalise fields into the grouped form so the template has one shape.
const groups = computed(() => {
  if (!props.fields.length) return []
  const first = props.fields[0]
  const isGrouped = first && typeof first === 'object' && 'group' in first && Array.isArray(first.items)
  if (isGrouped) {
    return props.fields.map((g) => ({ title: g.group, items: g.items }))
  }
  return [{ title: '', items: props.fields }]
})

const flatFields = computed(() => groups.value.flatMap((g) => g.items))

// field.showIf(formData) hides a field (and skips its validation) when false.
function isVisible(field) {
  return !field.showIf || field.showIf(formData)
}

const formData = reactive({})

const pad2 = (n) => String(n).padStart(2, '0')
const HOURS = Array.from({ length: 24 }, (_, i) => pad2(i))
const MINUTES = Array.from({ length: 60 }, (_, i) => pad2(i))

// "HH:MM" or "HH:MM:SS" -> part 0 (jam) / 1 (menit)
function timePart(prop, idx) {
  return String(formData[prop] || '').split(':')[idx] || ''
}

function setTimePart(prop, idx, value) {
  const parts = [timePart(prop, 0) || '00', timePart(prop, 1) || '00']
  parts[idx] = value
  formData[prop] = `${parts[0]}:${parts[1]}`
}
const errors = reactive({})
const ipScanning = reactive({})
const ipScanResults = reactive({})
const ipScanError = reactive({})

const { fetchApi } = useApi()

async function scanIpField(field) {
  ipScanning[field.prop] = true
  ipScanError[field.prop] = ''
  ipScanResults[field.prop] = []
  try {
    const octets = (formData[field.prop] || '').split('.')
    const prefix = octets.length === 4 ? octets.slice(0, 3).join('.') : '192.168.1'
    const port = (field.portProp && Number(formData[field.portProp])) || 5000
    const res = await fetchApi('/api/setup/discover-gates', {
      method: 'POST',
      body: JSON.stringify({ subnet: `${prefix}.0/24`, port }),
    })
    ipScanResults[field.prop] = res.candidates || []
    if (!ipScanResults[field.prop].length) {
      ipScanError[field.prop] = `Tidak ada controller ditemukan di ${prefix}.0/24 — cek kabel LAN atau isi IP manual.`
    }
  } catch (err) {
    ipScanError[field.prop] = `Gagal scan: ${err.message}`
  } finally {
    ipScanning[field.prop] = false
  }
}

watch(
  () => props.modelValue,
  async (val) => {
    if (val) {
      await nextTick()
      Object.keys(errors).forEach((k) => delete errors[k])
      for (const field of flatFields.value) {
        formData[field.prop] =
          props.initialData[field.prop] ?? field.default ?? (field.type === 'boolean' ? false : '')
      }
      if (props.initialData.id != null) {
        formData.id = props.initialData.id
      } else {
        delete formData.id
      }
    }
  },
  { immediate: true },
)

function handleClose() {
  emit('update:modelValue', false)
}

function validate() {
  let valid = true
  Object.keys(errors).forEach((k) => delete errors[k])
  for (const field of flatFields.value.filter(isVisible)) {
    if (field.required) {
      const val = formData[field.prop]
      if (val === undefined || val === null || val === '') {
        errors[field.prop] = `${typeof field.label === 'function' ? field.label(formData) : field.label} wajib diisi`
        valid = false
      }
    }
  }
  return valid
}

function handleSubmit() {
  if (!validate()) return
  emit('submit', { ...formData })
}
</script>
