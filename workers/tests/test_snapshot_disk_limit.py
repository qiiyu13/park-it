"""Snapshot disk-pressure guard deletes oldest files until under the low mark."""

import os

from workers.background import cleanup_worker


class _Result:
    rowcount = 0

    def __init__(self, rows=()):
        self.rows = list(rows)

    def scalars(self):
        return self

    def all(self):
        return self.rows


class _FakeDb:
    """First query = filenames of ACTIVE cars' photos (protected)."""

    def __init__(self, protected=()) -> None:
        self.executed = 0
        self.committed = False
        self.protected = protected

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt):
        self.executed += 1
        return _Result(self.protected if self.executed == 1 else ())

    async def commit(self):
        self.committed = True


async def test_deletes_oldest_until_below_low_mark(tmp_path, monkeypatch):
    for i in range(14):
        f = tmp_path / f"snap{i}.jpg"
        f.write_bytes(b"x")
        os.utime(f, (1000 + i, 1000 + i))  # snap0 oldest
    # Each file is "worth" 2 % of the disk: 14 files -> 90 %.
    monkeypatch.setattr(
        cleanup_worker, "_disk_used_pct", lambda d: 62 + 2 * len(list(d.glob("*.jpg")))
    )
    db = _FakeDb()

    result = await cleanup_worker.enforce_snapshot_disk_limit(
        {}, db_factory=lambda: db, snapshot_dir=tmp_path
    )

    # 90 -> 78 %: six oldest gone, the rest kept.
    assert result["deleted_files"] == 6
    assert sorted(p.name for p in tmp_path.glob("*.jpg")) == sorted(
        f"snap{i}.jpg" for i in range(6, 14)
    )
    assert db.committed


async def test_keeps_parked_cars_and_caps_when_disk_stays_full(tmp_path, monkeypatch):
    """Something else fills the disk: never wipe every photo, never a parked car's."""
    for i in range(6):
        f = tmp_path / f"snap{i}.jpg"
        f.write_bytes(b"x")
        os.utime(f, (1000 + i, 1000 + i))
    monkeypatch.setattr(cleanup_worker, "_disk_used_pct", lambda d: 95)  # never drops
    db = _FakeDb(protected=["snap0.jpg"])  # oldest belongs to a car still inside

    result = await cleanup_worker.enforce_snapshot_disk_limit(
        {}, db_factory=lambda: db, snapshot_dir=tmp_path
    )

    # 5 deletable -> at most 2 per run; snap0 untouched.
    assert result["deleted_files"] == 2
    assert sorted(p.name for p in tmp_path.glob("*.jpg")) == [
        "snap0.jpg", "snap3.jpg", "snap4.jpg", "snap5.jpg"
    ]


async def test_noop_below_high_mark(tmp_path, monkeypatch):
    (tmp_path / "a.jpg").write_bytes(b"x")
    monkeypatch.setattr(cleanup_worker, "_disk_used_pct", lambda d: 85)

    result = await cleanup_worker.enforce_snapshot_disk_limit(
        {}, db_factory=_FakeDb, snapshot_dir=tmp_path
    )

    assert result["deleted_files"] == 0
    assert (tmp_path / "a.jpg").exists()


def test_session_cleanup_is_gone():
    """Completed transactions are kept forever (yearly revenue reports)."""
    from workers.settings import BackgroundWorkerSettings

    assert not hasattr(cleanup_worker, "cleanup_old_sessions")
    names = [c.name for c in BackgroundWorkerSettings.cron_jobs]
    assert "cleanup_old_sessions" not in names
    assert "enforce_snapshot_disk_limit" in names
