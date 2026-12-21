#!/usr/bin/env python3
"""Regression tests for ai-local-training-loop abstain-floor degradation."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest


script = Path(__file__).resolve().parents[1] / "ai" / "aq-local-training-loop"
loader = SourceFileLoader("aq_local_training_loop", str(script))
spec = spec_from_loader(loader.name, loader)
assert spec is not None
training_loop = module_from_spec(spec)
loader.exec_module(training_loop)


@pytest.mark.parametrize(
    ("abstained", "passing", "dry_run", "expected_reason"),
    [
        (11, 1, False, "infra_failure_ratio_exceeded"),
        (0, 12, False, None),
        (2, 10, False, None),
        (3, 9, False, None),
        (4, 8, False, "infra_failure_ratio_exceeded"),
        (11, 1, True, None),
        (12, 0, False, "no_scored_cases"),
    ],
)
def test_compute_eval_degraded(abstained, passing, dry_run, expected_reason):
    scores = [{"abstain": True}] * abstained + [{"pass": True}] * passing
    assert training_loop.compute_eval_degraded(scores, dry_run=dry_run) == (
        expected_reason is not None,
        expected_reason,
    )
