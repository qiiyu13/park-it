"""Snapshot disk-pressure guard deletes oldest files until under the low mark."""

import os

from workers.background import cleanup_worker


class _Result:
    rowcount = 0

    def scalars(self):
        return self

    def all(self):
        return []


class _FakeDb:
    def __init__(self) -> None:
        self.executed = 0
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, stmt):
        self.executed += 1
        return _Result()

    async def commit(self):
        self.committed = True


async def test_deletes_oldest_until_below_low_mark(tmp_path, monkeypatch):
    for i in range(10):
        f = tmp_path / f"snap{i}.jpg"
        f.write_bytes(b"x")
        os.utime(f, (1000 + i, 1000 + i))  # snap0 oldest
    # Each file is "worth" 2 % of the disk: 10 files -> 90 %.
    monkeypatch.setattr(
        cleanup_worker, "_disk_used_pct", lambda d: 70 + 2 * len(list(d.glob("*.jpg")))
    )
    db = _FakeDb()

    result = await cleanup_worker.enforce_snapshot_disk_limit(
        {}, db_factory=lambda: db, snapshot_dir=tmp_path
    )

    # 90 -> 78 %: six oldest gone, four newest kept.
    assert result["deleted_files"] == 6
    assert sorted(p.name for p in tmp_path.glob("*.jpg")) == [f"snap{i}.jpg" for i in range(6, 10)]
    assert db.committed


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
