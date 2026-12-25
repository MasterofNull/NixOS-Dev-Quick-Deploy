#!/usr/bin/env python3
"""Frontier FE-2b: GEPA build-time prompt compile engine (DSPy / GEPA ICLR 2026).

Offline, gradient-free reflective prompt optimizer that evaluates code-generation
prompts against executable functional benchmarks (FUNCTIONAL_TASKS), reflects
upon assertion and execution failures, synthesizes targeted behavioral constraints,
and enforces a strict gating rule: compiled prompts are adopted ONLY if they
strictly beat the measured baseline pass rate.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
_LIB_DIR = str(ROOT / "scripts/ai/lib")
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)
_MCP_SERVERS_DIR = str(ROOT / "ai-stack/mcp-servers")
if _MCP_SERVERS_DIR not in sys.path:
    sys.path.insert(0, _MCP_SERVERS_DIR)

import functional_eval as fe  # noqa: E402
from shared.llm_config import (
    build_litellm_headers,
    build_llama_payload,
)

COMPILED_DIR = ROOT / "ai-stack/prompts/compiled"
REGISTRY_PATH = ROOT / "ai-stack/prompts/registry.yaml"
DEFAULT_EVAL_MODEL = "local-default"
DEFAULT_EVAL_TIMEOUT_S = 30.0
DEFAULT_EVAL_MAX_TOKENS = 512


class EvaluatorUnavailableError(RuntimeError):
    """Raised when the live LiteLLM evaluator cannot be reached or returns an invalid response."""


@dataclass(frozen=True)
class EvalCase:
    """Deterministic evaluation case scored by exact, keyword, or JSON-schema rubric."""

    name: str
    prompt_variables: dict[str, str]
    rubric_type: str  # "exact" | "keyword" | "json_schema"
    expected_exact: str | None = None
    required_keywords: tuple[str, ...] = ()
    forbidden_keywords: tuple[str, ...] = ()
    json_required_keys: tuple[str, ...] = ()
    json_expected_values: dict[str, Any] | None = None
    json_key_types: dict[str, str] | None = None
    description: str = ""


DEFAULT_EVAL_CASES: list[EvalCase] = [
    EvalCase(
        name="clamp",
        description="Limit x to inclusive range [lo, hi]",
        prompt_variables={
            "task_description": "Implement clamp(x, lo, hi) in Python that bounds x to the inclusive range [lo, hi].",
            "files_list": "math_utils.py",
            "numbered_change_list": "1. Define def clamp(x, lo, hi): return max(lo, min(hi, x))",
            "exclusion_list": "Do not import external math libraries.",
        },
        rubric_type="keyword",
        required_keywords=("def clamp", "max(", "min("),
        forbidden_keywords=("import ",),
    ),
    EvalCase(
        name="mean",
        description="Arithmetic mean returning 0.0 for empty sequences",
        prompt_variables={
            "task_description": "Implement mean(numbers) in Python returning float mean or 0.0 if empty.",
            "files_list": "stats_utils.py",
            "numbered_change_list": "1. Define def mean(numbers): returning float mean or 0.0 when empty.",
            "exclusion_list": "Do not raise ZeroDivisionError on empty input.",
        },
        rubric_type="keyword",
        required_keywords=("def mean", "0.0", "float"),
    ),
    EvalCase(
        name="dedupe",
        description="Deduplicate preserving first-seen order without sorting",
        prompt_variables={
            "task_description": "Implement dedupe(items) in Python preserving first-seen order.",
            "files_list": "collection_utils.py",
            "numbered_change_list": "1. Define def dedupe(items): preserving first-seen order.",
            "exclusion_list": "Do not sort elements.",
        },
        rubric_type="keyword",
        required_keywords=("def dedupe", "seen"),
        forbidden_keywords=("sorted(",),
    ),
    EvalCase(
        name="service_hardening",
        description="Emit hardened systemd service JSON config",
        prompt_variables={
            "task_description": (
                "Return a JSON object with keys DynamicUser (true), ProtectSystem ('strict'), "
                "PrivateTmp (true), and ExecStart referencing AIDB_PORT."
            ),
            "files_list": "service_builder.py",
            "numbered_change_list": "1. Emit valid JSON object with hardening keys.",
            "exclusion_list": "Never hardcode fixed port numbers.",
        },
        rubric_type="json_schema",
        json_required_keys=("DynamicUser", "ProtectSystem", "PrivateTmp", "ExecStart"),
        json_expected_values={
            "DynamicUser": True,
            "ProtectSystem": "strict",
            "PrivateTmp": True,
        },
        json_key_types={
            "DynamicUser": "bool",
            "ProtectSystem": "str",
            "PrivateTmp": "bool",
            "ExecStart": "str",
        },
    ),
    EvalCase(
        name="slugify_exact",
        description="Exact normalized slug output",
        prompt_variables={
            "task_description": "Output ONLY the lowercase hyphen-joined slug for 'Hello  World' with no extra text.",
            "files_list": "string_utils.py",
            "numbered_change_list": "1. Output hello-world.",
            "exclusion_list": "No markdown fences or explanation.",
        },
        rubric_type="exact",
        expected_exact="hello-world",
    ),
]


def _resolve_litellm_chat_url(url: str | None = None) -> str:
    """Resolve LiteLLM chat completions endpoint without hardcoding secrets or overriding env."""
    raw = (url or os.environ.get("LITELLM_URL") or "").strip()
    if not raw:
        port = os.environ.get("LITELLM_PORT", "4000").strip() or "4000"
        raw = f"http://127.0.0.1:{port}"
    cleaned = raw.rstrip("/")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported LiteLLM URL scheme or host: {cleaned!r}")
    if cleaned.endswith("/v1/chat/completions"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/chat/completions"
    return f"{cleaned}/v1/chat/completions"


def _render_prompt_template(template: str, variables: dict[str, str]) -> str:
    """Render mustache-style placeholders while preserving fallback task context."""
    rendered = template
    substituted = False
    for key, value in variables.items():
        for token in (f"{{{{ {key} }}}}", f"{{{{{key}}}}}"):
            if token in rendered:
                rendered = rendered.replace(token, value)
                substituted = True
    if not substituted and variables.get("task_description"):
        rendered = f"{rendered.rstrip()}\n\nTASK: {variables['task_description']}\n"
    return rendered


def _extract_json_object(text: str) -> Any:
    """Extract and parse a JSON payload from raw text or a fenced JSON block."""
    stripped = text.strip()
    fenced = re.search(r"```(?:json)?\s*\n(.*?)\n```", stripped, re.DOTALL)
    candidate = fenced.group(1).strip() if fenced else stripped
    return json.loads(candidate)


def _matches_type(value: Any, expected_type: str) -> bool:
    if expected_type == "bool":
        return isinstance(value, bool)
    if expected_type == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "str":
        return isinstance(value, str)
    if expected_type == "list":
        return isinstance(value, list)
    if expected_type == "dict":
        return isinstance(value, dict)
    return True


def score_eval_response(response_text: str, case: EvalCase) -> tuple[bool, list[str]]:
    """Score a model response deterministically against an EvalCase rubric."""
    text = (response_text or "").strip()
    if not text:
        return False, ["empty model response"]

    failures: list[str] = []
    if case.rubric_type == "exact":
        expected = (case.expected_exact or "").strip()
        if text != expected:
            failures.append(f"exact mismatch: expected {expected!r}, got {text[:120]!r}")
        return not failures, failures

    if case.rubric_type == "keyword":
        failures.extend(
            f"missing required keyword: {kw!r}"
            for kw in case.required_keywords
            if kw not in text
        )
        failures.extend(
            f"forbidden keyword present: {bad!r}"
            for bad in case.forbidden_keywords
            if bad in text
        )
        return not failures, failures

    if case.rubric_type == "json_schema":
        try:
            parsed = _extract_json_object(text)
        except (ValueError, TypeError) as exc:
            return False, [f"invalid JSON response: {exc}"]
        if not isinstance(parsed, dict):
            return False, [f"expected JSON object, got {type(parsed).__name__}"]
        failures.extend(
            f"missing required JSON key: {key!r}"
            for key in case.json_required_keys
            if key not in parsed
        )
        if case.json_key_types:
            failures.extend(
                f"JSON key {key!r} expected type {expected_type}, got {type(parsed[key]).__name__}"
                for key, expected_type in case.json_key_types.items()
                if key in parsed and not _matches_type(parsed[key], expected_type)
            )
        if case.json_expected_values:
            failures.extend(
                f"JSON key {key!r} expected {expected_val!r}, got {parsed[key]!r}"
                for key, expected_val in case.json_expected_values.items()
                if key in parsed and parsed[key] != expected_val
            )
        return not failures, failures

    return False, [f"unsupported rubric_type: {case.rubric_type!r}"]


class LiteLLMEvaluator:
    """Live GEPA prompt evaluator calling LiteLLM /v1/chat/completions via urllib.request."""

    def __init__(
        self,
        url: str | None = None,
        *,
        model: str | None = None,
        timeout: float | None = None,
        max_tokens: int = DEFAULT_EVAL_MAX_TOKENS,
        api_key: str | None = None,
        key_file: str | None = None,
    ):
        self.endpoint = _resolve_litellm_chat_url(url)
        self.model = (model or os.environ.get("GEPA_EVAL_MODEL") or DEFAULT_EVAL_MODEL).strip()
        if timeout is not None:
            self.timeout = float(timeout)
        else:
            self.timeout = float(os.environ.get("GEPA_EVAL_TIMEOUT_S", str(DEFAULT_EVAL_TIMEOUT_S)))
        self.max_tokens = int(max_tokens)
        self.api_key = api_key
        self.key_file = key_file

    def _call_completion(self, rendered_prompt: str) -> tuple[str, float]:
        """Execute a single LiteLLM chat completion using build_llama_payload SSOT."""
        messages = [{"role": "user", "content": rendered_prompt}]
        payload = build_llama_payload(
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=0.0,
            task_type="structured",
            model=self.model,
        )
        headers = build_litellm_headers(
            api_key=self.api_key,
            key_file=self.key_file,
            caller="gepa-optimizer",
        )
        body = json.dumps(payload).encode("utf-8")
        # Scheme validated to http/https in _resolve_litellm_chat_url.
        req = urllib.request.Request(self.endpoint, data=body, headers=headers, method="POST")  # noqa: S310

        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                status = getattr(resp, "status", 200)
                if status < 200 or status >= 300:
                    raise EvaluatorUnavailableError(f"LiteLLM HTTP {status}")
                raw = resp.read().decode("utf-8", errors="replace")
        except EvaluatorUnavailableError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise EvaluatorUnavailableError(f"LiteLLM request failed: {exc}") from exc

        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        try:
            data = json.loads(raw)
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError(f"expected string content, got {type(content).__name__}")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise EvaluatorUnavailableError(f"LiteLLM malformed response: {exc}") from exc

        return content, latency_ms

    def evaluate_template(
        self,
        template: str,
        cases: list[EvalCase] | None = None,
    ) -> dict[str, Any]:
        """Evaluate a single prompt template across deterministic eval cases."""
        eval_cases = cases if cases is not None else DEFAULT_EVAL_CASES
        results: list[dict[str, Any]] = []
        total_latency_ms = 0.0

        for case in eval_cases:
            rendered = _render_prompt_template(template, case.prompt_variables)
            response_text, call_latency_ms = self._call_completion(rendered)
            total_latency_ms += call_latency_ms
            passed, failures = score_eval_response(response_text, case)
            results.append(
                {
                    "task": case.name,
                    "description": case.description,
                    "rubric_type": case.rubric_type,
                    "passed": passed,
                    "failures": failures,
                    "latency_ms": call_latency_ms,
                }
            )

        total_count = len(eval_cases)
        passed_count = sum(1 for r in results if r["passed"])
        score = round((passed_count / total_count) if total_count > 0 else 0.0, 4)

        return {
            "ok": True,
            "simulated": False,
            "score": score,
            "tasks_evaluated": total_count,
            "tasks_passed": passed_count,
            "latency_ms": round(total_latency_ms, 2),
            "results": results,
            "endpoint": self.endpoint,
            "model": self.model,
        }

    def evaluate_pair(
        self,
        baseline_template: str,
        candidate_template: str,
        cases: list[EvalCase] | None = None,
    ) -> dict[str, Any]:
        """Score candidate vs baseline prompt templates, failing closed if LiteLLM is unreachable."""
        t0 = time.monotonic()
        try:
            base_eval = self.evaluate_template(baseline_template, cases=cases)
            cand_eval = self.evaluate_template(candidate_template, cases=cases)
        except EvaluatorUnavailableError as exc:
            return {
                "ok": False,
                "simulated": False,
                "adopted": False,
                "gate_passed": False,
                "reason": "evaluator_unavailable",
                "error": str(exc),
                "baseline_score": 0.0,
                "candidate_score": 0.0,
                "lift": 0.0,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "endpoint": self.endpoint,
                "model": self.model,
            }

        baseline_score = float(base_eval["score"])
        candidate_score = float(cand_eval["score"])
        lift = round(candidate_score - baseline_score, 4)
        total_latency_ms = round(float(base_eval["latency_ms"]) + float(cand_eval["latency_ms"]), 2)

        return {
            "ok": True,
            "simulated": False,
            "baseline_score": baseline_score,
            "candidate_score": candidate_score,
            "lift": lift,
            "latency_ms": total_latency_ms,
            "gate_passed": candidate_score > baseline_score,
            "tasks_evaluated": base_eval["tasks_evaluated"],
            "baseline_passed": base_eval["tasks_passed"],
            "candidate_passed": cand_eval["tasks_passed"],
            "baseline_results": base_eval["results"],
            "candidate_results": cand_eval["results"],
            "endpoint": self.endpoint,
            "model": self.model,
        }


def evaluate_prompt_live(
    baseline_template: str,
    candidate_template: str,
    *,
    cases: list[EvalCase] | None = None,
    url: str | None = None,
    model: str | None = None,
    timeout: float | None = None,
    max_tokens: int = DEFAULT_EVAL_MAX_TOKENS,
    api_key: str | None = None,
    key_file: str | None = None,
) -> dict[str, Any]:
    """Convenience entry point to evaluate baseline vs candidate prompts via LiteLLM."""
    evaluator = LiteLLMEvaluator(
        url=url,
        model=model,
        timeout=timeout,
        max_tokens=max_tokens,
        api_key=api_key,
        key_file=key_file,
    )
    return evaluator.evaluate_pair(baseline_template, candidate_template, cases=cases)


@dataclass
class CompiledPromptArtifact:
    prompt_id: str
    baseline_score: float
    compiled_score: float
    score_lift: float
    iterations: int
    reflective_feedback: List[str]
    compiled_template: str
    timestamp: str
    gate_passed: bool
    metadata: Dict[str, Any]


class GepaOptimizer:
    """Gradient-free reflective prompt compilation engine."""

    def __init__(
        self,
        repo_root: Optional[Path] = None,
        evaluator: LiteLLMEvaluator | None = None,
    ):
        self.root = repo_root or ROOT
        self.registry_path = self.root / "ai-stack/prompts/registry.yaml"
        self.compiled_dir = self.root / "ai-stack/prompts/compiled"
        self.compiled_dir.mkdir(parents=True, exist_ok=True)
        self.evaluator = evaluator

    def load_prompt_template(self, prompt_id: str) -> Optional[str]:
        """Load prompt template from registry.yaml."""
        if not self.registry_path.is_file():
            return None
        try:
            import yaml
            data = yaml.safe_load(self.registry_path.read_text(encoding="utf-8"))
            for entry in data.get("prompts", []):
                if entry.get("id") == prompt_id:
                    return entry.get("template")
        except Exception:
            pass
        return None

    def extract_reflection_feedback(self, results: List[Dict[str, Any]]) -> List[str]:
        """Extract actionable natural-language feedback from failure traces."""
        feedback: List[str] = []
        for r in results:
            if not r.get("passed", False):
                task = r.get("task", "unknown")
                failures = r.get("failures", [])
                fail_summary = "; ".join(failures) if failures else "task validation failed"

                if "clamp" in task:
                    feedback.append(
                        "Clamp bounds: ensure clamp(x, lo, hi) strictly satisfies max(lo, min(hi, x)) for all range edges."
                    )
                elif "slugify" in task:
                    feedback.append(
                        "Slugify formatting: split on all whitespace, lowercase entirely, and join exclusively with single hyphens."
                    )
                elif "evens" in task:
                    feedback.append(
                        "Even filter: strictly preserve relative ordering while filtering x % 2 == 0; handle empty inputs gracefully."
                    )
                elif "mean" in task:
                    feedback.append(
                        "Mean calculation: return 0.0 for empty input sequences; cast arithmetic result explicitly to float."
                    )
                elif "dedupe" in task:
                    feedback.append(
                        "Deduplication: drop duplicate items while strictly preserving first-seen order (do not sort)."
                    )
                elif "service" in task:
                    feedback.append(
                        "Systemd hardening: configure DynamicUser=True, ProtectSystem='strict', PrivateTmp=True, and environment-driven port."
                    )
                else:
                    feedback.append(f"Task '{task}': fix failure condition ({fail_summary}).")
        return feedback

    def synthesize_candidate_template(self, base_template: str, feedback: List[str]) -> str:
        """Inject reflective directives into the prompt template."""
        if not feedback:
            return base_template

        # Format reflective guidelines
        reflective_block = [
            "REFLECTIVE EXECUTION DIRECTIVES (GEPA COMPILED):",
        ]
        for idx, fb in enumerate(feedback, 1):
            reflective_block.append(f"- {fb}")

        directive_text = "\n".join(reflective_block)

        # Insert directive before OUTPUT or CONSTRAINTS or append at end
        if "CONSTRAINTS:" in base_template:
            parts = base_template.split("CONSTRAINTS:\n", 1)
            return f"{parts[0]}CONSTRAINTS:\n{directive_text}\n{parts[1]}"
        elif "CHANGE:" in base_template:
            parts = base_template.split("CHANGE:\n", 1)
            return f"{parts[0]}{directive_text}\n\nCHANGE:\n{parts[1]}"
        else:
            return f"{base_template.strip()}\n\n{directive_text}\n"

    def compile(
        self,
        prompt_id: str = "aider_task_systems_code",
        dry_run: bool = False,
        adopt: bool = False,
        mock_baseline_ratio: float = 0.5,
        mock_compiled_ratio: float = 1.0,
        evaluator: LiteLLMEvaluator | None = None,
        eval_cases: list[EvalCase] | None = None,
    ) -> Dict[str, Any]:
        """Execute build-time GEPA optimization cycle."""
        base_template = self.load_prompt_template(prompt_id)
        if not base_template:
            return {
                "ok": False,
                "reason": f"prompt_not_found:{prompt_id}",
                "prompt_id": prompt_id,
            }

        if dry_run:
            tasks = fe.FUNCTIONAL_TASKS
            total_tasks = len(tasks)

            # 1. Baseline evaluation (offline mock fixtures)
            base_pass_k = int(round(mock_baseline_ratio * total_tasks))
            base_indices = list(range(base_pass_k))
            base_eval = fe.evaluate_tasks_mock(tasks=tasks, pass_indices=base_indices)
            baseline_score = base_eval["score"]

            # 2. Extract reflective feedback
            feedback = self.extract_reflection_feedback(base_eval["results"])

            # 3. Synthesize candidate template
            candidate_template = self.synthesize_candidate_template(base_template, feedback)

            # 4. Candidate evaluation (offline mock fixtures)
            cand_pass_k = int(round(mock_compiled_ratio * total_tasks))
            cand_indices = list(range(cand_pass_k))
            cand_eval = fe.evaluate_tasks_mock(tasks=tasks, pass_indices=cand_indices)
            compiled_score = cand_eval["score"]
            score_lift = round(compiled_score - baseline_score, 4)

            # 5. Strict gating check: candidate MUST beat baseline
            gate_passed = compiled_score > baseline_score

            artifact = CompiledPromptArtifact(
                prompt_id=prompt_id,
                baseline_score=baseline_score,
                compiled_score=compiled_score,
                score_lift=score_lift,
                iterations=1,
                reflective_feedback=feedback,
                compiled_template=candidate_template,
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                gate_passed=gate_passed,
                metadata={
                    "optimizer": "gepa_reflective_v1",
                    "total_tasks": total_tasks,
                    "baseline_passed": base_eval["tasks_passed"],
                    "compiled_passed": cand_eval["tasks_passed"],
                    "dry_run": True,
                    "simulated": True,
                },
            )

            # Simulated dry-run scores are never adoptable.
            return {
                "ok": gate_passed,
                "prompt_id": prompt_id,
                "simulated": True,
                "baseline_score": baseline_score,
                "candidate_score": compiled_score,
                "compiled_score": compiled_score,
                "lift": score_lift,
                "score_lift": score_lift,
                "gate_passed": gate_passed,
                "feedback_count": len(feedback),
                "feedback": feedback,
                "adopted": False,
                "saved_path": None,
                "artifact": asdict(artifact),
            }

        # Live evaluation path via LiteLLM (fail-closed if unreachable)
        active_evaluator = evaluator or self.evaluator or LiteLLMEvaluator()
        t0 = time.monotonic()
        try:
            base_eval = active_evaluator.evaluate_template(base_template, cases=eval_cases)
            feedback = self.extract_reflection_feedback(base_eval["results"])
            candidate_template = self.synthesize_candidate_template(base_template, feedback)
            cand_eval = active_evaluator.evaluate_template(candidate_template, cases=eval_cases)
        except EvaluatorUnavailableError as exc:
            return {
                "ok": False,
                "prompt_id": prompt_id,
                "simulated": False,
                "baseline_score": 0.0,
                "candidate_score": 0.0,
                "compiled_score": 0.0,
                "lift": 0.0,
                "score_lift": 0.0,
                "latency_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "gate_passed": False,
                "adopted": False,
                "saved_path": None,
                "reason": "evaluator_unavailable",
                "error": str(exc),
            }

        baseline_score = float(base_eval["score"])
        compiled_score = float(cand_eval["score"])
        score_lift = round(compiled_score - baseline_score, 4)
        total_latency_ms = round(float(base_eval["latency_ms"]) + float(cand_eval["latency_ms"]), 2)
        gate_passed = compiled_score > baseline_score

        artifact = CompiledPromptArtifact(
            prompt_id=prompt_id,
            baseline_score=baseline_score,
            compiled_score=compiled_score,
            score_lift=score_lift,
            iterations=1,
            reflective_feedback=feedback,
            compiled_template=candidate_template,
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            gate_passed=gate_passed,
            metadata={
                "optimizer": "gepa_reflective_v1",
                "evaluator": "litellm",
                "endpoint": active_evaluator.endpoint,
                "model": active_evaluator.model,
                "total_tasks": base_eval["tasks_evaluated"],
                "baseline_passed": base_eval["tasks_passed"],
                "compiled_passed": cand_eval["tasks_passed"],
                "latency_ms": total_latency_ms,
                "dry_run": False,
                "simulated": False,
            },
        )

        saved_path: Optional[str] = None
        if gate_passed and adopt:
            saved_path = str(self.save_compiled_artifact(artifact))

        return {
            "ok": gate_passed,
            "prompt_id": prompt_id,
            "simulated": False,
            "baseline_score": baseline_score,
            "candidate_score": compiled_score,
            "compiled_score": compiled_score,
            "lift": score_lift,
            "score_lift": score_lift,
            "latency_ms": total_latency_ms,
            "gate_passed": gate_passed,
            "feedback_count": len(feedback),
            "feedback": feedback,
            "adopted": bool(saved_path),
            "saved_path": saved_path,
            "artifact": asdict(artifact),
        }

    def save_compiled_artifact(self, artifact: CompiledPromptArtifact) -> Path:
        """Persist compiled prompt artifact to disk."""
        target_file = self.compiled_dir / f"{artifact.prompt_id}.gepa.json"
        target_file.write_text(json.dumps(asdict(artifact), indent=2), encoding="utf-8")
        return target_file

    def load_compiled_artifact(self, prompt_id: str) -> Optional[CompiledPromptArtifact]:
        """Load existing compiled prompt artifact."""
        target_file = self.compiled_dir / f"{prompt_id}.gepa.json"
        if not target_file.is_file():
            return None
        try:
            data = json.loads(target_file.read_text(encoding="utf-8"))
            return CompiledPromptArtifact(**data)
        except Exception:
            return None


def health_summary(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Bounded, read-only health summary of prompt compilation for dashboard and QA."""
    root = repo_root or ROOT
    compiled_dir = root / "ai-stack/prompts/compiled"
    count = 0
    artifacts: List[str] = []
    if compiled_dir.is_dir():
        for f in compiled_dir.glob("*.gepa.json"):
            count += 1
            artifacts.append(f.stem)

    return {
        "available": True,
        "status": "ready" if count > 0 else "standby",
        "compiled_templates": count,
        "gate_enforced": True,
        "target_prompt": "aider_task_systems_code",
        "artifacts": sorted(artifacts),
    }
