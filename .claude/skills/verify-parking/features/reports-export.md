# Laporan — report exports

Admins view reports by tab and download them as Excel/PDF/CSV. Every Excel export shares one
layout (`api/app/services/xlsx_style.py`): title block, KPI strip, Excel Table, formula
totals (`SUBTOTAL`), Accounting format, print setup.

## Sub-features

- Tabs: Ringkasan, Aktivitas Pintu, Log Akses, Per Pos Keluar, Per Shift, Pendapatan,
  Karcis Hilang, Daftar Member, Pembayaran Member.
- `summary-export` — Ringkasan → **Export CSV / Export Excel / Export PDF**
  (`Ringkasan_Laporan_<from>_<to>.<ext>`).
- `revenue-export` — Pendapatan daily (month) / yearly exports.
- `access-export` — Log Akses export.
- `member-payments-export` — Pembayaran Member export.

## How to get to it (user POV)

- Sidebar → **Laporan** (route `/report`), as admin; pick a tab and date range.

## Driving it with Playwright (`bin/lib.mjs`)

Preconditions: baseline plus at least one completed transaction in the range (insert as in
`pos-exit-cash.md` with `status='COMPLETED'`, `exit_time`, `fee`, `gate_out_id`, `payment_method='CASH'`).

- **Open.** `login(p)`, `p.goto(WEB + '/report')`, select the tab by its label.
- **Download.** `const [d] = await Promise.all([p.waitForEvent('download'), p.getByRole('button', { name: 'Export Excel' }).click()])`;
  `await d.saveAs(EVIDENCE + '/' + d.suggestedFilename())`.
- **Proof.** Open the file: `python3 -c "import openpyxl; wb=openpyxl.load_workbook('<file>'); print(wb.sheetnames)"`
  and recalc-render: `soffice --headless --convert-to pdf --outdir $EVIDENCE <file>` then view the PDF —
  totals must show numbers (formulas carry no cached value until recalculated).

## Gotchas

- Totals are formulas; `openpyxl` with `data_only=True` reads `None` until LibreOffice/Excel recalcs.
  Convert with `soffice --headless --calc --convert-to xlsx` first to read computed values.
- The daily revenue workbook opens on a protected **Ringkasan** sheet linked to booth sheets.
- Structure (unique table headers, no merged cells, `fullCalcOnLoad`) is unit-tested in
  `api/tests/test_xlsx_exports.py`; this recipe proves the user path and rendering.
- Not yet driven end to end with this skill.
