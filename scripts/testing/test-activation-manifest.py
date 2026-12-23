#!/usr/bin/env python3
"""Tests for scripts/governance/check-activation-manifest.py using temp repos."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts/governance/check-activation-manifest.py"
sys.path.insert(0, str(ROOT / "scripts/governance/lib"))
from clean_git_env import clean_git_env  # noqa: E402

OPTIONS_NIX = "{ options.services.aiFoo = { enable = lib.mkEnableOption \"foo\"; }; }\n"
MODULE_NIX = "{ config = { services.aiFoo.enable = true; }; }\n"


def sh(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env=clean_git_env())


def entry(**kw):
    e = {"feature": "foo", "entrypoint": "scripts/ai/aq-foo", "live_caller": "scripts/ai/caller.sh",
         "enable": None, "health_signal": "scripts/ai/health.py:foo_health", "deferral": None,
         "consumers": [{"path": "scripts/ai/caller.sh", "kind": "caller"}]}
    e.update(kw)
    return e


class Case(unittest.TestCase):
    def make_repo(self, features, files=None, new_files=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        base_files = {
            "scripts/ai/aq-foo": "#!/bin/sh\n",
            "scripts/ai/caller.sh": "aq-foo run\n",
            "scripts/ai/health.py": "def foo_health(): pass\n",
            "nix/modules/core/options.nix": OPTIONS_NIX,
            "nix/profiles/p.nix": "{ }\n",
            "config/activation-manifest.json": json.dumps({"schema_version": 1, "features": features}),
        }
        base_files.update(files or {})
        for rel, text in base_files.items():
            p = tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        sh(tmp, "init", "-q", "-b", "main")
        sh(tmp, "config", "user.email", "t@example.invalid")
        sh(tmp, "config", "user.name", "t")
        sh(tmp, "add", "-A")
        sh(tmp, "commit", "-q", "-m", "base")
        for rel, text in (new_files or {}).items():
            p = tmp / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
            sh(tmp, "add", rel)
        return tmp

    def run_check(self, repo, *extra):
        r = subprocess.run([sys.executable, str(CHECKER), "--repo-root", str(repo), *extra],
                           capture_output=True, text=True, env=clean_git_env())
        return r.returncode, r.stdout

    def test_fully_wired_passes(self):
        repo = self.make_repo([entry(enable="services.aiFoo.enable")],
                              files={"nix/profiles/p.nix": MODULE_NIX})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_new_aq_script_without_entry_fails(self):
        repo = self.make_repo([entry()], new_files={"scripts/ai/aq-bar": "#!/bin/sh\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("scripts/ai/aq-bar", out)

    def test_new_systemd_unit_without_entry_fails(self):
        repo = self.make_repo([entry()], new_files={
            "nix/modules/other.nix": "{ systemd.services.aq-baz = { }; }\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("aq-baz", out)

    def test_vm_test_fixture_unit_is_not_an_entrypoint(self):
        repo = self.make_repo([entry()], new_files={
            "nix/tests/smoke.nix": "{ systemd.services.aq-vmonly = { }; }\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("aq-vmonly", out)

    def test_merge_ignores_entrypoints_from_incoming_side(self):
        repo = self.make_repo([entry()])
        sh(repo, "checkout", "-q", "-b", "other")
        (repo / "scripts/ai/aq-theirs").write_text("#!/bin/sh\n")
        sh(repo, "add", "-A")
        sh(repo, "commit", "-q", "-m", "theirs")
        sh(repo, "checkout", "-q", "main")
        (repo / "scripts/ai/aq-ours").write_text("#!/bin/sh\n")
        sh(repo, "add", "-A")
        sh(repo, "commit", "-q", "-m", "ours")
        sh(repo, "merge", "-q", "--no-commit", "--no-ff", "other")
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("scripts/ai/aq-ours", out)
        self.assertNotIn("aq-theirs", out)

    def test_live_caller_not_referencing_fails(self):
        repo = self.make_repo([entry()], files={"scripts/ai/caller.sh": "nothing here\n"})
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 1, out)
        self.assertIn("does not reference", out)

    def test_enable_unset_without_deferral_fails(self):
        repo = self.make_repo([entry(enable="services.aiFoo.enable")])
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 1, out)
        self.assertIn("set to true nowhere", out)

    def test_enable_set_only_in_declaring_module_fails(self):
        repo = self.make_repo([entry(enable="services.aiFoo.enable")],
                              files={"nix/modules/core/options.nix": OPTIONS_NIX + MODULE_NIX})
        rc, _ = self.run_check(repo)
        self.assertEqual(rc, 1)

    def test_missing_health_symbol_fails(self):
        repo = self.make_repo([entry(health_signal="scripts/ai/health.py:nope")])
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 1, out)
        self.assertIn("health_signal symbol", out)

    def test_deferred_entry_passes(self):
        d = {"date": date.today().isoformat(), "reason": "no caller yet", "tracking": "backlog"}
        repo = self.make_repo([entry(enable="services.aiFoo.enable", deferral=d, consumers=[],
                                     unfinished_reason="no caller yet", owner_next_step="wire",
                                     review_by=(date.today() + timedelta(days=7)).isoformat())],
                              files={"scripts/ai/caller.sh": "nothing\n"})
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 0, out)

    def test_stale_deferral_warns_only(self):
        old = (date.today() - timedelta(days=200)).isoformat()
        d = {"date": old, "reason": "waiting", "tracking": "backlog"}
        repo = self.make_repo([entry(enable="services.aiFoo.enable", deferral=d)])
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 0, out)
        self.assertIn("WARN", out)

    def test_invalid_deferral_fails(self):
        repo = self.make_repo([entry(deferral={"date": "yesterday", "reason": ""})])
        rc, _ = self.run_check(repo)
        self.assertEqual(rc, 1)

    def test_new_script_with_entry_passes(self):
        repo = self.make_repo([entry(entrypoint="scripts/ai/aq-bar", live_caller="scripts/ai/caller.sh")],
                              files={"scripts/ai/caller.sh": "aq-bar\n"},
                              new_files={"scripts/ai/aq-bar": "#!/bin/sh\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_missing_consumers_field_fails(self):
        e = entry()
        del e["consumers"]
        rc, out = self.run_check(self.make_repo([e]))
        self.assertEqual(rc, 1, out)
        self.assertIn("`consumers` list is required", out)

    def test_no_consumer_without_reason_fails(self):
        rc, out = self.run_check(self.make_repo([entry(consumers=[])]))
        self.assertEqual(rc, 1, out)
        self.assertIn("no production consumer", out)

    def test_test_only_consumer_is_not_production(self):
        c = [{"path": "scripts/ai/caller.sh", "kind": "test-only"}]
        rc, out = self.run_check(self.make_repo([entry(consumers=c)]))
        self.assertEqual(rc, 1, out)

    def test_consumer_path_must_exist(self):
        c = [{"path": "scripts/ai/ghost.sh", "kind": "caller"}]
        rc, out = self.run_check(self.make_repo([entry(consumers=c)]))
        self.assertEqual(rc, 1, out)
        self.assertIn("ghost.sh is not an existing file", out)

    def test_bad_consumer_kind_fails(self):
        c = [{"path": "scripts/ai/caller.sh", "kind": "vibes"}]
        rc, out = self.run_check(self.make_repo([entry(consumers=c)]))
        self.assertEqual(rc, 1, out)

    def test_documented_unfinished_passes_and_is_counted(self):
        e = entry(consumers=[], unfinished_reason="nothing calls it", owner_next_step="wire",
                  review_by=(date.today() + timedelta(days=7)).isoformat())
        rc, out = self.run_check(self.make_repo([e]))
        self.assertEqual(rc, 0, out)
        self.assertIn("unfinished (no production consumer): 1", out)
        self.assertIn("unfinished: foo", out)

    def test_unfinished_needs_next_step_and_review_date(self):
        rc, out = self.run_check(self.make_repo(
            [entry(consumers=[], unfinished_reason="x", owner_next_step="maybe")]))
        self.assertEqual(rc, 1, out)
        self.assertIn("owner_next_step", out)
        self.assertIn("review_by", out)

    def test_overdue_review_warns_only(self):
        e = entry(consumers=[], unfinished_reason="x", owner_next_step="archive",
                  review_by=(date.today() - timedelta(days=3)).isoformat())
        rc, out = self.run_check(self.make_repo([e]))
        self.assertEqual(rc, 0, out)
        self.assertIn("review_by", out)

    def test_directory_is_not_a_consumer(self):
        c = [{"path": "scripts/ai", "kind": "caller"}]
        rc, out = self.run_check(self.make_repo([entry(consumers=c)]))
        self.assertEqual(rc, 1, out)
        self.assertIn("not an existing file", out)

    def test_consumer_must_reference_the_capability(self):
        repo = self.make_repo([entry(consumers=[{"path": "scripts/ai/other.sh", "kind": "caller"}])],
                              files={"scripts/ai/other.sh": "echo unrelated\n"})
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 1, out)
        self.assertIn("does not reference", out)

    def test_comment_mention_is_not_a_consumer(self):
        repo = self.make_repo([entry(consumers=[{"path": "scripts/ai/other.sh", "kind": "caller"}])],
                              files={"scripts/ai/other.sh": "# TODO call aq-foo someday\necho x\n"})
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 1, out)

    def test_staged_consumer_uses_index_content(self):
        path = "scripts/ai/other.sh"
        consumer = {"path": path, "kind": "caller"}
        repo = self.make_repo([entry(consumers=[consumer])], files={path: "aq-foo run\n"})
        (repo / path).write_text("other run\n")
        sh(repo, "add", path)
        (repo / path).write_text("aq-foo run\n")
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn(f"consumer {path} does not reference", out)
        sh(repo, "add", path)
        (repo / path).write_text("other run\n")
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_shell_diagnostic_is_not_a_consumer(self):
        path = "scripts/ai/other.sh"
        consumer = {"path": path, "kind": "caller"}
        for message in ('echo "Use aq-foo to continue" >&2\n',
                        "printf '%s\\n' 'Use aq-foo to continue' >&2\n",
                        "echo '$(aq-foo run)'\n"):
            with self.subTest(message=message):
                repo = self.make_repo([entry(consumers=[consumer])], files={path: message})
                rc, out = self.run_check(repo)
                self.assertEqual(rc, 1, out)
                self.assertIn(f"consumer {path} does not reference", out)

    def test_shell_diagnostic_preserves_command(self):
        path = "scripts/ai/other.sh"
        consumer = {"path": path, "kind": "caller"}
        for body in ('echo "Starting"; aq-foo run\n',
                     'printf "%s\\n" "$(aq-foo run)"\n'):
            with self.subTest(body=body):
                repo = self.make_repo([entry(consumers=[consumer])], files={path: body})
                rc, out = self.run_check(repo)
                self.assertEqual(rc, 0, out)

    def test_ref_token_accepts_indirect_consumer(self):
        c = [{"path": "scripts/ai/other.sh", "kind": "route", "ref": "/foo/run"}]
        repo = self.make_repo([entry(consumers=c)], files={"scripts/ai/other.sh": "POST /foo/run\n"})
        rc, out = self.run_check(repo)
        self.assertEqual(rc, 0, out)
        c[0]["ref"] = "/missing"
        rc, out = self.run_check(self.make_repo([entry(consumers=c)], files={"scripts/ai/other.sh": "POST /foo/run\n"}))
        self.assertEqual(rc, 1, out)

    def test_null_unfinished_reason_fails(self):
        for reason in (None, "", "   ", 7):
            e = entry(consumers=[], unfinished_reason=reason, owner_next_step="wire",
                      review_by=(date.today() + timedelta(days=7)).isoformat())
            rc, out = self.run_check(self.make_repo([e]))
            self.assertEqual(rc, 1, (reason, out))

    def test_wired_entry_rejects_explicit_null_unfinished_reason(self):
        rc, out = self.run_check(self.make_repo([entry(unfinished_reason=None)]))
        self.assertEqual(rc, 1, out)
        self.assertIn("unfinished_reason must be a non-blank string", out)

    def test_wired_entry_counts_zero_unfinished(self):
        rc, out = self.run_check(self.make_repo([entry()]))
        self.assertEqual(rc, 0, out)
        self.assertIn("unfinished (no production consumer): 0", out)

    NEW_OPT = {"nix/modules/new.nix": "{ options.services.aiNew = { enable = lib.mkEnableOption \"new\"; }; }\n"}
    ON = {"nix/profiles/p.nix": "{ services.aiNew.enable = true; }\n"}

    def test_new_option_enabled_in_same_change_passes(self):
        repo = self.make_repo([entry()], new_files={**self.NEW_OPT, **self.ON})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_new_option_not_enabled_fails(self):
        repo = self.make_repo([entry()], new_files=self.NEW_OPT)
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("services.aiNew.enable", out)

    def test_escaped_interpolation_preserves_following_option_code(self):
        prefix = "{ example = ''\n  echo ''${value}\n'';\n"
        suffix = "  another = ''another string'';\n}\n"
        declaration_path = "nix/modules/new.nix"
        config_path = "nix/profiles/p.nix"
        repo = self.make_repo([entry()], new_files={
            declaration_path: prefix + '  options.services.aiNew.enable = lib.mkEnableOption "new";\n' + suffix,
        })
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("services.aiNew.enable", out)

        (repo / config_path).write_text(
            prefix + "  services.aiNew.enable = true;\n" + suffix
        )
        sh(repo, "add", config_path)
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_new_option_requires_literal_true_at_exact_path(self):
        for config in (
            "{ services.aiNew.enable = true && false; }",
            "{ other.services.aiNew.enable = true; }",
            "{ other = { aiNew = { enable = true; }; }; }",
        ):
            with self.subTest(config=config):
                repo = self.make_repo([entry()], new_files={
                    **self.NEW_OPT, "nix/profiles/p.nix": config + "\n"})
                rc, out = self.run_check(repo, "--staged")
                self.assertEqual(rc, 1, out)
                self.assertIn("new option services.aiNew.enable is not enabled", out)

    def test_new_option_accepts_exact_nested_config_path(self):
        config = (
            '{ config = lib.mkIf (cfg.profile == "dev") {\n'
            '  services.aiNew = { enable = lib.mkDefault true; };\n'
            '}; }\n'
        )
        repo = self.make_repo([entry()], new_files={**self.NEW_OPT, "nix/profiles/p.nix": config})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_new_option_before_existing_declaration_on_same_line_fails(self):
        path = "nix/modules/new.nix"
        existing = self.NEW_OPT[path]
        edited = existing.replace("{ enable", '{ extra = lib.mkEnableOption "extra"; enable')
        repo = self.make_repo([entry()], files={path: existing}, new_files={path: edited})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("new option services.aiNew.extra is not enabled", out)
        self.assertNotIn("new option services.aiNew.enable is not enabled", out)

    def test_new_option_with_dated_deferral_passes(self):
        d = {"date": date.today().isoformat(), "reason": "needs hw", "review_by": "2026-12-20"}
        repo = self.make_repo([entry(feature="new", enable="services.aiNew.enable", deferral=d)],
                              new_files=self.NEW_OPT)
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_new_option_deferral_without_review_by_fails(self):
        d = {"date": date.today().isoformat(), "reason": "needs hw"}
        repo = self.make_repo([entry(feature="new", enable="services.aiNew.enable", deferral=d)],
                              new_files=self.NEW_OPT)
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)

    NESTED = ("{ lib, ... }:\n{\n  options = {\n    mySystem.aiStack.deep = {\n"
              "      enable = lib.mkEnableOption \"deep\";\n    };\n  };\n}\n")

    def test_nested_declaration_resolves_full_path(self):
        repo = self.make_repo([entry()], new_files={"nix/modules/deep.nix": self.NESTED})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("mySystem.aiStack.deep.enable", out)
        on = {"nix/profiles/p.nix": "{ mySystem.aiStack.deep.enable = true; }\n"}
        repo = self.make_repo([entry()], new_files={"nix/modules/deep.nix": self.NESTED, **on})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)

    def test_unresolvable_declaration_fails(self):
        repo = self.make_repo([entry()], new_files={
            "nix/modules/odd.nix": "{ config = { x = lib.mkEnableOption \"x\"; }; }\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)

    def test_staged_ignores_unstaged_enable(self):
        repo = self.make_repo([entry()], new_files=self.NEW_OPT)
        (repo / "nix/profiles/p.nix").write_text("{ services.aiNew.enable = true; }\n")
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)

    def test_staged_ignores_unstaged_deferral(self):
        repo = self.make_repo([entry()], new_files=self.NEW_OPT)
        d = {"date": date.today().isoformat(), "reason": "hw", "review_by": "2026-12-20"}
        (repo / "config/activation-manifest.json").write_text(json.dumps(
            {"schema_version": 1, "features": [entry(feature="new", enable="services.aiNew.enable",
                                                      deferral=d)]}))
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)

    def test_commented_out_enable_does_not_count(self):
        repo = self.make_repo([entry()], new_files={
            **self.NEW_OPT, "nix/profiles/p.nix": "{\n  # services.aiNew.enable = true;\n}\n"})
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 1, out)

    def test_editing_existing_option_description_passes(self):
        repo = self.make_repo([entry()], files=self.NEW_OPT)
        edited = self.NEW_OPT["nix/modules/new.nix"].replace('"new"', '"new, reworded"')
        (repo / "nix/modules/new.nix").write_text(edited)
        sh(repo, "add", "nix/modules/new.nix")
        rc, out = self.run_check(repo, "--staged")
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
