"""Member import/export via Excel (.xlsx)."""

import io
import re
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.app.cache.reference_data import invalidate_members
from api.app.middleware.auth import require_admin
from api.app.models.member import Member
from api.app.models.vehicle_type import VehicleType
from api.app.schemas.member import MemberCreate
from api.app.services.audit import log_action
from api.app.services.xlsx_style import FONT, finish, protect, save
from api.database import get_db

router = APIRouter(prefix="/members/excel", tags=["Members"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
DATE_FMT = "DD/MM/YYYY"

# (header, field) in sheet order.
COLUMNS = [
    ("No. Kartu", "card_number"),
    ("Nama", "name"),
    ("Plat", "plate_number"),
    ("Jenis Kendaraan", "vehicle_type"),
    ("Telepon", "phone"),
    ("Email", "email"),
    ("Alamat", "address"),
    ("Aktif", "is_active"),
    ("Berlaku Dari", "valid_from"),
    ("Berlaku Sampai", "valid_until"),
    ("Catatan", "notes"),
]
WIDTHS = [18, 28, 14, 18, 16, 26, 32, 8, 14, 14, 32]
TRUE_WORDS = {"ya", "y", "1", "true", "aktif"}
FALSE_WORDS = {"tidak", "t", "n", "0", "false", "nonaktif"}


def _norm(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _text(value: Any) -> str | None:
    """Cell -> trimmed text; Excel numbers lose the spurious '.0'."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"tanggal '{text}' tidak valid (gunakan DD/MM/YYYY)")


def _bool(value: Any) -> bool:
    text = _norm(_text(value))
    if not text:
        return True
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    raise ValueError(f"Aktif '{value}' tidak valid (isi Ya/Tidak)")


def _write_sheet(
    ws: Worksheet, rows: list[list[Any]], vehicle_types: list[str], row_font: Font | None = None
) -> None:
    ws.append([h for h, _ in COLUMNS])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for i, width in enumerate(WIDTHS):
        ws.column_dimensions[chr(ord("A") + i)].width = width
    ws.freeze_panes = "A2"
    for values in rows:
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, date):
                cell.number_format = DATE_FMT
            if row_font:
                cell.font = row_font
    # Card numbers and phones stay text so leading zeros survive editing in Excel,
    # including rows typed in later (column style, not just existing cells).
    for col in ("A", "E"):
        ws.column_dimensions[col].number_format = "@"
        for (cell,) in ws.iter_rows(min_col=ord(col) - 64, max_col=ord(col) - 64):
            cell.number_format = "@"
    # Same look as the reports; header stays on row 1 so the file re-imports as-is.
    finish(ws, header_rows=(1,), date_cols=(9, 10), text_cols=(1, 5),
           widths={i + 1: w for i, w in enumerate(WIDTHS)}, landscape=True)
    _dropdowns(ws, vehicle_types)


def _dropdowns(ws: Worksheet, vehicle_types: list[str]) -> None:
    """Guide typing in the input sheet: Aktif Ya/Tidak, Jenis from the system's list
    (warning only: codes are accepted too), real dates. Whole column, for new rows."""
    def rule(cols: str, **kw: Any) -> None:
        dv = DataValidation(allow_blank=True, showErrorMessage=True, **kw)
        for c in cols.split():
            dv.add(f"{c}2:{c}{MAX_ROWS + 1}")
        ws.add_data_validation(dv)

    rule("H", type="list", formula1='"Ya,Tidak"', errorTitle="Aktif",
         error="Pilih Ya atau Tidak.")
    rule("I J", type="date", operator="greaterThan", formula1="DATE(2000,1,1)",
         errorTitle="Tanggal", error="Isi tanggal, contoh 31/12/2026.")
    if vehicle_types:
        lists = ws.parent.create_sheet("Daftar")
        for name in vehicle_types:
            lists.append([name])
        lists.sheet_state = "hidden"
        rule("D", type="list", formula1=f"=Daftar!$A$1:$A${len(vehicle_types)}",
             errorStyle="warning", errorTitle="Jenis Kendaraan",
             error="Jenis tidak ada di daftar sistem. Lanjutkan?")


async def _vehicle_type_names(db: AsyncSession) -> list[str]:
    return list((await db.execute(select(VehicleType.name).order_by(VehicleType.id))).scalars())


def _xlsx(wb: Workbook, filename: str) -> Response:
    return Response(
        content=save(wb),
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export")
async def export_members(
    active_only: bool = Query(False),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> Response:
    """Download all members as .xlsx (re-importable as-is)."""
    stmt = select(Member).order_by(Member.name)
    if active_only:
        stmt = stmt.where(Member.is_active.is_(True))
    members = (await db.execute(stmt)).scalars().all()
    wb = Workbook()
    ws = wb.active
    ws.title = "Member"
    _write_sheet(ws, vehicle_types=await _vehicle_type_names(db), rows=[
        [
            m.card_number, m.name, m.plate_number,
            m.vehicle_type.name if m.vehicle_type else None,
            m.phone, m.email, m.address, "Ya" if m.is_active else "Tidak",
            m.valid_from, m.valid_until, m.notes,
        ]
        for m in members
    ])
    return _xlsx(wb, f"Member_{date.today().isoformat()}.xlsx")


@router.get("/template")
async def member_template(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> Response:
    """Empty import template with one example row and a help sheet."""
    vt = (await db.execute(select(VehicleType).order_by(VehicleType.id).limit(1))).scalar()
    wb = Workbook()
    ws = wb.active
    ws.title = "Member"
    example = [
        "0012345678", "Budi Santoso", "B1234ABC", vt.name if vt else "Motor",
        "081234567890", "budi@contoh.com", "Jl. Merdeka No. 1", "Ya",
        date(2026, 1, 1), date(2026, 12, 31), "Contoh - hapus baris ini",
    ]
    _write_sheet(ws, [example], await _vehicle_type_names(db),
                 Font(name=FONT, italic=True, color="808080"))

    help_ws = wb.create_sheet("Petunjuk", 1)
    help_ws.append(["Kolom", "Keterangan"])
    for row in [
        ("No. Kartu", "Wajib dan unik. Kartu yang sudah terdaftar akan diperbarui, "
                      "yang belum akan ditambahkan. Simpan sebagai teks agar angka 0 di depan "
                      "tidak hilang."),
        ("Nama", "Wajib."),
        ("Plat", "Nomor plat kendaraan (opsional)."),
        ("Jenis Kendaraan", "Harus sama dengan nama atau kode jenis kendaraan yang ada "
                            "di sistem (opsional)."),
        ("Telepon / Email / Alamat", "Opsional."),
        ("Aktif", "Ya atau Tidak. Kosong = Ya."),
        ("Berlaku Dari / Berlaku Sampai", "Tanggal DD/MM/YYYY atau format tanggal Excel. "
                                          "Berlaku Sampai tidak boleh sebelum Berlaku Dari."),
        ("Catatan", "Opsional."),
        ("", "Hapus baris contoh (huruf miring abu-abu) sebelum import. "
             "Baris kosong dilewati. Maksimal 5000 baris."),
    ]:
        help_ws.append(row)
    finish(help_ws, header_rows=(1,), widths={1: 30, 2: 90}, landscape=True, table=False)
    for row in help_ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    protect(help_ws)
    return _xlsx(wb, "Template_Member.xlsx")


@router.post("/import")
async def import_members(
    request: Request,
    file: UploadFile = File(...),
    dry_run: bool = Query(True),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: dict = Depends(require_admin),
) -> dict:
    """Validate (dry_run) or upsert members by card number. All-or-nothing."""
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File terlalu besar (maksimal 5 MB)")
    try:
        wb = load_workbook(io.BytesIO(content), data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="File bukan Excel .xlsx yang valid") from exc
    rows = wb.worksheets[0].iter_rows(values_only=True)
    header = next(rows, None) or ()
    by_header = {_norm(h): f for h, f in COLUMNS}
    col_of = {by_header[_norm(h)]: i for i, h in enumerate(header) if _norm(h) in by_header}
    missing = [h for h, f in COLUMNS[:2] if f not in col_of]
    if missing:
        raise HTTPException(status_code=400, detail=f"Kolom wajib tidak ada: {', '.join(missing)}")

    vts = (await db.execute(select(VehicleType))).scalars().all()
    vt_lookup = {_norm(v.name): v.id for v in vts} | {_norm(v.code): v.id for v in vts}

    parsed: list[MemberCreate] = []
    errors: list[dict] = []
    seen: dict[str, int] = {}
    skipped_blank = 0
    for row_no, raw in enumerate(rows, start=2):
        if all(_text(v) is None for v in raw):
            skipped_blank += 1
            continue
        if len(parsed) + len(errors) >= MAX_ROWS:
            raise HTTPException(status_code=400, detail=f"Maksimal {MAX_ROWS} baris per import")
        cell = {f: raw[i] if i < len(raw) else None for f, i in col_of.items()}
        card = _text(cell.get("card_number"))
        try:
            if not card:
                raise ValueError("No. Kartu wajib diisi")
            if card in seen:
                raise ValueError(f"No. Kartu duplikat dengan baris {seen[card]}")
            seen[card] = row_no
            vt_name = _text(cell.get("vehicle_type"))
            vt_id = vt_lookup.get(_norm(vt_name)) if vt_name else None
            if vt_name and vt_id is None:
                raise ValueError(f"Jenis Kendaraan '{vt_name}' tidak dikenal")
            valid_from = _date(cell.get("valid_from"))
            valid_until = _date(cell.get("valid_until"))
            if valid_from and valid_until and valid_until < valid_from:
                raise ValueError("Berlaku Sampai sebelum Berlaku Dari")
            parsed.append(MemberCreate(
                card_number=card,
                name=_text(cell.get("name")) or "",
                plate_number=_text(cell.get("plate_number")),
                vehicle_type_id=vt_id,
                phone=_text(cell.get("phone")),
                email=_text(cell.get("email")),
                address=_text(cell.get("address")),
                is_active=_bool(cell.get("is_active")),
                valid_from=valid_from,
                valid_until=valid_until,
                notes=_text(cell.get("notes")),
            ))
        except ValidationError as exc:
            labels = {f: h for h, f in COLUMNS}
            msg = "; ".join(
                f"{labels.get(str(e['loc'][0]), e['loc'][0])}: "
                + ("wajib diisi" if e["type"] == "string_too_short" else e["msg"])
                for e in exc.errors()
            )
            errors.append({"row": row_no, "card_number": card, "message": msg})
        except ValueError as exc:
            errors.append({"row": row_no, "card_number": card, "message": str(exc)})

    existing = {
        m.card_number: m
        for m in (await db.execute(
            select(Member).where(Member.card_number.in_([p.card_number for p in parsed]))
        )).scalars().all()
    } if parsed else {}
    result = {
        "dry_run": dry_run,
        "total": len(parsed) + len(errors),
        "created": sum(p.card_number not in existing for p in parsed),
        "updated": sum(p.card_number in existing for p in parsed),
        "skipped_blank": skipped_blank,
        "errors": errors,
    }
    if dry_run:
        return result
    if errors:
        raise HTTPException(status_code=400, detail=result)

    for p in parsed:
        member = existing.get(p.card_number)
        if member is None:
            db.add(Member(**p.model_dump()))
        else:
            for field, value in p.model_dump().items():
                setattr(member, field, value)
    await log_action(
        db,
        action="MEMBER_IMPORT",
        user_id=int(current_user["sub"]) if current_user.get("sub") else None,
        username=current_user.get("username"),
        entity_type="Member",
        details={"file": file.filename, "created": result["created"],
                 "updated": result["updated"]},
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    await db.commit()
    await invalidate_members()
    return result
