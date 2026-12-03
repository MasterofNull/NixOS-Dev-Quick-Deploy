#!/usr/bin/env python3
"""Static guard: harness-sdk-release.yml jobs that read secrets or mint OIDC tokens must run in the `release` environment.

The `release` GitHub Environment is protected (owner reviewer; deploy only from main and harness-sdk-v* tags). Without
`environment: release` a same-repo PR could edit the workflow and read NPM_TOKEN or mint an id-token.
"""
from __future__ import annotations

import copy
import json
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


def findings(doc: dict) -> list[str]:
    errs: list[str] = []
    jobs = doc.get("jobs") or {}
    top = {k: v for k, v in doc.items() if k != "jobs"}
    if "secrets." in json.dumps(top):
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
            "secrets." in json.dumps(job)
            or job.get("secrets") is not None
            or _has_id_token_write(job.get("permissions"))
        )
        required = sensitive or name in PUBLISH_JOBS
        if required and _env_name(job) != ENVIRONMENT:
            errs.append(f"job {name} needs environment: {ENVIRONMENT} (secrets or id-token: write, or a publish job)")
    return errs


def main() -> int:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    errs = findings(doc)

    bad = copy.deepcopy(doc)
    bad["jobs"]["publish-npm"].pop("environment", None)
    assert findings(bad), "removing environment from publish-npm must fail"

    bad = copy.deepcopy(doc)
    bad["jobs"]["validate"]["permissions"]["id-token"] = "write"
    assert findings(bad), "id-token: write on an unbound job must fail"

    bad = copy.deepcopy(doc)
    bad["jobs"]["validate"]["env"] = {"TOKEN": "${{ secrets.NPM_TOKEN }}"}
    assert findings(bad), "secrets.* on an unbound job must fail"

    if errs:
        for e in errs:
            print(f"test-release-workflow-environment: FAIL: {e}", file=sys.stderr)
        return 1
    print("test-release-workflow-environment: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
