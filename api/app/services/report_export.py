"""Report export service — CSV, Excel, PDF."""

import csv
import io
from datetime import date

from api.app.schemas.report import SummaryReport


def _summary_rows(report: SummaryReport) -> list[tuple[str, str, float, str]]:
    """(section, label, value, kind) — kind 'money' | 'count'. One source for all formats."""
    return [
        ("Parkir", "Total transaksi", report.total_transactions, "count"),
        ("Parkir", "Transaksi selesai", report.completed_transactions, "count"),
        ("Parkir", "Kendaraan masih di dalam", report.active_transactions, "count"),
        ("Parkir", "Total pendapatan parkir", report.total_revenue, "money"),
        ("Parkir", "Pendapatan tunai", report.cash_revenue, "money"),
        ("Parkir", "Pendapatan e-money", report.emoney_revenue, "money"),
        ("Parkir", "Pendapatan member (kartu RFID)", report.rfid_revenue, "money"),
        ("Parkir", "Tarif rata-rata", round(report.average_fee), "money"),
        ("Iuran member", "Jumlah pembayaran iuran", report.membership_payments, "count"),
        ("Iuran member", "Pendapatan iuran member", report.membership_revenue, "money"),
    ]


def _period(date_from: date | None, date_to: date | None) -> str | None:
    if not (date_from and date_to):
        return None
    return f"Periode {date_from:%d/%m/%Y} s/d {date_to:%d/%m/%Y}"


def _idr(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def export_summary_csv(
    report: SummaryReport, date_from: date | None = None, date_to: date | None = None
) -> bytes:
    """Summary as CSV (semicolon-separated: Excel on an Indonesian PC splits on ';')."""
    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    if period := _period(date_from, date_to):
        writer.writerow([period])
    writer.writerow(["Bagian", "Keterangan", "Nilai"])
    for section, label, value, _kind in _summary_rows(report):
        writer.writerow([section, label, int(value)])
    return output.getvalue().encode("utf-8-sig")


def export_summary_xlsx(
    report: SummaryReport,
    site_name: str = "E-Parking",
    date_from: date | None = None,
    date_to: date | None = None,
) -> bytes:
    """Summary as Excel, styled like every other export."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    from api.app.services.xlsx_style import COUNT, MONEY, finish, title_block

    wb = Workbook()
    ws = wb.active
    ws.title = "Ringkasan"
    start = title_block(ws, "Ringkasan laporan parkir", site_name, _period(date_from, date_to))
    ws.append(["Bagian", "Keterangan", "Nilai"])
    header = start + 1
    last_section = None
    for section, label, value, kind in _summary_rows(report):
        ws.append([section if section != last_section else None, label, value])
        # Counts and money share the Nilai column: money rows carry "Rp".
        ws.cell(ws.max_row, 3).number_format = f'"Rp" {MONEY}' if kind == "money" else COUNT
        if section != last_section:
            ws.cell(ws.max_row, 1).font = Font(bold=True)
        last_section = section
    finish(ws, header_rows=(header,), widths={1: 16, 2: 34, 3: 18}, landscape=False)
    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def export_summary_pdf(
    report: SummaryReport,
    site_name: str = "E-Parking",
    date_from: date | None = None,
    date_to: date | None = None,
) -> bytes:
    """Summary as an A4 PDF: title block, sectioned table, Indonesian number format."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from api.app.services.xlsx_style import printed_at

    navy = colors.HexColor("#1F3A5F")
    output = io.BytesIO()
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Ringkasan laporan parkir - {site_name}")
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Title"], fontSize=16, textColor=navy, alignment=0,
                        spaceAfter=2)
    sub = ParagraphStyle("sub", parent=styles["Normal"], fontSize=10, leading=13)
    meta = ParagraphStyle("meta", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#5B6675"))
    elements = [
        Paragraph("RINGKASAN LAPORAN PARKIR", h1),
        Paragraph(f"<b>{site_name}</b>", sub),
        Paragraph(" · ".join(p for p in (_period(date_from, date_to), printed_at()) if p), meta),
        Spacer(1, 8 * mm),
    ]

    data = [["Keterangan", "Nilai"]]
    section_rows = []
    last_section = None
    for section, label, value, kind in _summary_rows(report):
        if section != last_section:
            section_rows.append(len(data))
            data.append([section.upper(), ""])
            last_section = section
        data.append([label, f"Rp {_idr(value)}" if kind == "money" else _idr(value)])

    table = Table(data, colWidths=[110 * mm, 64 * mm])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#C9D2DD")),
        ("BOX", (0, 0), (-1, -1), 0.6, navy),
    ]
    for r in section_rows:
        style += [
            ("BACKGROUND", (0, r), (-1, r), colors.HexColor("#E2E9F2")),
            ("FONTNAME", (0, r), (-1, r), "Helvetica-Bold"),
            ("SPAN", (0, r), (-1, r)),
        ]
    table.setStyle(TableStyle(style))
    elements.append(table)
    elements.append(Spacer(1, 6 * mm))
    elements.append(Paragraph(
        "Pendapatan iuran member dicatat terpisah dan tidak termasuk dalam total pendapatan parkir.",
        meta,
    ))

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#5B6675"))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Halaman {doc_.page}")
        canvas.drawString(18 * mm, 10 * mm, site_name)
        canvas.restoreState()

    doc.build(elements, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


def export_member_payments_xlsx(
    items: list[dict], site_name: str, date_from: date, date_to: date
) -> bytes:
    """Member fee payments in a date range; void rows listed but left out of the total."""
    from datetime import datetime

    from openpyxl import Workbook

    from api.app.services.xlsx_style import finish, title_block

    wb = Workbook()
    ws = wb.active
    ws.title = "Pembayaran Member"
    start = title_block(ws, "Pembayaran iuran member", site_name, _period(date_from, date_to))
    ws.append(["No. Nota", "Tanggal", "Nama", "No. Kartu", "Plat", "Jenis", "Bulan",
               "Berlaku dari", "Berlaku sampai", "Petugas", "Status", "Jumlah (Rp)"])
    header = start + 1
    for i in items:
        ws.append([
            i["receipt_no"], datetime.fromisoformat(i["paid_at"][:19]), i["member_name"],
            i["card_number"], i["plate_number"], i["vehicle_type"], i["months"],
            date.fromisoformat(str(i["period_from"])[:10]), date.fromisoformat(str(i["period_to"])[:10]),
            i["operator_name"], f"BATAL: {i['void_reason']}" if i["is_void"] else "Lunas", i["amount"],
        ])
    paid = [i for i in items if not i["is_void"]]
    ws.append([f"JUMLAH ({len(paid)} pembayaran)", *[None] * 10, sum(i["amount"] for i in paid)])
    finish(ws, header_rows=(header,), total_rows=(ws.max_row,), money_cols=(12,), count_cols=(7,),
           date_cols=(8, 9), datetime_cols=(2,), text_cols=(4,), landscape=True)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
