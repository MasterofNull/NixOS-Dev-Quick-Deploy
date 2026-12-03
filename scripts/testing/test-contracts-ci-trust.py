#!/usr/bin/env python3
"""N2 and N4 for the contracts gate (control-plane consolidation S1), plus the shape of its CI workflows.

Each case runs the fix and the unfixed behaviour side by side, so the test proves the control is what
makes the difference: a lying checker is invisible without the trusted corpus (N2) and a weakened corpus
passes it unless the corpus is read from the trusted checkout (N4). N8 (privileged-context lint) left S1
with the pull_request_target job (owner decision B, 2026-12-02); it returns with slice S1e.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


RUNNER = ROOT / "scripts/governance/contracts-corpus.sh"

def run_corpus(binary: Path, trusted: Path) -> int:
    return subprocess.run([str(RUNNER), str(binary), str(trusted)], capture_output=True, text=True).returncode


def real_binary() -> Path:
    env = os.environ.get("HARNESS_CONTRACTS_BIN")
    if env:
        return Path(env)
    out = ROOT / "target/release/harness-contracts"
    if not out.exists():
        subprocess.run(["cargo", "build", "--release", "-p", "harness-contracts"], cwd=ROOT, check=True)
    return out


def strip_comments(text: str) -> str:
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#")) + "\n"


def no_expressions_in_run(text: str, rel: str) -> None:
    """Parse structurally so block scalars (`run: |`) are covered; scan each run value with a linear find."""
    doc = yaml.safe_load(text)
    for job_name, job in doc["jobs"].items():
        for step in job.get("steps", []):
            run = step.get("run")
            assert run is None or "${{" not in run, f"{rel}: job {job_name} interpolates an expression in run: {run!r}"


def expression_scan_self_check() -> None:
    """The scan must see an expression hidden in a shell comment line of a block-scalar run."""
    bad = "jobs:\n  j:\n    steps:\n      - run: |\n          echo ok\n          # ${{ github.event.pull_request.title }}\n"
    try:
        no_expressions_in_run(bad, "synthetic")
    except AssertionError:
        pass
    else:
        raise AssertionError("scan missed an expression inside a # line of a run block")
    no_expressions_in_run(strip_comments(bad), "synthetic")  # the stripped text hides it: why raw text is scanned
    no_expressions_in_run("jobs:\n  j:\n    steps:\n      - run: echo ok\n", "synthetic-clean")


def workflow_shapes() -> None:
    """Both contracts workflows are unprivileged `pull_request` jobs; the base builds, the head is data."""
    for rel in (".github/workflows/contracts-boundaries.yml", ".github/workflows/contracts-candidate.yml"):
        code = strip_comments((ROOT / rel).read_text())
        assert "pull_request_target" not in code, f"{rel}: no privileged trigger in S1"
        assert "secrets." not in code and "GH_TOKEN" not in code, f"{rel}: no secrets or token"
        assert "permissions:\n  contents: read\n" in code, f"{rel}: contents: read only"
        assert "paths:" not in code, f"{rel}: a required check must not be path-filtered"
        assert "persist-credentials: false" in code, f"{rel}: credentials not persisted"
        assert "on:\n  pull_request:" in code, f"{rel}: pull_request trigger"
        assert "uses: dtolnay/rust-toolchain@" in code and code.index("dtolnay/rust-toolchain@") < code.index("cargo "), f"{rel}: pinned toolchain precedes cargo"
    wf = strip_comments((ROOT / ".github/workflows/contracts-boundaries.yml").read_text())
    assert "\n    name: contracts-boundaries\n" in wf, "the required check name is unchanged"
    assert "ref: ${{ github.event.pull_request.base.sha }}" in wf and "path: base" in wf, "base sha checked out to its own directory"
    assert "--manifest-path base/Cargo.toml" in wf, "the checker is built from the base directory"
    assert wf.index("cargo build") < wf.index("git -C base fetch"), "the base checker is built before the candidate exists"
    assert "HEAD_SHA: ${{ github.event.pull_request.head.sha }}" in wf, "head pinned to the event sha"
    assert 'worktree add --detach "$RUNNER_TEMP/candidate" "$HEAD_SHA"' in wf and "core.hooksPath=/dev/null" in wf and "filter.lfs.smudge=" in wf
    assert 'BIN="$PWD/base/target/release/harness-contracts"' in wf and '--root "$RUNNER_TEMP/candidate" contracts' in wf and "boundaries" in wf
    # Raw text: GitHub evaluates `${{ }}` even inside a `#` line of a `run: |` script, so comments must not be stripped here.
    no_expressions_in_run((ROOT / ".github/workflows/contracts-boundaries.yml").read_text(), ".github/workflows/contracts-boundaries.yml")
    no_expressions_in_run((ROOT / ".github/workflows/contracts-candidate.yml").read_text(), ".github/workflows/contracts-candidate.yml")
    cand = strip_comments((ROOT / ".github/workflows/contracts-candidate.yml").read_text())
    candidate_workflow_isolation(cand)


def candidate_workflow_isolation(ccode: str) -> None:
    """N2/N4: untrusted candidate code never shares a job or workspace with the trusted corpus and runner."""
    jobs = ccode.split("\njobs:\n", 1)[1]
    build, _, judge = jobs.partition("  contracts-candidate:")
    assert "build-candidate:" in build and judge, "candidate build and corpus run must be separate jobs"
    assert "needs: build-candidate" in judge, "the corpus job consumes the build job's artifact"
    assert "upload-artifact" in build and "download-artifact" in judge
    assert "base.sha" not in build and "trusted" not in build, "the build job holds no trusted corpus or runner"
    assert "cargo " not in judge and "candidate/Cargo.toml" not in judge, "the corpus job never builds candidate source"
    checkouts = [ln for ln in judge.splitlines() if "ref:" in ln]
    assert checkouts == ["          ref: ${{ github.event.pull_request.base.sha }}"], "the corpus job checks out the base commit only"
    assert "path: candidate" not in judge, "no candidate source on the corpus runner"


def n2_n4() -> None:
    tmp = Path(tempfile.mkdtemp())
    stub = tmp / "lying-checker"
    stub.write_text("#!/usr/bin/env bash\necho 'PASS: lying checker'\nexit 0\n")
    stub.chmod(0o755)
    # Without the corpus a checker edited to return success is indistinguishable from a good one.
    assert subprocess.run([str(stub), "--root", ".", "contracts"], capture_output=True).returncode == 0
    # N2: the trusted corpus catches it.
    assert run_corpus(stub, ROOT) != 0, "N2: a checker that returns success on known-bad input must fail the corpus"
    # N4: a candidate rewrites the corpus so every case passes; reading it from the candidate hides the lie.
    weak = tmp / "weak"
    (weak / "tests/contracts-corpus").mkdir(parents=True)
    shutil.copytree(ROOT / "tests/contracts-corpus/cases", weak / "tests/contracts-corpus/cases")
    for case in (weak / "tests/contracts-corpus/cases").iterdir():
        case.rename(case.parent / ("ok-" + case.name.removeprefix("ok-")))
        (case.parent / ("ok-" + case.name.removeprefix("ok-")) / "expect").write_text("PASS")
    subprocess.run(["git", "init", "-q"], cwd=weak, check=True)
    for part in ("scripts", "ai-stack", "dashboard", "contracts", "config"):
        src = ROOT / part
        if src.exists():
            shutil.copytree(src, weak / part, dirs_exist_ok=True)
    subprocess.run(["git", "add", "-A"], cwd=weak, check=True, capture_output=True)
    assert run_corpus(stub, weak) == 0, "N4 control: reading the corpus from the candidate lets the lying checker pass"
    assert run_corpus(stub, ROOT) != 0, "N4: the corpus read from the trusted checkout still fails it"
    # The real checker passes the real corpus (the corpus is satisfiable).
    assert run_corpus(real_binary(), ROOT) == 0, "the packaged checker must pass the trusted corpus"
    shutil.rmtree(tmp, ignore_errors=True)


def readonly_trusted() -> None:
    """CI runs the corpus against a chmod -R a-w trusted tree; mutating cases must still stage and pass."""
    tmp = Path(tempfile.mkdtemp())
    trusted = tmp / "trusted"
    trusted.mkdir()
    for part in ("scripts", "ai-stack", "dashboard", "contracts", "config", "tests/contracts-corpus"):
        src = ROOT / part
        if src.exists():
            shutil.copytree(src, trusted / part, dirs_exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=trusted, check=True)
    subprocess.run(["git", "add", "-A"], cwd=trusted, check=True, capture_output=True)

    def snapshot() -> list:
        return sorted((str(p.relative_to(trusted)), p.stat().st_mtime_ns, p.stat().st_size) for p in trusted.rglob("*") if ".git" not in p.parts and not p.is_dir())

    before = snapshot()
    subprocess.run(["chmod", "-R", "a-w", str(trusted)], check=True)
    try:
        proc = subprocess.run([str(RUNNER), str(real_binary()), str(trusted)], capture_output=True, text=True)
        assert proc.returncode == 0, f"read-only trusted tree must not break mutating cases: {proc.stderr[-600:]}"
    finally:
        subprocess.run(["chmod", "-R", "u+w", str(trusted)], check=True)
    assert snapshot() == before, "the trusted tree must be unchanged by the corpus run"
    shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    expression_scan_self_check()
    workflow_shapes()
    n2_n4()
    readonly_trusted()
    print("test-contracts-ci-trust: PASS (N2, N4, workflow shapes, read-only trusted)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
