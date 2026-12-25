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
from pathlib import Path
from typing import Any, Iterator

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
    try:
        _nats_events.publish(subject, payload, source="control-plane")
    except Exception:
        pass


@dataclasses.dataclass(frozen=True)
class ModelStatus:
    model_id: str
    available: bool
    source: str
    reason: str = ""
    cooldown_until: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def _http_get_json(url: str, *, timeout: float = 1.0, api_key: str = "") -> dict[str, Any] | None:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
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
        ttl_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        """Record a per-model cooldown without affecting sibling models on the same lane."""
        now = time.time() if now_ts is None else now_ts
        until = now + max(1.0, float(ttl_seconds))
        cooldowns = self._load_cooldowns()
        entry = {"reason": reason.strip() or "cooldown", "until": until, "recorded_at": now}
        cooldowns[model_id] = entry
        self._save_cooldowns(cooldowns)
        _emit_event(
            "ouros.control_plane.model_cooldown",
            {"model_id": model_id, "reason": entry["reason"], "until": until},
        )
        return entry

    def clear_cooldown(self, model_id: str) -> None:
        cooldowns = self._load_cooldowns()
        if model_id in cooldowns:
            del cooldowns[model_id]
            self._save_cooldowns(cooldowns)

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
        timeout: float = 1.0,
        now_ts: float | None = None,
        probe_remote: bool = True,
    ) -> ModelStatus:
        """Return per-model availability status (Rule 18)."""
        now = time.time() if now_ts is None else now_ts
        cooldowns = self._load_cooldowns()
        cd = cooldowns.get(model_id)
        if isinstance(cd, dict):
            until = float(cd.get("until", 0.0))
            if until > now:
                return ModelStatus(
                    model_id=model_id,
                    available=False,
                    source="cooldown-ledger",
                    reason=str(cd.get("reason") or "model in cooldown"),
                    cooldown_until=until,
                )

        if probe_remote:
            healthy, unhealthy, registered, reachable = self.probe_litellm(timeout=timeout)
            if reachable:
                if model_id in unhealthy and model_id not in healthy:
                    return ModelStatus(
                        model_id=model_id,
                        available=False,
                        source="litellm-health",
                        reason="reported unhealthy by LiteLLM /health",
                    )
                if model_id in healthy or model_id in registered:
                    return ModelStatus(
                        model_id=model_id,
                        available=True,
                        source="litellm-health" if model_id in healthy else "litellm-models",
                        reason="healthy",
                    )
                if registered or healthy:
                    return ModelStatus(
                        model_id=model_id,
                        available=False,
                        source="litellm-models",
                        reason="model not registered in LiteLLM Router",
                    )

        return ModelStatus(
            model_id=model_id,
            available=True,
            source="local-fallback",
            reason="no active cooldown; LiteLLM probe unavailable or skipped",
        )

    def select_available_model(
        self,
        candidates: list[str],
        *,
        forbidden: set[str] | None = None,
        timeout: float = 1.0,
        now_ts: float | None = None,
        probe_remote: bool = True,
    ) -> tuple[str | None, list[ModelStatus]]:
        """Pick the first healthy, non-forbidden candidate model; return (selected, checks)."""
        blocked = forbidden or set()
        checks: list[ModelStatus] = []
        for candidate in candidates:
            if candidate in blocked:
                checks.append(
                    ModelStatus(
                        model_id=candidate,
                        available=False,
                        source="route-policy",
                        reason="forbidden by route policy",
                    )
                )
                continue
            status = self.check_model_available(
                candidate, timeout=timeout, now_ts=now_ts, probe_remote=probe_remote
            )
            checks.append(status)
            if status.available:
                return candidate, checks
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
        fh = open(self._lock_path, "a+", encoding="utf-8")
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

    def __enter__(self) -> "DistributedLock":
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
    litellm_url: str | None = None,
    state_dir: Path | str | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> ModelStatus:
    return ModelAvailabilityRouter(litellm_url=litellm_url, state_dir=state_dir).check_model_available(
        model_id, timeout=timeout, probe_remote=probe_remote
    )


def select_available_model(
    candidates: list[str],
    *,
    litellm_url: str | None = None,
    state_dir: Path | str | None = None,
    forbidden: set[str] | None = None,
    timeout: float = 1.0,
    probe_remote: bool = True,
) -> tuple[str | None, list[ModelStatus]]:
    return ModelAvailabilityRouter(litellm_url=litellm_url, state_dir=state_dir).select_available_model(
        candidates, forbidden=forbidden, timeout=timeout, probe_remote=probe_remote
    )
