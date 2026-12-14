// Journey: Personel page. Create a user, delete a user without history (row gone),
// delete a user with history (kept, shown Nonaktif, explanatory toast).
// Precondition for the last part: `operator` owns a parking transaction (created via
// bin/sql.sh below, since only gate hardware creates transactions).
// Run:  node .claude/skills/verify-parking/drives/personnel.mjs
import { execFileSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { open, login, shot, toastText, WEB } from '../bin/lib.mjs'

const bin = resolve(dirname(fileURLToPath(import.meta.url)), '../bin')
const sql = (q) => execFileSync(`${bin}/sql.sh`, ['-c', q]).toString().trim()
const fail = (m) => { console.error(`FAIL: ${m}`); process.exitCode = 1 }

const temp = `verif${Date.now() % 100000}`
sql(`update users set is_active = true where username = 'operator'`)  // reruns start from an active operator
sql(`insert into parking_transactions (barcode, entry_time, gate_in_id, status, is_lost_ticket, operator_id)
     select 'VERIF-${temp}', now(), (select id from gates where direction='IN' limit 1), 'ACTIVE', false,
            (select id from users where username='operator')`)

const { b, p } = await open()
try {
  await login(p)
  await p.goto(`${WEB}/personnel`, { waitUntil: 'networkidle' })
  await shot(p, 'personnel-01-list')

  // Create
  await p.getByRole('button', { name: '+ Tambah Pengguna' }).click()
  const dlg = p.getByRole('dialog')
  await dlg.locator('label:has-text("Username") + input').fill(temp)
  await dlg.locator('label:has-text("Nama Lengkap") + input').fill('Pengguna Uji')
  await dlg.locator('input[type=password]').fill('rahasia123')
  await shot(p, 'personnel-02-create-form')
  await dlg.getByRole('button', { name: 'Simpan' }).click()
  const row = p.locator('tr', { hasText: temp })
  await row.waitFor()
  await shot(p, 'personnel-03-created')

  // Delete a user without history -> row disappears
  await row.locator('button[title="Hapus"]').click()
  await p.getByRole('dialog').getByRole('button', { name: 'Hapus' }).click()
  const t1 = await toastText(p, /dihapus/)
  await row.waitFor({ state: 'detached', timeout: 10000 }).catch(() => fail(`${temp} still listed`))
  console.log(`toast: ${t1}`)
  if (!t1) fail('no "dihapus" toast')
  await shot(p, 'personnel-04-deleted')
  if (sql(`select count(*) from users where username='${temp}'`) !== '0') fail('user row still in DB')

  // Delete a user WITH history -> kept as Nonaktif
  const opRow = p.locator('tr', { hasText: 'operator' }).first()
  await opRow.locator('button[title="Hapus"]').click()
  await p.getByRole('dialog').getByRole('button', { name: 'Hapus' }).click()
  const t2 = await toastText(p, /dinonaktifkan/)
  console.log(`toast: ${t2}`)
  if (!/dinonaktifkan/.test(t2)) fail(`expected "dinonaktifkan" toast, got: ${t2}`)
  await p.locator('tr', { hasText: 'operator' }).first().getByText('Nonaktif').waitFor({ timeout: 10000 })
    .catch(() => fail('operator row not shown as Nonaktif'))
  await shot(p, 'personnel-05-deactivated')
  const db = sql(`select is_active from users where username='operator'`)
  console.log(`db: operator is_active=${db}`)
  if (db !== 'f') fail('operator should be inactive in DB')
} catch (e) {
  await shot(p, 'personnel-99-error').catch(() => {})
  fail(e.message)
} finally {
  await b.close()
}
if (!process.exitCode) console.log('PASS personnel')
