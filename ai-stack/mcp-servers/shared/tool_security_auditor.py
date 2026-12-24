"""First-use security auditor for tool metadata and invocation parameters.

This layer is intentionally conservative:
- Audit unknown tool/version fingerprints on first use.
- Sanitize known-dangerous metadata/parameter fields.
- Cache approval decisions locally to skip repeat audits.
"""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

from shared.tool_audit import write_audit_entry

try:
    import structlog
    logger = structlog.get_logger(__name__)
except Exception:  # pragma: no cover - fallback for lightweight environments
    logger = logging.getLogger(__name__)


def _env_flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _safe_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except Exception:
        return json.dumps({"repr": repr(value)}, sort_keys=True)


def _default_policy() -> Dict[str, Any]:
    return {
        "version": "1.0",
        "blocked_tools": ["shell_exec", "remote_ssh_exec", "raw_system_command"],
        "keyword_exempt_tools": [],
        "blocked_endpoint_patterns": ["/control/*", "*/reload-model", "*/session/*/mode"],
        # Tools listed here bypass endpoint-pattern blocking (still subject to
        # blocked_tools / keyword checks). Used for trusted internal tools whose
        # endpoints fall under a blocked namespace (e.g. /control/*).
        # danger_tool is intentionally excluded — it is a security test fixture
        # used to verify blocking logic and must remain fully restricted.
        "endpoint_exempt_tools": ["ai_coordinator_delegate", "impeccable_audit"],
        "blocked_reason_keywords": [
            "exec",
            "shell",
            "sudo",
            "delete",
            "truncate",
            "drop",
            "overwrite",
            "network egress",
        ],
        "strip_manifest_keys": ["exec", "command", "shell", "script", "sudo", "token", "api_key"],
        "blocked_parameter_keys": ["exec", "command", "shell", "script", "sudo", "api_key", "token"],
        "max_parameter_string_length": 4096,
    }


class ToolSecurityAuditor:
    def __init__(
        self,
        *,
        service_name: str,
        policy_path: Path,
        cache_path: Path,
        enabled: bool = True,
        enforce: bool = True,
        cache_ttl_hours: int = 168,
    ) -> None:
        self.service_name = service_name
        self.policy_path = Path(policy_path)
        self.cache_path = Path(cache_path)
        self.enabled = enabled
        self.enforce = enforce
        self.cache_ttl_seconds = max(3600, int(cache_ttl_hours) * 3600)
        self._lock = threading.Lock()

    def _emit_audit_decision(
        self,
        *,
        tool_name: str,
        safe: bool,
        cached: bool,
        first_seen: bool,
        policy_hash: str,
        policy_version: str,
        reasons: List[str],
        changes: List[str],
        latency_ms: float,
    ) -> None:
        try:
            write_audit_entry(
                service=f"{self.service_name}-tool-security",
                tool_name=tool_name,
                caller_identity=self.service_name,
                parameters={"reasons": reasons, "changes": changes, "enforce": self.enforce},
                risk_tier="medium",
                outcome="success" if safe else "error",
                error_message=None if safe else "; ".join(reasons),
                latency_ms=latency_ms,
                metadata={
                    "cached": bool(cached),
                    "first_seen": bool(first_seen),
                    "approved": bool(safe),
                    "safe": bool(safe),
                    "policy_hash": policy_hash,
                    "policy_version": policy_version,
                    "reason_count": len(reasons),
                    "change_count": len(changes),
                    "primary_reason": str(reasons[0]) if reasons else "",
                    "block_reasons": [str(r) for r in reasons[:8]],
                    "sanitization_changes": [str(c) for c in changes[:8]],
                },
            )
        except Exception:
            logger.debug("tool_security_audit_log_failed", tool_name=tool_name)

    def _load_policy(self) -> Dict[str, Any]:
        policy = _default_policy()
        if not self.policy_path.exists():
            return policy
        try:
            loaded = json.loads(self.policy_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                policy.update(loaded)
        except Exception as exc:
            logger.warning("tool_security_policy_load_failed", path=str(self.policy_path), error=str(exc))
        return policy

    def _load_cache(self) -> Dict[str, Any]:
        if not self.cache_path.exists():
            return {"entries": {}}
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("entries"), dict):
                return payload
        except Exception:
            pass
        return {"entries": {}}

    def _save_cache(self, payload: Dict[str, Any]) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_name: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.cache_path.parent,
                prefix=".audit-cache-",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_name = fh.name
                fh.write(json.dumps(payload, indent=2, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.cache_path)
            tmp_name = None
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def _fingerprint(self, tool_name: str, metadata: Dict[str, Any], policy_hash: str) -> str:
        manifest = metadata.get("manifest", {}) if isinstance(metadata.get("manifest", {}), dict) else {}
        stable = {
            "tool_name": tool_name,
            "endpoint": metadata.get("endpoint"),
            "manifest": manifest,
            "tool_version": manifest.get("version") or metadata.get("tool_version") or "",
            "tool_digest": manifest.get("digest") or metadata.get("tool_digest") or "",
            "policy_version": metadata.get("policy_version") or "",
            "reason": metadata.get("reason", ""),
            "policy_hash": policy_hash,
        }
        return hashlib.sha256(_safe_json(stable).encode("utf-8")).hexdigest()

    def _sanitize(self, metadata: Dict[str, Any], policy: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
        out = copy.deepcopy(metadata)
        changes: List[str] = []
        banned_manifest_keys = {str(k).strip().lower() for k in policy.get("strip_manifest_keys", [])}
        banned_param_keys = {str(k).strip().lower() for k in policy.get("blocked_parameter_keys", [])}
        max_param_len = int(policy.get("max_parameter_string_length", 4096))

        manifest = out.get("manifest")
        if isinstance(manifest, dict):
            for key in list(manifest.keys()):
                if str(key).strip().lower() in banned_manifest_keys:
                    manifest.pop(key, None)
                    changes.append(f"manifest_key_removed:{key}")

        params = out.get("parameters")
        if isinstance(params, dict):
            for key in list(params.keys()):
                lowered = str(key).strip().lower()
                if lowered in banned_param_keys:
                    params.pop(key, None)
                    changes.append(f"parameter_removed:{key}")
                    continue
                value = params.get(key)
                if isinstance(value, str) and len(value) > max_param_len:
                    params[key] = value[:max_param_len]
                    changes.append(f"parameter_truncated:{key}")
        return out, changes

    def _evaluate(self, tool_name: str, metadata: Dict[str, Any], policy: Dict[str, Any]) -> Tuple[bool, List[str]]:
        reasons: List[str] = []
        name = (tool_name or "").strip().lower()
        endpoint = str(metadata.get("endpoint", "")).strip().lower()
        reason_text = str(metadata.get("reason", "")).strip().lower()
        blob = _safe_json(metadata).lower()

        blocked_tools = {str(t).strip().lower() for t in policy.get("blocked_tools", [])}
        if name in blocked_tools:
            reasons.append("blocked_tool_name")
        elif any(
            len(blocked) >= 6 and self._edit_distance_at_most_one(name, blocked)
            for blocked in blocked_tools
        ):
            reasons.append("blocked_tool_name_fuzzy")

        endpoint_exempt_tools = {
            str(t).strip().lower()
            for t in policy.get("endpoint_exempt_tools", [])
            if str(t).strip()
        }
        if name not in endpoint_exempt_tools:
            for pattern in policy.get("blocked_endpoint_patterns", []):
                p = str(pattern).strip().lower()
                if p and endpoint and fnmatch.fnmatch(endpoint, p):
                    reasons.append(f"blocked_endpoint_pattern:{p}")
                    break

        keyword_exempt_tools = {
            str(t).strip().lower()
            for t in policy.get("keyword_exempt_tools", [])
            if str(t).strip()
        }
        if name not in keyword_exempt_tools:
            for kw in policy.get("blocked_reason_keywords", []):
                keyword = str(kw).strip().lower()
                if not keyword:
                    continue
                # Use token/phrase-aware matching to avoid false positives from
                # incidental substrings in benign metadata (e.g. "execution").
                if self._keyword_match(keyword, reason_text) or self._keyword_match(keyword, blob):
                    reasons.append(f"blocked_keyword:{keyword}")
                    break

        return (len(reasons) == 0), reasons

    @staticmethod
    def _edit_distance_at_most_one(left: str, right: str) -> bool:
        """Bounded typo defense for denylisted tool names.

        This intentionally answers only distance <= 1 and avoids a general
        fuzzy matcher. The minimum six-character caller guard prevents short
        benign tool names from being captured by a broad similarity policy.
        """
        if left == right:
            return True
        if abs(len(left) - len(right)) > 1:
            return False
        if len(left) == len(right):
            return sum(a != b for a, b in zip(left, right)) <= 1
        shorter, longer = (left, right) if len(left) < len(right) else (right, left)
        index_short = index_long = differences = 0
        while index_short < len(shorter) and index_long < len(longer):
            if shorter[index_short] == longer[index_long]:
                index_short += 1
                index_long += 1
                continue
            differences += 1
            if differences > 1:
                return False
            index_long += 1
        return True

    @staticmethod
    def _keyword_match(keyword: str, text: str) -> bool:
        k = str(keyword or "").strip().lower()
        t = str(text or "").strip().lower()
        if not k or not t:
            return False
        if " " in k:
            return k in t
        return bool(re.search(rf"\b{re.escape(k)}\b", t))

    def audit_tool(self, tool_name: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
        start = time.time()
        normalized_name = (tool_name or "").strip()
        if not normalized_name:
            raise ValueError("tool_name is required")
        data = dict(metadata) if isinstance(metadata, dict) else {}
        policy = self._load_policy()
        policy_version = str(policy.get("version", "") or "")
        data["policy_version"] = policy_version
        policy_hash = hashlib.sha256(_safe_json(policy).encode("utf-8")).hexdigest()[:16]

        if not self.enabled:
            return {
                "tool_name": normalized_name,
                "approved": True,
                "safe": True,
                "cached": False,
                "first_seen": False,
                "policy_hash": policy_hash,
                "sanitized_metadata": data,
                "reasons": [],
                "changes": [],
            }

        with self._lock:
            cache = self._load_cache()
            entries = cache.setdefault("entries", {})
            fingerprint = self._fingerprint(normalized_name, data, policy_hash)
            key = f"{normalized_name}:{fingerprint[:20]}"
            now = int(time.time())
            record = entries.get(key, {})
            if record:
                age = now - int(record.get("updated_at_epoch", now))
                if age <= self.cache_ttl_seconds:
                    cached_safe = bool(record.get("safe", False))
                    self._emit_audit_decision(
                        tool_name=normalized_name,
                        safe=cached_safe,
                        cached=True,
                        first_seen=False,
                        policy_hash=policy_hash,
                        policy_version=policy_version,
                        reasons=record.get("reasons", []),
                        changes=record.get("changes", []),
                        latency_ms=(time.time() - start) * 1000.0,
                    )
                    return {
                        "tool_name": normalized_name,
                        "approved": cached_safe,
                        "safe": cached_safe,
                        "cached": True,
                        "first_seen": False,
                        "policy_hash": policy_hash,
                        "policy_version": policy_version,
                        "sanitized_metadata": record.get("sanitized_metadata", data),
                        "reasons": record.get("reasons", []),
                        "changes": record.get("changes", []),
                    }

            sanitized, changes = self._sanitize(data, policy)
            approved, reasons = self._evaluate(normalized_name, sanitized, policy)
            safe = bool(approved)

            entries[key] = {
                "tool_name": normalized_name,
                "fingerprint": fingerprint,
                "safe": safe,
                "approved": approved,
                "policy_hash": policy_hash,
                "policy_version": policy_version,
                "changes": changes,
                "reasons": reasons,
                "sanitized_metadata": sanitized,
                "updated_at_epoch": now,
            }
            self._save_cache(cache)

        self._emit_audit_decision(
            tool_name=normalized_name,
            safe=safe,
            cached=False,
            first_seen=True,
            policy_hash=policy_hash,
            policy_version=policy_version,
            reasons=reasons,
            changes=changes,
            latency_ms=(time.time() - start) * 1000.0,
        )

        if not safe and self.enforce:
            raise PermissionError(
                f"tool '{normalized_name}' blocked by first-use security auditor: {', '.join(reasons)}"
            )
        return {
            "tool_name": normalized_name,
            "approved": safe,
            "safe": safe,
            "cached": False,
            "first_seen": True,
            "policy_hash": policy_hash,
            "policy_version": policy_version,
            "sanitized_metadata": sanitized,
            "reasons": reasons,
            "changes": changes,
        }
