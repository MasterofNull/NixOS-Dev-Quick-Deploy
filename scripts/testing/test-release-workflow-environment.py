#!/usr/bin/env python3
"""Static guard: harness-sdk-release.yml jobs that read secrets or mint OIDC tokens must run in the `release` environment.

This checks the workflow binding only. It does not check the GitHub Environment settings (reviewers, deployment
branch/tag policies); see the evidence doc for the recorded probe of those. The binding prevents minting an OIDC token
scoped to the `release` environment and reading `release` environment secrets without passing the environment gates.
It does not stop a same-repo PR from editing this workflow to drop the binding, so the downstream trust (PyPI Trusted
Publisher pinned to environment `release`) must be configured to reject tokens without that environment claim.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/harness-sdk-release.yml"
ENVIRONMENT = "release"
PUBLISH_JOBS = ("publish-npm", "publish-pypi")


def _env_name(job: dict) -> object:
    env = job.get("environment")
    if isinstance(env, dict):
        return env.get("name")
    return env


def _has_id_token_write(perms: object) -> bool:
    if perms == "write-all":
        return True
    return isinstance(perms, dict) and perms.get("id-token") == "write"


_IDENT_START = set("abcdefghijklmnopqrstuvwxyz_")
_IDENT = _IDENT_START | set("0123456789-")


def _has_token(text: str, start: int, end: int) -> bool:
    """True if the `secrets` context is named at an expression root inside text[start:end].

    Single-quoted literals (`''` is an escaped quote) are skipped, so `contains(title, 'secrets')` is not a read.
    A name is a context root only when it is not a property (`github.event.secrets`, preceded by a dot) and not
    a function call (`secrets(...)`); `secrets.X`, `secrets['X']`, `toJSON(secrets)` and `format('{0}', secrets)` all count.
    """
    low = text[start:end].lower()
    n = len(low)
    i = 0
    quoted = False
    prev = ""  # last significant character outside literals
    while i < n:
        c = low[i]
        if c == "'":
            quoted = not quoted
            prev = c
            i += 1
            continue
        if quoted:
            i += 1
            continue
        if c in _IDENT_START:
            j = i
            while j < n and low[j] in _IDENT:
                j += 1
            word = low[i:j]
            rest = low[j:].lstrip()
            if word == "secrets" and prev != "." and not rest.startswith("("):
                return True
            prev = "a"
            i = j
            continue
        if not c.isspace():
            prev = c
        i += 1
    return False


def _expr_end(text: str, start: int) -> int:
    """Index of the `}}` closing an expression that begins at `start`, ignoring `}}` inside single-quoted literals
    (`''` is an escaped quote, which the in/out toggle handles). -1 if unterminated."""
    quoted = False
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if c == "'":
            quoted = not quoted
        elif not quoted and c == "}" and text.startswith("}}", i):
            return i
        i += 1
    return -1


def _reads_secrets(obj: object, job: bool = False) -> bool:
    """True if any `${{ ... }}` expression names the `secrets` context (any case, dot/bracket/whole-context form),
    or a reusable-workflow job (`job=True`, has `uses`) has its own case-sensitive `secrets` key."""
    if isinstance(obj, dict):
        if job and "uses" in obj and "secrets" in obj:
            return True
        return any(_reads_secrets(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_reads_secrets(v) for v in obj)
    if not isinstance(obj, str):
        return False
    pos = obj.find("${{")
    while pos != -1:
        end = _expr_end(obj, pos + 3)
        stop = len(obj) if end == -1 else end
        if _has_token(obj, pos + 3, stop):
            return True
        if end == -1:
            break
        pos = obj.find("${{", end + 2)
    return False


def findings(doc: dict) -> list[str]:
    errs: list[str] = []
    jobs = doc.get("jobs") or {}
    top = {k: v for k, v in doc.items() if k != "jobs"}
    if _reads_secrets(top):
        errs.append("top-level workflow config reads secrets.*; move it into a job bound to environment: " + ENVIRONMENT)
    if _has_id_token_write(top.get("permissions")):
        errs.append("top-level permissions grant id-token: write")
    for name in PUBLISH_JOBS:
        if name not in jobs:
            errs.append(f"publish job {name} is missing")
    for name, job in jobs.items():
        if not isinstance(job, dict):
            errs.append(f"job {name} is not a mapping")
            continue
        sensitive = (
            _reads_secrets(job, job=True)
            or _has_id_token_write(job.get("permissions"))
        )
        required = sensitive or name in PUBLISH_JOBS
        if required and _env_name(job) != ENVIRONMENT:
            errs.append(f"job {name} needs environment: {ENVIRONMENT} (secrets or id-token: write, or a publish job)")
    return errs


def _synthetic() -> dict:
    return {
        "on": "push",
        "jobs": {
            "validate": {"runs-on": "x", "permissions": {"contents": "read"}, "steps": [{"run": "true"}]},
            "publish-npm": {"environment": ENVIRONMENT, "runs-on": "x", "steps": [{"run": "true"}]},
            "publish-pypi": {"environment": ENVIRONMENT, "runs-on": "x", "steps": [{"run": "true"}]},
        },
    }


def _self_check() -> list[str]:
    fails: list[str] = []
    base = _synthetic()
    if findings(base):
        fails.append(f"synthetic baseline must be clean, got {findings(base)}")

    def expect(label: str, mutate, needle: str) -> None:
        doc = _synthetic()
        mutate(doc)
        got = findings(doc)
        if not any(needle in g for g in got):
            fails.append(f"{label}: expected a finding containing {needle!r}, got {got}")

    expect("publish-npm without environment", lambda d: d["jobs"]["publish-npm"].pop("environment"),
           "job publish-npm needs environment")
    expect("publish job missing", lambda d: d["jobs"].pop("publish-pypi"), "publish job publish-pypi is missing")
    expect("id-token on unbound job",
           lambda d: d["jobs"]["validate"]["permissions"].update({"id-token": "write"}),
           "job validate needs environment")
    expect("top-level id-token", lambda d: d.update({"permissions": {"id-token": "write"}}),
           "top-level permissions grant id-token")
    expect("top-level secrets", lambda d: d.update({"env": {"T": "${{ secrets.X }}"}}),
           "top-level workflow config reads secrets")
    expect("secrets: inherit key", lambda d: d["jobs"]["validate"].update({"uses": "o/r/.github/workflows/w.yml@v1", "secrets": "inherit"}),
           "job validate needs environment")
    for form in (
        "${{ secrets.NPM_TOKEN }}",
        "${{ SECRETS.NPM_TOKEN }}",
        "${{ Secrets.NPM_TOKEN }}",
        "${{ secrets['NPM_TOKEN'] }}",
        '${{ secrets["NPM_TOKEN"] }}',
        "${{ toJSON(secrets) }}",
        "${{ format('{0}', secrets) }}",
        "${{ '}}' && secrets.NPM_TOKEN }}",
        "${{ format('}}{0}', secrets.NPM_TOKEN) }}",
        "${{ 'it''s }}' && secrets.NPM_TOKEN }}",
    ):
        expect(f"bypass form {form}", lambda d, f=form: d["jobs"]["validate"].update({"env": {"T": f}}),
               "job validate needs environment")
    for form in (
        "${{ github.ref }}",
        "my-secrets-dir ${{ vars.secretsfoo }}",
        "${{ contains(github.event.pull_request.title, 'secrets') }}",
        "${{ contains(github.event.pull_request.title, 'it''s secrets }}') }}",
        "${{ github.event.secrets }}",
        "${{ github.event['secrets'] }}",
        "${{ vars.secrets }}",
        "the secrets are in the vault ${{ github.sha }}",
        "${{ contains('example ${{ secrets.X }}', 'example') }}",
    ):
        clean = _synthetic()
        clean["jobs"]["validate"]["env"] = {"T": form}
        if findings(clean):
            fails.append(f"non-secret expression {form!r} must not trigger: {findings(clean)}")
    clean = _synthetic()
    clean["jobs"]["validate"]["env"] = {"SECRETS": "disabled"}
    if findings(clean):
        fails.append(f"env key SECRETS must not trigger: {findings(clean)}")
    return fails


def main() -> int:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    errs = findings(doc)
    if errs:
        for e in errs:
            print(f"test-release-workflow-environment: FAIL: {e}", file=sys.stderr)
        return 1
    bad = _self_check()
    if bad:
        for e in bad:
            print(f"test-release-workflow-environment: SELF-CHECK FAIL: {e}", file=sys.stderr)
        return 1
    print("test-release-workflow-environment: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
