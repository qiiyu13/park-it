"""One look for every Excel export: title block, KPI strip, styled header,
Excel Table (filter/sort, banded rows), formula totals, number/date formats,
fitted columns and a print setup (A4, fit to page width, header repeated,
page numbers). One font (Calibri), no merged cells.

Usage: ``title_block`` first (``kpis=True`` reserves the KPI strip), append
rows, add the total row with ``subtotal()`` formulas, call ``finish(ws, ...)``,
fill the strip with ``kpi_fill`` and return ``save(wb)``.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.table import Table, TableStyleInfo

from shared.config import get_settings

HEADER_FILL = PatternFill("solid", start_color="1F3A5F")
FONT = "Calibri"
HEADER_FONT = Font(name=FONT, bold=True, color="FFFFFF")
ZEBRA_FILL = PatternFill("solid", start_color="F3F6FA")
TOTAL_FILL = PatternFill("solid", start_color="E2E9F2")
_line = Side(style="thin", color="C9D2DD")
_header_line = Side(style="thin", color="1F3A5F")
BORDER = Border(left=_line, right=_line, top=_line, bottom=_line)
HEADER_BORDER = Border(left=_header_line, right=_header_line, top=_header_line, bottom=_header_line)
TOTAL_BORDER = Border(left=_line, right=_line, top=Side(style="medium", color="1F3A5F"), bottom=_line)

# Accounting layout (zero shows as "-"); headers carry the "(Rp)" unit.
MONEY = '_-* #,##0_-;-* #,##0_-;_-* "-"_-;_-@_-'
MONEY_RP = '_-"Rp"* #,##0_-;-"Rp"* #,##0_-;_-"Rp"* "-"_-;_-@_-'
COUNT = '#,##0;-#,##0;"-"'
DATE = "DD/MM/YYYY"
DATETIME = "DD/MM/YYYY HH:MM"


def printed_at() -> str:
    now = datetime.now(ZoneInfo(get_settings().app_timezone))
    return f"Dicetak {now:%d/%m/%Y %H:%M}"


def title_block(
    ws, title: str, site_name: str, period: str | None = None, *, kpis: bool = False
) -> int:
    """Rows 1-3: report title, site name, period + print time; row 4 blank.
    ``kpis`` reserves rows 5-7 for ``kpi_fill`` (label row, value row, blank).

    Returns the number of rows used (header goes on the next row).
    """
    ws.append([title.upper()])
    ws.append([site_name])
    ws.append([" · ".join(p for p in (period, printed_at()) if p)])
    ws.append([])
    ws["A1"].font = Font(name=FONT, bold=True, size=14, color="1F3A5F")
    ws["A2"].font = Font(name=FONT, bold=True, size=11)
    ws["A3"].font = Font(name=FONT, italic=True, size=9, color="5B6675")
    if kpis:
        for _ in range(3):
            ws.append([])
        return 7
    return 4


def col(c: int) -> str:
    return get_column_letter(c)


def subtotal(c: int, first: int, last: int, fn: int = 109):
    """Filter-aware total of column ``c`` rows first..last; 0 when there are no rows
    (an inverted range would wrap onto the total cell itself)."""
    if last < first:
        return 0
    return f"=SUBTOTAL({fn},{col(c)}{first}:{col(c)}{last})"


def sheet_ref(ws, cell: str) -> str:
    """Cross-sheet reference, quoted: 'Pos Depan'!D12."""
    return "'" + ws.title.replace("'", "''") + "'!" + cell


def kpi_fill(ws, items: list[tuple[str, object, str]], ncols: int | None = None) -> None:
    """Headline numbers in rows 5-6 (reserved by ``title_block(kpis=True)``).

    ``items`` = (label, value or formula, number format). Each KPI spans an equal
    share of the table width with Center Across Selection (no merged cells).
    """
    ncols = ncols or ws.max_column
    n = len(items)
    for i, (label, value, fmt) in enumerate(items):
        start = 1 + round(i * ncols / n)
        end = max(start, round((i + 1) * ncols / n))
        ws.cell(5, start, label)
        ws.cell(6, start, value).number_format = fmt
        for c in range(start, end + 1):
            edge = Side(style="thick", color="FFFFFF")
            for r, font in ((5, Font(name=FONT, size=9, color="5B6675")),
                            (6, Font(name=FONT, bold=True, size=14, color="1F3A5F"))):
                cell = ws.cell(r, c)
                cell.font = font
                cell.fill = ZEBRA_FILL
                cell.alignment = Alignment(horizontal="centerContinuous", vertical="center")
                cell.border = Border(left=edge if c == start else None,
                                     right=edge if c == end else None)
    ws.row_dimensions[5].height = 18
    ws.row_dimensions[6].height = 26


def protect(ws, unlocked: tuple[str, ...] = ()) -> None:
    """Lock a summary/calculation sheet (no password: Review > Unprotect Sheet).
    Filtering, sorting and column widths stay allowed; ``unlocked`` cells stay editable."""
    for ref in unlocked:
        ws[ref].protection = Protection(locked=False)
    p = ws.protection
    p.sheet = True
    p.autoFilter = p.sort = p.formatColumns = p.formatRows = False


def _table_name(ws) -> str:
    base = "Tabel_" + re.sub(r"[^A-Za-z0-9_]", "_", ws.title)
    taken = {name for sheet in ws.parent.worksheets for name in sheet.tables}
    name, n = base, 2
    while name in taken:
        name, n = f"{base}_{n}", n + 1
    return name


def save(wb) -> bytes:
    """Serialize; formulas carry no cached value, so Excel recalculates on open."""
    wb.calculation.fullCalcOnLoad = True
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _display_len(value, fmt: str | None) -> int:
    if value is None:
        return 0
    if isinstance(value, datetime):
        return 16
    if isinstance(value, date):
        return 10
    if isinstance(value, str) and value.startswith("="):
        return 12  # a formula: its text says nothing about the shown value
    if isinstance(value, (int, float)):
        return len(f"{value:,.0f}") if fmt in (MONEY, COUNT) else len(str(value))
    return max(len(line) for line in str(value).split("\n"))


def finish(
    ws,
    *,
    header_rows: tuple[int, ...],
    total_rows: tuple[int, ...] = (),
    money_cols: tuple[int, ...] = (),
    count_cols: tuple[int, ...] = (),
    date_cols: tuple[int, ...] = (),
    datetime_cols: tuple[int, ...] = (),
    text_cols: tuple[int, ...] = (),
    widths: dict[int, float] | None = None,
    landscape: bool | None = None,
    zebra: bool = True,
    table: bool = True,
) -> None:
    """Style a finished sheet. Columns are 1-based indexes.

    ``table``: the last header row + data rows (everything above the first total
    row) become an Excel Table — filter buttons, banded rows that follow new rows.
    Header names must be unique non-empty text. Skipped when there is no data.
    """
    last_header = max(header_rows)
    ncols = ws.max_column
    last_data = (min(total_rows) if total_rows else ws.max_row + 1) - 1
    with_table = table and last_data > last_header
    if with_table:
        ref = f"A{last_header}:{col(ncols)}{last_data}"
        tab = Table(displayName=_table_name(ws), ref=ref)
        tab.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
        ws.add_table(tab)
        zebra = False  # the table style bands rows, including rows typed in later
    formats = {
        **dict.fromkeys(money_cols, MONEY),
        **dict.fromkeys(count_cols, COUNT),
        **dict.fromkeys(date_cols, DATE),
        **dict.fromkeys(datetime_cols, DATETIME),
        **dict.fromkeys(text_cols, "@"),
    }

    for r in header_rows:
        ws.row_dimensions[r].height = 30
        for c in range(1, ncols + 1):
            cell = ws.cell(r, c)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = HEADER_BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    data_index = 0
    for r in range(last_header + 1, ws.max_row + 1):
        is_total = r in total_rows
        row_empty = all(ws.cell(r, c).value is None for c in range(1, ncols + 1))
        if row_empty and not is_total:
            continue
        for c in range(1, ncols + 1):
            cell = ws.cell(r, c)
            if c in formats:
                cell.number_format = formats[c]
            if is_total:
                cell.font = Font(name=FONT, bold=True)
                cell.fill = TOTAL_FILL
                cell.border = TOTAL_BORDER
            else:
                cell.border = BORDER
                if zebra and data_index % 2:
                    cell.fill = ZEBRA_FILL
            if c in date_cols or c in datetime_cols:
                cell.alignment = Alignment(horizontal="center")
        if not is_total:
            data_index += 1

    # Fitted widths from header words and data (title rows are excluded).
    widths = widths or {}
    for c in range(1, ncols + 1):
        if c in widths:
            ws.column_dimensions[get_column_letter(c)].width = widths[c]
            continue
        longest = 0
        for r in header_rows:
            v = ws.cell(r, c).value
            if v:
                longest = max(longest, min(len(str(v)), 16))  # headers wrap
        for r in range(last_header + 1, ws.max_row + 1):
            longest = max(longest, _display_len(ws.cell(r, c).value, formats.get(c)))
        ws.column_dimensions[get_column_letter(c)].width = max(7, min(longest + 3, 42))

    total_width = sum(ws.column_dimensions[get_column_letter(c)].width or 9 for c in range(1, ncols + 1))
    ws.freeze_panes = ws.cell(last_header + 1, 1)
    ws.sheet_view.showGridLines = False
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = (
        "landscape" if (landscape if landscape is not None else total_width > 90) else "portrait"
    )
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = f"{min(header_rows)}:{last_header}"
    ws.page_margins = PageMargins(left=0.4, right=0.4, top=0.5, bottom=0.6)
    ws.oddFooter.left.text = "&A"
    ws.oddFooter.center.text = "Halaman &P dari &N"
    ws.oddFooter.left.size = ws.oddFooter.center.size = 8
