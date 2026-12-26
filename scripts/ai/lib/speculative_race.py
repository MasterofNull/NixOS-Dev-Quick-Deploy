"""Speculative Best-of-N multi-model worktree racing engine.

Pure stdlib Python module backing `scripts/ai/aq-race`.
Creates isolated git worktrees per candidate, runs candidate edits (fixture
patches/commands in --dry-run mode, or delegate-to-* wrappers in live mode),
evaluates each candidate with an objective fail-closed verification rubric
(test pass/fail, Semgrep high findings, diff hygiene, wall time), writes a
structured race receipt JSON, and never auto-mutates `main`.
"""
from __future__ import annotations

import concurrent.futures
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_RACE_DIR = Path("/var/lib/ai-stack/races")
FALLBACK_RACE_DIR = Path(tempfile.gettempdir()) / "ai-stack-races"

LANE_WRAPPERS: dict[str, str] = {
    "claude": "delegate-to-claude",
    "gemini": "delegate-to-gemini",
    "codex": "delegate-to-codex",
    "local": "delegate-to-local",
    "local-qwen": "delegate-to-local",
    "qwen": "delegate-to-local",
}

_UNITTEST_RAN_RE = re.compile(r"Ran\s+(\d+)\s+tests?\s+in\s+")
_UNITTEST_FAIL_RE = re.compile(r"failures=(\d+)")
_UNITTEST_ERR_RE = re.compile(r"errors=(\d+)")
_PYTEST_PASSED_RE = re.compile(r"(\d+)\s+passed\b")
_PYTEST_FAILED_RE = re.compile(r"(\d+)\s+failed\b")
_PYTEST_ERROR_RE = re.compile(r"(\d+)\s+errors?\b")
_EXPLICIT_COUNTS_RE = re.compile(r"TESTS_PASSED=(\d+)\s+TESTS_TOTAL=(\d+)")
_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")


@dataclass(frozen=True)
class CandidateSpec:
    """Specification for one speculative race candidate."""

    lane: str
    model: str = ""
    command_or_patch: str = ""


@dataclass(frozen=True)
class CandidateScore:
    """Deterministic, fail-closed objective score for a candidate."""

    eligible: bool
    score: float
    disqualification_reasons: tuple[str, ...]
    tests_passed: int
    tests_total: int
    semgrep_high: int
    diff_lines: int
    duration_s: float
    diff_penalty: float
    time_penalty: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligible": self.eligible,
            "score": self.score,
            "disqualification_reasons": list(self.disqualification_reasons),
            "tests_passed": self.tests_passed,
            "tests_total": self.tests_total,
            "semgrep_high": self.semgrep_high,
            "diff_lines": self.diff_lines,
            "duration_s": round(self.duration_s, 4),
            "diff_penalty": self.diff_penalty,
            "time_penalty": self.time_penalty,
        }


@dataclass(frozen=True)
class CandidateResult:
    """Full execution and verification record for one candidate."""

    candidate_id: str
    lane: str
    model: str
    worktree_path: str
    worktree_preserved: bool
    apply_ok: bool
    apply_error: str
    verify_exit_code: int
    verify_stdout_tail: str
    verify_stderr_tail: str
    diff_files: int
    diff_added: int
    diff_deleted: int
    diff_lines: int
    semgrep_checked: bool
    semgrep_high: int
    duration_s: float
    score: CandidateScore
    rank: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "candidate_id": self.candidate_id,
            "lane": self.lane,
            "model": self.model,
            "worktree_path": self.worktree_path,
            "worktree_preserved": self.worktree_preserved,
            "apply_ok": self.apply_ok,
            "apply_error": self.apply_error,
            "verify_exit_code": self.verify_exit_code,
            "verify_stdout_tail": self.verify_stdout_tail,
            "verify_stderr_tail": self.verify_stderr_tail,
            "diff_stats": {
                "files": self.diff_files,
                "added": self.diff_added,
                "deleted": self.diff_deleted,
                "total_lines": self.diff_lines,
            },
            "semgrep_checked": self.semgrep_checked,
            "semgrep_high": self.semgrep_high,
            "duration_s": round(self.duration_s, 4),
            "score": self.score.to_dict(),
        }


@dataclass(frozen=True)
class RaceReceipt:
    """Structured receipt written for every speculative race."""

    schema_version: int
    race_id: str
    created_at: str
    mode: str
    task: str
    verify_cmd: str
    repo_root: str
    base_ref: str
    winner: dict[str, Any] | None
    candidates: tuple[CandidateResult, ...]
    receipt_path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "race_id": self.race_id,
            "created_at": self.created_at,
            "mode": self.mode,
            "task": self.task,
            "verify_cmd": self.verify_cmd,
            "repo_root": self.repo_root,
            "base_ref": self.base_ref,
            "winner": self.winner,
            "candidates": [c.to_dict() for c in self.candidates],
            "receipt_path": self.receipt_path,
        }


def score_candidate(
    tests_passed: int,
    tests_total: int,
    semgrep_high: int,
    diff_lines: int,
    duration_s: float,
) -> CandidateScore:
    """Compute deterministic, fail-closed candidate score.

    Any failing test (`tests_total <= 0` or `tests_passed < tests_total`) or
    any high-severity Semgrep finding (`semgrep_high > 0`) disqualifies the
    candidate from winning (`eligible=False, score=0.0`).
    """
    reasons: list[str] = []
    if tests_total <= 0:
        reasons.append("no_tests_verified")
    if tests_passed < 0 or (tests_total > 0 and tests_passed > tests_total):
        reasons.append("invalid_test_counts")
    elif tests_total > 0 and tests_passed < tests_total:
        reasons.append("tests_failed")

    if semgrep_high < 0:
        reasons.append("invalid_semgrep_count")
    elif semgrep_high > 0:
        reasons.append("semgrep_high_findings")

    clean_diff = max(0, int(diff_lines))
    clean_duration = max(0.0, float(duration_s))

    if reasons:
        return CandidateScore(
            eligible=False,
            score=0.0,
            disqualification_reasons=tuple(reasons),
            tests_passed=int(tests_passed),
            tests_total=int(tests_total),
            semgrep_high=int(semgrep_high),
            diff_lines=clean_diff,
            duration_s=clean_duration,
            diff_penalty=0.0,
            time_penalty=0.0,
        )

    diff_penalty = round(min(40.0, clean_diff * 0.15), 4)
    time_penalty = round(min(15.0, clean_duration * 0.05), 4)
    final_score = round(max(1.0, 100.0 - diff_penalty - time_penalty), 4)

    return CandidateScore(
        eligible=True,
        score=final_score,
        disqualification_reasons=(),
        tests_passed=int(tests_passed),
        tests_total=int(tests_total),
        semgrep_high=int(semgrep_high),
        diff_lines=clean_diff,
        duration_s=clean_duration,
        diff_penalty=diff_penalty,
        time_penalty=time_penalty,
    )


def resolve_race_dir(override: str | Path | None = None) -> Path:
    """Resolve writable race receipt directory with `/tmp/ai-stack-races` fallback."""
    candidates: list[Path] = []
    if override is not None and str(override).strip():
        candidates.append(Path(override).expanduser())
    env_dir = os.environ.get("AQ_RACE_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser())
    candidates.append(DEFAULT_RACE_DIR)
    candidates.append(FALLBACK_RACE_DIR)

    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            if os.access(candidate, os.W_OK):
                return candidate
        except OSError:
            continue

    FALLBACK_RACE_DIR.mkdir(parents=True, exist_ok=True)
    return FALLBACK_RACE_DIR


def parse_test_counts(output: str, exit_code: int) -> tuple[int, int]:
    """Extract `(tests_passed, tests_total)` from verification output, fail-closed."""
    explicit = _EXPLICIT_COUNTS_RE.search(output)
    if explicit:
        passed = int(explicit.group(1))
        total = int(explicit.group(2))
        if exit_code != 0 and passed >= total:
            passed = max(0, total - 1)
        return passed, total

    pytest_passed = _PYTEST_PASSED_RE.search(output)
    pytest_failed = _PYTEST_FAILED_RE.search(output)
    pytest_error = _PYTEST_ERROR_RE.search(output)
    if pytest_passed or pytest_failed or pytest_error:
        passed = int(pytest_passed.group(1)) if pytest_passed else 0
        failed = int(pytest_failed.group(1)) if pytest_failed else 0
        errors = int(pytest_error.group(1)) if pytest_error else 0
        total = passed + failed + errors
        if exit_code != 0 and passed >= total:
            total = max(total, 1)
            passed = max(0, total - 1)
        return passed, total

    unittest_ran = _UNITTEST_RAN_RE.search(output)
    if unittest_ran:
        total = int(unittest_ran.group(1))
        fail_m = _UNITTEST_FAIL_RE.search(output)
        err_m = _UNITTEST_ERR_RE.search(output)
        failed = (int(fail_m.group(1)) if fail_m else 0) + (int(err_m.group(1)) if err_m else 0)
        if exit_code == 0 and failed == 0:
            return total, total
        failed = max(failed, 1) if exit_code != 0 else failed
        return max(0, total - failed), total

    if exit_code == 0:
        return 1, 1
    return 0, 1


def _run_git(repo: Path, args: list[str], timeout_s: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )


def _resolve_repo_root(repo_root: str | Path | None) -> Path:
    if repo_root is not None and str(repo_root).strip():
        return Path(repo_root).expanduser().resolve()
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    proc = _run_git(Path.cwd(), ["rev-parse", "--show-toplevel"])
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return Path.cwd().resolve()


def _is_git_repo(path: Path) -> bool:
    proc = _run_git(path, ["rev-parse", "--is-inside-work-tree"])
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def _head_sha(repo: Path) -> str:
    proc = _run_git(repo, ["rev-parse", "HEAD"])
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return "HEAD"


def measure_diff_stats(worktree: Path, base_ref: str = "HEAD") -> tuple[int, int, int, int]:
    """Return `(files_changed, added_lines, deleted_lines, total_diff_lines)`."""
    if not _is_git_repo(worktree):
        return 0, 0, 0, 0

    files: set[str] = set()
    added = 0
    deleted = 0

    numstat = _run_git(worktree, ["diff", "--numstat", base_ref])
    if numstat.returncode == 0:
        for line in numstat.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            add_s, del_s, rel = parts[0], parts[1], parts[2]
            files.add(rel)
            if add_s.isdigit():
                added += int(add_s)
            if del_s.isdigit():
                deleted += int(del_s)

    untracked = _run_git(worktree, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode == 0:
        for raw_rel in untracked.stdout.splitlines():
            rel = raw_rel.strip()
            if not rel:
                continue
            files.add(rel)
            fpath = worktree / rel
            if fpath.is_file():
                with contextlib.suppress(OSError):
                    added += len(fpath.read_text(encoding="utf-8", errors="replace").splitlines())

    return len(files), added, deleted, added + deleted


def run_semgrep_high_check(
    worktree: Path, timeout_s: int = 60, base_ref: str = "HEAD"
) -> tuple[bool, int, str]:
    """Run Semgrep ERROR/HIGH scan on changed files when requested and installed."""
    semgrep_bin = shutil.which("semgrep")
    if not semgrep_bin:
        return True, 1, "semgrep_not_installed"

    changed_paths: list[str] = []
    if _is_git_repo(worktree):
        diff_names = _run_git(worktree, ["diff", "--name-only", base_ref])
        if diff_names.returncode == 0:
            changed_paths.extend(p.strip() for p in diff_names.stdout.splitlines() if p.strip())
        untracked = _run_git(worktree, ["ls-files", "--others", "--exclude-standard"])
        if untracked.returncode == 0:
            changed_paths.extend(p.strip() for p in untracked.stdout.splitlines() if p.strip())

    existing = [p for p in dict.fromkeys(changed_paths) if (worktree / p).is_file()]
    if not existing:
        return True, 0, ""

    try:
        proc = subprocess.run(
            [semgrep_bin, "--config", "auto", "--severity", "ERROR", "--json", "--quiet", *existing],
            cwd=str(worktree),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except Exception as exc:
        return True, 1, f"{type(exc).__name__}: {exc}"[:400]

    if proc.returncode != 0:
        return True, 1, (proc.stderr or f"semgrep_exit_{proc.returncode}")[:400]
    raw_stdout = (proc.stdout or "").strip()
    if not raw_stdout:
        return True, 1, (proc.stderr or "semgrep_empty_output")[:400]
    try:
        payload = json.loads(raw_stdout)
    except ValueError:
        return True, 1, (proc.stderr or "semgrep_parse_error")[:400]

    results = payload.get("results")
    if not isinstance(results, list):
        return True, 1, (proc.stderr or "semgrep_invalid_results")[:400]
    return True, len(results), ""


def _apply_dry_run_fixture(worktree: Path, command_or_patch: str, timeout_s: int) -> tuple[bool, str]:
    spec = command_or_patch.strip()
    if not spec:
        return True, ""

    # 1. Existing patch/diff file on disk
    maybe_path = Path(spec).expanduser()
    if maybe_path.is_file() and maybe_path.suffix in {".patch", ".diff"}:
        proc = _run_git(worktree, ["apply", "--whitespace=nowarn", str(maybe_path)], timeout_s=timeout_s)
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout or "git apply failed").strip()[:400]
        return True, ""

    # 2. Inline unified diff
    if spec.startswith("diff --git ") or (spec.startswith("--- ") and "\n+++ " in spec):
        proc = subprocess.run(
            ["git", "-C", str(worktree), "apply", "--whitespace=nowarn", "-"],
            input=spec,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout or "git apply inline failed").strip()[:400]
        return True, ""

    # 3. Executable fixture script or command evaluated inside the isolated worktree
    proc = subprocess.run(
        ["bash", "-c", spec],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"fixture command exited {proc.returncode}").strip()
        return False, err[:400]
    return True, ""


def _invoke_live_lane(
    repo_root: Path,
    worktree: Path,
    candidate: CandidateSpec,
    task: str,
    timeout_s: int,
) -> tuple[bool, str]:
    if candidate.command_or_patch.strip():
        return _apply_dry_run_fixture(worktree, candidate.command_or_patch, timeout_s)

    wrapper_name = LANE_WRAPPERS.get(candidate.lane.strip().lower())
    if not wrapper_name:
        return False, f"unsupported_lane:{candidate.lane}"

    # Resolve wrapper strictly inside the isolated worktree so wrappers deriving
    # REPO_ROOT from BASH_SOURCE stay scoped to the candidate worktree (never main).
    wrapper_path = worktree / "scripts" / "ai" / wrapper_name
    if not wrapper_path.is_file():
        return False, f"missing_worktree_wrapper:{wrapper_path}"

    cmd: list[str] = [str(wrapper_path), "--prompt", task, "--role", "implement", "--wait"]
    if wrapper_name == "delegate-to-gemini":
        cmd.extend(["--mode", "yolo"])
        if candidate.model:
            cmd.extend(["--model", candidate.model])
    elif wrapper_name == "delegate-to-local":
        cmd.extend(["--mode", "agent", "--no-worktree"])
    elif wrapper_name == "delegate-to-claude" and candidate.model:
        cmd.extend(["--model-tier", candidate.model])

    env = os.environ.copy()
    env["REPO_ROOT"] = str(worktree)
    proc = subprocess.run(
        cmd,
        cwd=str(worktree),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"{wrapper_name} exited {proc.returncode}").strip()
        return False, err[:400]
    return True, ""


def _create_isolated_worktree(repo_root: Path, base_dir: Path, slug: str, base_ref: str) -> Path:
    wt_path = base_dir / slug
    if _is_git_repo(repo_root):
        proc = _run_git(repo_root, ["worktree", "add", "--detach", str(wt_path), base_ref])
        if proc.returncode != 0:
            raise RuntimeError(
                f"git worktree add failed for {slug}: {(proc.stderr or proc.stdout).strip()}"
            )
        return wt_path

    wt_path.mkdir(parents=True, exist_ok=True)
    return wt_path


def _remove_isolated_worktree(repo_root: Path, wt_path: Path) -> None:
    if _is_git_repo(repo_root) and wt_path.exists():
        _run_git(repo_root, ["worktree", "remove", "--force", str(wt_path)])
    if wt_path.exists():
        shutil.rmtree(wt_path, ignore_errors=True)


def rank_results(results: list[CandidateResult]) -> list[CandidateResult]:
    """Deterministically rank candidate results (eligible + highest score first)."""
    ordered = sorted(
        results,
        key=lambda r: (
            0 if r.score.eligible else 1,
            -r.score.score,
            r.diff_lines,
            r.duration_s,
            r.lane,
            r.model,
            r.candidate_id,
        ),
    )
    return [replace(item, rank=idx) for idx, item in enumerate(ordered, start=1)]


def _evaluate_candidate(
    *,
    index: int,
    candidate: CandidateSpec,
    repo_root: Path,
    worktree_base: Path,
    base_ref: str,
    task: str,
    verify_cmd: str,
    dry_run: bool,
    enable_semgrep: bool,
    timeout_s: int,
) -> CandidateResult:
    safe_lane = _SAFE_SLUG_RE.sub("-", candidate.lane.strip().lower()).strip("-") or "lane"
    candidate_id = f"c{index:02d}-{safe_lane}"
    started = time.monotonic()

    try:
        wt_path = _create_isolated_worktree(repo_root, worktree_base, candidate_id, base_ref)
    except Exception as exc:
        elapsed = time.monotonic() - started
        err = f"{type(exc).__name__}: {exc}"[:400]
        sc = score_candidate(0, 1, 0, 0, elapsed)
        return CandidateResult(
            candidate_id=candidate_id,
            lane=candidate.lane,
            model=candidate.model,
            worktree_path=str(worktree_base / candidate_id),
            worktree_preserved=False,
            apply_ok=False,
            apply_error=err,
            verify_exit_code=1,
            verify_stdout_tail="",
            verify_stderr_tail=err,
            diff_files=0,
            diff_added=0,
            diff_deleted=0,
            diff_lines=0,
            semgrep_checked=False,
            semgrep_high=0,
            duration_s=elapsed,
            score=sc,
        )

    try:
        if dry_run:
            apply_ok, apply_error = _apply_dry_run_fixture(wt_path, candidate.command_or_patch, timeout_s)
        else:
            apply_ok, apply_error = _invoke_live_lane(repo_root, wt_path, candidate, task, timeout_s)
    except Exception as exc:
        apply_ok, apply_error = False, f"{type(exc).__name__}: {exc}"[:400]

    if not apply_ok:
        elapsed = time.monotonic() - started
        files, added, deleted, total_diff = measure_diff_stats(wt_path, base_ref)
        sc = score_candidate(0, 1, 0, total_diff, elapsed)
        return CandidateResult(
            candidate_id=candidate_id,
            lane=candidate.lane,
            model=candidate.model,
            worktree_path=str(wt_path),
            worktree_preserved=False,
            apply_ok=False,
            apply_error=apply_error,
            verify_exit_code=1,
            verify_stdout_tail="",
            verify_stderr_tail=apply_error,
            diff_files=files,
            diff_added=added,
            diff_deleted=deleted,
            diff_lines=total_diff,
            semgrep_checked=False,
            semgrep_high=0,
            duration_s=elapsed,
            score=sc,
        )

    try:
        verify_proc = subprocess.run(
            ["bash", "-c", verify_cmd],
            cwd=str(wt_path),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        verify_rc = verify_proc.returncode
        verify_stdout = verify_proc.stdout
        verify_stderr = verify_proc.stderr
    except Exception as exc:
        verify_rc = 124 if isinstance(exc, subprocess.TimeoutExpired) else 1
        verify_stdout = ""
        verify_stderr = f"{type(exc).__name__}: {exc}"[:400]

    combined_out = f"{verify_stdout}\n{verify_stderr}"
    tests_passed, tests_total = parse_test_counts(combined_out, verify_rc)

    semgrep_checked = False
    semgrep_high = 0
    if enable_semgrep:
        try:
            semgrep_checked, semgrep_high, _ = run_semgrep_high_check(
                wt_path, timeout_s=min(timeout_s, 90), base_ref=base_ref
            )
        except Exception:
            semgrep_checked, semgrep_high = True, 1

    try:
        files, added, deleted, total_diff = measure_diff_stats(wt_path, base_ref)
    except Exception:
        files, added, deleted, total_diff = 0, 0, 0, 0
    elapsed = time.monotonic() - started
    sc = score_candidate(tests_passed, tests_total, semgrep_high, total_diff, elapsed)

    return CandidateResult(
        candidate_id=candidate_id,
        lane=candidate.lane,
        model=candidate.model,
        worktree_path=str(wt_path),
        worktree_preserved=False,
        apply_ok=True,
        apply_error="",
        verify_exit_code=verify_rc,
        verify_stdout_tail=verify_stdout[-800:],
        verify_stderr_tail=verify_stderr[-800:],
        diff_files=files,
        diff_added=added,
        diff_deleted=deleted,
        diff_lines=total_diff,
        semgrep_checked=semgrep_checked,
        semgrep_high=semgrep_high,
        duration_s=elapsed,
        score=sc,
    )


def run_race(
    *,
    task: str,
    candidates: list[CandidateSpec],
    verify_cmd: str,
    repo_root: str | Path | None = None,
    dry_run: bool = False,
    race_dir: str | Path | None = None,
    enable_semgrep: bool = False,
    timeout_s: int = 300,
    max_workers: int | None = None,
    keep_all_worktrees: bool = False,
    keep_winner_in_dry_run: bool = False,
) -> RaceReceipt:
    """Execute a speculative Best-of-N race across isolated worktrees."""
    if not candidates:
        raise ValueError("at least one candidate is required")
    if not verify_cmd.strip():
        raise ValueError("verify_cmd must be non-empty")

    resolved_repo = _resolve_repo_root(repo_root)
    base_ref = _head_sha(resolved_repo) if _is_git_repo(resolved_repo) else "none"
    now = datetime.now(UTC)
    ts_slug = now.strftime("%Y%m%dT%H%M%S%fZ")
    race_id = f"race-{ts_slug}"
    created_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    worktree_base = Path(tempfile.mkdtemp(prefix=f"aq-race-{ts_slug}-"))
    workers = max(1, min(max_workers or len(candidates), len(candidates)))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {
            pool.submit(
                _evaluate_candidate,
                index=idx,
                candidate=spec,
                repo_root=resolved_repo,
                worktree_base=worktree_base,
                base_ref=base_ref,
                task=task,
                verify_cmd=verify_cmd,
                dry_run=dry_run,
                enable_semgrep=enable_semgrep,
                timeout_s=timeout_s,
            ): idx
            for idx, spec in enumerate(candidates, start=1)
        }
        raw_results = [fut.result() for fut in concurrent.futures.as_completed(future_map)]

    ranked = rank_results(raw_results)
    winner_id = ranked[0].candidate_id if ranked and ranked[0].score.eligible else None

    final_candidates: list[CandidateResult] = []
    any_preserved = False
    for item in ranked:
        preserve = keep_all_worktrees or (
            item.candidate_id == winner_id and (not dry_run or keep_winner_in_dry_run)
        )
        if preserve:
            any_preserved = True
            final_candidates.append(replace(item, worktree_preserved=True))
        else:
            _remove_isolated_worktree(resolved_repo, Path(item.worktree_path))
            final_candidates.append(replace(item, worktree_preserved=False))

    if not any_preserved:
        shutil.rmtree(worktree_base, ignore_errors=True)
    if _is_git_repo(resolved_repo):
        _run_git(resolved_repo, ["worktree", "prune"])

    winner_dict = final_candidates[0].to_dict() if winner_id is not None else None

    out_dir = resolve_race_dir(race_dir)
    receipt_path = out_dir / f"{race_id}.json"

    receipt = RaceReceipt(
        schema_version=1,
        race_id=race_id,
        created_at=created_at,
        mode="dry-run" if dry_run else "live",
        task=task,
        verify_cmd=verify_cmd,
        repo_root=str(resolved_repo),
        base_ref=base_ref,
        winner=winner_dict,
        candidates=tuple(final_candidates),
        receipt_path=str(receipt_path),
    )

    tmp_receipt = out_dir / f".{race_id}.json.tmp"
    tmp_receipt.write_text(json.dumps(receipt.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_receipt.replace(receipt_path)
    return receipt


def list_races(race_dir: str | Path | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """List recent race receipts sorted newest-first."""
    out_dir = resolve_race_dir(race_dir)
    files = sorted(out_dir.glob("race-*.json"), key=lambda p: p.name, reverse=True)
    items: list[dict[str, Any]] = []
    for path in files[: max(0, limit)]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        winner = payload.get("winner")
        items.append(
            {
                "race_id": payload.get("race_id", path.stem),
                "created_at": payload.get("created_at", ""),
                "mode": payload.get("mode", ""),
                "task": payload.get("task", ""),
                "candidate_count": len(payload.get("candidates", []))
                if isinstance(payload.get("candidates"), list)
                else 0,
                "winner_lane": winner.get("lane") if isinstance(winner, dict) else None,
                "winner_score": winner.get("score", {}).get("score") if isinstance(winner, dict) else None,
                "receipt_path": str(path),
            }
        )
    return items
