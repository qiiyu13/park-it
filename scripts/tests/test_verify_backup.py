"""Tests for backup verification script."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from scripts.verify_backup import (
    check_backup_exists,
    check_backup_integrity,
    find_latest_backup,
    verify_backup,
)


class TestFindLatestBackup:
    def test_no_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = find_latest_backup(tmp)
            assert result is None

    def test_finds_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "parking_20260101_000000.dump"
            new = Path(tmp) / "parking_20261231_000000.dump"
            old.write_bytes(b"old")
            new.write_bytes(b"new")
            os.utime(old, (0, 0))
            (Path(tmp) / "parking_20270101_000000.sql.gz").write_bytes(b"legacy")
            result = find_latest_backup(tmp)
            assert result == new


class TestCheckBackupExists:
    def test_missing_file(self):
        passed, msg = check_backup_exists(Path("/nonexistent"))
        assert passed is False
        assert "not found" in msg.lower()

    def test_empty_file(self):
        with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as f:
            f.write(b"")
            path = Path(f.name)
        passed, msg = check_backup_exists(path)
        path.unlink()
        assert passed is False
        assert "empty" in msg.lower()

    def test_valid_file(self):
        with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as f:
            f.write(b"PGDMP")
            path = Path(f.name)
        passed, msg = check_backup_exists(path)
        path.unlink()
        assert passed is True
        assert "MB" in msg


TOC = "3456; 0 16390 TABLE DATA public gates parking\n"


def _dump(tmp: str) -> Path:
    path = Path(tmp) / "parking_20261231_000000.dump"
    path.write_bytes(b"PGDMP fake")
    return path


class TestCheckBackupIntegrity:
    def test_pg_restore_list_ok(self):
        ok = subprocess.CompletedProcess([], 0, stdout=TOC, stderr="")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=ok) as run:
            path = _dump(tmp)
            passed, msg = check_backup_integrity(path)
        assert passed is True
        assert run.call_args.args[0] == ["pg_restore", "--list", str(path)]

    def test_pg_restore_rejects_file(self):
        bad = subprocess.CompletedProcess([], 1, stdout="", stderr="input file is too short")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=bad):
            passed, msg = check_backup_integrity(_dump(tmp))
        assert passed is False
        assert "too short" in msg

    def test_no_table_data(self):
        empty = subprocess.CompletedProcess([], 0, stdout=";\n", stderr="")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=empty):
            passed, _ = check_backup_integrity(_dump(tmp))
        assert passed is False


class TestVerifyBackup:
    def test_full_verification_pass(self):
        ok = subprocess.CompletedProcess([], 0, stdout=TOC, stderr="")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=ok):
            result = verify_backup(_dump(tmp), max_age_hours=25)
        assert result["overall"] == "PASS"
        assert set(result["checks"]) == {"exists", "age", "integrity"}

    def test_full_verification_fail_old(self):
        ok = subprocess.CompletedProcess([], 0, stdout=TOC, stderr="")
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.run", return_value=ok):
            path = _dump(tmp)
            os.utime(path, (0, 0))
            result = verify_backup(path, max_age_hours=25)
        assert result["overall"] == "FAIL"
        assert result["checks"]["age"]["passed"] is False

    def test_full_verification_fail_missing(self):
        result = verify_backup(Path("/nonexistent"))
        assert result["overall"] == "FAIL"
