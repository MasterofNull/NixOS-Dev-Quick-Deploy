"""Online Contextual-Bandit Model Router (UCB1 & Beta-Thompson Sampling).

Learns continuously from real evaluation and review outcomes keyed by
``(task_class, model_id)``, persists atomically with ``fcntl.flock`` +
``os.replace`` to ``/var/lib/ai-stack/hybrid/bandit-state.json``, and
exposes live routing telemetry endpoints on ``hybrid-coordinator``.

Pure Python standard library core — aiohttp is imported lazily inside
``register_routes()`` so CLI tools and unit tests can import this module
without third-party dependencies.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import math
import os
import random
import tempfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("hybrid-coordinator.contextual_bandit")

DEFAULT_STATE_PATH = Path(
    os.path.join(os.environ.get("HYBRID_DATA_DIR", "/var/lib/ai-stack/hybrid"), "bandit-state.json")
)
STATE_SCHEMA_VERSION = 1

# Reward shaping constants (bounded in [0.0, 1.0])
DEFAULT_LATENCY_SCALE_MS = 10_000.0
DEFAULT_LATENCY_WEIGHT = 0.15
DEFAULT_MAX_LATENCY_PENALTY = 0.25
DEFAULT_COST_WEIGHT = 2.0
DEFAULT_MAX_COST_PENALTY = 0.30

_REMOTE_MODEL_MARKERS = (
    "claude",
    "anthropic",
    "gpt-",
    "openai",
    "o1",
    "o3",
    "o4",
    "gemini",
    "google",
    "codex",
    "remote",
)
_LOCAL_MODEL_MARKERS = (
    "local",
    "qwen",
    "llama",
    "ollama",
    "vllm",
    "gguf",
    "mistral",
    "deepseek-r1-distill",
    "phi",
    "gemma",
)

CandidateSpec = str | Mapping[str, Any]


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def is_local_model(model_id: str) -> bool:
    """Return True when ``model_id`` identifies a locally hosted model."""
    lower = model_id.strip().lower()
    if not lower:
        return False
    if any(marker in lower for marker in _REMOTE_MODEL_MARKERS):
        return False
    return any(marker in lower for marker in _LOCAL_MODEL_MARKERS)


def compute_reward(
    *,
    passed: bool,
    latency_ms: float = 0.0,
    cost_usd: float = 0.0,
    latency_scale_ms: float = DEFAULT_LATENCY_SCALE_MS,
    latency_weight: float = DEFAULT_LATENCY_WEIGHT,
    max_latency_penalty: float = DEFAULT_MAX_LATENCY_PENALTY,
    cost_weight: float = DEFAULT_COST_WEIGHT,
    max_cost_penalty: float = DEFAULT_MAX_COST_PENALTY,
) -> float:
    """Combine pass/fail, latency penalty, and cost weight into a reward in [0, 1].

    A failed outcome always receives ``0.0`` reward so fast/free failures never
    outscore slower passing models.
    """
    if not passed:
        return 0.0
    safe_latency = max(0.0, float(latency_ms))
    safe_cost = max(0.0, float(cost_usd))
    scale = max(1.0, float(latency_scale_ms))
    latency_penalty = min(latency_weight * (safe_latency / scale), max_latency_penalty)
    cost_penalty = min(cost_weight * safe_cost, max_cost_penalty)
    reward = 1.0 - latency_penalty - cost_penalty
    return round(max(0.05, min(1.0, reward)), 6)


@dataclass
class ArmStats:
    """Per-(task_class, model_id) bandit statistics."""

    task_class: str
    model_id: str
    pulls: int = 0
    successes: int = 0
    total_reward: float = 0.0
    avg_latency_ms: float = 0.0
    total_cost_usd: float = 0.0
    last_updated: str = ""

    @property
    def failures(self) -> int:
        return max(0, self.pulls - self.successes)

    @property
    def mean_reward(self) -> float:
        if self.pulls <= 0:
            return 0.0
        return self.total_reward / self.pulls

    @property
    def pass_rate(self) -> float:
        if self.pulls <= 0:
            return 0.0
        return self.successes / self.pulls

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_class": self.task_class,
            "model_id": self.model_id,
            "pulls": self.pulls,
            "successes": self.successes,
            "total_reward": round(self.total_reward, 6),
            "mean_reward": round(self.mean_reward, 6),
            "pass_rate": round(self.pass_rate, 6),
            "avg_latency_ms": round(self.avg_latency_ms, 3),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "is_local": is_local_model(self.model_id),
            "last_updated": self.last_updated,
        }

    @classmethod
    def from_dict(cls, task_class: str, model_id: str, raw: Mapping[str, Any]) -> ArmStats:
        return cls(
            task_class=task_class,
            model_id=model_id,
            pulls=max(0, int(raw.get("pulls", 0))),
            successes=max(0, int(raw.get("successes", 0))),
            total_reward=float(raw.get("total_reward", 0.0)),
            avg_latency_ms=max(0.0, float(raw.get("avg_latency_ms", 0.0))),
            total_cost_usd=max(0.0, float(raw.get("total_cost_usd", 0.0))),
            last_updated=str(raw.get("last_updated", "")),
        )


def _normalize_candidates(
    candidate_models: Sequence[CandidateSpec],
    unavailable_models: Iterable[str] | None = None,
) -> list[str]:
    """Filter out unavailable/cooled-down models (Rule 18) while preserving order."""
    blocked = {str(m).strip() for m in (unavailable_models or ()) if str(m).strip()}
    eligible: list[str] = []
    seen: set[str] = set()
    for entry in candidate_models:
        if isinstance(entry, str):
            model_id = entry.strip()
            available = True
        else:
            model_id = str(entry.get("model_id") or entry.get("id") or "").strip()
            is_available = entry.get("available", True)
            is_cooled_down = bool(entry.get("cooled_down", False))
            status = str(entry.get("status", "")).strip().lower()
            available = bool(is_available) and not is_cooled_down and status not in {
                "unavailable",
                "cooled_down",
                "cooldown",
                "down",
                "rate_limited",
            }
        if not model_id or not available or model_id in blocked or model_id in seen:
            continue
        seen.add(model_id)
        eligible.append(model_id)
    return eligible


def _confidence_score(arms: Sequence[ArmStats]) -> float:
    """Return a bounded [0.0, 1.0] confidence estimate for the leading arm."""
    active = [arm for arm in arms if arm.pulls > 0]
    if not active:
        return 0.0
    ordered = sorted(active, key=lambda a: (a.mean_reward, a.pulls), reverse=True)
    best = ordered[0]
    sample_factor = 1.0 - math.exp(-best.pulls / 5.0)
    if len(ordered) == 1:
        return round(min(1.0, sample_factor * max(0.25, best.mean_reward)), 4)
    runner_up = ordered[1]
    margin = max(0.0, best.mean_reward - runner_up.mean_reward)
    margin_factor = min(1.0, 0.4 + margin * 2.0)
    return round(max(0.0, min(1.0, sample_factor * margin_factor)), 4)


class ContextualBanditRouter:
    """Online contextual-bandit router with atomic flock-backed JSON persistence."""

    def __init__(self, state_path: Path | str | None = None) -> None:
        raw_path = state_path or os.environ.get("BANDIT_STATE_PATH") or DEFAULT_STATE_PATH
        self.state_path = Path(raw_path)
        self._arms: dict[str, dict[str, ArmStats]] = {}
        self._updated_at: str = ""
        self._load_unlocked()

    @property
    def lock_path(self) -> Path:
        return self.state_path.with_name(f"{self.state_path.name}.lock")

    @contextmanager
    def _file_lock(self, *, exclusive: bool) -> Iterator[None]:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        with open(self.lock_path, "a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), mode)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _load_unlocked(self) -> None:
        if not self.state_path.exists():
            self._arms = {}
            return
        try:
            payload = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("contextual_bandit: failed reading %s: %s", self.state_path, exc)
            return
        if not isinstance(payload, dict):
            return
        self._updated_at = str(payload.get("updated_at", ""))
        raw_tasks = payload.get("task_classes", {})
        if not isinstance(raw_tasks, dict):
            return
        loaded: dict[str, dict[str, ArmStats]] = {}
        for task_class, raw_models in raw_tasks.items():
            if not isinstance(raw_models, dict):
                continue
            model_map: dict[str, ArmStats] = {}
            for model_id, raw_arm in raw_models.items():
                if isinstance(raw_arm, dict):
                    model_map[str(model_id)] = ArmStats.from_dict(
                        str(task_class), str(model_id), raw_arm
                    )
            loaded[str(task_class)] = model_map
        self._arms = loaded

    def _serialize_state(self) -> dict[str, Any]:
        return {
            "version": STATE_SCHEMA_VERSION,
            "updated_at": self._updated_at or _utc_now_iso(),
            "task_classes": {
                task_class: {
                    model_id: {
                        "pulls": arm.pulls,
                        "successes": arm.successes,
                        "total_reward": round(arm.total_reward, 6),
                        "avg_latency_ms": round(arm.avg_latency_ms, 3),
                        "total_cost_usd": round(arm.total_cost_usd, 6),
                        "last_updated": arm.last_updated,
                    }
                    for model_id, arm in sorted(model_map.items())
                }
                for task_class, model_map in sorted(self._arms.items())
            },
        }

    def _save_atomic_unlocked(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._serialize_state(), indent=2, sort_keys=True) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self.state_path.name}.",
            suffix=".tmp",
            dir=str(self.state_path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, self.state_path)
        except Exception:
            with suppress(OSError):
                os.unlink(tmp_name)
            raise

    def reload(self) -> None:
        """Reload state from disk under a shared file lock."""
        if not self.state_path.exists():
            return
        with self._file_lock(exclusive=False):
            self._load_unlocked()

    def get_arm(self, task_class: str, model_id: str) -> ArmStats:
        existing = self._arms.get(task_class, {}).get(model_id)
        if existing is not None:
            return existing
        return ArmStats(task_class=task_class, model_id=model_id)

    def select_arm(
        self,
        task_class: str,
        candidate_models: Sequence[CandidateSpec],
        *,
        exploration_c: float = 1.0,
        min_pulls: int = 2,
        unavailable_models: Iterable[str] | None = None,
        strategy: str = "ucb1",
        rng: random.Random | None = None,
    ) -> str:
        """Select a model arm for ``task_class`` using UCB1 or Beta-Thompson Sampling.

        Every eligible candidate is explored at least ``min_pulls`` times before
        exploiting the highest-scoring arm. Unavailable or cooled-down models are
        filtered out automatically (Rule 18).
        """
        task_key = task_class.strip()
        if not task_key:
            raise ValueError("task_class must be non-empty")

        eligible = _normalize_candidates(candidate_models, unavailable_models=unavailable_models)
        if not eligible:
            raise ValueError(f"No available candidate models for task_class={task_key!r}")

        min_required = max(0, int(min_pulls))
        arms = [self.get_arm(task_key, model_id) for model_id in eligible]

        # Deterministic exploration phase: cover every arm up to min_pulls first.
        under_explored = [arm for arm in arms if arm.pulls < min_required]
        if under_explored:
            under_explored.sort(key=lambda arm: (arm.pulls, eligible.index(arm.model_id)))
            return under_explored[0].model_id

        if strategy == "thompson":
            prng = rng if rng is not None else random.Random()  # noqa: S311
            best_model = eligible[0]
            best_sample = -1.0
            for arm in arms:
                alpha = 1.0 + max(0.0, arm.total_reward)
                beta = 1.0 + max(0.0, float(arm.pulls) - arm.total_reward)
                sample = prng.betavariate(alpha, beta)
                if sample > best_sample:
                    best_sample = sample
                    best_model = arm.model_id
            return best_model

        if strategy != "ucb1":
            raise ValueError(f"Unsupported bandit strategy: {strategy!r}")

        total_pulls = sum(arm.pulls for arm in arms)
        log_total = math.log(max(total_pulls, 1))
        c_val = max(0.0, float(exploration_c))

        best_score = -math.inf
        best_model = eligible[0]
        for arm in arms:
            if arm.pulls <= 0:
                return arm.model_id
            ucb_score = arm.mean_reward + c_val * math.sqrt(log_total / arm.pulls)
            if ucb_score > best_score:
                best_score = ucb_score
                best_model = arm.model_id
        return best_model

    def record_outcome(
        self,
        task_class: str,
        model_id: str,
        *,
        passed: bool,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
    ) -> dict[str, Any]:
        """Atomically record a real eval/review outcome and return updated arm metrics."""
        task_key = task_class.strip()
        model_key = model_id.strip()
        if not task_key:
            raise ValueError("task_class must be non-empty")
        if not model_key:
            raise ValueError("model_id must be non-empty")

        safe_latency = max(0.0, float(latency_ms))
        safe_cost = max(0.0, float(cost_usd))
        reward = compute_reward(
            passed=bool(passed),
            latency_ms=safe_latency,
            cost_usd=safe_cost,
        )
        now = _utc_now_iso()

        with self._file_lock(exclusive=True):
            self._load_unlocked()
            task_map = self._arms.setdefault(task_key, {})
            arm = task_map.get(model_key)
            if arm is None:
                arm = ArmStats(task_class=task_key, model_id=model_key)
                task_map[model_key] = arm

            arm.pulls += 1
            if passed:
                arm.successes += 1
            arm.total_reward += reward
            arm.avg_latency_ms += (safe_latency - arm.avg_latency_ms) / arm.pulls
            arm.total_cost_usd += safe_cost
            arm.last_updated = now
            self._updated_at = now
            self._save_atomic_unlocked()
            result = arm.to_dict()
            result["last_reward"] = reward
            return result

    def summary(self, *, task_class: str | None = None) -> dict[str, Any]:
        """Return full per-task-class leaderboard and local-share telemetry."""
        self.reload()
        selected_tasks = (
            {task_class: self._arms.get(task_class, {})}
            if task_class is not None
            else self._arms
        )

        leaderboard: dict[str, dict[str, Any]] = {}
        overall_pulls = 0
        overall_local_pulls = 0

        for tc, model_map in sorted(selected_tasks.items()):
            arms = sorted(
                model_map.values(),
                key=lambda a: (a.mean_reward, a.pass_rate, a.pulls),
                reverse=True,
            )
            tc_pulls = sum(a.pulls for a in arms)
            tc_local_pulls = sum(a.pulls for a in arms if is_local_model(a.model_id))
            overall_pulls += tc_pulls
            overall_local_pulls += tc_local_pulls
            recommended = arms[0].model_id if arms and arms[0].pulls > 0 else None
            local_share_pct = round((tc_local_pulls / tc_pulls) * 100.0, 2) if tc_pulls > 0 else 0.0
            leaderboard[tc] = {
                "recommended_model": recommended,
                "confidence": _confidence_score(arms),
                "local_share_pct": local_share_pct,
                "total_pulls": tc_pulls,
                "arms": [a.to_dict() for a in arms],
            }

        overall_local_share = (
            round((overall_local_pulls / overall_pulls) * 100.0, 2) if overall_pulls > 0 else 0.0
        )
        return {
            "version": STATE_SCHEMA_VERSION,
            "state_path": str(self.state_path),
            "updated_at": self._updated_at,
            "total_pulls": overall_pulls,
            "local_share_pct": overall_local_share,
            "task_classes": leaderboard,
        }


_BANDIT_HOLDER: dict[str, ContextualBanditRouter] = {}


def get_bandit(state_path: Path | str | None = None) -> ContextualBanditRouter:
    """Return the process-wide ContextualBanditRouter singleton."""
    if state_path is not None:
        _BANDIT_HOLDER["default"] = ContextualBanditRouter(state_path=state_path)
    elif "default" not in _BANDIT_HOLDER:
        _BANDIT_HOLDER["default"] = ContextualBanditRouter()
    return _BANDIT_HOLDER["default"]


def register_routes(
    http_app: Any,
    *,
    bandit: ContextualBanditRouter | None = None,
) -> tuple[Any, Any]:
    """Register GET /api/routing/bandit and POST /api/routing/bandit/outcome."""
    from aiohttp import web

    router_instance = bandit if bandit is not None else get_bandit()

    async def handle_bandit_summary(request: web.Request) -> web.Response:
        task_class = request.query.get("task_class")
        payload = await asyncio.to_thread(router_instance.summary, task_class=task_class)
        return web.json_response(payload)

    async def handle_bandit_outcome(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "invalid_json"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "body_must_be_object"}, status=400)

        task_class = str(body.get("task_class") or "").strip()
        model_id = str(body.get("model_id") or "").strip()
        if not task_class or not model_id or "passed" not in body:
            return web.json_response(
                {"error": "task_class, model_id, and passed are required"},
                status=400,
            )
        if not isinstance(body["passed"], bool):
            return web.json_response({"error": "passed must be a boolean"}, status=400)

        try:
            latency_ms = float(body.get("latency_ms", 0.0))
            cost_usd = float(body.get("cost_usd", 0.0))
        except (TypeError, ValueError):
            return web.json_response(
                {"error": "latency_ms and cost_usd must be numeric"},
                status=400,
            )

        try:
            arm = await asyncio.to_thread(
                router_instance.record_outcome,
                task_class,
                model_id,
                passed=body["passed"],
                latency_ms=latency_ms,
                cost_usd=cost_usd,
            )
        except Exception as exc:
            logger.error("handle_bandit_outcome failed: %s", exc)
            return web.json_response({"error": str(exc)}, status=500)

        return web.json_response({"status": "recorded", "arm": arm})

    http_app.router.add_get("/api/routing/bandit", handle_bandit_summary)
    http_app.router.add_post("/api/routing/bandit/outcome", handle_bandit_outcome)
    return handle_bandit_summary, handle_bandit_outcome
