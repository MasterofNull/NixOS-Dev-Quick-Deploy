#!/usr/bin/env python3
"""FT-6 risk classifier (report-only). classify(paths, diff_stats) -> {tier, reasons, policy}.

Composes on PRSI: the low/medium/high baseline comes from prsi-orchestrator.py `_risk_tier()`
(loaded by file path -- the name has a hyphen, so it cannot be a normal import; falls back to the
same mapping when unloadable). `core` is the extra top tier above PRSI's vocabulary. The PRSI
high-risk rubric checklist is attached to high/core policies. Tier never self-lowers: callers
passing a claimed tier get max(claimed, computed).
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
POLICY_PATH = ROOT / "config/factory/risk-tier-policy.json"
MODEL_COORDINATOR_PATH = ROOT / "config/model-coordinator.json"
PRSI_PATH = ROOT / "scripts/automation/prsi-orchestrator.py"


class PolicyError(RuntimeError):
    """Raised when risk-tier policy or required rubric is missing or corrupt (fail-closed)."""


def load_policy(path: Path = POLICY_PATH, *, strict: bool = False) -> dict:
    p = Path(path)
    if not p.exists():
        raise PolicyError(f"risk-tier policy missing: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PolicyError(f"risk-tier policy corrupt ({p}): {exc}") from exc
    if not isinstance(data, dict) or "tier_order" not in data or "tiers" not in data or "rules" not in data:
        raise PolicyError(f"risk-tier policy missing required keys: {p}")
    if strict:
        rubric_rel = data.get("rubric")
        if not rubric_rel or not (ROOT / rubric_rel).exists():
            raise PolicyError(f"required rubric missing: {rubric_rel}")
    return data


def _prsi_baseline(kind: str) -> str:
    """kind: low-class -> safe knowledge action, medium -> safe routing action, high -> unsafe."""
    action = {"low": {"safe": True, "type": "knowledge"},
              "medium": {"safe": True, "type": "routing"},
              "high": {"safe": False}}[kind]
    try:
        spec = importlib.util.spec_from_file_location("_prsi_orch", PRSI_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod._risk_tier(action)
    except Exception:
        return kind  # identical to PRSI's mapping above


def _any(patterns, path):
    return any(re.search(p, path) for p in patterns)


def _max_tier(order, *tiers):
    return max(tiers, key=order.index)


def classify(paths, diff_stats=None, claimed=None, policy=None) -> dict:
    pol = policy or load_policy()
    order = pol["tier_order"]
    rules = pol["rules"]
    reasons, kinds, tags = [], set(), set()
    paths = [p for p in (paths or []) if p]
    for p in paths:
        if _any(rules["core"]["patterns"], p):
            kinds.add("core"); tags.add("core-piece"); reasons.append(f"core-piece: {p}")
            continue
        hit = [t for t, pats in rules["high"].items() if _any(pats, p)]
        if hit:
            kinds.add("high"); tags.update(hit); reasons.append(f"{'+'.join(sorted(hit))}: {p}")
        elif _any(rules["low"]["patterns"], p):
            kinds.add("low")
        else:
            kinds.add("medium"); reasons.append(f"code/config: {p}")
    if "core" in kinds:
        tier = "core"
    elif "high" in kinds:
        tier = _prsi_baseline("high")
    elif "medium" in kinds:
        tier = _prsi_baseline("medium")
    else:
        tier = _prsi_baseline("low")
    stats = diff_stats or {}
    esc = pol["diff_escalation"]
    changed = int(stats.get("added", 0)) + int(stats.get("deleted", 0))
    if tier in ("low", "medium") and (changed >= esc["changed_lines"] or int(stats.get("files", len(paths))) >= esc["files"]):
        tier = order[order.index(tier) + 1]
        reasons.append(f"diff size escalation ({changed} lines)")
    if claimed:
        if claimed not in order:
            reasons.append(f"ignored unknown claimed tier {claimed!r}")
        elif order.index(claimed) > order.index(tier):
            tier = claimed
            reasons.append(f"claimed tier {claimed} kept (higher than computed)")
        elif order.index(claimed) < order.index(tier):
            reasons.append(f"claimed tier {claimed} rejected: never self-lowered")
    policy_out = dict(pol["tiers"][tier])
    if tier in pol.get("rubric_tiers", []):
        try:
            policy_out["rubric_checklist"] = json.loads((ROOT / pol["rubric"]).read_text()).get("required_checklist", [])
        except Exception:
            policy_out["rubric_checklist"] = []
    return {"tier": tier, "tags": sorted(tags), "reasons": reasons, "policy": policy_out,
            "mode": pol.get("mode", "report-only")}


_VALID_PASS_DISPOSITIONS = frozenset({"PASS", "APPROVED", "PASS_WITH_FOLLOWUPS"})

_TIER_TO_LITELLM_GROUP = {
    "low": "local-fast",
    "medium": "local-coder",
    "high": "remote-balanced",
    "core": "remote-review",
}


def validate_multi_review_receipts(
    tier: str,
    receipts: list[dict],
    *,
    author_lane: str,
    subject_sha: str,
    policy: dict | None = None,
) -> dict:
    """Validate structured multi-review receipts against tier requirements (S2).

    Rejects duplicate reviewers, stale subject SHAs, author-conflicting lanes,
    and non-PASS dispositions. Never allows a PR to satisfy core with <2 valid
    independent reviewers.
    """
    pol = policy or load_policy(strict=True)
    if tier not in pol["tiers"]:
        raise PolicyError(f"unknown risk tier: {tier!r}")
    tier_cfg = pol["tiers"][tier]
    required = int(tier_cfg.get("min_reviewers", 0))
    need_independent = bool(tier_cfg.get("independent_reviewer_required", False))

    errors: list[str] = []
    seen_reviewers: set[str] = set()
    valid_reviewers: list[str] = []
    author_norm = (author_lane or "").strip().lower()

    for idx, rec in enumerate(receipts or []):
        if not isinstance(rec, dict):
            errors.append(f"receipt[{idx}]: malformed non-dict receipt")
            continue
        reviewer_lane = str(rec.get("reviewer_lane") or "").strip().lower()
        reviewer_id = str(rec.get("reviewer_id") or f"{reviewer_lane}:{rec.get('reviewer_model', '')}").strip().lower()
        rec_sha = str(rec.get("subject_sha") or "").strip()
        disp = str(rec.get("disposition") or "").strip().upper()

        if not reviewer_lane:
            errors.append(f"receipt[{idx}]: missing reviewer_lane")
            continue
        if rec_sha != subject_sha:
            errors.append(f"receipt[{idx}]: stale subject_sha {rec_sha!r} != {subject_sha!r}")
            continue
        if need_independent and author_norm and reviewer_lane == author_norm:
            errors.append(f"receipt[{idx}]: author-conflicting lane {reviewer_lane!r}")
            continue
        if disp not in _VALID_PASS_DISPOSITIONS:
            errors.append(f"receipt[{idx}]: non-passing disposition {disp!r}")
            continue
        if reviewer_id in seen_reviewers:
            errors.append(f"receipt[{idx}]: duplicate reviewer {reviewer_id!r}")
            continue
        seen_reviewers.add(reviewer_id)
        valid_reviewers.append(reviewer_id)

    ok = len(valid_reviewers) >= required
    if not ok:
        errors.append(f"insufficient valid receipts for tier={tier}: got {len(valid_reviewers)}, need {required}")
    return {
        "ok": ok,
        "tier": tier,
        "required": required,
        "valid_count": len(valid_reviewers),
        "valid_reviewers": valid_reviewers,
        "errors": errors,
    }


def build_work_class_record(
    paths: list[str],
    *,
    role: str = "implementer",
    complexity: str = "medium",
    modality: str = "code",
    diff_stats: dict | None = None,
    claimed: str | None = None,
    policy: dict | None = None,
) -> dict:
    """Build the unified versioned work-class record driving routing & review gates (S2/S3)."""
    pol = policy or load_policy(strict=True)
    if not paths:
        raise PolicyError("empty scope: paths must be non-empty for work-class classification")
    result = classify(paths, diff_stats=diff_stats, claimed=claimed, policy=pol)
    tier = result["tier"]
    tier_policy = result["policy"]

    coordinator_models: list[str] = []
    if MODEL_COORDINATOR_PATH.exists():
        try:
            mc = json.loads(MODEL_COORDINATOR_PATH.read_text(encoding="utf-8"))
            lanes = mc.get("lanes") or {}
            if isinstance(lanes, dict):
                coordinator_models = sorted(lanes.keys())
        except (OSError, ValueError):
            pass

    return {
        "schema_version": "1.0",
        "policy_version": str(pol.get("version", "1.0")),
        "risk": tier,
        "complexity": complexity,
        "role": role,
        "modality": modality,
        "tags": result["tags"],
        "reasons": result["reasons"],
        "min_reviewers": int(tier_policy.get("min_reviewers", 0)),
        "independent_reviewer_required": bool(tier_policy.get("independent_reviewer_required", False)),
        "lock": tier_policy.get("lock", "none"),
        "litellm_model_group": _TIER_TO_LITELLM_GROUP.get(tier, "local-coder"),
        "available_coordinator_lanes": coordinator_models,
    }
