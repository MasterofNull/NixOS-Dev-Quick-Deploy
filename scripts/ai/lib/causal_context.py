#!/usr/bin/env python3
"""Unified Causal Context Packet builder (Milestone B / aq-context-packet v2).

Assembles a strictly token-bounded (<= 2000 tokens / <= 8000 chars default)
causal context packet for any task description and optional repo-relative file
list by combining:

1. Beads Task & Plan Context (`scripts/ai/lib/dev_tracker.py`)
2. Bi-Temporal Memory Facts (`GET :8003/api/memory/facts?limit=8`, fail-open)
3. Live Tempo Recent Traces / Errors (`GET :3200/api/search?limit=5`, fail-open)
4. Code / Test Ownership (`git log -n 5 --oneline` + `config/ci-checks.json`)

Every external source is fail-open with a 1.5s timeout and reports its honest
availability in `sources_status` (never fakes unreachable services).
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

try:
    import dev_tracker as _dev_tracker
except Exception:  # pragma: no cover - fail-open if dev_tracker is absent
    _dev_tracker = None  # type: ignore[assignment]

SCHEMA_VERSION = "causal-context-packet/v2"
DEFAULT_MAX_TOKENS = 2000
CHARS_PER_TOKEN = 4
DEFAULT_HTTP_TIMEOUT_S = 1.5
_MAX_FACT_CHARS = 220
_TOKEN_WORD_RE = re.compile(r"[a-zA-Z0-9_.-]{3,}")
_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "into",
        "only",
        "add",
        "fix",
        "run",
        "use",
        "are",
        "was",
        "not",
        "all",
        "any",
        "per",
        "via",
    }
)


def estimate_tokens(text: str) -> int:
    """Deterministic char/4 token estimate matching aq-context-packet."""
    return (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def _is_nix_store_path(path: Path) -> bool:
    raw = str(path)
    return raw == "/nix/store" or raw.startswith("/nix/store/")


def _resolve_default_repo_root() -> Path:
    """Resolve the default repository root, avoiding /nix/store package paths.

    Resolution order:
    1. ``os.environ["REPO_ROOT"]`` if it names an existing directory outside ``/nix/store``.
    2. ``Path.cwd()`` walking upward to find ``.git`` or ``config/ci-checks.json`` (excluding ``/nix/store``).
    3. ``Path(__file__).resolve().parents[3]`` fallback.
    """
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        env_path = Path(env_root).resolve()
        if env_path.is_dir() and not _is_nix_store_path(env_path):
            return env_path

    try:
        cwd = Path.cwd().resolve()
    except OSError:
        cwd = None
    if cwd is not None:
        for candidate in (cwd, *cwd.parents):
            if _is_nix_store_path(candidate):
                continue
            if (candidate / ".git").exists() or (candidate / "config" / "ci-checks.json").is_file():
                return candidate

    parents = Path(__file__).resolve().parents
    return parents[3] if len(parents) > 3 else parents[-1]


def resolve_repo_root(repo_root: Path | str | None = None) -> Path:
    """Resolve the repository root deterministically."""
    if repo_root is not None:
        return Path(repo_root).resolve()
    return _resolve_default_repo_root()


def _parse_port(env_key: str, default: int) -> int:
    raw = os.environ.get(env_key, "").strip()
    if raw.isdigit():
        return int(raw)
    if raw:
        try:
            parsed = urlparse(raw)
            if parsed.port:
                return int(parsed.port)
        except ValueError:
            pass
        match = re.search(r":(\d+)$", raw)
        if match:
            return int(match.group(1))
    return default


def default_memory_base_url() -> str:
    explicit = os.environ.get("MEMORY_BROKER_URL") or os.environ.get("HYBRID_COORDINATOR_URL") or ""  # contract: D01
    if explicit.strip():
        return explicit.strip().rstrip("/")
    port = _parse_port("HYBRID_PORT", 8003)
    return f"http://127.0.0.1:{port}"  # contract: D01


def default_tempo_base_url() -> str:
    explicit = os.environ.get("TEMPO_URL", "").strip()
    if explicit:
        return explicit.rstrip("/")
    port = _parse_port("TEMPO_PORT", 3200)
    return f"http://127.0.0.1:{port}"


def validate_repo_files(files: Iterable[str] | None, repo_root: Path) -> list[str]:
    """Validate and normalize repo-relative file paths, rejecting traversal."""
    if not files:
        return []
    root_resolved = repo_root.resolve()
    normalized: list[str] = []
    seen: set[str] = set()

    for raw in files:
        if not isinstance(raw, str):
            raise ValueError("file path must be a string")
        cleaned = raw.strip()
        if not cleaned:
            continue
        if "\x00" in cleaned or "\n" in cleaned or "\r" in cleaned:
            raise ValueError(f"invalid control character in file path: {cleaned!r}")
        if cleaned.startswith("-"):
            raise ValueError(f"file path cannot start with '-': {cleaned!r}")

        # Split raw path segments before resolution to catch explicit '..'
        raw_parts = cleaned.replace("\\", "/").split("/")
        if any(part == ".." for part in raw_parts):
            raise ValueError(f"path traversal rejected: {cleaned!r}")

        p = Path(cleaned)
        candidate = p.resolve() if p.is_absolute() else (root_resolved / p).resolve()

        try:
            common = os.path.commonpath([str(root_resolved), str(candidate)])
        except ValueError as exc:
            raise ValueError(f"path escapes repository root: {cleaned!r}") from exc
        if common != str(root_resolved):
            raise ValueError(f"path escapes repository root: {cleaned!r}")

        rel = candidate.relative_to(root_resolved).as_posix()
        if rel == ".":
            raise ValueError(f"file path must name a file, not repo root: {cleaned!r}")
        if rel not in seen:
            seen.add(rel)
            normalized.append(rel)

    return normalized


def _extract_keywords(task: str, files: list[str]) -> set[str]:
    words = {
        w.lower()
        for w in _TOKEN_WORD_RE.findall(task or "")
        if w.lower() not in _STOP_WORDS
    }
    for f in files:
        stem = Path(f).stem.lower()
        for part in re.split(r"[-_./]", stem):
            if len(part) >= 3 and part not in _STOP_WORDS:
                words.add(part)
    return words


def _keyword_score(text: str, keywords: set[str]) -> int:
    if not text or not keywords:
        return 0
    low = text.lower()
    return sum(1 for kw in keywords if kw in low)


def _parse_timestamp_epoch(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            pass
        try:
            iso = s[:-1] + "+00:00" if s.endswith("Z") else s
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _is_fact_active(fact: dict[str, Any], now_epoch: float) -> bool:
    """Return True if bi-temporal fact is neither superseded nor expired."""
    superseded_by = fact.get("superseded_by")
    if isinstance(superseded_by, str) and superseded_by.strip():
        return False
    if superseded_by is not None and not isinstance(superseded_by, str) and bool(superseded_by):
        return False

    valid_until = _parse_timestamp_epoch(fact.get("valid_until"))
    if valid_until is not None and valid_until <= now_epoch:
        return False

    valid_from = _parse_timestamp_epoch(fact.get("valid_from"))
    return valid_from is None or valid_from <= now_epoch + 60.0


def _http_get_json(url: str, timeout_s: float) -> Any:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"unsupported URL scheme: {parsed.scheme!r}")
    req = Request(url, method="GET", headers={"Accept": "application/json"})  # noqa: S310
    with urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _collect_beads_context(
    task: str,
    files: list[str],
    repo_root: Path,
    keywords: set[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    empty_section = {
        "ready_items": [],
        "active_claims": [],
        "summary": {"ready_count": 0, "claimed_count": 0},
    }
    if _dev_tracker is None:
        return empty_section, {"status": "unavailable", "error": "dev_tracker module unavailable"}

    try:
        ready_queue = _dev_tracker.get_ready_queue(repo_root=repo_root)
        claims_map = _dev_tracker.get_claims(repo_root=repo_root)
    except Exception as exc:
        return empty_section, {"status": "unavailable", "error": str(exc)[:160]}

    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, item in enumerate(ready_queue):
        haystack = " ".join(
            str(item.get(k) or "")
            for k in ("beads_id", "plan_id", "item_id", "name", "goal", "phase", "priority_lane")
        )
        score = _keyword_score(haystack, keywords)
        scored.append((score, idx, item))

    scored.sort(key=lambda t: (-t[0], t[1]))
    top_ready = [
        {
            "beads_id": str(it.get("beads_id") or ""),
            "plan_id": str(it.get("plan_id") or ""),
            "item_id": str(it.get("item_id") or ""),
            "name": str(it.get("name") or "")[:120],
            "status": str(it.get("status") or ""),
            "priority": it.get("priority"),
            "claimed_by": it.get("claimed_by"),
            "relevance": sc,
        }
        for sc, _, it in scored[:5]
    ]

    active_claims: list[dict[str, Any]] = []
    for beads_id, meta in sorted(claims_map.items()):
        if not isinstance(meta, dict):
            continue
        active_claims.append(
            {
                "beads_id": str(beads_id),
                "lane": str(meta.get("lane") or meta.get("claimed_by") or ""),
                "claimed_at": str(meta.get("claimed_at") or ""),
            }
        )
        if len(active_claims) >= 5:
            break

    matched_count = sum(1 for sc, _, _ in scored if sc > 0)
    section = {
        "ready_items": top_ready,
        "active_claims": active_claims,
        "summary": {
            "ready_count": len(ready_queue),
            "claimed_count": len(claims_map),
        },
    }
    status = {
        "status": "ok",
        "ready_count": len(ready_queue),
        "matched_count": matched_count,
        "claims_count": len(claims_map),
    }
    return section, status


def _collect_memory_facts(
    memory_base_url: str,
    keywords: set[str],
    *,
    timeout_s: float = DEFAULT_HTTP_TIMEOUT_S,
    limit: int = 8,
    now_epoch: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = f"{memory_base_url.rstrip('/')}/api/memory/facts?limit={limit}"
    try:
        payload = _http_get_json(url, timeout_s=timeout_s)
    except (URLError, HTTPError, TimeoutError, OSError, ValueError) as exc:
        return [], {"status": "unavailable", "url": url, "error": str(exc)[:160]}

    raw_facts = payload.get("facts", []) if isinstance(payload, dict) else (payload if isinstance(payload, list) else [])
    if not isinstance(raw_facts, list):
        return [], {"status": "unavailable", "url": url, "error": "unexpected response shape"}

    now = time.time() if now_epoch is None else now_epoch
    active_facts: list[tuple[int, int, dict[str, Any]]] = []
    filtered_out = 0

    for idx, item in enumerate(raw_facts):
        if not isinstance(item, dict):
            continue
        if not _is_fact_active(item, now):
            filtered_out += 1
            continue
        fact_text = str(item.get("fact") or item.get("content") or "").strip()
        if not fact_text:
            continue
        compact_text = " ".join(fact_text.split())
        if len(compact_text) > _MAX_FACT_CHARS:
            compact_text = compact_text[: _MAX_FACT_CHARS - 3].rstrip() + "..."
        scope = str(item.get("scope") or "general")
        score = _keyword_score(f"{scope} {compact_text}", keywords)
        active_facts.append(
            (
                score,
                idx,
                {
                    "id": str(item.get("id") or ""),
                    "scope": scope,
                    "source": str(item.get("source") or ""),
                    "fact": compact_text,
                    "event_time": str(item.get("event_time") or ""),
                    "valid_until": item.get("valid_until"),
                    "relevance": score,
                },
            )
        )

    active_facts.sort(key=lambda t: (-t[0], t[1]))
    items = [entry for _, _, entry in active_facts[:limit]]
    status = {
        "status": "ok",
        "url": url,
        "fetched": len(raw_facts),
        "active": len(items),
        "filtered_out": filtered_out,
    }
    return items, status


def _collect_tempo_traces(
    tempo_base_url: str,
    keywords: set[str],
    *,
    timeout_s: float = DEFAULT_HTTP_TIMEOUT_S,
    limit: int = 5,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = f"{tempo_base_url.rstrip('/')}/api/search?limit={limit}"
    try:
        payload = _http_get_json(url, timeout_s=timeout_s)
    except (URLError, HTTPError, TimeoutError, OSError, ValueError) as exc:
        return [], {"status": "unavailable", "url": url, "error": str(exc)[:160]}

    raw_traces = payload.get("traces", []) if isinstance(payload, dict) else []
    if not isinstance(raw_traces, list):
        return [], {"status": "unavailable", "url": url, "error": "unexpected response shape"}

    scored: list[tuple[int, int, int, dict[str, Any]]] = []
    error_count = 0
    for idx, tr in enumerate(raw_traces):
        if not isinstance(tr, dict):
            continue
        trace_id = str(tr.get("traceID") or tr.get("trace_id") or "").strip()
        if not trace_id:
            continue
        root_service = str(tr.get("rootServiceName") or tr.get("root_service") or "unknown")
        root_name = str(tr.get("rootTraceName") or tr.get("root_name") or "unknown")
        raw_dur = tr.get("durationMs", tr.get("duration_ms", 0))
        try:
            duration_ms = int(raw_dur) if raw_dur is not None else 0
        except (TypeError, ValueError):
            duration_ms = 0

        status_str = str(tr.get("status") or "").lower()
        is_error = (
            status_str in {"error", "failed", "status_code_error"}
            or bool(tr.get("error"))
            or any(tok in root_name.lower() for tok in ("error", "fail", "exception", "500"))
        )
        if is_error:
            error_count += 1
        rel = _keyword_score(f"{root_service} {root_name}", keywords)
        scored.append(
            (
                1 if is_error else 0,
                rel,
                -idx,
                {
                    "trace_id": trace_id,
                    "root_service": root_service,
                    "root_name": root_name[:120],
                    "duration_ms": duration_ms,
                    "is_error": is_error,
                    "relevance": rel,
                },
            )
        )

    scored.sort(key=lambda t: (-t[0], -t[1], -t[2]))
    items = [entry for _, _, _, entry in scored[:limit]]
    status = {
        "status": "ok",
        "url": url,
        "count": len(items),
        "error_count": error_count,
    }
    return items, status


def _glob_matches_path(pattern: str, rel_path: str) -> bool:
    """Match a ci-checks.json path pattern (supports `**`) against a repo-relative POSIX path."""
    pat = pattern.strip().lstrip("./")
    if not pat:
        return False
    if pat == rel_path:
        return True
    if "**" in pat:
        # Convert glob with ** into regex
        escaped = re.escape(pat)
        escaped = escaped.replace(r"\*\*/", "(?:.+/)?")
        escaped = escaped.replace(r"\*\*", ".*")
        escaped = escaped.replace(r"\*", "[^/]*")
        escaped = escaped.replace(r"\?", "[^/]")
        return re.fullmatch(escaped, rel_path) is not None
    return fnmatch.fnmatch(rel_path, pat)


def _match_ci_checks(files: list[str], repo_root: Path) -> tuple[list[dict[str, Any]], str | None]:
    ci_path = repo_root / "config" / "ci-checks.json"
    if not ci_path.is_file():
        return [], "config/ci-checks.json not found"
    try:
        data = json.loads(ci_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [], f"failed to parse ci-checks.json: {exc}"

    checks = data.get("checks", [])
    if not isinstance(checks, list):
        return [], "invalid checks list in ci-checks.json"

    if not files:
        return [], None

    matched: list[tuple[int, dict[str, Any]]] = []
    seen_ids: set[str] = set()

    for chk in checks:
        if not isinstance(chk, dict):
            continue
        cid = str(chk.get("id") or "").strip()
        cmd = str(chk.get("cmd") or "").strip()
        if not cid or not cmd or cid in seen_ids:
            continue

        paths = chk.get("paths") or []
        tests = chk.get("tests") or []
        matched_files: list[str] = []
        specificity = 0

        for f in files:
            if isinstance(tests, list) and f in tests:
                matched_files.append(f)
                specificity = max(specificity, 3)
                continue
            if isinstance(paths, list):
                for pat in paths:
                    if not isinstance(pat, str):
                        continue
                    if pat == f:
                        matched_files.append(f)
                        specificity = max(specificity, 3)
                        break
                    if _glob_matches_path(pat, f):
                        matched_files.append(f)
                        # Prefer narrower globs over repo-wide '**/*.py'
                        spec = 1 if pat.startswith("**/") or pat in {"**/*.py", "**/*.sh", "scripts/**"} else 2
                        specificity = max(specificity, spec)
                        break

        if matched_files:
            seen_ids.add(cid)
            matched.append(
                (
                    specificity,
                    {
                        "id": cid,
                        "cmd": cmd,
                        "matched_files": sorted(set(matched_files)),
                    },
                )
            )

    matched.sort(key=lambda t: (-t[0], t[1]["id"]))
    return [entry for _, entry in matched[:8]], None


def _collect_recent_commits(files: list[str], repo_root: Path) -> tuple[list[str], str | None]:
    existing_files = [f for f in files if (repo_root / f).exists()]
    cmd = ["git", "log", "-n", "5", "--oneline"]
    if existing_files:
        cmd.extend(["--", *existing_files])
    try:
        proc = subprocess.run(
            cmd,
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], str(exc)[:160]

    if proc.returncode != 0:
        err = (proc.stderr or "").strip()
        return [], err[:160] if err else f"git log exited {proc.returncode}"

    commits = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not commits and existing_files:
        # New untracked file: fall back to repo-wide recent commits
        try:
            proc2 = subprocess.run(
                ["git", "log", "-n", "5", "--oneline"],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
            if proc2.returncode == 0:
                commits = [line.strip() for line in proc2.stdout.splitlines() if line.strip()]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return commits[:5], None


def _collect_code_ownership(
    files: list[str],
    repo_root: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    commits, git_err = _collect_recent_commits(files, repo_root)
    checks, ci_err = _match_ci_checks(files, repo_root)

    errors = [e for e in (git_err, ci_err) if e]
    if errors and not commits and not checks:
        status: dict[str, Any] = {"status": "unavailable", "error": "; ".join(errors)}
    elif errors:
        status = {
            "status": "degraded",
            "recent_commits": len(commits),
            "owning_checks": len(checks),
            "error": "; ".join(errors),
        }
    else:
        status = {
            "status": "ok",
            "recent_commits": len(commits),
            "owning_checks": len(checks),
        }

    return {"recent_commits": commits, "owning_checks": checks}, status


def render_causal_packet_markdown(packet: dict[str, Any]) -> str:
    """Render a causal context packet deterministically to compact Markdown."""
    lines: list[str] = []
    task = packet.get("task", "")
    files = packet.get("files", [])
    sources = packet.get("sources_status", {})
    sections = packet.get("sections", {})

    lines.append("# Causal Context Packet (v2)")
    lines.append(f"Task: {task}")
    if files:
        lines.append(f"Files: {', '.join(files)}")

    src_summary = ", ".join(
        f"{name}={meta.get('status', 'unknown')}"
        for name, meta in sorted(sources.items())
    )
    lines.append(f"Sources: {src_summary}")

    # 1. Code & Test Ownership (highest actionability)
    own = sections.get("code_ownership", {})
    checks = own.get("owning_checks", [])
    commits = own.get("recent_commits", [])
    if checks or commits:
        lines.append("\n## Code & Test Ownership")
        lines.extend(
            f"- Test [{chk['id']}]: `{chk['cmd']}` ({', '.join(chk.get('matched_files', []))})"
            for chk in checks
        )
        lines.extend(f"- Commit: {c}" for c in commits)

    # 2. Beads Task & Plan Context
    beads = sections.get("beads", {})
    ready_items = beads.get("ready_items", [])
    claims = beads.get("active_claims", [])
    if ready_items or claims:
        summary = beads.get("summary", {})
        lines.append(
            f"\n## Beads Ready Queue (ready={summary.get('ready_count', 0)}, claimed={summary.get('claimed_count', 0)})"
        )
        lines.extend(
            (
                f"- {it['beads_id']} (P{it.get('priority', '?')}, {it.get('status', '')})"
                + (f" [claimed:{it['claimed_by']}]" if it.get("claimed_by") else "")
                + f": {it.get('name', '')}"
            )
            for it in ready_items
        )
        lines.extend(
            f"- Claim: {cl['beads_id']} by {cl['lane']} ({cl['claimed_at']})"
            for cl in claims
        )

    # 3. Bi-Temporal Memory Facts
    facts = sections.get("memory_facts", [])
    if facts:
        lines.append("\n## Active Memory Facts")
        lines.extend(f"- [{f.get('scope', 'general')}] {f.get('fact', '')}" for f in facts)

    # 4. Live Tempo Traces / Errors
    traces = sections.get("tempo_traces", [])
    if traces:
        lines.append("\n## Recent Tempo Traces")
        lines.extend(
            f"- {tr['trace_id'][:12]} {tr['root_service']} {tr['root_name']} "
            f"({tr['duration_ms']}ms){' [ERROR]' if tr.get('is_error') else ''}"
            for tr in traces
        )

    return "\n".join(lines).rstrip() + "\n"


def _enforce_budget(packet: dict[str, Any], max_tokens: int) -> dict[str, Any]:
    """Deterministically trim sections until rendered markdown fits within max_tokens."""
    max_chars = max_tokens * CHARS_PER_TOKEN
    truncated: list[str] = []

    def _mark(name: str) -> None:
        if name not in truncated:
            truncated.append(name)

    sections = packet["sections"]

    def _fits() -> tuple[bool, str]:
        md = render_causal_packet_markdown(packet)
        return (len(md) <= max_chars and estimate_tokens(md) <= max_tokens), md

    ok, md = _fits()

    # Step 1: Trim tempo_traces
    while not ok and sections["tempo_traces"]:
        sections["tempo_traces"].pop()
        _mark("tempo_traces")
        ok, md = _fits()

    # Step 2: Trim memory_facts
    while not ok and sections["memory_facts"]:
        sections["memory_facts"].pop()
        _mark("memory_facts")
        ok, md = _fits()

    # Step 3: Trim beads active_claims, then ready_items
    while not ok and sections["beads"]["active_claims"]:
        sections["beads"]["active_claims"].pop()
        _mark("beads.active_claims")
        ok, md = _fits()

    while not ok and sections["beads"]["ready_items"]:
        sections["beads"]["ready_items"].pop()
        _mark("beads.ready_items")
        ok, md = _fits()

    # Step 4: Trim code_ownership commits, then owning_checks
    while not ok and sections["code_ownership"]["recent_commits"]:
        sections["code_ownership"]["recent_commits"].pop()
        _mark("code_ownership.recent_commits")
        ok, md = _fits()

    while not ok and sections["code_ownership"]["owning_checks"]:
        sections["code_ownership"]["owning_checks"].pop()
        _mark("code_ownership.owning_checks")
        ok, md = _fits()

    # Step 5: Hard cap if max_tokens is extremely small (e.g. header alone exceeds cap)
    if not ok:
        _mark("header_hard_cap")
        if max_chars <= 3:
            md = md[:max_chars]
        else:
            md = md[: max_chars - 4].rstrip() + "...\n"
            if len(md) > max_chars:
                md = md[:max_chars]

    chars_used = len(md)
    tokens_used = estimate_tokens(md)
    packet["truncated_sections"] = truncated
    packet["budget_used"] = {
        "chars": chars_used,
        "tokens": tokens_used,
        "max_tokens": max_tokens,
        "max_chars": max_chars,
        "utilization_pct": round((tokens_used / max_tokens) * 100.0, 2) if max_tokens > 0 else 0.0,
    }
    packet["markdown"] = md
    return packet


def build_causal_context_packet(
    task: str,
    files: Iterable[str] | None = None,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    repo_root: Path | str | None = None,
    memory_base_url: str | None = None,
    tempo_base_url: str | None = None,
    http_timeout_s: float = DEFAULT_HTTP_TIMEOUT_S,
    now_epoch: float | None = None,
) -> dict[str, Any]:
    """Assemble a strictly token-bounded Unified Causal Context Packet."""
    if not isinstance(task, str) or not task.strip():
        raise ValueError("task must be a non-empty string")
    if not isinstance(max_tokens, int) or max_tokens <= 0:
        raise ValueError("max_tokens must be a positive integer")

    clean_task = " ".join(task.strip().split())
    root = resolve_repo_root(repo_root)
    valid_files = validate_repo_files(files, root)
    keywords = _extract_keywords(clean_task, valid_files)

    mem_url = memory_base_url if memory_base_url is not None else default_memory_base_url()
    tmp_url = tempo_base_url if tempo_base_url is not None else default_tempo_base_url()

    beads_sec, beads_status = _collect_beads_context(clean_task, valid_files, root, keywords)
    memory_sec, memory_status = _collect_memory_facts(
        mem_url,
        keywords,
        timeout_s=http_timeout_s,
        limit=8,
        now_epoch=now_epoch,
    )
    tempo_sec, tempo_status = _collect_tempo_traces(
        tmp_url,
        keywords,
        timeout_s=http_timeout_s,
        limit=5,
    )
    own_sec, own_status = _collect_code_ownership(valid_files, root)

    packet: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "task": clean_task,
        "files": valid_files,
        "max_tokens": max_tokens,
        "max_chars": max_tokens * CHARS_PER_TOKEN,
        "sources_status": {
            "beads": beads_status,
            "memory_facts": memory_status,
            "tempo_traces": tempo_status,
            "code_ownership": own_status,
        },
        "sections": {
            "beads": beads_sec,
            "memory_facts": memory_sec,
            "tempo_traces": tempo_sec,
            "code_ownership": own_sec,
        },
        "truncated_sections": [],
        "budget_used": {},
        "markdown": "",
    }
    return _enforce_budget(packet, max_tokens)


def build_causal_packet_prompt(
    task: str,
    files: Iterable[str] | None = None,
    *,
    max_tokens: int = 1200,
    repo_root: Path | str | None = None,
    memory_base_url: str | None = None,
    tempo_base_url: str | None = None,
    http_timeout_s: float = DEFAULT_HTTP_TIMEOUT_S,
) -> str:
    """Build a bounded `<causal-context-packet>` prompt prefix; fail-open to ''."""
    try:
        cap = min(max(int(max_tokens), 64), DEFAULT_MAX_TOKENS)
        packet = build_causal_context_packet(
            task,
            files,
            max_tokens=cap,
            repo_root=repo_root,
            memory_base_url=memory_base_url,
            tempo_base_url=tempo_base_url,
            http_timeout_s=http_timeout_s,
        )
        md = packet.get("markdown", "").strip()
        if not md:
            return ""
        return f"<causal-context-packet>\n{md}\n</causal-context-packet>"
    except Exception:
        return ""
