#!/usr/bin/env python3
"""delegate-to-local: auto mode is classified before skill enrichment; degraded selector is logged.

Hermetic: the script is copied into a temp tree whose lib/ holds stubs (classifier, skill
selector, preflight, worktree helper, dispatcher). No network, no model calls.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "ai" / "delegate-to-local"

STUBS = {
    # Keyword classifier like the real one: "commit " switches to agent mode.
    "dispatch.py": '''
import os, sys
def classify_mode(prompt):
    return "agent" if "commit " in prompt else "direct"
if __name__ == "__main__":
    a = sys.argv
    open(os.environ["STUB_LOG"], "a").write("dispatch mode=" + a[a.index("--mode") + 1] + "\\n")
''',
    "local_skill_projection.py": '''
import os
from types import SimpleNamespace
def select_local_skills(task, repo_root=None):
    if os.environ.get("STUB_SKILL") == "degraded":
        return SimpleNamespace(status="degraded", prompt="", reason="selector-nonzero")
    return SimpleNamespace(status="selected", prompt="\\n\\nSKILL: always commit the work", reason=None)
''',
    "local_preflight.py": '''
import os, sys
a = sys.argv
open(os.environ["STUB_LOG"], "a").write("preflight mode=" + a[a.index("--mode") + 1] + "\\n")
''',
    "conn_retry.py": "import sys, subprocess\nsys.exit(subprocess.call(sys.argv[sys.argv.index(\"--\") + 1:]))\n",
    "worktree-isolation.sh": '''
wt_create() { echo "wt_create" >> "$STUB_LOG"; return 1; }
audit_event_start() { :; }
audit_event_end() { :; }
audit_save_session() { :; }
wt_handback() { return 0; }
wt_teardown() { return 0; }
wt_tag_registry() { return 0; }
''',
}


class TestSkillModeOrdering(unittest.TestCase):
    def _run(self, prompt: str, skill: str) -> tuple[str, str]:
        with tempfile.TemporaryDirectory(prefix="dtl-skill-mode-") as tmp:
            root = Path(tmp)
            ai = root / "scripts" / "ai"
            lib = ai / "lib"
            lib.mkdir(parents=True)
            shutil.copy2(SCRIPT, ai / "delegate-to-local")
            for name in ("delegation-dir.sh", "brief_caps.py", "task_registry.py"):
                src = SCRIPT.parent / "lib" / name
                if src.exists():
                    shutil.copy2(src, lib / name)
            for name, body in STUBS.items():
                (lib / name).write_text(body)
            log = root / "stub.log"
            env = dict(os.environ, STUB_LOG=str(log), STUB_SKILL=skill,
                       AQ_LOCAL_SKILLS="1", HOME=str(root), AQ_ALLOW_VOLATILE_DIR="1", AQ_LOCAL_POWER_GATE="0")
            proc = subprocess.run(
                [str(ai / "delegate-to-local"), "--prompt", prompt, "--wait", "--no-consult"],
                cwd=root, env=env, capture_output=True, text=True, timeout=60, check=False,
            )
            return (log.read_text() if log.exists() else ""), proc.stderr + proc.stdout

    def test_skill_text_does_not_switch_informational_task_to_agent(self) -> None:
        log, out = self._run("Explain QA", "selected")
        self.assertIn("Skill projection attached", out)
        self.assertNotIn("wt_create", log, out)
        self.assertIn("mode=direct", log, out)
        self.assertIn("preflight mode=direct", log, out)

    def test_degraded_selector_reason_is_logged(self) -> None:
        _, out = self._run("Explain QA", "degraded")
        self.assertIn("selector-nonzero", out)


if __name__ == "__main__":
    unittest.main()
