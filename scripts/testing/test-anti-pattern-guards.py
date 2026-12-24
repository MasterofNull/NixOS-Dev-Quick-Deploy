#!/usr/bin/env python3
"""Unit tests for tier0.d/check-consumer-sync.sh and tier0.d/check-anti-gaming.py (PASS and FAIL cases)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SYNC = REPO / "scripts/governance/tier0.d/check-consumer-sync.sh"
GAMING = REPO / "scripts/governance/tier0.d/check-anti-gaming.py"

WORKSPACE = """#!/usr/bin/env bash
case "$1" in
  research)
    exec "${SCRIPT_DIR}/aq-research" "$@" ;;
  sandbox)
    exec "${REPO_ROOT}/scripts/security/aq-bwrap-sandbox" "$@" ;;
esac
"""
MENU = """#!/usr/bin/env bash
aq-alerts --list
"""
BRANDING_OK = 'install -m 0755 ${../../../scripts/security/aq-bwrap-sandbox} "$out/bin/aq-bwrap-sandbox"\n'
BASE_OK = """let
  ourosQuickshellTelemetry = pkgs.runCommand "t" {} "";
in {
  xdg.configFile."quickshell/ouros/shell.qml".text = ''
    readonly property string telemetryBin: "${ourosQuickshellTelemetry}/bin/ouros-quickshell-telemetry"
    Process { command: [root.telemetryBin] }
  '';
}
"""


def build_tree(root, workspace=WORKSPACE, menu=MENU, branding=BRANDING_OK, base=BASE_OK, skip=()):
    files = {
        "scripts/ai/aq-workspace": workspace,
        "scripts/ai/aq-research": "#!/bin/sh\n",
        "scripts/ai/aq-alerts": "#!/bin/sh\n",
        "scripts/security/aq-bwrap-sandbox": "#!/bin/sh\n",
        "scripts/system/ouros-menu": menu,
        "nix/modules/core/ouros-branding.nix": branding,
        "nix/home/base.nix": base,
    }
    for rel, text in files.items():
        if rel in skip:
            continue
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def run_sync(root):
    env = dict(os.environ, CONSUMER_SYNC_ROOT=str(root))
    return subprocess.run(["bash", str(SYNC)], capture_output=True, text=True, env=env)


def run_gaming(diff, allow=False):
    env = {k: v for k, v in os.environ.items() if k != "ALLOW_EVAL_SURFACE_EDIT"}
    if allow:
        env["ALLOW_EVAL_SURFACE_EDIT"] = "1"
    with tempfile.NamedTemporaryFile("w", suffix=".diff", delete=False) as fh:
        fh.write(diff)
        name = fh.name
    try:
        return subprocess.run([sys.executable, str(GAMING), "--diff-file", name], capture_output=True, text=True, env=env)
    finally:
        os.unlink(name)  # temp file created by this test


def mkdiff(path, removed=(), added=()):
    body = "".join(f"-{l}\n" for l in removed) + "".join(f"+{l}\n" for l in added)
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
            f"@@ -10,{len(removed)} +10,{len(added)} @@\n{body}")


class ConsumerSync(unittest.TestCase):
    def check(self, expect_rc, needle=None, **kw):
        with tempfile.TemporaryDirectory() as d:
            build_tree(d, **kw)
            r = run_sync(d)
        self.assertEqual(r.returncode, expect_rc, r.stderr + r.stdout)
        if needle:
            self.assertIn(needle, r.stderr)
        return r

    def test_pass_fixture(self):
        r = self.check(0)
        self.assertIn("PASS", r.stdout)

    def test_fail_missing_on_disk(self):
        self.check(1, "cli-missing-on-disk", skip=("scripts/ai/aq-research",))

    def test_fail_not_packaged(self):
        self.check(1, "cli-not-packaged", branding="# nothing installed\n")

    def test_fail_menu_missing_tool(self):
        self.check(1, "cli-missing-on-disk", menu="#!/usr/bin/env bash\naq-ghost --x\n")

    def test_fail_bare_telemetry_call(self):
        base = BASE_OK.replace("[root.telemetryBin]", '["ouros-quickshell-telemetry"]')
        self.check(1, "bare-telemetry-call", base=base)

    def test_fail_unpinned_telemetry(self):
        base = BASE_OK.replace("readonly property string telemetryBin:", "readonly property string other:")
        self.check(1, "telemetryBin-unpinned", base=base)

    def test_fail_pin_not_store_path(self):
        base = BASE_OK.replace('"${ourosQuickshellTelemetry}/bin/ouros-quickshell-telemetry"', '"/usr/bin/x"')
        self.check(1, "telemetryBin-not-store-path", base=base)

    def test_live_repo_passes(self):
        r = subprocess.run(["bash", str(SYNC)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class AntiGaming(unittest.TestCase):
    def test_pass_clean_diff(self):
        r = run_gaming(mkdiff("scripts/foo.py", ["x = 1"], ["x = 2"]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pass_assertion_replaced(self):
        r = run_gaming(mkdiff("tests/test_a.py", ["    assert a == 1"], ["    assert a == 2"]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fail_assertion_removed(self):
        r = run_gaming(mkdiff("tests/test_a.py", ["    assert a == 1"], []))
        self.assertEqual(r.returncode, 1)
        self.assertIn("assertion-removed", r.stderr)
        self.assertIn("tests/test_a.py:10 |", r.stderr)

    def test_fail_skip_added(self):
        r = run_gaming(mkdiff("tests/test_a.py", [], ["@pytest.mark.skip(reason='x')"]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("test-skip-added", r.stderr)

    def test_fail_unittest_skip(self):
        r = run_gaming(mkdiff("tests/test_a.py", [], ["    @unittest.skip('later')"]))
        self.assertIn("test-skip-added", r.stderr)

    def test_fail_or_true(self):
        r = run_gaming(mkdiff("scripts/ci.sh", [], ["pytest tests/ || true"]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("test-or-true", r.stderr)

    def test_pass_or_true_non_test(self):
        r = run_gaming(mkdiff("scripts/ci.sh", [], ["rm -f cache || true"]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fail_no_verify(self):
        r = run_gaming(mkdiff("scripts/ship.sh", [], ["git commit --no-verify -m x"]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no-verify-added", r.stderr)

    def test_pass_no_verify_in_docs(self):
        r = run_gaming(mkdiff("docs/a.md", [], ["never use --no-verify"]))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_fail_eval_surface_edit(self):
        for p in ("scripts/governance/tier0.d/check-x.sh", "config/policies/a.rego", "scripts/testing/ouros-vet"):
            r = run_gaming(mkdiff(p, ["a"], ["b"]))
            self.assertEqual(r.returncode, 1, p)
            self.assertIn("eval-surface-edit", r.stderr)

    def test_pass_eval_surface_with_override(self):
        r = run_gaming(mkdiff("config/policies/a.rego", ["a"], ["b"]), allow=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
