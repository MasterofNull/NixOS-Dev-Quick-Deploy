#!/usr/bin/env python3
"""Attribution-gated verified trajectory collector (`f3-s5-trajectory-collector`).

Collects independently reviewed, verified coding-agent trajectories from:
1. Review receipts (`.agents/delegation/review-receipts/*.json` and git `review-receipts` ref),
2. OTel GenAI experience spools (OpenLineage + `gen_ai.*` JSONL),
3. Git commit metadata for verified receipt SHAs.

Strict Rule 19 / Rule 23 anti-poisoning contract:
- Every candidate MUST pass ``evaluate_learning_sink_gate()`` from
  ``ai-stack/mcp-servers/hybrid-coordinator/telemetry/otel_genai.py``.
- Rejects ``poisoned``, ``unverified``, ``infrastructure_error``, ``infeasible``,
  ``cancelled``, revoked receipts, non-PASS verdicts, and self-reviewed trajectories
  (``author_lane == reviewer_lane`` or missing lane provenance).
- Scrubs secret patterns before writing OpenAI/ShareGPT JSONL with ``0o600`` mode.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _ensure_otel_genai_importable() -> None:
    """Add hybrid-coordinator root to sys.path using standard imports (no spec_from_file_location)."""
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    env_repo = os.environ.get("REPO_ROOT", "").strip()
    if env_repo:
        candidates.append(Path(env_repo) / "ai-stack" / "mcp-servers" / "hybrid-coordinator")
    for parent in here.parents:
        hc = parent / "ai-stack" / "mcp-servers" / "hybrid-coordinator"
        if hc.is_dir():
            candidates.append(hc)
            break
    for cand in candidates:
        if cand.is_dir() and str(cand) not in sys.path:
            sys.path.insert(0, str(cand))


_ensure_otel_genai_importable()
from telemetry.otel_genai import evaluate_learning_sink_gate  # type: ignore[import-not-found]

_PASS_VERDICTS = frozenset({"PASS", "APPROVED", "PASS_WITH_FOLLOWUPS"})

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|auth[_-]?token)\s*([=:])\s*['\"]?[^\s'\",;}{]+['\"]?"),
        r"\1\2[REDACTED]",
    ),
    (
        re.compile(r"Bearer\s+[A-Za-z0-9._\-+/=]{8,}"),
        "Bearer [REDACTED]",
    ),
    (
        re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{12,}\b"),
        "sk-[REDACTED]",
    ),
    (
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
        "gh_[REDACTED]",
    ),
    (
        re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        "github_pat_[REDACTED]",
    ),
    (
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "AKIA[REDACTED]",
    ),
    (
        re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b"),
        "AIza[REDACTED]",
    ),
    (
        re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}\b"),
        "xox-[REDACTED]",
    ),
)

_SYSTEM_PROMPT = (
    "You are an Ouros autonomous software engineering agent. Follow NixOS declarative-only "
    "standards, minimal-code discipline, OWASP security hygiene, and independent peer review."
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def default_output_path() -> Path:
    state_home = Path(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")))
    return state_home / "ouros" / "trajectories" / "verified-sharegpt.jsonl"


def default_spool_dir() -> Path:
    state_home = Path(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")))
    return state_home / "ouros" / "experience-spool"


def scrub_secrets(text: str) -> tuple[str, int]:
    """Scrub secret/credential patterns from text and return ``(cleaned, replacements)``."""
    cleaned = text
    total = 0
    for pattern, repl in _SECRET_PATTERNS:
        cleaned, count = pattern.subn(repl, cleaned)
        total += count
    return cleaned, total


def _scrub_obj(value: Any) -> tuple[Any, int]:
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, list):
        out_list = []
        total = 0
        for item in value:
            cleaned, count = _scrub_obj(item)
            out_list.append(cleaned)
            total += count
        return out_list, total
    if isinstance(value, dict):
        out_dict = {}
        total = 0
        for k, v in value.items():
            cleaned, count = _scrub_obj(v)
            out_dict[k] = cleaned
            total += count
        return out_dict, total
    return value, 0


def _normalize_lane(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().lower()


def _load_git_ref_receipts(
    repo_root: Path,
    ref_name: str,
) -> tuple[list[tuple[str, dict[str, Any]]], set[tuple[int | None, str]]]:
    """Load receipts and revocations from a git ref (e.g. ``refs/remotes/origin/review-receipts``)."""
    receipts: list[tuple[str, dict[str, Any]]] = []
    revoked: set[tuple[int | None, str]] = set()

    if not (repo_root / ".git").exists():
        return receipts, revoked

    # Resolve first existing candidate ref.
    candidates = [ref_name]
    if ref_name == "review-receipts":
        candidates = ["refs/remotes/origin/review-receipts", "refs/heads/review-receipts", "review-receipts"]

    resolved_ref: str | None = None
    for cand in candidates:
        chk = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--verify", "--quiet", cand],
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode == 0:
            resolved_ref = cand
            break

    if not resolved_ref:
        return receipts, revoked

    ls_proc = subprocess.run(
        ["git", "-C", str(repo_root), "ls-tree", "-r", "--name-only", resolved_ref],
        capture_output=True,
        text=True,
        check=False,
    )
    if ls_proc.returncode != 0:
        return receipts, revoked

    for raw_rel_path in ls_proc.stdout.splitlines():
        rel_path = raw_rel_path.strip()
        if not rel_path.endswith(".json"):
            continue
        show_proc = subprocess.run(
            ["git", "-C", str(repo_root), "show", f"{resolved_ref}:{rel_path}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if show_proc.returncode != 0:
            continue
        try:
            data = json.loads(show_proc.stdout)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        if rel_path.startswith("revocations/"):
            pr_val = data.get("pr")
            sha_val = str(data.get("reviewed_head_sha") or "").strip()
            if sha_val:
                revoked.add((int(pr_val) if isinstance(pr_val, int) else None, sha_val))
        else:
            raw_sha = hashlib.sha256(show_proc.stdout.encode("utf-8")).hexdigest()
            receipts.append((raw_sha, data))

    return receipts, revoked


def _load_dir_receipts(
    receipts_dir: Path,
) -> tuple[list[tuple[str, dict[str, Any]]], set[tuple[int | None, str]]]:
    """Load receipts and revocations from a local directory."""
    receipts: list[tuple[str, dict[str, Any]]] = []
    revoked: set[tuple[int | None, str]] = set()
    if not receipts_dir.is_dir():
        return receipts, revoked

    for path in sorted(receipts_dir.rglob("*.json")):
        try:
            raw_text = path.read_text(encoding="utf-8", errors="replace")
            data = json.loads(raw_text)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        if "revocations" in path.parts or data.get("revoked_at"):
            pr_val = data.get("pr")
            sha_val = str(data.get("reviewed_head_sha") or "").strip()
            if sha_val:
                revoked.add((int(pr_val) if isinstance(pr_val, int) else None, sha_val))
        else:
            raw_sha = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            receipts.append((raw_sha, data))

    return receipts, revoked


def _commit_summary(repo_root: Path, sha: str) -> tuple[str, str, str]:
    """Return ``(subject, body, stat_summary)`` for a commit if present in ``repo_root``."""
    if not sha or not (repo_root / ".git").exists():
        return "", "", ""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "show", "--stat", "--format=%s%x1f%b%x1f", sha],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return "", "", ""
    parts = proc.stdout.split("\x1f", 2)
    subject = parts[0].strip() if len(parts) > 0 else ""
    body = parts[1].strip() if len(parts) > 1 else ""
    stat = parts[2].strip()[:1200] if len(parts) > 2 else ""
    return subject, body, stat


def evaluate_receipt_candidate(
    receipt: dict[str, Any],
    *,
    revoked: set[tuple[int | None, str]] | None = None,
) -> dict[str, Any]:
    """Apply Rule 19/23 anti-poisoning checks + ``evaluate_learning_sink_gate`` to a receipt."""
    pr_num = receipt.get("pr") if isinstance(receipt.get("pr"), int) else None
    head_sha = str(receipt.get("reviewed_head_sha") or "").strip()
    author_lane = _normalize_lane(receipt.get("author_lane"))
    reviewer_lane = _normalize_lane(receipt.get("reviewer_lane"))
    verdict = str(receipt.get("verdict") or "").strip().upper()

    is_revoked = bool(
        revoked
        and head_sha
        and ((pr_num, head_sha) in revoked or (None, head_sha) in revoked)
    )
    explicit_poisoned = bool(receipt.get("poisoned", False)) or is_revoked
    if is_revoked:
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution="unknown",
            attribution_supplied=True,
            verified=False,
            poisoned=True,
        )
        return {"accepted": False, "reason": "revoked_receipt", "gate": gate}

    if explicit_poisoned:
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution=receipt.get("attribution"),
            attribution_supplied=bool(receipt.get("attribution")),
            verified=False,
            poisoned=True,
        )
        return {"accepted": False, "reason": gate["reason"], "gate": gate}

    if not author_lane or not reviewer_lane or author_lane == "unknown" or reviewer_lane == "unknown":
        gate = evaluate_learning_sink_gate(
            outcome="unknown",
            attribution="unknown",
            attribution_supplied=True,
            verified=False,
            poisoned=False,
        )
        return {"accepted": False, "reason": "missing_lane_provenance", "gate": gate}

    if author_lane == reviewer_lane:
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution="unknown",
            attribution_supplied=True,
            verified=False,
            poisoned=True,
        )
        return {"accepted": False, "reason": "self_reviewed_rejected", "gate": gate}

    if receipt.get("verified") is False:
        gate = evaluate_learning_sink_gate(
            outcome="success" if verdict in _PASS_VERDICTS else "failure",
            attribution=receipt.get("attribution"),
            attribution_supplied=bool(receipt.get("attribution")),
            verified=False,
            poisoned=False,
        )
        return {"accepted": False, "reason": gate["reason"], "gate": gate}

    if verdict not in _PASS_VERDICTS:
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution=receipt.get("attribution") or "unknown",
            attribution_supplied=True,
            verified=True,
            poisoned=False,
        )
        return {"accepted": False, "reason": f"non_pass_verdict:{verdict or 'EMPTY'}", "gate": gate}

    raw_attr = receipt.get("attribution")
    attr_supplied = raw_attr is not None and str(raw_attr).strip() != ""
    gate = evaluate_learning_sink_gate(
        outcome="success",
        attribution=raw_attr,
        attribution_supplied=attr_supplied,
        user_feedback=int(receipt.get("user_feedback") or 0),
        verified=True,
        poisoned=False,
    )
    if not (gate["learning_eligible"] and gate["positive"]):
        return {"accepted": False, "reason": gate["reason"], "gate": gate}

    return {"accepted": True, "reason": gate["reason"], "gate": gate}


def evaluate_spool_candidate(record: dict[str, Any]) -> dict[str, Any]:
    """Re-verify an OTel GenAI experience spool entry through ``evaluate_learning_sink_gate``."""
    ol = record.get("openlineage", record)
    facet = ((ol.get("run") or {}).get("facets") or {}).get("genai_attribution")
    if not isinstance(facet, dict):
        return {"accepted": False, "reason": "missing_genai_attribution_facet", "gate": None}

    author_ids = {str(x) for x in (facet.get("author_run_ids") or []) if x}
    reviewer_ids = {str(x) for x in (facet.get("reviewed_run_ids") or []) if x}
    if author_ids and reviewer_ids and (author_ids & reviewer_ids):
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution="unknown",
            attribution_supplied=True,
            verified=False,
            poisoned=True,
        )
        return {"accepted": False, "reason": "self_reviewed_spool_rejected", "gate": gate}

    author_lane = _normalize_lane(record.get("author_lane") or facet.get("author_lane") or facet.get("model"))
    reviewer_lane = _normalize_lane(record.get("reviewer_lane") or facet.get("reviewer_lane"))
    if reviewer_lane and author_lane and reviewer_lane == author_lane:
        gate = evaluate_learning_sink_gate(
            outcome="failure",
            attribution="unknown",
            attribution_supplied=True,
            verified=False,
            poisoned=True,
        )
        return {"accepted": False, "reason": "self_reviewed_spool_rejected", "gate": gate}

    sink_decision = str(facet.get("sink_gate_decision") or "")
    poisoned = bool(record.get("poisoned", False)) or ("poisoned" in sink_decision)
    verified = (record.get("verified", True) is not False) and ("unverified" not in sink_decision)
    if not reviewer_ids and not reviewer_lane:
        verified = False

    outcome = str(facet.get("outcome") or "unknown")
    attribution = facet.get("attribution")
    attribution_supplied = bool(facet.get("attribution_supplied", False))
    if isinstance(attribution, str) and attribution in {"infrastructure_error", "infeasible", "cancelled"}:
        attribution_supplied = True

    gate = evaluate_learning_sink_gate(
        outcome=outcome,
        attribution=attribution,
        attribution_supplied=attribution_supplied,
        user_feedback=int(record.get("user_feedback") or 0),
        verified=verified,
        poisoned=poisoned,
    )
    if not (gate["learning_eligible"] and gate["positive"]):
        return {"accepted": False, "reason": gate["reason"], "gate": gate}

    return {"accepted": True, "reason": gate["reason"], "gate": gate}


def collect_verified_trajectories(
    *,
    repo_root: str | Path,
    output_path: str | Path | None = None,
    receipts_dir: str | Path | None = None,
    receipts_ref: str | None = "review-receipts",
    spool_dir: str | Path | None = None,
    limit: int = 500,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Scan review receipts and OTel spools, gate via ``evaluate_learning_sink_gate``, export ShareGPT JSONL."""
    root = Path(repo_root).resolve()
    out_path = Path(output_path) if output_path is not None else default_output_path()
    r_dir = Path(receipts_dir) if receipts_dir is not None else (root / ".agents" / "delegation" / "review-receipts")
    s_dir = Path(spool_dir) if spool_dir is not None else default_spool_dir()

    all_receipts: list[tuple[str, dict[str, Any]]] = []
    all_revoked: set[tuple[int | None, str]] = set()

    dir_receipts, dir_revoked = _load_dir_receipts(r_dir)
    all_receipts.extend(dir_receipts)
    all_revoked.update(dir_revoked)

    if receipts_ref:
        ref_receipts, ref_revoked = _load_git_ref_receipts(root, receipts_ref)
        all_receipts.extend(ref_receipts)
        all_revoked.update(ref_revoked)

    exported_rows: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    rejection_counts: dict[str, int] = {}
    scanned = 0
    secrets_scrubbed = 0

    def _bump_reject(reason: str) -> None:
        rejection_counts[reason] = rejection_counts.get(reason, 0) + 1

    # 1. Process review receipts
    for receipt_sha, receipt in all_receipts:
        scanned += 1
        decision = evaluate_receipt_candidate(receipt, revoked=all_revoked)
        if not decision["accepted"]:
            _bump_reject(decision["reason"])
            continue

        head_sha = str(receipt.get("reviewed_head_sha") or "").strip()
        dedup_key = f"receipt:{head_sha}:{receipt_sha}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        subject, body, stat = _commit_summary(root, head_sha)
        pr_num = receipt.get("pr")
        user_prompt = (
            f"Implement PR #{pr_num}: {subject}"
            if subject
            else f"Implement verified change for PR #{pr_num} ({head_sha[:12]})."
        )
        assistant_parts = [
            f"Verified implementation for PR #{pr_num} (commit {head_sha[:12]}).",
        ]
        if body:
            assistant_parts.append(body[:2000])
        if stat:
            assistant_parts.append(f"Changed files:\n{stat}")

        row = {
            "verified": True,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": "\n\n".join(assistant_parts)},
            ],
            "metadata": {
                "source": "review_receipt",
                "author_lane": _normalize_lane(receipt.get("author_lane")),
                "reviewer_lane": _normalize_lane(receipt.get("reviewer_lane")),
                "pr": pr_num,
                "commit": head_sha,
                "receipt_sha": receipt_sha,
                "verdict": str(receipt.get("verdict") or "").strip().upper(),
                "sink_gate_reason": decision["reason"],
                "collected_at": _utc_now_iso(),
            },
        }
        cleaned_row, scrubbed = _scrub_obj(row)
        secrets_scrubbed += scrubbed
        exported_rows.append(cleaned_row)
        if len(exported_rows) >= limit:
            break

    # 2. Process OTel GenAI experience spools
    if len(exported_rows) < limit and s_dir.is_dir():
        for spool_file in sorted(s_dir.glob("*.jsonl")):
            try:
                lines = spool_file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for raw_line in lines:
                line = raw_line.strip()
                if not line:
                    continue
                scanned += 1
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    _bump_reject("malformed_spool_json")
                    continue
                if not isinstance(rec, dict):
                    _bump_reject("malformed_spool_record")
                    continue

                decision = evaluate_spool_candidate(rec)
                if not decision["accepted"]:
                    _bump_reject(decision["reason"])
                    continue

                ol = rec.get("openlineage", rec)
                run_id = str((ol.get("run") or {}).get("runId") or "")
                facet = ((ol.get("run") or {}).get("facets") or {}).get("genai_attribution") or {}
                dedup_key = f"spool:{run_id}"
                if run_id and dedup_key in seen_keys:
                    continue
                if run_id:
                    seen_keys.add(dedup_key)

                prompt_text = str(rec.get("prompt") or f"Execute verified task for run {run_id}.")
                response_text = str(rec.get("response") or rec.get("summary") or f"Completed verified run {run_id}.")
                row = {
                    "verified": True,
                    "messages": [
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": prompt_text},
                        {"role": "assistant", "content": response_text},
                    ],
                    "metadata": {
                        "source": "otel_spool",
                        "author_lane": _normalize_lane(rec.get("author_lane") or facet.get("model")),
                        "reviewer_lane": _normalize_lane(rec.get("reviewer_lane") or "independent"),
                        "pr": rec.get("pr"),
                        "commit": str(rec.get("commit") or ""),
                        "receipt_sha": str(rec.get("receipt_sha") or run_id),
                        "verdict": "PASS",
                        "sink_gate_reason": decision["reason"],
                        "collected_at": _utc_now_iso(),
                    },
                }
                cleaned_row, scrubbed = _scrub_obj(row)
                secrets_scrubbed += scrubbed
                exported_rows.append(cleaned_row)
                if len(exported_rows) >= limit:
                    break
            if len(exported_rows) >= limit:
                break

    if not dry_run:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".traj-", suffix=".jsonl", dir=str(out_path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                for row in exported_rows:
                    fh.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, out_path)
            os.chmod(out_path, 0o600)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    rejected = sum(rejection_counts.values())
    return {
        "ok": True,
        "dry_run": dry_run,
        "repo_root": str(root),
        "output_path": str(out_path),
        "scanned": scanned,
        "exported": len(exported_rows),
        "rejected": rejected,
        "rejection_reasons": rejection_counts,
        "secrets_scrubbed": secrets_scrubbed,
        "redactions_applied": secrets_scrubbed,
        "file_mode": "0600" if not dry_run else None,
    }
