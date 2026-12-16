# E-Parking v2 verification map

Maintained source for verifying user-facing behavior of the web UI. Read this index, then
use the matching feature file as the recipe. When a feature has several entry points, a proof
that drives only one of them is incomplete.

## Baseline preconditions

- Instance launched with `bin/up.sh` (fresh DB, seeded) and `bin/doctor.sh` exits 0.
- Seed data: users `admin/admin123` (admin) and `operator/operator123` (Operator Satu);
  vehicle types Motor (MTR) and Mobil (MBL); shifts Pagi/Sore/Malam; member Budi Santoso
  card `W12345678`; gates `GIN01` (IN, compass) and `GOUT01` (OUT); `setup_complete=true`.
- Never drive an instance this run did not start (check the `doctor.sh` marker).

## Driving conventions

- Log in through the form with `login(p)` from `bin/lib.mjs`; never set cookies by hand.
- Prefer visible labels, placeholders, `title=` attributes, dialog roles and the POS `#pos-*`
  ids over DOM position. UI text is Indonesian.
- Wait for toasts by content (`toastText(p, /…/)`); stale toasts stay on screen.
- Preconditions the UI cannot create go through `bin/sql.sh` and are stated in the recipe.
- Screenshot before and after the action into `$EVIDENCE`; check DB side effects.

## Features

| Feature | File | Status |
|---|---|---|
| Personel (users: create, delete, deactivate-with-history) | [personnel.md](personnel.md) | proven by `drives/personnel.mjs` |
| POS kiosk exit: ticket lookup + cash payment, Reset, Mode setor karcis, Buka Palang Tanpa Karcis | [pos-exit-cash.md](pos-exit-cash.md) | Mode setor payment + Reset + dialog driven 2026-12-16 |
| Pembersihan Tiket (bulk Batal of hanging tickets) | [tickets-cleanup.md](tickets-cleanup.md) | driven 2026-12-16 |
| Laporan exports (Excel/PDF/CSV) | [reports-export.md](reports-export.md) | recipe, not yet driven |
| Member + Excel import/export + iuran | [members.md](members.md) | recipe, not yet driven |
| Perangkat (gates, booths, printers, serial) | [devices.md](devices.md) | recipe, not yet driven |

Not coverable here (hardware): barrier opening, ticket/receipt printing, RFID/e-money
reads, entrance gate daemons. Verify those on a site machine, not in this instance.
