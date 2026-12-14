# Personel (user accounts)

Admins manage login accounts (admin / supervisor / operator) on the Personel page: create,
edit, and delete. Deleting a user who appears in history (parking transactions, shifts) does
not remove the row; it deactivates them (no login, hidden from shift workers) and says so.

## Sub-features

- `create` — "+ Tambah Pengguna" dialog: Username, Nama Lengkap, Role, Password, Telepon, Aktif.
- `edit` — pencil icon (`title="Edit"`) on a row, same dialog.
- `delete-plain` — trash icon (`title="Hapus"`), confirm "Hapus" → row removed, toast "Pengguna <u> dihapus".
- `delete-with-history` — same action on a user with transactions → toast "… punya riwayat
  transaksi, jadi dinonaktifkan …", row stays with status **Nonaktif** (was a 500 before `6c476cd`).

## How to get to it (user POV)

- Sidebar → **Personil** (route `/personnel`), as admin.

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: baseline; for `delete-with-history`, `operator` owns a transaction and is active:

```bash
bin/sql.sh -c "update users set is_active=true where username='operator'"
bin/sql.sh -c "insert into parking_transactions (barcode, entry_time, gate_in_id, status, is_lost_ticket, operator_id)
  select 'VERIF-1', now(), (select id from gates where direction='IN' limit 1), 'ACTIVE', false,
         (select id from users where username='operator')"
```

- **Open.** `login(p)`, `p.goto(WEB + '/personnel')`. Table lists Administrator and Operator Satu.
- **Create.** Click `+ Tambah Pengguna`; in `getByRole('dialog')` fill `label:has-text("Username") + input`,
  `label:has-text("Nama Lengkap") + input`, `input[type=password]`; click `Simpan`. A row with the username appears.
- **Delete plain.** In that row click `button[title="Hapus"]`, then the dialog's `Hapus`.
  `toastText(p, /dihapus/)`; the row detaches; `bin/sql.sh -c "select count(*) from users where username='<u>'"` → `0`.
- **Delete with history.** Same on the `operator` row. `toastText(p, /dinonaktifkan/)`; the row shows
  `Nonaktif`; `bin/sql.sh -c "select is_active from users where username='operator'"` → `f`.
- **Proof.** `node drives/personnel.mjs` does all of the above (resets `operator` first) and
  writes `personnel-01..05-*.png` to `$EVIDENCE`; exit 0 + `PASS personnel`.

## Gotchas

- `operator` stays deactivated after a run; the drive re-activates it at start.
- Two toasts stack ("Pengguna dibuat" can still be visible during the next step); always wait by text.
- The deactivate message comes from the API response — an old frontend build shows the
  generic "Pengguna … dihapus" toast even when the user was only deactivated. Check `is_active` in the DB.
- The row status column reads `Aktif` / `Nonaktif`; the worker picker (`/api/users/workers`) hides inactive users.
