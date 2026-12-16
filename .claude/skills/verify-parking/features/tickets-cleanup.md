# Pembersihan Tiket (bulk Batal)

Owner/admin closes tickets left "inside" after a los-palang period (cars left without a scan)
in one go: every ACTIVE ticket that entered in a time window becomes VOID (shown "Void (Batal)"),
fee 0, note = the reason, one TRANSACTION_VOID audit entry per ticket. Revenue (COMPLETED only)
is unchanged. Single-ticket Batal stays in the transaction detail dialog.

## Sub-features

- `count` — dry run: "Hitung tiket" shows how many ACTIVE tickets entered in the window.
- `apply` — "Batalkan N tiket" voids them; toast "N tiket dibatalkan".
- Reason pre-fills as `Los Palang (Jam HH.MM–HH.MM)` from the chosen times (SOP wording), editable.
- Guards: end after start, end not in the future, max 5000 tickets.

## How to get to it (user POV)

- Sidebar → **Transaksi** (`/transaksi`), tab Transaksi Parkir, button **Pembersihan Tiket** (admin only).

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: ACTIVE tickets in a past window (only gate hardware creates them), e.g.

```bash
bin/sql.sh -c "insert into parking_transactions (barcode, entry_time, gate_in_id, status, is_lost_ticket)
  select 'LP'||g, timestamptz '2026-12-15 11:00+07' + (g||' minutes')::interval,
         (select id from gates where direction='IN' limit 1), 'ACTIVE', false from generate_series(1,12) g"
```

- `login(p)`, `p.goto(WEB + '/transaksi')`, click `Pembersihan Tiket`.
- In `getByRole('dialog')`: fill `input[type=datetime-local]` nth(0)/nth(1) (`2026-12-15T11:00`, `…T12:00`),
  dispatch `change` on the second so the reason pre-fills; check `#bulk-reason`.
- Click `Hitung tiket` → text "12 tiket aktif pada rentang ini"; click `Batalkan 12 tiket` → `toastText(p, /dibatalkan/)`.
- Proof: `bin/sql.sh -c "select status, count(*), sum(fee) from parking_transactions where barcode like 'LP%' group by 1"`
  → `VOID|12|0`; audit rows `action='TRANSACTION_VOID'`.

## Gotchas

- datetime-local values are local (browser TZ Asia/Jakarta via `open()`); the page sends ISO with offset.
- Tickets paid between count and apply are skipped (count vs `voided` can differ by design).
- API: `POST /api/transactions/bulk-void` `{entry_from, entry_to, reason, dry_run}`; covered by `api/tests/test_bulk_void.py`.
