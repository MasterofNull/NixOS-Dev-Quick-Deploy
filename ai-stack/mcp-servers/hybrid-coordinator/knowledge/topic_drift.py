#!/usr/bin/env python3
"""Athena A2: Rate-limited topic-drift memory nudge (stdlib-only).

Computes EWMA cosine drift over the already-computed Qdrant query embedding
without any extra inference calls. Defaults to `observe` (measure-only).
"""
from __future__ import annotations

import contextvars
import logging
import math
import os
import random
import re
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

logger = logging.getLogger("hybrid-coordinator.topic-drift")

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_VALID_MODES = frozenset({"off", "observe", "hint"})
_WARNED: set[str] = set()

CONSTANT_MEMORY_NUDGE = (
    "Topic shift detected in this retrieval session; consider recalling or "
    "checkpointing relevant working memory for the new topic."
)

# Per-request mutable holder installed in _execute_query_search before create_task/wait_for.
_QUERY_VECTOR_HOLDER: contextvars.ContextVar[Optional[List[List[float]]]] = contextvars.ContextVar(
    "hybrid_topic_drift_vector_holder", default=None
)


def _warn_once(key: str, msg: str) -> None:
    if key not in _WARNED:
        _WARNED.add(key)
        logger.warning(msg)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError("non-finite")
        return val
    except ValueError:
        _warn_once(name, f"Invalid {name}={raw!r}; using default {default}")
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        _warn_once(name, f"Invalid {name}={raw!r}; using default {default}")
        return default


@dataclass(frozen=True)
class TopicDriftConfig:
    mode: str = "observe"
    lam: float = 0.85
    threshold: float = 0.47
    jitter: float = 0.01
    max_nudges: int = 4
    cooldown_turns: int = 8
    max_sessions: int = 256

    @classmethod
    def from_env(cls) -> "TopicDriftConfig":
        mode = os.environ.get("AI_TOPIC_DRIFT_MODE", "observe").strip().lower()
        if mode not in _VALID_MODES:
            _warn_once("AI_TOPIC_DRIFT_MODE", f"Invalid AI_TOPIC_DRIFT_MODE={mode!r}; defaulting to 'observe'")
            mode = "observe"

        lam = _env_float("AI_TOPIC_DRIFT_LAMBDA", 0.85)
        if not (0.0 < lam < 1.0):
            _warn_once("AI_TOPIC_DRIFT_LAMBDA", f"Out-of-range AI_TOPIC_DRIFT_LAMBDA={lam}; using 0.85")
            lam = 0.85

        threshold = _env_float("AI_TOPIC_DRIFT_THRESHOLD", 0.47)
        if not (0.0 < threshold <= 2.0):
            _warn_once("AI_TOPIC_DRIFT_THRESHOLD", f"Out-of-range AI_TOPIC_DRIFT_THRESHOLD={threshold}; using 0.47")
            threshold = 0.47

        jitter = _env_float("AI_TOPIC_DRIFT_JITTER", 0.01)
        if not (0.0 <= jitter < threshold):
            _warn_once("AI_TOPIC_DRIFT_JITTER", f"Out-of-range AI_TOPIC_DRIFT_JITTER={jitter}; using 0.01")
            jitter = min(0.01, threshold / 2.0)

        max_nudges = _env_int("AI_TOPIC_DRIFT_MAX_NUDGES", 4)
        if max_nudges < 0:
            max_nudges = 4

        cooldown_turns = _env_int("AI_TOPIC_DRIFT_COOLDOWN_TURNS", 8)
        if cooldown_turns < 1:
            cooldown_turns = 8

        max_sessions = _env_int("AI_TOPIC_DRIFT_MAX_SESSIONS", 256)
        if max_sessions < 1:
            max_sessions = 256

        return cls(
            mode=mode,
            lam=lam,
            threshold=threshold,
            jitter=jitter,
            max_nudges=max_nudges,
            cooldown_turns=cooldown_turns,
            max_sessions=max_sessions,
        )


def install_vector_holder() -> tuple[contextvars.Token, List[List[float]]]:
    """Install a fresh mutable holder for the current logical request."""
    holder: List[List[float]] = []
    token = _QUERY_VECTOR_HOLDER.set(holder)
    return token, holder


def reset_vector_holder(token: contextvars.Token) -> None:
    _QUERY_VECTOR_HOLDER.reset(token)


def offer_query_vector(vector: Optional[Sequence[float]]) -> None:
    """Offer the first computed query vector for the current request (no-op if already set)."""
    holder = _QUERY_VECTOR_HOLDER.get()
    if holder is None or holder or vector is None:
        return
    try:
        vec = [float(x) for x in vector]
    except (TypeError, ValueError):
        return
    if vec:
        holder.append(vec)


def _normalize(vec: Sequence[float]) -> Optional[List[float]]:
    if not vec:
        return None
    vals: List[float] = []
    norm_sq = 0.0
    for x in vec:
        try:
            fx = float(x)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(fx):
            return None
        vals.append(fx)
        norm_sq += fx * fx
    if norm_sq <= 0.0 or not math.isfinite(norm_sq):
        return None
    inv = 1.0 / math.sqrt(norm_sq)
    return [v * inv for v in vals]


@dataclass
class _SessionState:
    centroid: List[float]
    turns: int = 0
    turns_since_nudge: int = 0
    nudges: int = 0


class TopicDriftTracker:
    """Bounded in-memory EWMA topic-drift tracker keyed by retrieval_session_id."""

    def __init__(
        self,
        config: Optional[TopicDriftConfig] = None,
        rng: Optional[random.Random] = None,
    ) -> None:
        self._config = config
        self._rng = rng or random.Random()
        self._sessions: OrderedDict[str, _SessionState] = OrderedDict()

    @property
    def config(self) -> TopicDriftConfig:
        return self._config if self._config is not None else TopicDriftConfig.from_env()

    def clear(self) -> None:
        self._sessions.clear()

    def commit_turn(
        self,
        session_id: Optional[str],
        vector: Optional[Sequence[float]],
        *,
        count: Optional[Callable[[str, str], None]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Commit one non-cached turn and return a memory_nudge dict in `hint` mode only."""
        cfg = self.config
        if cfg.mode == "off":
            return None
        if not isinstance(session_id, str) or not _SESSION_ID_RE.fullmatch(session_id):
            return None
        v = _normalize(vector) if vector is not None else None
        if v is None:
            return None

        state = self._sessions.get(session_id)
        if state is None:
            while len(self._sessions) >= cfg.max_sessions:
                self._sessions.popitem(last=False)
            self._sessions[session_id] = _SessionState(centroid=v, turns=1, turns_since_nudge=1, nudges=0)
            if count:
                count("init", cfg.mode)
            return None

        self._sessions.move_to_end(session_id)
        if len(v) != len(state.centroid):
            if count:
                count("dim_mismatch", cfg.mode)
            return None

        cos_sim = sum(a * b for a, b in zip(v, state.centroid))
        cos_sim = max(-1.0, min(1.0, cos_sim))
        velocity = 1.0 - cos_sim

        # Update EWMA centroid after measuring velocity
        lam = cfg.lam
        one_minus = 1.0 - lam
        updated = _normalize([lam * c + one_minus * vi for c, vi in zip(state.centroid, v)])
        if updated is not None:
            state.centroid = updated

        jitter_val = self._rng.uniform(-cfg.jitter, cfg.jitter) if cfg.jitter > 0.0 else 0.0
        eligible = (
            state.turns >= cfg.cooldown_turns
            and state.turns_since_nudge >= cfg.cooldown_turns
            and state.nudges < cfg.max_nudges
        )

        state.turns += 1
        state.turns_since_nudge += 1

        if eligible and velocity > (cfg.threshold + jitter_val):
            state.nudges += 1
            state.turns_since_nudge = 0
            if cfg.mode == "hint":
                if count:
                    count("nudge", cfg.mode)
                return {
                    "message": CONSTANT_MEMORY_NUDGE,
                    "velocity": round(velocity, 4),
                    "nudge_index": state.nudges,
                }
            if count:
                count("would_nudge", cfg.mode)
            logger.info(
                "topic_drift_would_nudge session=%s velocity=%.4f nudge_index=%d",
                session_id, velocity, state.nudges,
            )
            return None

        if count:
            count("turn", cfg.mode)
        return None


_DEFAULT_TRACKER = TopicDriftTracker()


def commit_topic_drift(
    session_id: Optional[str],
    vector: Optional[Sequence[float]],
    *,
    count: Optional[Callable[[str, str], None]] = None,
) -> Optional[Dict[str, Any]]:
    return _DEFAULT_TRACKER.commit_turn(session_id, vector, count=count)
