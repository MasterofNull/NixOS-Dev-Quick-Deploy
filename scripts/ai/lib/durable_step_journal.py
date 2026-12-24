#!/usr/bin/env python3
"""Crash-safe append-only JSONL durable step journal (Temporal-compatible idempotent replay).

Stores workflow step records in:
  ${XDG_STATE_HOME:-~/.local/state}/ouros/step-journal/<workflow_id>.jsonl
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

_BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
_FORBIDDEN_TMPFS_PREFIXES = ("/tmp", "/dev/shm", "/var/tmp")


def default_journal_dir() -> Path:
    state_home = Path(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")))
    return state_home / "ouros" / "step-journal"


def read_current_boot_id() -> str:
    """Return kernel boot_id UUID, or a deterministic fallback when /proc is unavailable."""
    try:
        boot_id = _BOOT_ID_PATH.read_text(encoding="ascii").strip()
        if boot_id:
            return boot_id
    except OSError:
        pass
    return os.environ.get("AQ_BOOT_ID", "unknown-boot-id")


def default_coordinator_state_dir(override: str | Path | None = None) -> Path:
    """Resolve durable coordinator state dir (/var/lib or XDG_STATE_HOME), refusing tmpfs paths."""
    raw = (
        str(override)
        if override is not None
        else os.environ.get("AQ_COORDINATOR_STATE_DIR", "/var/lib/ai-hybrid-coordinator")
    ).strip()
    if not raw:
        raise ValueError("coordinator state dir must be non-empty")
    resolved = Path(raw).expanduser().resolve()
    resolved_str = str(resolved)
    for prefix in _FORBIDDEN_TMPFS_PREFIXES:
        if resolved_str == prefix or resolved_str.startswith(prefix + "/"):
            raise ValueError(f"Refusing tmpfs coordinator state dir: {resolved_str}")
    if override is None and "AQ_COORDINATOR_STATE_DIR" not in os.environ:
        # When running unprivileged outside the systemd unit, fall back to persistent XDG_STATE_HOME.
        if not resolved.exists() and not os.access(resolved.parent, os.W_OK):
            state_home = Path(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")))
            return (state_home / "ouros" / "coordinator-state").resolve()
    return resolved


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _sanitize_workflow_id(workflow_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", workflow_id.strip()).strip("._")
    if not cleaned:
        raise ValueError("workflow_id must contain at least one alphanumeric character")
    return cleaned


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


class StepJournal:
    """Append-only JSONL durable step journal with crash-safe idempotent step replay."""

    def __init__(self, workflow_id: str, journal_dir: str | Path | None = None) -> None:
        self.workflow_id = workflow_id.strip()
        safe_id = _sanitize_workflow_id(self.workflow_id)
        self.journal_dir = Path(journal_dir) if journal_dir is not None else default_journal_dir()
        self.journal_path = self.journal_dir / f"{safe_id}.jsonl"

        self._completed: dict[str, Any] = {}
        self._failed: set[str] = set()
        self._running: dict[str, dict[str, Any]] = {}
        self._reconciled: set[str] = set()
        self._last_step: str | None = None
        self._updated_at: str | None = None

        self._load()

    def _load(self) -> None:
        if not self.journal_path.is_file():
            return
        with self.journal_path.open("r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    # Tolerate a trailing truncated line left by an abrupt crash.
                    continue
                if not isinstance(rec, dict):
                    continue
                step_id = rec.get("step_id")
                status = rec.get("status")
                if not isinstance(step_id, str) or not step_id:
                    continue
                if status in ("ok", "completed"):
                    self._completed[step_id] = rec.get("result")
                    self._failed.discard(step_id)
                    self._running.pop(step_id, None)
                    self._reconciled.discard(step_id)
                elif status == "running":
                    if step_id not in self._completed:
                        self._running[step_id] = rec
                elif status in ("interrupted", "reconciled"):
                    self._running.pop(step_id, None)
                    self._reconciled.add(step_id)
                elif status == "failed":
                    self._running.pop(step_id, None)
                    if step_id not in self._completed:
                        self._failed.add(step_id)
                self._last_step = step_id
                ts = rec.get("ts")
                if isinstance(ts, str) and ts:
                    self._updated_at = ts

    def _append_record(self, record: dict[str, Any]) -> None:
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        payload = (json.dumps(record, separators=(",", ":"), default=str) + "\n").encode("utf-8")
        fd = os.open(str(self.journal_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                written += os.write(fd, view[written:])
            os.fsync(fd)
        finally:
            os.close(fd)

    def run_step(self, step_id: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute ``fn`` idempotently; return cached result if ``step_id`` already succeeded."""
        if not isinstance(step_id, str) or not step_id.strip():
            raise ValueError("step_id must be a non-empty string")
        step_id = step_id.strip()

        if step_id in self._completed:
            return self._completed[step_id]

        t0 = time.monotonic()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
            ts = _utc_now_iso()
            self._append_record(
                {
                    "ts": ts,
                    "workflow_id": self.workflow_id,
                    "step_id": step_id,
                    "status": "failed",
                    "duration_ms": duration_ms,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            self._failed.add(step_id)
            self._last_step = step_id
            self._updated_at = ts
            raise

        duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
        ts = _utc_now_iso()
        self._append_record(
            {
                "ts": ts,
                "workflow_id": self.workflow_id,
                "step_id": step_id,
                "status": "ok",
                "duration_ms": duration_ms,
                "result": result,
            }
        )
        self._completed[step_id] = result
        self._failed.discard(step_id)
        self._last_step = step_id
        self._updated_at = ts
        return result

    def summary(self) -> dict[str, Any]:
        """Return compact workflow progress summary."""
        return {
            "workflow_id": self.workflow_id,
            "completed_steps": len(self._completed),
            "failed_steps": len(self._failed),
            "running_steps": len(self._running),
            "reconciled_steps": len(self._reconciled),
            "last_step": self._last_step,
            "updated_at": self._updated_at,
        }


def latest_journal_summary(journal_dir: str | Path | None = None) -> dict[str, Any] | None:
    """Return summary() for the most recently modified journal file, or None."""
    jdir = Path(journal_dir) if journal_dir is not None else default_journal_dir()
    if not jdir.is_dir():
        return None
    candidates: list[tuple[float, Path]] = []
    try:
        for entry in jdir.iterdir():
            if entry.suffix == ".jsonl" and entry.is_file():
                try:
                    candidates.append((entry.stat().st_mtime, entry))
                except OSError:
                    continue
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    latest_path = candidates[0][1]
    journal = StepJournal(latest_path.stem, journal_dir=jdir)
    return journal.summary()


def reconcile_boot_journals(
    journal_dir: str | Path | None = None,
    *,
    current_boot_id: str | None = None,
    check_pids: bool = True,
    coordinator_state_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Reconcile phantom running steps/workflows after a reboot or coordinator restart (S3 / S7).

    Scans all ``*.jsonl`` step journals (and optional coordinator state JSONL run records).
    Any ``status == "running"`` step whose ``boot_id`` differs from ``current_boot_id`` or whose
    ``pid`` is no longer alive gets an idempotent ``status == "interrupted"`` record appended.
    """
    boot_id = (current_boot_id or "").strip() or read_current_boot_id()
    jdir = Path(journal_dir) if journal_dir is not None else default_journal_dir()

    reconciled_steps: list[dict[str, Any]] = []
    resumable_workflows: list[str] = []
    completed_workflows: list[str] = []

    dirs_to_scan: list[Path] = [jdir]
    if coordinator_state_dir is not None:
        cdir = default_coordinator_state_dir(coordinator_state_dir)
        if cdir != jdir:
            dirs_to_scan.append(cdir)

    for scan_dir in dirs_to_scan:
        if not scan_dir.is_dir():
            continue
        for entry in sorted(scan_dir.glob("*.jsonl")):
            journal = StepJournal(entry.stem, journal_dir=scan_dir)
            changed = False
            for step_id, rec in list(journal._running.items()):
                rec_boot = str(rec.get("boot_id") or "")
                rec_pid = rec.get("pid")
                boot_mismatch = bool(rec_boot) and rec_boot != boot_id
                pid_dead = check_pids and isinstance(rec_pid, int) and not _pid_alive(rec_pid)
                if boot_mismatch or pid_dead or (not rec_boot and rec_pid is None):
                    reason = "boot_id_changed" if boot_mismatch else ("pid_exited" if pid_dead else "orphan_running")
                    journal._append_record(
                        {
                            "ts": _utc_now_iso(),
                            "workflow_id": journal.workflow_id,
                            "step_id": step_id,
                            "status": "interrupted",
                            "boot_id": boot_id,
                            "pid": os.getpid(),
                            "reason": reason,
                        }
                    )
                    journal._running.pop(step_id, None)
                    journal._reconciled.add(step_id)
                    reconciled_steps.append(
                        {
                            "workflow_id": journal.workflow_id,
                            "step_id": step_id,
                            "reason": reason,
                            "journal_path": str(entry),
                        }
                    )
                    changed = True
            if journal._failed or journal._reconciled or changed:
                resumable_workflows.append(journal.workflow_id)
            elif journal._completed and not journal._running:
                completed_workflows.append(journal.workflow_id)

    return {
        "boot_id": boot_id,
        "reconciled_count": len(reconciled_steps),
        "reconciled": reconciled_steps,
        "resumable_workflows": sorted(set(resumable_workflows)),
        "completed_workflows": sorted(set(completed_workflows)),
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def archive_old_journals_zstd(
    journal_dir: str | Path | None = None,
    archive_dir: str | Path | None = None,
    *,
    max_age_days: float = 7.0,
    now_ts: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Archive completed journals older than ``max_age_days`` via upstream ``zstd`` + SHA-256 verify (S0b).

    Never reclaims the source file until ``zstd -t`` and SHA-256 verification succeed.
    Active/in-flight journals (running steps) are always skipped.
    """
    jdir = Path(journal_dir) if journal_dir is not None else default_journal_dir()
    adir = Path(archive_dir) if archive_dir is not None else (jdir / "archive")
    now = float(now_ts) if now_ts is not None else time.time()
    cutoff = now - max(0.0, float(max_age_days)) * 86400.0
    zstd_bin = shutil.which("zstd")

    archived: list[dict[str, str]] = []
    skipped: list[str] = []

    if not jdir.is_dir():
        return {"archived": archived, "skipped": skipped, "dry_run": dry_run, "zstd_bin": zstd_bin}

    for entry in sorted(jdir.glob("*.jsonl")):
        try:
            st = entry.stat()
        except OSError:
            continue
        if st.st_mtime > cutoff:
            skipped.append(entry.name)
            continue
        journal = StepJournal(entry.stem, journal_dir=jdir)
        if journal._running:
            skipped.append(entry.name)
            continue
        if dry_run:
            archived.append({"source": str(entry), "archive": str(adir / f"{entry.name}.zst"), "status": "dry_run"})
            continue
        if not zstd_bin:
            raise RuntimeError("zstd binary not found in PATH")

        adir.mkdir(parents=True, exist_ok=True)
        out_path = adir / f"{entry.name}.zst"
        proc = subprocess.run(
            [zstd_bin, "-q", "-f", "-o", str(out_path), str(entry)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"zstd compression failed for {entry}: {proc.stderr.strip()}")

        verify = subprocess.run(
            [zstd_bin, "-t", "-q", str(out_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if verify.returncode != 0:
            raise RuntimeError(f"zstd integrity test failed for {out_path}: {verify.stderr.strip()}")

        digest = _sha256_file(out_path)
        sha_path = Path(f"{out_path}.sha256")
        sha_path.write_text(f"{digest}  {out_path.name}\n", encoding="utf-8")
        os.chmod(sha_path, 0o600)

        # Reclaim source only after verified compression + SHA-256 sidecar write.
        entry.unlink()
        archived.append({"source": str(entry), "archive": str(out_path), "sha256": digest, "status": "archived"})

    return {"archived": archived, "skipped": skipped, "dry_run": dry_run, "zstd_bin": zstd_bin}
