#!/usr/bin/env python3
"""Backup verification script for E-Parking v2.

Verifies that database backups (pg_dump custom format, see
scripts/backup_database.sh) exist, are recent, and are restorable.

Usage:
    python scripts/verify_backup.py /var/backups/parking/parking_20260426_000000.dump
    python scripts/verify_backup.py --latest /var/backups/parking/
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from shared.logging import configure_logging, get_logger

logger = get_logger("backup_verify")

# Same source as backup_database.sh: BACKUP_DIR, which parking-backup.service
# sets to /var/lib/parking-backups on installed servers.
DEFAULT_BACKUP_DIR = os.environ.get("BACKUP_DIR", "/var/lib/parking-backups")


def find_latest_backup(backup_dir: str) -> Path | None:
    """Find the most recent backup file in a directory."""
    path = Path(backup_dir)
    if not path.exists():
        return None

    backups = sorted(
        path.glob("parking_*.dump"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return backups[0] if backups else None


def check_backup_exists(backup_path: Path) -> tuple[bool, str]:
    """Check if backup file exists and is non-empty."""
    if not backup_path.exists():
        return False, f"File not found: {backup_path}"
    if backup_path.stat().st_size == 0:
        return False, "File is empty"
    size_mb = backup_path.stat().st_size / (1024**2)
    return True, f"File exists ({size_mb:.1f} MB)"


def check_backup_age(backup_path: Path, max_age_hours: int = 25) -> tuple[bool, str]:
    """Check if backup is recent enough."""
    mtime = datetime.fromtimestamp(backup_path.stat().st_mtime, tz=UTC)
    age = datetime.now(UTC) - mtime
    if age > timedelta(hours=max_age_hours):
        return False, f"Backup is {age.total_seconds() / 3600:.1f} hours old"
    return True, f"Backup is {age.total_seconds() / 3600:.1f} hours old"


def check_backup_integrity(backup_path: Path) -> tuple[bool, str]:
    """Read the dump's table of contents with pg_restore --list."""
    try:
        proc = subprocess.run(
            ["pg_restore", "--list", str(backup_path)],
            capture_output=True,
            text=True,
            timeout=300,
        )
    except Exception as e:
        return False, f"pg_restore --list failed: {e}"
    if proc.returncode != 0:
        return False, f"pg_restore --list failed: {proc.stderr.strip()[:200]}"
    tables = sum(1 for line in proc.stdout.splitlines() if " TABLE DATA " in line)
    if tables == 0:
        return False, "Dump contains no table data"
    return True, f"pg_restore --list OK ({tables} tables)"


def verify_backup(backup_path: Path, max_age_hours: int = 25) -> dict:
    """Run all verification checks on a backup file."""
    results = {
        "file": str(backup_path),
        "checks": {},
        "overall": "PENDING",
    }

    checks = [
        ("exists", check_backup_exists),
        ("age", check_backup_age),
        ("integrity", check_backup_integrity),
    ]

    all_passed = True
    for name, check_fn in checks:
        try:
            if name == "age":
                passed, message = check_fn(backup_path, max_age_hours)
            else:
                passed, message = check_fn(backup_path)
        except Exception as e:
            passed, message = False, f"Check crashed: {e}"
        results["checks"][name] = {"passed": passed, "message": message}
        if not passed:
            all_passed = False
            if name == "exists":
                break

    results["overall"] = "PASS" if all_passed else "FAIL"
    return results


def main():
    parser = argparse.ArgumentParser(description="Verify E-Parking database backup")
    parser.add_argument("backup_path", nargs="?", help="Path to backup file")
    parser.add_argument("--latest", metavar="DIR", help="Find latest backup in directory")
    parser.add_argument("--max-age", type=int, default=25, help="Maximum backup age in hours")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    args = parser.parse_args()

    configure_logging()

    # Determine backup path
    if args.latest:
        backup_path = find_latest_backup(args.latest)
        if not backup_path:
            print(f"ERROR: No backup found in {args.latest}", file=sys.stderr)
            sys.exit(1)
    elif args.backup_path:
        backup_path = Path(args.backup_path)
    else:
        backup_path = find_latest_backup(DEFAULT_BACKUP_DIR)
        if not backup_path:
            print(f"ERROR: No backup found in {DEFAULT_BACKUP_DIR}", file=sys.stderr)
            sys.exit(1)

    # Run verification
    results = verify_backup(backup_path, args.max_age)

    # Output
    if args.json:
        import json
        print(json.dumps(results, indent=2))
    else:
        print(f"Backup: {results['file']}")
        print(f"Overall: {results['overall']}")
        print()
        for name, check in results["checks"].items():
            icon = "✅" if check["passed"] else "❌"
            print(f"  {icon} {name}: {check['message']}")

    sys.exit(0 if results["overall"] == "PASS" else 1)


if __name__ == "__main__":
    main()
