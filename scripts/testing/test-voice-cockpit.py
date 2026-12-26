#!/usr/bin/env python3
"""Unit tests for Moonshot Wave 3.2: Ambient Local Voice Cockpit."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
AQ_VOICE = REPO_ROOT / "scripts" / "ai" / "aq-voice"
VOICE_NIX = REPO_ROOT / "nix" / "modules" / "services" / "voice-cockpit.nix"


def _run_aq_voice(*args: str, env_override: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.setdefault("AI_STRICT_ENV", "false")
    if env_override:
        env.update(env_override)
    return subprocess.run(
        [sys.executable, str(AQ_VOICE), *args],
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
        check=False,
    )


class TestVoiceCockpit(unittest.TestCase):
    def test_status_json_schema(self) -> None:
        proc = _run_aq_voice("--status", "--json")
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        payload = json.loads(proc.stdout)
        for key in ("status", "stt", "tts", "hybrid_coordinator", "audio", "binaries"):
            self.assertIn(key, payload)
        self.assertIn(payload["status"], ("ready", "degraded"))
        self.assertIn("reachable", payload["stt"])
        self.assertIn("reachable", payload["tts"])
        self.assertIn("reachable", payload["hybrid_coordinator"])
        self.assertIn("ready", payload["audio"])
        self.assertIn("whisper-cli", payload["binaries"])

    def test_route_safe_intents(self) -> None:
        # Status intent
        p_status = _run_aq_voice("--route", "give me system status", "--dry-run", "--json")
        self.assertEqual(p_status.returncode, 0, msg=p_status.stderr)
        d_status = json.loads(p_status.stdout)
        self.assertEqual(d_status["status"], "dry_run")
        self.assertTrue(d_status["allowed"])
        self.assertTrue(d_status["read_only"])
        self.assertEqual(d_status["intent"], "status")
        self.assertIn(d_status["command"][0], ("ouros-vet", "aq-owner-brief"))

        # Alerts intent
        p_alerts = _run_aq_voice("--route", "show pending alerts", "--dry-run", "--json")
        self.assertEqual(p_alerts.returncode, 0, msg=p_alerts.stderr)
        d_alerts = json.loads(p_alerts.stdout)
        self.assertEqual(d_alerts["status"], "dry_run")
        self.assertTrue(d_alerts["allowed"])
        self.assertEqual(d_alerts["intent"], "alerts")
        self.assertEqual(d_alerts["command"], ["aq-alerts", "--json"])

        # General query intent -> hybrid-coordinator read-only
        p_query = _run_aq_voice("--route", "what is the current GPU memory budget", "--dry-run", "--json")
        self.assertEqual(p_query.returncode, 0, msg=p_query.stderr)
        d_query = json.loads(p_query.stdout)
        self.assertEqual(d_query["status"], "dry_run")
        self.assertTrue(d_query["allowed"])
        self.assertTrue(d_query["read_only"])
        self.assertEqual(d_query["intent"], "query")
        self.assertTrue(d_query["endpoint"].endswith("/query"))
        self.assertEqual(d_query["payload"]["mode"], "read_only")

    def test_route_refuses_destructive_commands(self) -> None:
        dangerous_transcripts = [
            "rm -rf /tmp/everything",
            "please delete all files in home",
            "run sudo nixos-rebuild switch",
            "reboot the machine now",
            "systemctl stop ai-llama-cpp",
            "git push --force origin main",
            "status && rm -rf /",
            "alerts; cat /etc/shadow",
            "$(whoami)",
        ]
        for phrase in dangerous_transcripts:
            with self.subTest(phrase=phrase):
                proc = _run_aq_voice("--route", phrase, "--dry-run", "--json")
                self.assertNotEqual(proc.returncode, 0, msg=f"Should refuse: {phrase}")
                payload = json.loads(proc.stdout)
                self.assertEqual(payload["status"], "refused")
                self.assertFalse(payload["allowed"])
                self.assertEqual(payload["reason"], "destructive_or_unsafe_voice_command")

    def test_transcribe_dry_run_and_path_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            wav = Path(tmpdir) / "sample.wav"
            wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")

            proc = _run_aq_voice("--transcribe", str(wav), "--dry-run", "--json")
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "dry_run")
            self.assertIn(payload["backend"], ("whisper_cli", "stt_http"))
            self.assertEqual(payload["audio_path"], str(wav.resolve()))

            # Reject unsupported extension
            txt = Path(tmpdir) / "notes.txt"
            txt.write_text("not audio", encoding="utf-8")
            bad_ext = _run_aq_voice("--transcribe", str(txt), "--dry-run", "--json")
            self.assertNotEqual(bad_ext.returncode, 0)
            self.assertIn("unsupported_audio_extension", json.loads(bad_ext.stdout)["error"])

        # Reject missing file
        missing = _run_aq_voice("--transcribe", "/tmp/nonexistent-aq-voice-sample.wav", "--dry-run", "--json")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("file_not_found", json.loads(missing.stdout)["error"])

        # Reject path traversal
        traversal = _run_aq_voice("--transcribe", "../../../etc/passwd", "--dry-run", "--json")
        self.assertNotEqual(traversal.returncode, 0)
        self.assertEqual(json.loads(traversal.stdout)["error"], "path_traversal_rejected")

    def test_nix_module_parse_and_hardening(self) -> None:
        self.assertTrue(VOICE_NIX.is_file(), f"Missing {VOICE_NIX}")
        nix_instantiate = shutil.which("nix-instantiate")
        if nix_instantiate:
            proc = subprocess.run(
                [nix_instantiate, "--parse", str(VOICE_NIX)],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)

        content = VOICE_NIX.read_text(encoding="utf-8")
        for expected in (
            "options.mySystem.aiStack.voiceCockpit",
            "DynamicUser = true;",
            "PrivateTmp = true;",
            "NoNewPrivileges = true;",
            "MemorySwapMax = 0;",
            "wyoming-one",
            "kokoro-fastapi",
            "espeak-ng",
            "8091",
            "8092",
        ):
            self.assertIn(expected, content)


if __name__ == "__main__":
    unittest.main()
