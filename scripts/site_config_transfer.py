"""Copy a site's configuration from one server to another.

    export:  python -m scripts.site_config_transfer export site-config.json
    import:  python -m scripts.site_config_transfer import site-config.json            (dry run)
             python -m scripts.site_config_transfer import site-config.json --apply    (writes)

Run from /opt/parking-system-v2 as a user that can read .env (sudo). The export holds
real secrets (camera passwords, password hashes, booth API keys): keep it chmod 600.

Copied: site_config, settings, area_parkir, vehicle_types, shifts, users, cameras,
printers, pos, gates, members, and /etc/parking/*.json (booth bridge configs, saved
in the file for reference; the import does not write them). Not copied: transactions,
sessions, snapshots, logs.

Rows are matched by their natural key (code / key / username / name / card number),
inserted when missing and updated when present. Database ids differ between servers,
so every reference is re-linked: gate area/pos, pos default gate, printer pos, and the
camera_ids / printer_id / default_vehicle_type_id inside gate hardware_config and pos
booth_peripherals.
"""

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

from sqlalchemy import MetaData, select

from api.database import engine

# (table, natural key) in dependency order.
TABLES = [
    ("site_config", None),
    ("settings", "key"),
    ("area_parkir", "code"),
    ("vehicle_types", "code"),
    ("shifts", "code"),
    ("users", "username"),
    ("cameras", "name"),
    ("pos", "code"),
    ("printers", "name"),
    ("gates", "code"),
    ("members", "card_number"),
]
SKIP_COLUMNS = {"id", "created_at", "updated_at", "is_online", "last_heartbeat", "last_seen_at",
                "last_status", "current"}
# Live state is not copied, but new rows still need a starting value.
INSERT_DEFAULTS = {"current": 0, "is_online": False, "last_status": {}}
# Column -> table it points at (database ids, re-linked on import).
FOREIGN = {
    "gates": {"area_parkir_id": "area_parkir", "pos_id": "pos"},
    "printers": {"pos_id": "pos"},
    "pos": {"default_gate_id": "gates"},
    "members": {"vehicle_type_id": "vehicle_types"},
}
# Ids stored inside JSON columns.
JSON_REFS = {"camera_ids": "cameras", "printer_id": "printers", "default_vehicle_type_id": "vehicle_types"}
JSON_COLUMNS = {"gates": "hardware_config", "pos": "booth_peripherals"}


def _plain(v):
    if isinstance(v, (datetime, date, time)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def _export(conn) -> dict:
    meta = MetaData()
    meta.reflect(conn, only=[t for t, _ in TABLES])
    out: dict = {"exported_at": datetime.now().isoformat(timespec="seconds"), "tables": {}}
    for name, _ in TABLES:
        table = meta.tables[name]
        rows = conn.execute(select(table).order_by(table.c.id)).mappings().all()
        out["tables"][name] = [{k: _plain(v) for k, v in r.items()} for r in rows]
    out["alembic_revision"] = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    return out


def _remap_json(value: dict | None, idmap: dict) -> dict | None:
    if not isinstance(value, dict):
        return value
    value = dict(value)
    for key, target in JSON_REFS.items():
        old = value.get(key)
        if old in (None, "", []):
            continue
        ids = idmap[target]
        if isinstance(old, list):
            value[key] = [ids[int(i)] for i in old if int(i) in ids]
        elif int(old) in ids:
            value[key] = ids[int(old)]
    return value


def _import(conn, data: dict, apply: bool) -> list[str]:
    meta = MetaData()
    meta.reflect(conn, only=[t for t, _ in TABLES])
    idmap: dict[str, dict[int, int]] = {t: {} for t, _ in TABLES}
    log: list[str] = []
    deferred: list[tuple] = []  # pos.default_gate_id needs gates first
    for name, natural in TABLES:
        table = meta.tables[name]
        cols = set(table.c.keys())
        for row in data["tables"].get(name, []):
            values = {k: v for k, v in row.items() if k in cols and k not in SKIP_COLUMNS}
            for col, target in FOREIGN.get(name, {}).items():
                if col not in values:
                    continue
                if name == "pos" and col == "default_gate_id":
                    values.pop(col)  # set after gates exist, below
                    continue
                values[col] = idmap[target].get(values[col]) if values[col] is not None else None
            if name == "pos":
                deferred.append(row)  # its gate and printer references come later
                values.pop("booth_peripherals", None)
            elif name in JSON_COLUMNS and JSON_COLUMNS[name] in values:
                values[JSON_COLUMNS[name]] = _remap_json(values[JSON_COLUMNS[name]], idmap)
            for k, v in list(values.items()):  # reflected Date/Time columns want Python types
                ctype = str(table.c[k].type).upper()
                if isinstance(v, str) and ctype == "TIME":
                    values[k] = time.fromisoformat(v)
                elif isinstance(v, str) and ctype == "DATE":
                    values[k] = date.fromisoformat(v)
            if natural is None:
                existing = conn.execute(select(table.c.id).order_by(table.c.id).limit(1)).scalar()
            else:
                existing = conn.execute(
                    select(table.c.id).where(table.c[natural] == row[natural]).order_by(table.c.id).limit(1)
                ).scalar()
            label = f"{name} {row.get(natural) if natural else ''}".strip()
            if existing is None:
                log.append(f"+ insert {label}")
                start = {k: v for k, v in INSERT_DEFAULTS.items() if k in cols}
                new_id = conn.execute(
                    table.insert().values(**start, **values).returning(table.c.id)
                ).scalar()
            else:
                current = conn.execute(select(table).where(table.c.id == existing)).mappings().one()
                diff = sorted(k for k, v in values.items() if _plain(current[k]) != _plain(v))
                log.append(f"~ update {label}: {', '.join(diff)}" if diff else f"= same   {label}")
                if diff:
                    conn.execute(table.update().where(table.c.id == existing).values(**values))
                new_id = existing
            idmap[name][row["id"]] = new_id
    pos = meta.tables["pos"]
    for row in deferred:
        old_gate = row.get("default_gate_id")
        conn.execute(pos.update().where(pos.c.code == row["code"]).values(
            default_gate_id=idmap["gates"].get(old_gate) if old_gate is not None else None,
            booth_peripherals=_remap_json(row.get("booth_peripherals"), idmap) or {},
        ))
    if not apply:
        log.append("DRY RUN: nothing written. Run again with --apply to write.")
    return log


async def main() -> None:
    import logging

    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    engine.echo = False
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["export", "import"])
    ap.add_argument("file", type=Path)
    ap.add_argument("--apply", action="store_true", help="import: write the changes (default is a dry run)")
    args = ap.parse_args()

    if args.action == "export":
        async with engine.connect() as conn:
            data = await conn.run_sync(_export)
        data["booth_configs"] = {}
        for path in sorted(Path("/etc/parking").glob("*.json")):
            try:
                data["booth_configs"][path.name] = json.loads(path.read_text())
            except (OSError, ValueError) as exc:
                print(f"skip {path}: {exc}", file=sys.stderr)
        args.file.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        args.file.chmod(0o600)
        counts = ", ".join(f"{t} {len(r)}" for t, r in data["tables"].items())
        print(f"exported to {args.file} ({counts}; booth configs {len(data['booth_configs'])})")
        return

    data = json.loads(args.file.read_text())
    async with engine.connect() as conn:
        trans = await conn.begin()
        try:
            log = await conn.run_sync(lambda c: _import(c, data, args.apply))
            await (trans.commit() if args.apply else trans.rollback())
        except Exception:
            await trans.rollback()
            raise
    print("\n".join(log))
    if args.apply:
        try:
            from api.app.cache.reference_data import invalidate_gates, invalidate_vehicle_types

            await invalidate_gates()
            await invalidate_vehicle_types()
        except Exception as exc:  # cache is best effort; it expires on its own
            print(f"cache not cleared: {exc}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
