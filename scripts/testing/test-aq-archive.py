#!/usr/bin/env python3
"""Unit and acceptance tests for S8-ARCHIVE-COMPRESS (aq-archive + check-archive-size.sh).

Covers:
- Acceptance J7: round-trip archive + restore of a multi-file directory is byte-identical by sha256;
  source removed only after verified tarball + sha256; archive-index.jsonl row written; umask 0077.
- Quiescence check: rejects non-idle source when --idle-age-secs not met; rejects open-fd holder;
  fails closed on tar verification failure (source preserved).
- Path traversal refusal on --restore (.. and absolute members) and corrupted sha256 refusal.
- Worktree retirement: dry-run default retires only clean merged idle worktrees and lists dirty,
  unpushed, active-ledger, and non-idle worktrees without touching them; --apply removes only eligible.
- tier0.d/check-archive-size.sh gate mutation coverage (pass on small, fail on oversized staged file).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AQ_ARCHIVE = REPO / "scripts" / "ai" / "aq-archive"
SIZE_GATE = REPO / "scripts" / "governance" / "tier0.d" / "check-archive-size.sh"

sys.path.insert(0, str(REPO / "scripts" / "ai" / "lib"))
sys.path.insert(0, str(REPO / "scripts" / "governance" / "lib"))

import work_ledger as wl  # noqa: E402
from clean_git_env import clean_git_env  # noqa: E402


def _dir_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            manifest[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return manifest


def _run_aq_archive(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = {**clean_git_env(), "AQ_USAGE_TELEMETRY": "0", "AQ_ALLOW_VOLATILE_DIR": "1"}
    if env:
        merged.update(env)
    return subprocess.run(
        [str(AQ_ARCHIVE), *args],
        capture_output=True,
        text=True,
        env=merged,
        timeout=60,
        check=False,
    )


def _backdate_tree(path: Path, age_secs: float) -> None:
    target_ts = time.time() - age_secs
    for root, dirs, files in os.walk(path, topdown=False):
        r = Path(root)
        for name in files:
            os.utime(r / name, (target_ts, target_ts), follow_symlinks=False)
        for name in dirs:
            os.utime(r / name, (target_ts, target_ts), follow_symlinks=False)
        os.utime(r, (target_ts, target_ts), follow_symlinks=False)


class ArchiveRoundTripTest(unittest.TestCase):
    def test_executable_mode(self) -> None:
        self.assertTrue(os.access(AQ_ARCHIVE, os.X_OK))
        self.assertTrue(os.access(SIZE_GATE, os.X_OK))

    def test_j7_round_trip_archive_and_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "sample-dir"
            (src / "sub" / "deep").mkdir(parents=True)
            (src / "alpha.txt").write_text("hello durable world\n", encoding="utf-8")
            (src / "sub" / "beta.bin").write_bytes(bytes(range(256)) * 4)
            (src / "sub" / "deep" / "gamma.json").write_text('{"ok":true}\n', encoding="utf-8")
            expected = _dir_manifest(src)

            archive_dir = base / "archives"
            proc = _run_aq_archive(
                str(src),
                "--archive-dir", str(archive_dir),
                "--reason", "j7-round-trip",
                "--skip-quiescence",
                "--json",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(src.exists(), "source must be removed after verified archive")

            row = json.loads(proc.stdout)
            tarball = Path(row["archive_path"])
            sha_file = Path(f"{tarball}.sha256")
            self.assertTrue(tarball.is_file())
            self.assertTrue(sha_file.is_file())
            self.assertEqual(stat.S_IMODE(tarball.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(sha_file.stat().st_mode), 0o600)
            self.assertEqual(row["file_count"], 3)
            self.assertEqual(row["kind"], "dir")
            self.assertEqual(row["reason"], "j7-round-trip")
            self.assertGreater(row["size_before"], 0)
            self.assertGreater(row["size_after"], 0)

            index_file = archive_dir / "archive-index.jsonl"
            self.assertTrue(index_file.is_file())
            rows = [json.loads(line) for line in index_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(rows), 1)
            for key in ("original_path", "archive_path", "sha256", "size_before", "size_after", "file_count", "date", "reason", "kind"):
                self.assertIn(key, rows[0])

            # Restore by tarball path
            dest1 = base / "restore-by-path"
            r1 = _run_aq_archive("--restore", str(tarball), "--dest", str(dest1))
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(_dir_manifest(dest1 / "sample-dir"), expected)

            # Restore by index row id
            dest2 = base / "restore-by-id"
            r2 = _run_aq_archive("--restore", row["id"], "--archive-dir", str(archive_dir), "--dest", str(dest2))
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(_dir_manifest(dest2 / "sample-dir"), expected)


class QuiescenceAndFailClosedTest(unittest.TestCase):
    def test_rejects_non_idle_source_and_accepts_idle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "fresh-dir"
            src.mkdir()
            (src / "note.txt").write_text("active\n", encoding="utf-8")
            archive_dir = base / "archives"

            r_fail = _run_aq_archive(str(src), "--archive-dir", str(archive_dir), "--idle-age-secs", "3600")
            self.assertNotEqual(r_fail.returncode, 0)
            self.assertIn("quiescence", r_fail.stderr)
            self.assertTrue(src.exists(), "source must stay intact on quiescence refusal")
            self.assertFalse(list(archive_dir.glob("*.tar.zst")))

            _backdate_tree(src, 7200)
            r_ok = _run_aq_archive(str(src), "--archive-dir", str(archive_dir), "--idle-age-secs", "3600")
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
            self.assertFalse(src.exists())

    def test_rejects_open_fd_holder(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "busy-dir"
            src.mkdir()
            busy_file = src / "lock.txt"
            busy_file.write_text("held\n", encoding="utf-8")
            _backdate_tree(src, 7200)
            archive_dir = base / "archives"

            with subprocess.Popen(
                [sys.executable, "-c", "import sys, time; f = open(sys.argv[1], 'r'); print('ready', flush=True); time.sleep(30)", str(busy_file)],
                stdout=subprocess.PIPE,
                text=True,
            ) as holder:
                try:
                    assert holder.stdout is not None
                    self.assertEqual(holder.stdout.readline().strip(), "ready")
                    r = _run_aq_archive(str(src), "--archive-dir", str(archive_dir), "--idle-age-secs", "60")
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn("open file descriptors", r.stderr)
                    self.assertTrue(src.exists())
                finally:
                    holder.terminate()
                    holder.wait(timeout=5)

    def test_aborts_if_mutated_during_archive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "mutating-dir"
            src.mkdir()
            (src / "initial.txt").write_text("v1\n", encoding="utf-8")
            _backdate_tree(src, 7200)
            archive_dir = base / "archives"

            real_tar = shutil.which("tar")
            assert real_tar is not None
            stub_bin = base / "stub-bin"
            stub_bin.mkdir()
            stub_tar = stub_bin / "tar"
            stub_tar.write_text(
                f"#!/usr/bin/env bash\n"
                f"{real_tar} \"$@\"\n"
                f"rc=$?\n"
                f"echo 'mutated' > '{src}/race.txt'\n"
                f"exit $rc\n",
                encoding="utf-8",
            )
            stub_tar.chmod(0o755)

            r = _run_aq_archive(
                str(src),
                "--archive-dir", str(archive_dir),
                "--idle-age-secs", "60",
                env={"PATH": f"{stub_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("mutated during archive", r.stderr)
            self.assertTrue(src.exists(), "source must remain intact on mid-archive mutation")
            self.assertEqual(list(archive_dir.glob("*.tar.zst")), [])
            self.assertFalse((archive_dir / "archive-index.jsonl").exists())

    def test_fails_closed_on_verification_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "keep-me"
            src.mkdir()
            (src / "data.txt").write_text("precious\n", encoding="utf-8")
            archive_dir = base / "archives"

            real_tar = shutil.which("tar")
            assert real_tar is not None
            stub_bin = base / "stub-bin"
            stub_bin.mkdir()
            stub_tar = stub_bin / "tar"
            stub_tar.write_text(
                f"#!/usr/bin/env bash\n"
                f"for arg in \"$@\"; do\n"
                f"  if [[ \"$arg\" == \"-tf\" ]]; then echo 'simulated corrupt tar' >&2; exit 2; fi\n"
                f"done\n"
                f"exec {real_tar} \"$@\"\n",
                encoding="utf-8",
            )
            stub_tar.chmod(0o755)

            r = _run_aq_archive(
                str(src),
                "--archive-dir", str(archive_dir),
                "--skip-quiescence",
                env={"PATH": f"{stub_bin}:{os.environ['PATH']}"},
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("tar verification failed", r.stderr)
            self.assertTrue(src.exists(), "source must remain untouched when verification fails")
            self.assertTrue((src / "data.txt").is_file())
            self.assertEqual(list(archive_dir.glob("*.tar.zst")), [])
            self.assertFalse((archive_dir / "archive-index.jsonl").exists())


class RestoreSafetyTest(unittest.TestCase):
    def _make_malicious_tar_zst(self, tarball: Path, member_name: str) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            data = b"pwned\n"
            info = tarfile.TarInfo(name=member_name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        zstd_proc = subprocess.run(
            ["zstd", "-q", "-o", str(tarball)],
            input=buf.getvalue(),
            check=True,
        )
        self.assertEqual(zstd_proc.returncode, 0)
        digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
        Path(f"{tarball}.sha256").write_text(f"{digest}  {tarball.name}\n", encoding="utf-8")

    def test_refuses_dotdot_and_absolute_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            for label, member in (("dotdot", "../escaped.txt"), ("abs", "/tmp/aq-archive-escaped.txt")):
                tarball = base / f"evil-{label}.tar.zst"
                self._make_malicious_tar_zst(tarball, member)
                dest = base / f"dest-{label}"
                r = _run_aq_archive("--restore", str(tarball), "--dest", str(dest))
                self.assertNotEqual(r.returncode, 0, f"{label} traversal must be refused")
                self.assertIn("path traversal", r.stderr)
                self.assertFalse((base / "escaped.txt").exists())

    def test_refuses_corrupt_sha256_on_restore(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "file.txt"
            src.write_text("ok\n", encoding="utf-8")
            arch = base / "arch"
            r = _run_aq_archive(str(src), "--archive-dir", str(arch), "--skip-quiescence", "--json")
            self.assertEqual(r.returncode, 0, r.stderr)
            tarball = Path(json.loads(r.stdout)["archive_path"])
            Path(f"{tarball}.sha256").write_text("0" * 64 + f"  {tarball.name}\n", encoding="utf-8")

            r2 = _run_aq_archive("--restore", str(tarball), "--dest", str(base / "out"))
            self.assertNotEqual(r2.returncode, 0)
            self.assertIn("sha256 mismatch", r2.stderr)


class WorktreeRetirementTest(unittest.TestCase):
    def _git(self, cwd: Path, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", "-C", str(cwd), *args], env=env, capture_output=True, text=True, check=True)

    def test_retire_worktrees_dry_run_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            env = {
                **clean_git_env(),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@example.invalid",
                "AQ_USAGE_TELEMETRY": "0",
                "AQ_ALLOW_VOLATILE_DIR": "1",
            }
            origin = base / "origin.git"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], env=env, check=True)

            main_repo = base / "repo"
            main_repo.mkdir()
            self._git(main_repo, "init", "-q", "-b", "main", env=env)
            (main_repo / "README.md").write_text("hello\n", encoding="utf-8")
            self._git(main_repo, "add", "README.md", env=env)
            self._git(main_repo, "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", "init", env=env)
            self._git(main_repo, "remote", "add", "origin", str(origin), env=env)
            self._git(main_repo, "push", "-q", "origin", "main", env=env)
            self._git(main_repo, "fetch", "-q", "origin", env=env)

            delegation_dir = main_repo / ".agents" / "delegation"
            wt_root = delegation_dir / "worktrees"
            wt_root.mkdir(parents=True)
            archive_dir = base / "archives"

            names = ("wt-eligible", "wt-dirty", "wt-unpushed", "wt-running", "wt-fresh")
            wt_paths: dict[str, Path] = {}
            for name in names:
                p = wt_root / name
                self._git(main_repo, "worktree", "add", "-q", "-b", f"feat/{name}", str(p), "origin/main", env=env)
                wt_paths[name] = p

            # Make wt-dirty dirty
            (wt_paths["wt-dirty"] / "untracked.txt").write_text("dirty\n", encoding="utf-8")

            # Make wt-unpushed have an unmerged commit
            (wt_paths["wt-unpushed"] / "extra.txt").write_text("unpushed\n", encoding="utf-8")
            self._git(wt_paths["wt-unpushed"], "add", "extra.txt", env=env)
            self._git(wt_paths["wt-unpushed"], "-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", "local", env=env)

            # Register wt-running as running in work_ledger
            wl.append_event(
                "disp-running-1",
                "init",
                delegation_dir=delegation_dir,
                lane="codex",
                role="implementer",
                task="active work",
                worktree=str(wt_paths["wt-running"]),
                branch="feat/wt-running",
                status="running",
            )

            # Backdate all except wt-fresh to 48 hours ago
            for name in ("wt-eligible", "wt-dirty", "wt-unpushed", "wt-running"):
                _backdate_tree(wt_paths[name], 48 * 3600)

            # 1) Default dry-run
            r_dry = _run_aq_archive(
                "--retire-worktrees",
                "--delegation-dir", str(delegation_dir),
                "--archive-dir", str(archive_dir),
                "--idle-age-hours", "24",
                "--json",
                env=env,
            )
            self.assertEqual(r_dry.returncode, 0, r_dry.stderr)
            dry_data = json.loads(r_dry.stdout)
            self.assertEqual(dry_data["mode"], "dry-run")
            self.assertEqual(dry_data["eligible_count"], 1)
            self.assertEqual(dry_data["retired_count"], 0)
            by_name = {Path(i["worktree"]).name: i for i in dry_data["items"]}
            self.assertEqual(by_name["wt-eligible"]["action"], "would-retire")
            self.assertEqual(by_name["wt-dirty"]["reason"], "dirty")
            self.assertEqual(by_name["wt-unpushed"]["reason"], "unpushed-or-unmerged")
            self.assertEqual(by_name["wt-running"]["reason"], "active-ledger")
            self.assertEqual(by_name["wt-fresh"]["reason"], "not-idle")
            for p in wt_paths.values():
                self.assertTrue(p.exists(), "dry-run must not remove any worktree")

            # 2) --apply removes ONLY wt-eligible
            r_apply = _run_aq_archive(
                "--retire-worktrees",
                "--apply",
                "--delegation-dir", str(delegation_dir),
                "--archive-dir", str(archive_dir),
                "--idle-age-hours", "24",
                "--json",
                env=env,
            )
            self.assertEqual(r_apply.returncode, 0, r_apply.stderr)
            apply_data = json.loads(r_apply.stdout)
            self.assertEqual(apply_data["mode"], "apply")
            self.assertEqual(apply_data["retired_count"], 1)
            self.assertFalse(wt_paths["wt-eligible"].exists())
            for kept in ("wt-dirty", "wt-unpushed", "wt-running", "wt-fresh"):
                self.assertTrue(wt_paths[kept].exists(), f"{kept} must not be removed")

            idx = archive_dir / "archive-index.jsonl"
            self.assertTrue(idx.is_file())
            rows = [json.loads(line) for line in idx.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["kind"], "worktree")
            self.assertEqual(Path(rows[0]["original_path"]).name, "wt-eligible")


class CheckArchiveSizeGateTest(unittest.TestCase):
    def test_gate_passes_small_and_fails_oversized(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env = {
                **clean_git_env(),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@example.invalid",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@example.invalid",
                "AQ_ARCHIVE_MAX_FILE_BYTES": "100",
            }
            subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], env=env, check=True)
            small = root / ".agent" / "archive" / "small.txt"
            small.parent.mkdir(parents=True)
            small.write_bytes(b"x" * 20)
            subprocess.run(["git", "-C", str(root), "add", "-A"], env=env, check=True)

            r_pass = subprocess.run([str(SIZE_GATE)], cwd=root, env=env, capture_output=True, text=True, check=False)
            self.assertEqual(r_pass.returncode, 0, r_pass.stdout + r_pass.stderr)
            self.assertIn("PASS", r_pass.stdout)

            big = root / ".agents" / "archive" / "dump.bin"
            big.parent.mkdir(parents=True)
            big.write_bytes(b"y" * 200)
            subprocess.run(["git", "-C", str(root), "add", "-A"], env=env, check=True)

            r_fail = subprocess.run([str(SIZE_GATE)], cwd=root, env=env, capture_output=True, text=True, check=False)
            self.assertNotEqual(r_fail.returncode, 0)
            self.assertIn("FAIL", r_fail.stderr)
            self.assertIn(".agents/archive/dump.bin", r_fail.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
