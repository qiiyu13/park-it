"""One look for every Excel export: title block, styled header, borders,
number/date formats, fitted columns and a print setup (A4, fit to page width,
header repeated, page numbers).

Usage: write rows with openpyxl as usual (``title_block`` first), then call
``finish(ws, ...)`` once the sheet is complete.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from shared.config import get_settings

HEADER_FILL = PatternFill("solid", start_color="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
ZEBRA_FILL = PatternFill("solid", start_color="F3F6FA")
TOTAL_FILL = PatternFill("solid", start_color="E2E9F2")
_line = Side(style="thin", color="C9D2DD")
_header_line = Side(style="thin", color="1F3A5F")
BORDER = Border(left=_line, right=_line, top=_line, bottom=_line)
HEADER_BORDER = Border(left=_header_line, right=_header_line, top=_header_line, bottom=_header_line)
TOTAL_BORDER = Border(left=_line, right=_line, top=Side(style="medium", color="1F3A5F"), bottom=_line)

MONEY = "#,##0"
COUNT = "#,##0"
DATE = "DD/MM/YYYY"
DATETIME = "DD/MM/YYYY HH:MM"


def printed_at() -> str:
    now = datetime.now(ZoneInfo(get_settings().app_timezone))
    return f"Dicetak {now:%d/%m/%Y %H:%M}"


def title_block(ws, title: str, site_name: str, period: str | None = None) -> int:
    """Rows 1-3: report title, site name, period + print time; row 4 blank.

    Returns the number of rows used (header goes on the next row).
    """
    ws.append([title.upper()])
    ws.append([site_name])
    ws.append([" · ".join(p for p in (period, printed_at()) if p)])
    ws.append([])
    ws["A1"].font = Font(bold=True, size=14, color="1F3A5F")
    ws["A2"].font = Font(bold=True, size=11)
    ws["A3"].font = Font(italic=True, size=9, color="5B6675")
    return 4


def _display_len(value, fmt: str | None) -> int:
    if value is None:
        return 0
    if isinstance(value, datetime):
        return 16
    if isinstance(value, date):
        return 10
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
) -> None:
    """Style a finished sheet. Columns are 1-based indexes."""
    last_header = max(header_rows)
    ncols = ws.max_column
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
                cell.font = Font(bold=True)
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
