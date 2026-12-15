#!/usr/bin/env python3
# Report recurring producer failures to RSI once per cooldown interval.
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

AI_DIR = Path(__file__).resolve().parents[1]


def _default_dir() -> Path:
    if configured := os.environ.get("AQ_RSI_DEDUP_DIR"):
        return Path(configured)
    delegation = AI_DIR.parents[1] / ".agents/delegation"
    try:
        delegation.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=delegation):
            return delegation
    except OSError:
        fallback = Path("/tmp/aq-rsi-auto-emit")  # noqa: S108 - shared fallback requires private ownership below.
        fallback.mkdir(mode=0o700, exist_ok=True)
        if (fallback.is_symlink() or fallback.stat().st_uid != os.getuid()
                or fallback.stat().st_mode & 0o077):
            raise PermissionError(f"Unsafe RSI state directory {fallback}") from None
        return fallback


def emit_rsi_incident(producer: str, subject: str, error: str, *, path: str = "",
                      severity: str = "medium", agent: str = "auto", cooldown_s: int = 86400,
                      state_dir: Path | None = None, rsi_bin: Path | None = None) -> dict[str, Any]:
    if os.environ.get("AQ_RSI_AUTO_EMIT") == "0":
        return {"ok": False, "skipped": "disabled"}
    try:
        directory = state_dir or _default_dir()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        state = directory / "rsi-auto-emit-dedup.json"
        key = hashlib.sha256(json.dumps([producer, subject]).encode()).hexdigest()
        with (directory / f"{key}.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            entries = json.loads(state.read_text()) if state.exists() else {}
            if key in entries and time.time() - entries[key] < cooldown_s:
                return {"ok": True, "deduped": True}
            result = subprocess.run(
                [rsi_bin or AI_DIR / "aq-rsi", "report", error, "--agent", agent,
                 "--subject", subject, "--producer", producer, "--path", path, "--severity", severity],
                capture_output=True, text=True, timeout=5, check=False,
            )
            if result.returncode:
                return {"ok": False, "error": result.stderr.strip() or f"aq-rsi exited {result.returncode}"}
            with state.with_suffix(".lock").open("a") as writer:
                fcntl.flock(writer, fcntl.LOCK_EX)
                entries = json.loads(state.read_text()) if state.exists() else {}
                entries[key] = time.time()
                with NamedTemporaryFile(mode="w", dir=directory, delete=False) as pending:
                    json.dump(entries, pending)
                os.replace(pending.name, state)
        return {"ok": True, "deduped": False}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Report a deduplicated RSI incident")
    for name in ("producer", "subject", "error"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--agent", default="auto")
    parser.add_argument("--path", default="")
    parser.add_argument("--severity", default="medium")
    outcome = emit_rsi_incident(**vars(parser.parse_args()))
    print(json.dumps(outcome))
    raise SystemExit(0 if outcome.get("ok") or outcome.get("skipped") else 1)
