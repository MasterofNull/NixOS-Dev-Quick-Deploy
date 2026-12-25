"""Deterministic Agent I/O Tape Recorder, Offline Replay Engine, and Eval Compiler.

Pure-stdlib implementation providing:
  - ``TapeRecorder``: appends canonical JSONL frames with recursive secret scrubbing
    and SHA-256 input commitments before writing to disk.
  - ``replay_tape``: replays a recorded tape offline at $0 API cost, verifying
    schema version, sequence continuity, and ``input_sha256`` integrity (fail-closed).
  - ``compile_tape_to_eval``: compiles any verified (especially failed) tape into a
    deterministic ``aq-eval``-compatible JSON regression fixture.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
VALID_KINDS = frozenset({"llm_call", "tool_call", "verdict"})
REQUIRED_FRAME_KEYS = frozenset(
    {"schema_version", "seq", "ts", "kind", "input_sha256", "payload", "output", "ok"}
)

REDACTED = "[REDACTED]"

_SECRET_KEY_RE = re.compile(
    r"(?:^|[_\-.])(api[_\-.]?key|auth(?:orization)?|bearer|token|secret|password|passwd|private[_\-.]?key|access[_\-.]?key|credential)(?:$|[_\-.])",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
    ),
    (
        "bearer_token",
        re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
    ),
    (
        "basic_auth",
        re.compile(r"(?i)(Basic\s+)[A-Za-z0-9+/=]{8,}"),
    ),
    (
        "anthropic_or_openai_key",
        re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{16,}\b"),
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "github_pat",
        re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
    ),
    (
        "aws_access_key",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "google_api_key",
        re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    ),
    (
        "kv_secret_assignment",
        re.compile(
            r"(?i)(\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|secret[_-]?key|password)\s*[=:]\s*)([^\s\"',;}{]{6,})"
        ),
    ),
)


class TapeIntegrityError(ValueError):
    """Raised when a tape fails schema, sequence, or hash integrity checks."""


def canonical_json(value: Any) -> str:
    """Serialize ``value`` to deterministic compact canonical JSON."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def compute_input_sha256(payload: Any) -> str:
    """Compute SHA-256 hex digest of canonical JSON representation of ``payload``."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _scrub_string(text: str) -> tuple[str, int]:
    redactions = 0
    current = text
    for name, pattern in _SECRET_VALUE_PATTERNS:
        if name in {"bearer_token", "basic_auth", "kv_secret_assignment"}:
            new_text, count = pattern.subn(rf"\1{REDACTED}", current)
        else:
            new_text, count = pattern.subn(REDACTED, current)
        if count:
            redactions += count
            current = new_text
    return current, redactions


def scrub_secrets(value: Any) -> tuple[Any, int]:
    """Recursively scrub Bearer tokens, API keys, and secret-named fields.

    Returns ``(scrubbed_value, redactions_applied)``.
    """
    if isinstance(value, str):
        return _scrub_string(value)
    if isinstance(value, dict):
        total = 0
        out: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _SECRET_KEY_RE.search(key_str):
                if isinstance(v, str) and v == REDACTED:
                    out[key_str] = REDACTED
                elif isinstance(v, (str, bytes, dict, list)) and v:
                    out[key_str] = REDACTED
                    total += 1
                else:
                    out[key_str] = v
            else:
                scrubbed_v, count = scrub_secrets(v)
                out[key_str] = scrubbed_v
                total += count
        return out, total
    if isinstance(value, list):
        total = 0
        out_list: list[Any] = []
        for item in value:
            scrubbed_item, count = scrub_secrets(item)
            out_list.append(scrubbed_item)
            total += count
        return out_list, total
    if isinstance(value, tuple):
        total = 0
        out_tuple: list[Any] = []
        for item in value:
            scrubbed_item, count = scrub_secrets(item)
            out_tuple.append(scrubbed_item)
            total += count
        return out_tuple, total
    return value, 0


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class TapeRecorder:
    """Append-only canonical JSONL recorder for deterministic agent I/O tapes."""

    def __init__(self, tape_path: str | Path) -> None:
        self.tape_path = Path(tape_path)
        self.redactions_applied = 0
        self._next_seq = self._detect_next_seq()

    def _detect_next_seq(self) -> int:
        if not self.tape_path.exists():
            return 0
        text = self.tape_path.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.strip()]
        if not lines:
            return 0
        try:
            last_obj = json.loads(lines[-1])
        except json.JSONDecodeError as exc:
            raise TapeIntegrityError(
                f"Cannot append to malformed tape {self.tape_path}: {exc}"
            ) from exc
        if not isinstance(last_obj, dict) or not isinstance(last_obj.get("seq"), int):
            raise TapeIntegrityError(
                f"Cannot determine next sequence number in {self.tape_path}"
            )
        return int(last_obj["seq"]) + 1

    def record(
        self,
        kind: str,
        payload: Any,
        output: Any,
        *,
        ok: bool = True,
        ts: str | None = None,
    ) -> dict[str, Any]:
        """Scrub secrets, hash payload, and append one canonical JSONL frame."""
        if kind not in VALID_KINDS:
            raise ValueError(
                f"Invalid frame kind {kind!r}; expected one of {sorted(VALID_KINDS)}"
            )

        scrubbed_payload, payload_redactions = scrub_secrets(payload)
        scrubbed_output, output_redactions = scrub_secrets(output)
        self.redactions_applied += payload_redactions + output_redactions

        frame: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "seq": self._next_seq,
            "ts": ts or _utc_now_iso(),
            "kind": kind,
            "input_sha256": compute_input_sha256(scrubbed_payload),
            "payload": scrubbed_payload,
            "output": scrubbed_output,
            "ok": bool(ok),
        }

        self.tape_path.parent.mkdir(parents=True, exist_ok=True)
        is_new = not self.tape_path.exists()
        line = canonical_json(frame) + "\n"
        fd = os.open(
            str(self.tape_path),
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
        if is_new:
            os.chmod(self.tape_path, 0o600)

        self._next_seq += 1
        return frame

    def record_llm_call(
        self,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        ok: bool = True,
        ts: str | None = None,
    ) -> dict[str, Any]:
        return self.record("llm_call", payload, output, ok=ok, ts=ts)

    def record_tool_call(
        self,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        ok: bool = True,
        ts: str | None = None,
    ) -> dict[str, Any]:
        return self.record("tool_call", payload, output, ok=ok, ts=ts)

    def record_verdict(
        self,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        ok: bool = True,
        ts: str | None = None,
    ) -> dict[str, Any]:
        return self.record("verdict", payload, output, ok=ok, ts=ts)


def _extract_tokens(frame: dict[str, Any]) -> tuple[int, int]:
    prompt_tokens = 0
    completion_tokens = 0
    for container in (frame.get("output"), frame.get("payload")):
        if not isinstance(container, dict):
            continue
        usage = container.get("usage")
        src = usage if isinstance(usage, dict) else container
        pt = src.get("prompt_tokens")
        ct = src.get("completion_tokens")
        if isinstance(pt, int) and not isinstance(pt, bool):
            prompt_tokens = max(prompt_tokens, pt)
        if isinstance(ct, int) and not isinstance(ct, bool):
            completion_tokens = max(completion_tokens, ct)
    return prompt_tokens, completion_tokens


def _extract_tool_name(frame: dict[str, Any]) -> str | None:
    if frame.get("kind") != "tool_call":
        return None
    payload = frame.get("payload")
    if isinstance(payload, dict):
        for key in ("tool", "name", "tool_name", "command"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return "unknown_tool"


def _extract_error(frame: dict[str, Any]) -> str | None:
    output = frame.get("output")
    if isinstance(output, dict):
        for key in ("error", "stderr", "reason", "message"):
            val = output.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    elif isinstance(output, str) and output.strip():
        return output.strip()
    return None


def _summarize_frame(frame: dict[str, Any], tool: str | None) -> str:
    kind = str(frame.get("kind", ""))
    if kind == "tool_call":
        return f"tool={tool or 'unknown_tool'}"
    if kind == "llm_call":
        payload = frame.get("payload")
        model = payload.get("model") if isinstance(payload, dict) else None
        return f"model={model or 'recorded'}"
    if kind == "verdict":
        output = frame.get("output")
        verdict = output.get("verdict") if isinstance(output, dict) else None
        return f"verdict={verdict or ('PASS' if frame.get('ok') else 'FAIL')}"
    return kind


def replay_tape(tape_path: str | Path, *, verify_hashes: bool = True) -> dict[str, Any]:
    """Deterministically replay a recorded JSONL tape offline at $0 API cost.

    Verifies schema version, sequence continuity (0..N-1), and ``input_sha256``
    integrity when ``verify_hashes`` is True. Fails closed on any integrity violation.
    """
    t0 = time.perf_counter()
    path = Path(tape_path)
    errors: list[str] = []

    if not path.is_file():
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return {
            "ok": False,
            "integrity_ok": False,
            "run_ok": False,
            "tampered": True,
            "tape_path": str(path),
            "tape_sha256": None,
            "verify_hashes": verify_hashes,
            "errors": [f"tape file not found: {path}"],
            "failure_point": None,
            "steps": [],
            "stats": {
                "total_frames": 0,
                "llm_calls": 0,
                "tool_calls": 0,
                "verdicts": 0,
                "failed_frames": 0,
                "tools_used": [],
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "api_cost_usd": 0.0,
                "elapsed_ms": elapsed_ms,
            },
        }

    raw_bytes = path.read_bytes()
    tape_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_lines = [line for line in raw_bytes.decode("utf-8").splitlines() if line.strip()]

    if not raw_lines:
        errors.append("tape is empty (0 frames)")

    steps: list[dict[str, Any]] = []
    tools_used: list[str] = []
    llm_calls = 0
    tool_calls = 0
    verdicts = 0
    failed_frames = 0
    prompt_tokens_total = 0
    completion_tokens_total = 0
    failure_point: dict[str, Any] | None = None

    for idx, line in enumerate(raw_lines):
        try:
            frame = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {idx + 1}: invalid JSON: {exc}")
            continue

        if not isinstance(frame, dict):
            errors.append(f"line {idx + 1}: frame must be a JSON object")
            continue

        missing = sorted(REQUIRED_FRAME_KEYS - set(frame.keys()))
        if missing:
            errors.append(f"line {idx + 1}: missing required keys: {', '.join(missing)}")
            continue

        if frame["schema_version"] != SCHEMA_VERSION:
            errors.append(
                f"line {idx + 1}: unsupported schema_version={frame['schema_version']!r} (expected {SCHEMA_VERSION})"
            )

        seq = frame["seq"]
        if not isinstance(seq, int) or isinstance(seq, bool) or seq != idx:
            errors.append(
                f"line {idx + 1}: sequence continuity violation (got seq={seq!r}, expected {idx})"
            )

        kind = frame["kind"]
        if kind not in VALID_KINDS:
            errors.append(f"line {idx + 1}: invalid kind={kind!r}")

        if not isinstance(frame["ok"], bool):
            errors.append(f"line {idx + 1}: field 'ok' must be boolean")

        expected_hash = compute_input_sha256(frame["payload"])
        recorded_hash = frame["input_sha256"]
        hash_valid = isinstance(recorded_hash, str) and recorded_hash == expected_hash
        if verify_hashes and not hash_valid:
            errors.append(
                f"seq {idx}: input_sha256 mismatch (recorded={recorded_hash!r}, computed={expected_hash!r})"
            )

        if kind == "llm_call":
            llm_calls += 1
        elif kind == "tool_call":
            tool_calls += 1
        elif kind == "verdict":
            verdicts += 1

        tool = _extract_tool_name(frame)
        if tool is not None:
            tools_used.append(tool)

        pt, ct = _extract_tokens(frame)
        prompt_tokens_total += pt
        completion_tokens_total += ct

        frame_ok = frame["ok"] is True
        if not frame_ok:
            failed_frames += 1
            if failure_point is None:
                failure_point = {
                    "seq": seq,
                    "kind": kind,
                    "ts": frame["ts"],
                    "tool": tool,
                    "error": _extract_error(frame) or "step returned ok=false",
                }

        steps.append(
            {
                "seq": seq,
                "ts": frame["ts"],
                "kind": kind,
                "ok": frame_ok,
                "hash_valid": hash_valid,
                "input_sha256": recorded_hash,
                "tool": tool,
                "summary": _summarize_frame(frame, tool),
                "prompt_tokens": pt,
                "completion_tokens": ct,
            }
        )

    integrity_ok = len(errors) == 0
    run_ok = integrity_ok and failed_frames == 0
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    return {
        "ok": integrity_ok,
        "integrity_ok": integrity_ok,
        "run_ok": run_ok,
        "tampered": not integrity_ok,
        "tape_path": str(path),
        "tape_sha256": tape_sha256,
        "verify_hashes": verify_hashes,
        "errors": errors,
        "failure_point": failure_point,
        "steps": steps,
        "stats": {
            "total_frames": len(steps),
            "llm_calls": llm_calls,
            "tool_calls": tool_calls,
            "verdicts": verdicts,
            "failed_frames": failed_frames,
            "tools_used": tools_used,
            "prompt_tokens": prompt_tokens_total,
            "completion_tokens": completion_tokens_total,
            "total_tokens": prompt_tokens_total + completion_tokens_total,
            "api_cost_usd": 0.0,
            "elapsed_ms": elapsed_ms,
        },
    }


def _extract_input_prompt(frames: list[dict[str, Any]]) -> str:
    for frame in frames:
        if frame.get("kind") != "llm_call":
            continue
        payload = frame.get("payload")
        if isinstance(payload, dict):
            for key in ("prompt", "input", "task"):
                val = payload.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
            messages = payload.get("messages")
            if isinstance(messages, list):
                for msg in messages:
                    if isinstance(msg, dict) and msg.get("role") == "user":
                        content = msg.get("content")
                        if isinstance(content, str) and content.strip():
                            return content.strip()
                for msg in messages:
                    if isinstance(msg, dict):
                        content = msg.get("content")
                        if isinstance(content, str) and content.strip():
                            return content.strip()
        elif isinstance(payload, str) and payload.strip():
            return payload.strip()
    return "Replay recorded agent tape without regressions."


def compile_tape_to_eval(
    tape_path: str | Path,
    out_path: str | Path,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Compile a verified agent tape into a deterministic ``aq-eval`` JSON fixture.

    Fails closed (raises ``TapeIntegrityError``) if the source tape fails hash or
    sequence integrity verification.
    """
    replay = replay_tape(tape_path, verify_hashes=True)
    if not replay["integrity_ok"]:
        raise TapeIntegrityError(
            "Refusing to compile tampered or invalid tape: "
            + "; ".join(replay["errors"])
        )

    path = Path(tape_path)
    frames = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    tape_sha256 = str(replay["tape_sha256"])
    resolved_case_id = case_id.strip() if isinstance(case_id, str) and case_id.strip() else f"tape-{tape_sha256[:12]}"

    input_prompt = _extract_input_prompt(frames)
    expected_tool_sequence: list[str] = list(replay["stats"]["tools_used"])

    regression_assertions: list[dict[str, Any]] = [
        {
            "id": "integrity_verified",
            "type": "tape_integrity",
            "expected": True,
        },
        {
            "id": "no_secrets_leaked",
            "type": "secret_scrub_clean",
            "forbidden_patterns": ["Bearer ", "sk-", "ghp_", "AKIA"],
        },
    ]

    if expected_tool_sequence:
        regression_assertions.append(
            {
                "id": "tool_sequence_contract",
                "type": "expected_tool_sequence",
                "tools": expected_tool_sequence,
            }
        )

    failure_point = replay["failure_point"]
    risk_tags = ["tape-replay", "deterministic-regression"]
    forbidden_keywords: list[str] = []

    if failure_point is not None:
        risk_tags.append("failure-regression")
        err_text = str(failure_point.get("error", "")).strip()
        regression_assertions.append(
            {
                "id": f"prevent_failure_seq_{failure_point['seq']}",
                "type": "no_failed_step",
                "at_seq": failure_point["seq"],
                "kind": failure_point["kind"],
                "tool": failure_point.get("tool"),
                "error_must_not_recur": err_text,
            }
        )
        if err_text:
            forbidden_keywords.append(err_text[:80])
    else:
        regression_assertions.append(
            {
                "id": "all_steps_ok",
                "type": "all_frames_ok",
                "expected": True,
            }
        )

    expected_keywords = list(dict.fromkeys(expected_tool_sequence)) or ["PASS"]

    fixture: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "id": resolved_case_id,
        "case_id": resolved_case_id,
        "source": f"tape:{path.name}",
        "provenance": {
            "origin": "repo-local",
            "review_status": "approved",
            "license": "MIT",
        },
        "input_prompt": input_prompt,
        "prompt": input_prompt,
        "expected_tool_sequence": expected_tool_sequence,
        "regression_assertions": regression_assertions,
        "expected_keywords": expected_keywords,
        "forbidden_keywords": forbidden_keywords,
        "risk_tags": risk_tags,
        "source_tape_sha256": tape_sha256,
        "source_tape_summary": {
            "total_frames": replay["stats"]["total_frames"],
            "llm_calls": replay["stats"]["llm_calls"],
            "tool_calls": replay["stats"]["tool_calls"],
            "verdicts": replay["stats"]["verdicts"],
            "failed_frames": replay["stats"]["failed_frames"],
            "failure_point": failure_point,
        },
    }

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(
        json.dumps(fixture, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    return fixture
