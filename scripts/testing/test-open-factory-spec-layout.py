#!/usr/bin/env python3
"""Check the AQ-OS factory layout and its declarative security constraints."""

import re
from pathlib import Path

import yaml

FACTORY = Path(__file__).resolve().parents[2] / "factory"


def read_mapping(path):
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(document, dict), path
    return document


def iter_stages(node):
    yield node
    for stage in node.get("stages", {}).values():
        yield from iter_stages(stage)


def test_factory_references():
    factory = read_mapping(FACTORY / "factory.yaml")
    for stage in iter_stages(factory["blueprint"]):
        assert (FACTORY / "workers" / stage["worker"] / "worker.md").is_file()
        prompt = stage.get("prompt")
        if isinstance(prompt, dict):
            assert (FACTORY / prompt["file"]).is_file()

    for defaults in ("workerDefaults", "scorerDefaults"):
        runner = factory[defaults]["runner"]
        read_mapping(FACTORY / "runners" / f"{runner}.yaml")
    for scorer in factory["x-aqos"]["scorers"]:
        assert (FACTORY / "scorers" / scorer / "scorer.md").is_file()


def test_review_is_independent_and_read_only():
    factory = read_mapping(FACTORY / "factory.yaml")
    stages = factory["blueprint"]["stages"]["work"]["stages"]
    reviewer = stages["review"]
    assert stages["implement"]["worker"] != reviewer["worker"]
    assert reviewer["x-aqos"]["toolPolicy"] == "read-only"
    assert reviewer["x-aqos"]["denyAuthorReview"] is True


def test_factory_contains_no_inline_credentials_or_remote_runner_urls():
    credential = re.compile(
        r"^\s*(?:password|token|api[_-]?key|secret(?:s)?|credential(?:s)?)"
        r"\s*:\s*(?!\[\]\s*$)\S",
        re.IGNORECASE | re.MULTILINE,
    )
    credential_signature = re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:ghp_|github_pat_|sk-)[\w-]{16,}"
    )
    for path in FACTORY.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            assert not credential.search(content), path
            assert not credential_signature.search(content), path
            assert "://" not in content, path

    runner = read_mapping(FACTORY / "runners" / "aqos-sandbox.yaml")
    assert runner["platform"]["linux"]["dockerImage"] == "aqos-sandbox:local"
    assert runner["x-aqos"]["pullImages"] is False
    assert runner["x-aqos"]["secretMounts"] == []
