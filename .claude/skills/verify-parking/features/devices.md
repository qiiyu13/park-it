# Perangkat (devices)

Admins configure the site's hardware: gates (controller host/port, relay, printer, camera,
RFID), booth POS registrations (code + PC IP + default exit gate), cameras, printers, and
USB-serial device installation.

## Sub-features

- Tabs: Ringkasan, Gates, Booth POS, Kamera, Printer, E-Money Reader, Alat Serial.
- `gate-edit` — per-gate form incl. **Printer (perangkat)** select (`hardware_config.printer_id`).
- `booth` — booth code, IP (POS lane auto-detect by client IP), default exit gate.
- `printer` — add/edit (NETWORK ip:9100 / SERIAL / BOOTH), **test print** (`POST /api/printers/{id}/test`).
- `serial` — Alat Serial: Deteksi lists `/dev/ttyUSB*`; **Pasang** writes a udev symlink `/dev/parking-<role>`.
- `gate-test-open` — test open per gate ("Uji palang dari halaman Alat").

## How to get to it (user POV)

- Sidebar → **Perangkat** (route `/device`), as admin; choose the tab.

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: baseline.

- **Gate printer mapping.** Printer tab: add a NETWORK printer; Gates tab: edit `GOUT01`, choose it in
  `Printer (perangkat)`, save. `bin/sql.sh -c "select hardware_config->>'printer_id' from gates where code='GOUT01'"`.
- **Booth.** Booth POS tab: add booth code + IP `127.0.0.1`, default gate `GOUT01`; then `/pos` shows "Terhubung ke …".
- **Proof.** Screenshots of the saved forms and the DB values.

## Gotchas

- Printer test, gate test-open and serial Pasang touch real hardware/root: here they fail
  (no printer at the IP → 502; no controller; `sudo -n` script not allowed for this user).
  Only the request/response handling is observable — never claim a print or a barrier move.
- Alat Serial runs `scripts/detect-serial-devices.sh` via `sudo -n` exactly as sudoers names it
  (no `bash` wrapper, fixed in `a7dfc77`); verify that on a site machine.
- Not yet driven end to end with this skill.
