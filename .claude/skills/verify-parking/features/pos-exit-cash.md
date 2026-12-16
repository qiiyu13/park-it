# POS kiosk — exit with cash

The cashier at an exit booth scans/types a ticket, sees the fee, takes cash, and the
transaction completes (receipt print + barrier open follow via hardware).

## Sub-features

- `worker-checkin` — "Belum ada petugas" dialog: pick a worker, **Mulai shift**.
- `ticket-lookup` — type the ticket in the scan box, Enter → fee, entry time, photos.
- `pay-cash` — **F1 Tunai** → cash dialog (`#pos-cash-amount`, quick amounts 1..n) →
  **Enter Terima pembayaran** → change shown, transaction `COMPLETED`.
- `lost-ticket` — type `xxxxx`/`xxxxxx` (5 or 6 x) → lost-ticket dialog (`#pos-lost-plate`, …).
- `manual-open` — **F11 Buka tanpa karcis** → dialog "Buka Palang Tanpa Karcis": supervisor
  username/password + exactly one of 4 reasons (`getByRole('radio', { name: … })`:
  Los Palang (Kondisi Ramai) · Tamu Manajemen / VIP / Dinas · Kendaraan Darurat · Uji Palang (Teknisi));
  no free text, API rejects anything else (422). Needs the booth bridge to actually open, see Gotchas.
- `reset` — **Reset** button under the scan box clears typed/scanned text and plate; no API call.
- `mode-setor` — **Mode setor karcis: mati/AKTIF** toggle on the idle screen (banner while on).
  For close-of-day scanning of tickets collected during los palang: payment recorded, barrier
  never opens; pay button reads **Terima pembayaran**; toast "Lunas tercatat, palang tidak dibuka".
  Without the mode, the after-payment screen (auto-open off) also offers "Lunas tanpa buka palang".
- Status bar: Pos / Pembaca kartu / Printer struk lights.

## How to get to it (user POV)

- Sidebar → **POS Kiosk** (route `/pos`), as operator or admin.

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: baseline plus an active ticket (only gate hardware creates one):

```bash
bin/sql.sh -c "insert into parking_transactions (barcode, entry_time, gate_in_id, status, is_lost_ticket, vehicle_type_id)
  select 'T0001', now() - interval '2 hours', (select id from gates where direction='IN' limit 1), 'ACTIVE', false,
         (select id from vehicle_types where code='MBL')"
```

- **Open.** `login(p, 'operator', 'operator123')`, `p.goto(WEB + '/pos')`. If `Belum ada petugas`
  shows, click the worker (`Operator Satu`) then `Mulai shift`. With one OUT gate the lane is
  auto-selected (no booth registration needed).
- **Lookup.** Fill `form[aria-labelledby=pos-ticket-label] input` with `T0001`, press Enter. Fee for 2 h Mobil appears.
- **Pay.** Press `F1`; dialog `aria-labelledby=pos-cash-title` opens; fill `#pos-cash-amount`; press Enter.
- **Proof.** Screenshot before/after; `bin/sql.sh -c "select status, fee, payment_method, operator_id from parking_transactions where barcode='T0001'"`
  → `COMPLETED`, the fee shown, `CASH`, the worker's id.

## Gotchas

- No booth bridge runs here (`ws://localhost:5678`), so after payment the POS shows a
  "Booth bridge tidak terhubung" error instead of opening the barrier, and the Pos light is red.
  The transaction is still completed — assert it in the DB; do not claim a barrier opened.
- F11 manual open refuses without the booth bridge ("Booth bridge tidak terhubung — palang
  tidak bisa dibuka dari POS ini"); the API side (`/api/gates/{id}/manual-open` 422 without reason)
  is covered by `api/tests/test_gate_control_routes.py`.
- Receipt printing is queued to ARQ; no worker runs here, so nothing prints.
- Fee depends on `entry_time`; keep the 2-hour offset to get a deterministic hourly fee.
- Site setting `cash_auto_open=true` (default and Ada Weleri): payment = **Enter** on
  "Terima & buka palang" (no cash dialog); with Mode setor on the same button reads "Terima pembayaran".
- Proven 2026-12-16: Mode setor payment → COMPLETED/CASH in DB, no open attempted; Reset clears input;
  manual-open dialog shows the 4 reasons. Plain cash exit with barrier open still not driven.
