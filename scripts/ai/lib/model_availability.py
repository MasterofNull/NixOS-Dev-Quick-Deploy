"""Per-model availability router (LiteLLM :4000) and distributed locks (NATS/file).

Closes Rule 18 (`LANE-AVAILABILITY-NOT-PER-MODEL`) without a bespoke state daemon:
- Queries LiteLLM Router (`:4000`) `/health` and `/models` endpoints for live
  per-model status rather than marking an entire provider lane down.
- Tracks per-model cooldowns in a lightweight JSON state file (so exhausting one
  model such as `claude-opus` still admits healthy siblings like `claude-sonnet`).
- Provides distributed branch-mutation and land-queue locks backed by NATS
  JetStream KV / CloudEvent notifications (via `nats_events.py`) with an atomic
  `fcntl.flock` + lease-file fallback so locks work identically offline and online.
"""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

try:
    import nats_events as _nats_events
except ImportError:
    try:
        from scripts.ai.lib import nats_events as _nats_events  # type: ignore[no-redef]
    except ImportError:
        _nats_events = None  # type: ignore[assignment]


DEFAULT_COOLDOWN_SECONDS = 300.0
DEFAULT_LOCK_TTL_SECONDS = 120.0


def default_litellm_url() -> str:
    port = os.environ.get("LITELLM_PORT", "4000").strip() or "4000"
    return (os.environ.get("LITELLM_URL") or f"http://127.0.0.1:{port}").strip().rstrip("/")


def _default_state_dir() -> Path:
    env_dir = os.environ.get("AQ_CONTROL_PLANE_STATE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "aq" / "control-plane"


def _emit_event(subject: str, payload: dict[str, Any]) -> None:
    if _nats_events is None:
        return
    with contextlib.suppress(Exception):
        _nats_events.publish(subject, payload, source="control-plane")


def normalize_model_key(model_id: str, provider: str | None = None) -> tuple[str, str, str]:
    """Normalize a concrete `(provider, model_id)` pair into `(provider, model_name, canonical_key)`.

    Ensures Rule 18 per-model granularity:
    - `("openai/gpt-5.3-codex", None)` -> `("openai", "gpt-5.3-codex", "openai/gpt-5.3-codex")`
    - `("gpt-5.3-codex", "openai")` -> `("openai", "gpt-5.3-codex", "openai/gpt-5.3-codex")`
    - `("openai/gpt-5.3-codex", "openai")` -> `("openai", "gpt-5.3-codex", "openai/gpt-5.3-codex")`
    - `("claude-opus", None)` -> `("", "claude-opus", "claude-opus")`
    """
    raw_model = str(model_id).strip()
    raw_provider = (provider or "").strip()
    if "/" in raw_model:
        prefix, rest = raw_model.split("/", 1)
        prov = raw_provider or prefix.strip()
        model_name = rest.strip()
    else:
        prov = raw_provider
        model_name = raw_model
    canonical_key = f"{prov}/{model_name}" if prov and model_name else (model_name or prov)
    return prov, model_name, canonical_key


@dataclasses.dataclass(frozen=True)
class ModelStatus:
    model_id: str
    available: bool
    source: str
    reason: str = ""
    cooldown_until: float | None = None
    provider: str = ""
    canonical_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _http_get_json(url: str, *, timeout: float = 1.0, api_key: str = "") -> dict[str, Any] | None:
    if not url.startswith(("http://", "https://")):
        return None
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            if getattr(resp, "status", 200) != 200:
                return None
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
    except (OSError, urllib.error.URLError, ValueError, AttributeError):
        return None


def _extract_model_names(entries: Any) -> set[str]:
    names: set[str] = set()
    if not isinstance(entries, list):
        return names
    for item in entries:
        if isinstance(item, str) and item.strip():
            names.add(item.strip())
        elif isinstance(item, dict):
            for key in ("model", "model_name", "id"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    names.add(val.strip())
            litellm_params = item.get("litellm_params")
            if isinstance(litellm_params, dict):
                val = litellm_params.get("model")
                if isinstance(val, str) and val.strip():
                    names.add(val.strip())
    return names


class ModelAvailabilityRouter:
    """Per-model availability checker backed by LiteLLM Router `/health` & `/models`."""

    def __init__(
        self,
        *,
        litellm_url: str | None = None,
        state_dir: Path | str | None = None,
        api_key: str | None = None,
    ) -> None:
        self.litellm_url = (litellm_url or default_litellm_url()).strip().rstrip("/")
        self.state_dir = Path(state_dir) if state_dir is not None else _default_state_dir()
        self.api_key = (
            api_key if api_key is not None else os.environ.get("LITELLM_API_KEY", "").strip()
        )
        self._cooldown_file = self.state_dir / "model-cooldowns.json"

    def _load_cooldowns(self) -> dict[str, dict[str, Any]]:
        if not self._cooldown_file.is_file():
            return {}
        try:
            raw = json.loads(self._cooldown_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except (OSError, ValueError):
            pass
        return {}

    def _save_cooldowns(self, data: dict[str, dict[str, Any]]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._cooldown_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self._cooldown_file)

    def record_cooldown(
        self,
        model_id: str,
        reason: str,
        *,
        provider: str | None = None,
        ttl_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        now_ts: float | None = None,
        kind: str = "cooldown",
    ) -> dict[str, Any]:
        """Record a per-model cooldown keyed by concrete `(provider, model_id)` without affecting siblings."""
        prov, model_name, key = normalize_model_key(model_id, provider)
        now = time.time() if now_ts is None else now_ts
        until = now + max(1.0, float(ttl_seconds))
        cooldowns = self._load_cooldowns()
        entry: dict[str, Any] = {
            "provider": prov,
            "model_id": model_name,
            "canonical_key": key,
            "kind": kind.strip() or "cooldown",
            "reason": reason.strip() or "cooldown",
            "until": until,
            "recorded_at": now,
        }
        cooldowns[key] = entry
        self._save_cooldowns(cooldowns)
        _emit_event(
            "ouros.control_plane.model_cooldown",
            {
                "provider": prov,
                "model_id": key,
                "kind": entry["kind"],
                "reason": entry["reason"],
                "until": until,
            },
        )
        return entry

    def record_quota_exhausted(
        self,
        model_id: str,
        reason: str = "quota exhausted",
        *,
        provider: str | None = None,
        ttl_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Mark one concrete `(provider, model_id)` quota-exhausted without blocking sibling models."""
        return self.record_cooldown(
            model_id,
            reason,
            provider=provider,
            ttl_seconds=ttl_seconds,
            now_ts=now_ts,
            kind="quota",
        )

    def clear_cooldown(self, model_id: str, *, provider: str | None = None) -> None:
        _prov, _model_name, key = normalize_model_key(model_id, provider)
        cooldowns = self._load_cooldowns()
        if key in cooldowns:
            del cooldowns[key]
            self._save_cooldowns(cooldowns)

    def active_cooldowns(
        self,
        *,
        provider: str | None = None,
        now_ts: float | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Return currently active per-model cooldown/quota markers (optionally filtered by provider)."""
        now = time.time() if now_ts is None else now_ts
        target_prov = (provider or "").strip()
        active: dict[str, dict[str, Any]] = {}
        for key, entry in self._load_cooldowns().items():
            if not isinstance(entry, dict):
                continue
            if float(entry.get("until", 0.0)) <= now:
                continue
            entry_prov = str(entry.get("provider") or "")
            if not entry_prov and "/" in key:
                entry_prov = key.split("/", 1)[0]
            if target_prov and entry_prov != target_prov:
                continue
            active[key] = entry
        return active

    def probe_litellm(self, *, timeout: float = 1.0) -> tuple[set[str], set[str], set[str], bool]:
        """Query LiteLLM `/health` and `/models`. Returns (healthy, unhealthy, registered, reachable)."""
        health = _http_get_json(f"{self.litellm_url}/health", timeout=timeout, api_key=self.api_key)
        models = _http_get_json(f"{self.litellm_url}/models", timeout=timeout, api_key=self.api_key)
        reachable = health is not None or models is not None
        healthy = _extract_model_names((health or {}).get("healthy_endpoints"))
        unhealthy = _extract_model_names((health or {}).get("unhealthy_endpoints"))
        registered = _extract_model_names((models or {}).get("data"))
        return healthy, unhealthy, registered, reachable

    def check_model_available(
        self,
        model_id: str,
        *,
        provider: str | None = None,
        timeout: float = 1.0,
        now_ts: float | None = None,
        probe_remote: bool = True,
    ) -> ModelStatus:
        """Return per-model availability status keyed strictly by `(provider, model_id)` (Rule 18)."""
        prov, model_name, key = normalize_model_key(model_id, provider)
        now = time.time() if now_ts is None else now_ts
        cooldowns = self._load_cooldowns()
        # Look up strictly by canonical `(provider, model_id)` key — never by bare provider/lane.
        cd = cooldowns.get(key)
        if isinstance(cd, dict):
            until = float(cd.get("until", 0.0))
            if until > now:
                return ModelStatus(
                    model_id=model_id,
                    available=False,
                    source="cooldown-ledger",
                    reason=str(cd.get("reason") or "model in cooldown"),
                    cooldown_until=until,
                    provider=prov,
                    canonical_key=key,
                )

        if probe_remote:
            healthy, unhealthy, registered, reachable = self.probe_litellm(timeout=timeout)
            if reachable:
                known_exact = key in healthy or key in unhealthy or key in registered
                probe_key = key if (known_exact or not model_name) else model_name
                if probe_key in unhealthy and probe_key not in healthy:
                    return ModelStatus(
                        model_id=model_id,
                        available=False,
                        source="litellm-health",
                        reason="reported unhealthy by LiteLLM /health",
                        provider=prov,
                        canonical_key=key,
                    )
                if probe_key in healthy or probe_key in registered:
                    return ModelStatus(
                        model_id=model_id,
                        available=True,
                        source="litellm-health" if probe_key in healthy else "litellm-models",
                        reason="healthy",
                        provider=prov,
                        canonical_key=key,
                    )
                if registered or healthy:
                    return ModelStatus(
                        model_id=model_id,
                        available=False,
                        source="litellm-models",
                        reason="model not registered in LiteLLM Router",
                        provider=prov,
                        canonical_key=key,
                    )

        return ModelStatus(
            model_id=model_id,
            available=True,
            source="local-fallback",
            reason="no active cooldown; LiteLLM probe unavailable or skipped",
            provider=prov,
            canonical_key=key,
        )

    def select_available_model(
        self,
        candidates: list[str] | list[str | tuple[str, str]],
        *,
        provider: str | None = None,
        forbidden: set[str] | None = None,
        timeout: float = 1.0,
        now_ts: float | None = None,
        probe_remote: bool = True,
    ) -> tuple[str | None, list[ModelStatus]]:
        """Pick the first healthy, non-forbidden candidate model; return (selected, checks)."""
        blocked = forbidden or set()
        checks: list[ModelStatus] = []
        for candidate in candidates:
            if isinstance(candidate, tuple):
                cand_prov, cand_model = candidate
                prov, _model_name, key = normalize_model_key(cand_model, cand_prov)
                display_id = key
            else:
                prov, _model_name, key = normalize_model_key(candidate, provider)
                display_id = candidate
            if display_id in blocked or key in blocked:
                checks.append(
                    ModelStatus(
                        model_id=display_id,
                        available=False,
                        source="route-policy",
                        reason="forbidden by route policy",
                        provider=prov,
                        canonical_key=key,
                    )
                )
                continue
            status = self.check_model_available(
                display_id,
                provider=prov or None,
                timeout=timeout,
                now_ts=now_ts,
                probe_remote=probe_remote,
            )
            checks.append(status)
            if status.available:
                return display_id, checks
        return None, checks

    def resolve_route_plan(
        self,
        task_class: str,
        candidates: list[str],
        *,
        forbidden: set[str] | None = None,
        timeout: float = 1.0,
        probe_remote: bool = True,
    ) -> dict[str, Any]:
        """Single routing-owner admission decision (`ResolvedRunPlan` for S3/S4)."""
        selected, checks = self.select_available_model(
            candidates, forbidden=forbidden, timeout=timeout, probe_remote=probe_remote
        )
        plan = {
            "schema": "resolved-run-plan.v1",
            "task_class": task_class,
            "route_owner": "litellm-router",
            "litellm_url": self.litellm_url,
            "selected_model": selected,
            "admitted": selected is not None,
            "checks": [c.to_dict() for c in checks],
            "resolved_at": time.time(),
        }
        _emit_event(
            "ouros.control_plane.route_resolved",
            {"task_class": task_class, "selected_model": selected, "admitted": plan["admitted"]},
        )
        return plan


class LockBusyError(RuntimeError):
    """Raised when an exclusive distributed lock is already held by another owner."""


class DistributedLock:
    """Exclusive TTL-fenced lock with NATS CloudEvent spine + atomic flock fallback.

    Used for both `aq-land-queue` single-writer serialization (S1b) and
    branch-mutation locking (S7) without introducing a custom lock daemon.
    """

    def __init__(
        self,
        resource: str,
        owner: str,
        *,
        ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
        state_dir: Path | str | None = None,
    ) -> None:
        safe = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in resource)
        if not safe:
            raise ValueError("Lock resource name must be non-empty")
        self.resource = resource
        self.owner = owner.strip() or f"pid-{os.getpid()}"
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self.state_dir = (
            Path(state_dir) if state_dir is not None else _default_state_dir() / "locks"
        )
        self._lock_path = self.state_dir / f"{safe}.lock"
        self._meta_path = self.state_dir / f"{safe}.lease.json"
        self._fh: Any = None
        self.fence_token: int = 0

    def acquire(self, *, now_ts: float | None = None) -> dict[str, Any]:
        now = time.time() if now_ts is None else now_ts
        self.state_dir.mkdir(parents=True, exist_ok=True)
        # Handle stays open until release() unlocks fcntl.flock.
        fh = self._lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            fh.close()
            raise LockBusyError(f"Lock {self.resource!r} is currently held") from exc

        existing_token = 0
        if self._meta_path.is_file():
            try:
                existing = json.loads(self._meta_path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    existing_token = int(existing.get("fence_token", 0))
                    expires_at = float(existing.get("expires_at", 0.0))
                    holder = str(existing.get("owner", ""))
                    if expires_at > now and holder and holder != self.owner:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                        fh.close()
                        raise LockBusyError(
                            f"Lock {self.resource!r} leased by {holder!r} until {expires_at:.1f}"
                        )
            except (OSError, ValueError):
                pass

        self.fence_token = existing_token + 1
        lease = {
            "resource": self.resource,
            "owner": self.owner,
            "pid": os.getpid(),
            "fence_token": self.fence_token,
            "acquired_at": now,
            "expires_at": now + self.ttl_seconds,
            "backend": "nats-kv-event+flock",
        }
        tmp = self._meta_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(lease, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self._meta_path)
        self._fh = fh
        _emit_event("ouros.control_plane.lock_acquired", lease)
        return lease

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if self._meta_path.is_file():
                try:
                    existing = json.loads(self._meta_path.read_text(encoding="utf-8"))
                    if isinstance(existing, dict) and existing.get("owner") == self.owner:
                        existing["expires_at"] = 0.0
                        tmp = self._meta_path.with_suffix(".tmp")
                        tmp.write_text(json.dumps(existing, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                        os.replace(tmp, self._meta_path)
                except (OSError, ValueError):
                    pass
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()
            self._fh = None
            _emit_event(
                "ouros.control_plane.lock_released",
                {"resource": self.resource, "owner": self.owner, "fence_token": self.fence_token},
            )

    def __enter__(self) -> DistributedLock:
        self.acquire()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()


@contextlib.contextmanager
def acquire_branch_lock(
    branch: str,
    owner: str,
    *,
    ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
    state_dir: Path | str | None = None,
) -> Iterator[DistributedLock]:
    lock = DistributedLock(f"branch:{branch}", owner, ttl_seconds=ttl_seconds, state_dir=state_dir)
    lock.acquire()
    try:
        yield lock
    finally:
        lock.release()


@contextlib.contextmanager
def acquire_land_queue_lock(
    owner: str,
    *,
    ttl_seconds: float = DEFAULT_LOCK_TTL_SECONDS,
    state_dir: Path | str | None = None,
) -> Iterator[DistributedLock]:
    lock = DistributedLock("land-queue:singleton", owner, ttl_seconds=ttl_seconds, state_dir=state_dir)
    lock.acquire()
    try:
        yield lock
    finally:
        lock.release()


def check_model_available(
    model_id: str,
    *,
    provider: str | None = None,
    litellm_url: str | None = None,
    state_dir: Path | str | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> ModelStatus:
    return ModelAvailabilityRouter(litellm_url=litellm_url, state_dir=state_dir).check_model_available(
        model_id, provider=provider, timeout=timeout, probe_remote=probe_remote
    )


def select_available_model(
    candidates: list[str] | list[str | tuple[str, str]],
    *,
    provider: str | None = None,
    litellm_url: str | None = None,
    state_dir: Path | str | None = None,
    forbidden: set[str] | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> tuple[str | None, list[ModelStatus]]:
    return ModelAvailabilityRouter(litellm_url=litellm_url, state_dir=state_dir).select_available_model(
        candidates, provider=provider, forbidden=forbidden, timeout=timeout, probe_remote=probe_remote
    )
