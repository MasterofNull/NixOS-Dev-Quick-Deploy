#!/usr/bin/env python3
"""Exercise the standalone review mint CLI and PR body field updates."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest

CLI = Path(__file__).resolve().parents[1] / "ai" / "aq-review-mint"
HEAD = "a" * 40
FIELDS = {
    "Author-lane": "codex",
    "Reviewed-by": "claude",
    "Review-Disposition": "PASS",
    "Reviewed-head-sha": HEAD,
    "Reviewed-subject-sha256": "b" * 64,
}
UPSERT = runpy.run_path(str(CLI))["upsert_review_fields"]


class ReviewMintTests(unittest.TestCase):
    def cli(self, reviewer="claude", head=HEAD, *extra):
        return subprocess.run(
            [sys.executable, str(CLI), "--pr", "42", "--head", head,
             "--author-lane", "codex", "--reviewer-lane", reviewer,
             "--dry-run", "--json", *extra],
            text=True, capture_output=True, check=False,
        )

    def test_same_lane_rejected(self):
        result = self.cli(" CODEX ")
        self.assertEqual(result.returncode, 2)
        self.assertIn("reviewer lane must differ", result.stderr)

    def test_invalid_head_rejected(self):
        result = self.cli("claude", "A" * 40)
        self.assertEqual(result.returncode, 2)
        self.assertIn("40 lowercase hex", result.stderr)

    def test_dry_run_plan(self):
        result = self.cli("claude", HEAD, "--run-id", "existing-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        mint, publish, edit = json.loads(result.stdout)["plan"]
        self.assertEqual(mint, [
            "aq-review-receipt", "mint", "--run-id", "existing-run", "--pr", "42",
            "--head", HEAD, "--author-lane", "codex", "--base", "origin/main",
            "--out", "<receipt-file>",
        ])
        self.assertEqual(publish, ["aq-review-receipt", "publish", "<receipt-file>"])
        self.assertEqual(edit, [
            "gh", "pr", "edit", "42", "--repo", "<receipt-repo>", "--body-file", "-",
        ])

    def test_reviewer_command(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        command = json.loads(result.stdout)["reviewer_command"]
        self.assertEqual(Path(command[0]).name, "delegate-to-claude")
        self.assertIn("## Findings", command[-1])
        self.assertIn("Review-Disposition:", command[-1])
        self.assertIn(HEAD, command[-1])

    def test_upsert_fresh_body(self):
        body = "## What\n\nExplain the change.\n"
        expected = body + "\n" + "".join(f"{k}: {v}\n" for k, v in FIELDS.items())
        self.assertEqual(UPSERT(body, FIELDS), expected)

    def test_upsert_stale_body(self):
        body = (
            "### Review record\nAuthor-lane: local\nReviewed-by: gemini\n"
            "Review-Disposition: REQUEST_CHANGES\nReviewed-head-sha: stale\n"
            "Reviewed-subject-sha256: stale\nReviewed-by: duplicate\n\n## What\n"
        )
        expected = (
            "### Review record\n" + "".join(f"{k}: {v}\n" for k, v in FIELDS.items())
            + "\n## What\n"
        )
        self.assertEqual(UPSERT(body, FIELDS), expected)
        self.assertEqual(UPSERT(expected, FIELDS), expected)


if __name__ == "__main__":
    unittest.main()
