# Member (RFID members, Excel, paid membership)

Admins manage RFID members, move them in and out of Excel, and take membership fee
payments with an 80 mm receipt.

## Sub-features

- `crud` — list / add / edit members (card number, name, plate, vehicle type, validity).
- `excel-export` — **Export Excel** → `Member_<date>.xlsx` (re-importable as-is).
- `excel-template` — template with example row, hidden `Daftar` sheet for the Jenis dropdown, Petunjuk sheet.
- `excel-import` — **Import Excel** → dialog "Import Member dari Excel": preview (dry run), then **Simpan**;
  all-or-nothing, errors listed per row.
- `pay` — row action **Bayar** → payment dialog (months, amount from vehicle type `member_monthly_fee`),
  receipt `MBR-YYMMDD-####`; history "Riwayat Bayar — <name>", void with reason.

## How to get to it (user POV)

- Sidebar → **Member** (route `/member`), as admin.

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: baseline (member Budi Santoso `W12345678`). For `pay`, a monthly fee on the type:
`bin/sql.sh -c "update vehicle_types set member_monthly_fee=150000 where code='MBL'"`.

- **Export.** `Promise.all([p.waitForEvent('download'), p.getByRole('button', { name: 'Export Excel' }).click()])` → save to `$EVIDENCE`;
  openpyxl: row 1 headers, `A2` = `W12345678` as text.
- **Import.** Edit the exported file (add a row with a new card), click `Import Excel`, set the file
  input in the dialog (`setInputFiles`), check the preview counts, click `Simpan`.
  `bin/sql.sh -c "select count(*) from members"` increases by one.
- **Pay.** Click `Bayar` on Budi's row, confirm; `bin/sql.sh -c "select receipt_no, amount, is_void from member_payments"`.
- **Proof.** Screenshots of preview + result; DB rows; the saved xlsx.

## Gotchas

- Import is all-or-nothing: one bad row (duplicate card, bad date) → nothing saved, errors shown. Good negative test.
- Card numbers are text; leading zeros must survive the round trip.
- The receipt prints through the booth/worker; here only the dialog + DB row are observable.
- Not yet driven end to end with this skill.
