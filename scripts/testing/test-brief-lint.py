#!/usr/bin/env python3
# Exercise local brief validation and the Codex wrapper's pre-dispatch path.
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LINT = [sys.executable, str(ROOT / "scripts/ai/lib/brief_lint.py")]
WRAPPER = str(ROOT / "scripts/ai/delegate-to-codex")
OWNED = "## Owned Paths\n- "


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        brief = root / "brief.md"
        brief.write_text("x" * 1000)
        for directory in (".agents/delegation/outputs", ".agents/plans/x"):
            (root / directory).mkdir(parents=True)
        delegation = root
        env = dict(os.environ, AQ_DELEGATION_DIR=str(delegation), AQ_DELEGATE_CWD=tmp,
                   AQ_BRIEF_LINT="1", AQ_BRIEF_MAX_CHARS="32000", AQ_ALLOW_VOLATILE_DIR="1")

        def run(argv: list[str], expected: int, prompt: str = "", **overrides: str) -> str:
            result = subprocess.run(argv, input=prompt, text=True, capture_output=True,
                                    env=env | overrides, check=False, timeout=10)
            assert result.returncode == expected, (argv[:4], result.returncode, result.stderr)
            return result.stderr

        review = "git fetch " + "x" * 44990
        for mode, prompt, status in [
            ("safe", "Run git merge origin/main", 2),
            ("safe", "Run git push and do not run tier0", 2),
            ("safe", "Do NOT run git merge\ndon't run git push", 0),
            ("safe", "never run git fetch\ndo not git pull", 0),
            ("safe", "Do not run git merge or git push.", 0),
            ("safe", "Never use `git fetch`, `git pull` and git push", 0),
            ("safe", "Do not edit X; git push", 2),
            ("safe", "Run git push.", 2),
            ("plan", review, 0),
            ("safe", "`" * 32001, 2),
            ("full-auto", " ", 2),
            ("plan", "", 2),
            ("safe", "   ", 2),
            ("safe", "## Owned Paths\n```md\n- `missing`\n```", 0),
            ("safe", "```\n## Owned Paths\n```\n- `missing`", 0),
            ("safe", "```foo```\n" + OWNED + "`missing`", 2),
            ("safe", "    ```\n    example\n    ```\n" + OWNED + "`missing`", 2),
            ("safe", "## Owned Paths\n```diff\n    ```\n- `missing`\n```", 0),
            ("safe", OWNED + "`brief.md` defines `thing`", 0),
            ("safe", OWNED + "`missing` described as NEW", 2),
            ("safe", OWNED + "`missing` (NEW)", 0),
            ("safe", OWNED + "`missing` NEW", 0),
            ("safe", OWNED + "`../escape` (NEW)", 2),
            ("safe", OWNED + "`/escape`", 2),
            ("safe", OWNED + "`.agents/plans/design` (NEW)", 2),
            ("safe", OWNED + "`.agents/`", 2),
            ("safe", OWNED + "`./`", 2),
            ("safe", OWNED + "`.`", 2),
            ("safe", OWNED + "``", 2),
            ("safe", OWNED + "`.agents/delegation/outputs/`", 0),
            ("safe", OWNED + "`.agents/plans/x/`", 2),
            ("safe", OWNED + "`**`", 2),
            ("safe", OWNED + "`.agents/**`", 2),
            ("safe", OWNED + "`.ag*`", 2),
            ("safe", OWNED + "`*`", 2),
            ("safe", OWNED + "`*.md`", 2),
            ("safe", OWNED + "`*/plans/**`", 2),
            ("safe", OWNED + "`scripts/**`", 0),
            ("safe", OWNED + "`scripts/ai/*.py`", 0),
            ("safe", "Do not run `git fetch origin` or `git push origin`.", 0),
            ("safe", "Run git -C . push origin main.", 2),
            ("safe", "Run git -C ./scripts push origin main.", 2),
            ("safe", "Run git -C ../repo push origin main", 2),
            ("safe", "Run git --git-dir=./x/.git push origin main", 2),
            ("safe", "Do not commit, merge, or run git push.", 0),
            ("safe", "Don't commit, merge, or run `git push`", 0),
            ("safe", "Do not commit. Run git push.", 2),
            ("safe", "Do not commit and run git push.", 2),
            ("safe", "Run git -c k=v --no-pager --git-dir=.git fetch", 2),
            ("safe", OWNED + "`.agents/[!p]*/**`", 0),
            ("safe", OWNED + "`.agents/[p]lans/**`", 2),
            ("safe", OWNED + "`brie[f].md`", 0),
            ("safe", OWNED + "`brief.m?`", 0),
            ("safe", OWNED + "`brie[x].md`", 2),
        ]:
            run([*LINT, "--mode", mode, "--repo-root", tmp], status, prompt)

        lint = [*LINT, "--mode", "safe", "--repo-root", tmp]
        for short, long, status in [
            ("git -c x=y push", "git " + "-c x=y " * 200 + "push", 2),
            ("git -c -c status", "git " + "-c " * 200 + "status", 0),
        ]:
            expected = run(lint, status, short)
            start = time.monotonic()
            assert run(lint, status, long) == expected
            elapsed = time.monotonic() - start
            assert elapsed < 0.5, (long[:40], elapsed)

        run([*LINT, "--mode", "safe", "--repo-root", tmp, "--prompt-file", str(brief)], 0)
        preview = [WRAPPER, "--print-prompt"]
        bad = [*preview, "--mode", "safe", "--prompt", "Run git merge origin/main"]
        assert "brief lint:" in run(bad, 2)
        assert not (delegation / "worktrees").exists()
        dispatch = [WRAPPER, "--mode", "safe", "--prompt", bad[-1]]
        assert "brief lint:" in run(dispatch, 2, CODEX_BIN="/bin/false")
        assert not (delegation / "worktrees").exists()
        run(bad, 0, AQ_BRIEF_LINT="0")
        run([*preview, "--role", "reviewer", "--prompt", review], 0)
        run([*preview, "--mode", "edit", "--prompt", "Run git pull"], 0)
        run([*preview, "--prompt", OWNED + "`scripts/ai/delegate-to-codex`"], 0)
        # Owned paths are checked against the worktree base commit, not the cwd checkout.
        run([*preview, "--prompt", OWNED + "`brief.md`"], 2)
        run([*preview, "--shared", "--prompt", OWNED + "`brief.md`"], 0)
        for profile, expected in [("auto", "lean"), ("full", "full")]:
            output = run([*preview, "--context-profile", profile, "--prompt-file", str(brief)], 0)
            assert f"profile={expected} " in output, output
    print("PASS brief lint CLI and Codex wrapper integration")


if __name__ == "__main__":
    main()
