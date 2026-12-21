"""Online SQLite snapshot backups with integrity check and retention pruning (stdlib only).

Uses SQLite's online `Connection.backup()` API so snapshots are completely consistent under live
WAL traffic without external cron daemons, root privileges, or write locks.
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import sqlite3
import threading
import time
from typing import Any


def _utc_stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%SZ")


def _utc_iso(ts: float | None = None) -> str:
    d = dt.datetime.fromtimestamp(ts, dt.timezone.utc) if ts is not None else dt.datetime.now(dt.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def list_backups(backup_dir: str | pathlib.Path, *, prefix: str = "odl") -> list[pathlib.Path]:
    d = pathlib.Path(backup_dir)
    if not d.is_dir():
        return []
    snaps = [p for p in d.glob(f"{prefix}-*.sqlite3") if p.is_file()]
    snaps.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return snaps


def backup_sqlite(
    db_path: str | pathlib.Path,
    backup_dir: str | pathlib.Path | None = None,
    *,
    keep: int = 14,
    prefix: str = "odl",
) -> dict[str, Any]:
    """Take an atomic, integrity-checked online backup of `db_path` and prune old snapshots."""
    src_p = pathlib.Path(db_path)
    if not src_p.is_file():
        return {"ok": False, "error": f"database not found: {src_p.name}"}
    dst_dir = pathlib.Path(backup_dir) if backup_dir else (src_p.parent / "backups")
    dst_dir.mkdir(parents=True, exist_ok=True)

    stamp = _utc_stamp()
    final_p = dst_dir / f"{prefix}-{stamp}.sqlite3"
    # Disambiguate sub-second back-to-back calls
    n = 1
    while final_p.exists():
        final_p = dst_dir / f"{prefix}-{stamp}-{n}.sqlite3"
        n += 1
    tmp_p = final_p.with_suffix(".sqlite3.tmp")

    src_conn = sqlite3.connect(str(src_p), timeout=30.0)
    dst_conn = sqlite3.connect(str(tmp_p), timeout=30.0)
    try:
        src_conn.backup(dst_conn)
        chk = dst_conn.execute("PRAGMA quick_check").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"backup integrity check failed: {chk!r}")
    except Exception:
        dst_conn.close()
        src_conn.close()
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    else:
        dst_conn.close()
        src_conn.close()

    os.replace(tmp_p, final_p)
    size_b = final_p.stat().st_size

    snaps = list_backups(dst_dir, prefix=prefix)
    pruned = 0
    keep_n = max(1, int(keep))
    for old in snaps[keep_n:]:
        try:
            old.unlink()
            pruned += 1
        except OSError:
            pass

    kept = list_backups(dst_dir, prefix=prefix)
    return {
        "ok": True,
        "filename": final_p.name,
        "path": str(final_p),
        "size_bytes": size_b,
        "kept": len(kept),
        "pruned": pruned,
        "created_at": _utc_iso(),
    }


class BackupScheduler:
    """Lightweight background daemon taking periodic online SQLite snapshots."""

    def __init__(
        self,
        db_path: str | pathlib.Path,
        backup_dir: str | pathlib.Path | None = None,
        *,
        interval_hours: float = 24.0,
        keep: int = 14,
        prefix: str = "odl",
    ) -> None:
        self.db_path = pathlib.Path(db_path)
        self.backup_dir = pathlib.Path(backup_dir) if backup_dir else (self.db_path.parent / "backups")
        self.interval_sec = max(60.0, float(interval_hours) * 3600.0)
        self.keep = max(1, int(keep))
        self.prefix = prefix
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_at: str = ""
        self._last_error: str = ""
        self._count: int = 0
        self._refresh_existing()

    def _refresh_existing(self) -> None:
        snaps = list_backups(self.backup_dir, prefix=self.prefix)
        with self._lock:
            self._count = len(snaps)
            if snaps:
                self._last_at = _utc_iso(snaps[0].stat().st_mtime)

    def _needs_backup_now(self) -> bool:
        snaps = list_backups(self.backup_dir, prefix=self.prefix)
        if not snaps:
            return True
        age = time.time() - snaps[0].stat().st_mtime
        return age >= self.interval_sec

    def run_now(self) -> dict[str, Any]:
        try:
            res = backup_sqlite(self.db_path, self.backup_dir, keep=self.keep, prefix=self.prefix)
            with self._lock:
                self._count = int(res.get("kept", 0))
                self._last_at = str(res.get("created_at") or _utc_iso())
                self._last_error = ""
            return res
        except Exception as e:
            with self._lock:
                self._last_error = str(e)[:200]
            return {"ok": False, "error": str(e)}

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self._needs_backup_now():
                self.run_now()
            # Sleep in 60s ticks so shutdown is responsive
            waited = 0.0
            while waited < min(self.interval_sec, 1800.0) and not self._stop.is_set():
                self._stop.wait(60.0)
                waited += 60.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="odl-backup", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def status(self) -> dict[str, Any]:
        with self._lock:
            out: dict[str, Any] = {
                "enabled": True,
                "interval_hours": round(self.interval_sec / 3600.0, 2),
                "keep": self.keep,
                "count": self._count,
                "last_at": self._last_at or None,
            }
            if self._last_error:
                out["last_error"] = self._last_error
            return out
