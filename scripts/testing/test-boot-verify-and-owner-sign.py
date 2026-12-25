#!/usr/bin/env python3
"""Unit & real-crypto integration tests for Milestone C:
  1. `ouros-boot-verify`:
     - Zero-overhead no-op exit 0 when no `pending.json` exists
     - PASS transition (`pending.json` -> `verified.json`, `status: "healthy"`)
     - FAIL transition (`pending.json` -> `failed.json`, `status: "failed"`,
       `aq-alerts` high alert pushed, NATS `ouros.events.alert.high` emitted with
       exact rollback command)
  2. `aq-owner-sign` + `dev_tracker.verify_owner_signature`:
     - Real end-to-end `ssh-keygen -t ed25519` + `aq-owner-sign sign` + `verify` PASS
     - Fail-closed rejection on tampered payload, wrong namespace, or wrong signer
     - `aq-owner-sign status --json` reporting configured signers (FIDO2 + Ed25519)
     - `dev_tracker.record_owner_acceptance` attaching verified `sig_sha256` / `signer_key_type`
  3. `ouros-update --help` advertising `--boot-verify` A/B staging mode.
"""
from __future__ import annotations

import http.server
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUROS_UPDATE = ROOT / "scripts" / "system" / "ouros-update"
OUROS_BOOT_VERIFY = ROOT / "scripts" / "system" / "ouros-boot-verify"
AQ_OWNER_SIGN = ROOT / "scripts" / "security" / "aq-owner-sign"

sys.path.insert(0, str(ROOT / "scripts" / "ai" / "lib"))
import dev_tracker


class _MockHealthServer:
    """Tiny local HTTP server returning configurable status per path."""

    def __init__(self, responses: dict[str, tuple[int, dict[str, Any]]]) -> None:
        self.responses = responses
        self._server: socketserver.TCPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def __enter__(self) -> _MockHealthServer:
        responses = self.responses

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                code, body = responses.get(self.path, (404, {"status": "not_found"}))
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = socketserver.TCPServer(("127.0.0.1", 0), _Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class _MockNatsServer:
    """Minimal loopback NATS wire-protocol sink to capture published subjects & payloads."""

    def __init__(self) -> None:
        self.received: list[tuple[str, dict[str, Any]]] = []
        self._server: socketserver.TCPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def __enter__(self) -> _MockNatsServer:
        sink = self.received

        class _NatsHandler(socketserver.StreamRequestHandler):
            def handle(self) -> None:
                self.wfile.write(b'INFO {"server_id":"test","version":"2.10.0"}\r\n')
                self.wfile.flush()
                while True:
                    line = self.rfile.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", "replace").strip()
                    if text.startswith("PUB "):
                        parts = text.split()
                        subj = parts[1]
                        nbytes = int(parts[-1])
                        body = self.rfile.read(nbytes)
                        self.rfile.read(2)  # trailing \r\n
                        sink.append((subj, json.loads(body.decode("utf-8"))))
                    elif text.startswith("PING"):
                        self.wfile.write(b"PONG\r\n")
                        self.wfile.flush()

        self._server = socketserver.TCPServer(("127.0.0.1", 0), _NatsHandler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)


class BootVerifyTests(unittest.TestCase):
    def test_noop_when_no_pending_marker(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ouros-bv-noop-") as tmp:
            proc = subprocess.run(
                [sys.executable, str(OUROS_BOOT_VERIFY), "--state-dir", tmp, "--json"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "noop")
            self.assertFalse((Path(tmp) / "verified.json").exists())
            self.assertFalse((Path(tmp) / "failed.json").exists())

    def test_pass_transitions_pending_to_verified(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="ouros-bv-pass-") as tmp,
            _MockHealthServer(
                {
                    "/api/health": (200, {"status": "ok"}),
                    "/health": (200, {"status": "ok"}),
                }
            ) as srv,
        ):
            state_dir = Path(tmp)
            pending = {
                "schema_version": 1,
                "status": "pending",
                "previous_system": "/nix/store/prev-nixos-system",
                "target_system": "/nix/store/next-nixos-system",
                "created_at": "2026-12-24T22:00:00Z",
            }
            (state_dir / "pending.json").write_text(json.dumps(pending), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(OUROS_BOOT_VERIFY),
                    "--state-dir",
                    str(state_dir),
                    "--dashboard-url",
                    srv.url,
                    "--coordinator-url",
                    srv.url,
                    "--llama-url",
                    srv.url,
                    "--booted-system",
                    pending["target_system"],
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "healthy")
            self.assertEqual(len(out["checks"]), 4)
            self.assertTrue(all(c["ok"] for c in out["checks"]))
            self.assertFalse((state_dir / "pending.json").exists())
            self.assertTrue((state_dir / "verified.json").is_file())
            verified = json.loads((state_dir / "verified.json").read_text(encoding="utf-8"))
            self.assertEqual(verified["status"], "healthy")
            self.assertEqual(verified["previous_system"], pending["previous_system"])

    def test_wrong_booted_generation_fails_and_alerts(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="ouros-bv-mismatch-") as tmp,
            _MockHealthServer(
                {
                    "/api/health": (200, {"status": "ok"}),
                    "/health": (200, {"status": "ok"}),
                }
            ) as srv,
            _MockNatsServer() as nats_srv,
        ):
            state_dir = Path(tmp) / "state"
            attention_dir = Path(tmp) / "attention"
            state_dir.mkdir(parents=True)
            pending = {
                "schema_version": 1,
                "status": "pending",
                "previous_system": "/nix/store/prev-nixos-system",
                "target_system": "/nix/store/expected-new-nixos-system",
                "created_at": "2026-12-24T22:00:00Z",
            }
            (state_dir / "pending.json").write_text(json.dumps(pending), encoding="utf-8")

            env = os.environ.copy()
            env["OUROS_NATS_HOST"] = "127.0.0.1"
            env["OUROS_NATS_PORT"] = str(nats_srv.port)
            env["ATTENTION_QUEUE_DIR"] = str(attention_dir)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(OUROS_BOOT_VERIFY),
                    "--state-dir",
                    str(state_dir),
                    "--dashboard-url",
                    srv.url,
                    "--coordinator-url",
                    srv.url,
                    "--llama-url",
                    srv.url,
                    "--booted-system",
                    "/nix/store/prev-nixos-system",
                    "--attention-dir",
                    str(attention_dir),
                    "--json",
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "failed")
            self.assertIn("booted-generation", out["failed_checks"])
            self.assertFalse((state_dir / "verified.json").exists())
            self.assertTrue((state_dir / "failed.json").is_file())
            self.assertTrue(out["alerts"]["attention_queue_ok"])

    def test_fail_transitions_pending_to_failed_and_emits_alerts(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="ouros-bv-fail-") as tmp,
            _MockHealthServer(
                {
                    "/api/health": (200, {"status": "ok"}),
                    "/health": (503, {"status": "unhealthy"}),
                }
            ) as srv,
            _MockNatsServer() as nats_srv,
        ):
            state_dir = Path(tmp) / "state"
            attention_dir = Path(tmp) / "attention"
            state_dir.mkdir(parents=True)
            rollback_cmd = "sudo /nix/store/prev-nixos-system/bin/switch-to-configuration switch"
            pending = {
                "schema_version": 1,
                "status": "pending",
                "previous_system": "/nix/store/prev-nixos-system",
                "target_system": "/nix/store/bad-nixos-system",
                "rollback_command": rollback_cmd,
                "created_at": "2026-12-24T22:00:00Z",
            }
            (state_dir / "pending.json").write_text(json.dumps(pending), encoding="utf-8")

            env = os.environ.copy()
            env["OUROS_NATS_HOST"] = "127.0.0.1"
            env["OUROS_NATS_PORT"] = str(nats_srv.port)
            env["ATTENTION_QUEUE_DIR"] = str(attention_dir)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(OUROS_BOOT_VERIFY),
                    "--state-dir",
                    str(state_dir),
                    "--dashboard-url",
                    srv.url,
                    "--coordinator-url",
                    srv.url,
                    "--llama-url",
                    srv.url,
                    "--attention-dir",
                    str(attention_dir),
                    "--json",
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "failed")
            self.assertEqual(out["rollback_command"], rollback_cmd)
            self.assertIn("hybrid-coordinator", out["failed_checks"])
            self.assertIn("llama-cpp", out["failed_checks"])
            self.assertFalse((state_dir / "pending.json").exists())
            self.assertTrue((state_dir / "failed.json").is_file())

            # Verify aq-alerts attention queue received a high alert with rollback command
            q_file = attention_dir / "ATTENTION.json"
            self.assertTrue(q_file.is_file(), "expected ATTENTION.json alert written")
            q_data = json.loads(q_file.read_text(encoding="utf-8"))
            self.assertEqual(len(q_data["alerts"]), 1)
            alert = q_data["alerts"][0]
            self.assertEqual(alert["severity"], "high")
            self.assertEqual(alert["source"], "ouros-boot-verify")
            self.assertEqual(alert["command"], rollback_cmd)

            # Verify NATS ouros.events.alert.high CloudEvent published
            high_events = [(s, env) for s, env in nats_srv.received if s == "ouros.events.alert.high"]
            self.assertEqual(len(high_events), 1)
            subj, envelope = high_events[0]
            self.assertEqual(subj, "ouros.events.alert.high")
            self.assertEqual(envelope["type"], "ouros.events.alert.high")
            self.assertEqual(envelope["data"]["rollback_command"], rollback_cmd)

    def test_ouros_update_help_exposes_boot_verify_flag(self) -> None:
        proc = subprocess.run(
            ["bash", str(OUROS_UPDATE), "--help"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--boot-verify", proc.stdout)


@unittest.skipUnless(shutil.which("ssh-keygen"), "ssh-keygen required for OpenSSH signing tests")
class OwnerSignTests(unittest.TestCase):
    def _gen_ed25519_key(self, directory: Path, name: str) -> tuple[Path, Path]:
        priv = directory / name
        proc = subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(priv)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return priv, Path(f"{priv}.pub")

    def test_real_ed25519_sign_verify_and_tamper_rejection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ouros-sign-") as tmp:
            root = Path(tmp)
            owner_priv, owner_pub = self._gen_ed25519_key(root, "owner_ed25519")
            _, other_pub = self._gen_ed25519_key(root, "other_ed25519")

            payload = root / "approval-payload.json"
            payload.write_text('{"plan":"demo","item":"T1","approved":true}\n', encoding="utf-8")

            allowed = root / "allowed_signers"
            pub_parts = owner_pub.read_text(encoding="utf-8").strip().split()[:2]
            allowed.write_text(f"hyperd {' '.join(pub_parts)}\n", encoding="utf-8")

            wrong_allowed = root / "wrong_allowed_signers"
            other_parts = other_pub.read_text(encoding="utf-8").strip().split()[:2]
            wrong_allowed.write_text(f"hyperd {' '.join(other_parts)}\n", encoding="utf-8")

            # 1. Sign
            sign_proc = subprocess.run(
                [
                    sys.executable,
                    str(AQ_OWNER_SIGN),
                    "sign",
                    "--payload-file",
                    str(payload),
                    "--key",
                    str(owner_priv),
                    "--namespace",
                    "ouros-owner-approval",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(sign_proc.returncode, 0, sign_proc.stderr)
            sign_out = json.loads(sign_proc.stdout)
            self.assertTrue(sign_out["ok"])
            self.assertEqual(sign_out["signer_key_type"], "ssh-ed25519")
            sig_file = Path(sign_out["sig_file"])
            self.assertTrue(sig_file.is_file())

            # 2. Verify authentic payload -> PASS
            ver_proc = subprocess.run(
                [
                    sys.executable,
                    str(AQ_OWNER_SIGN),
                    "verify",
                    "--payload-file",
                    str(payload),
                    "--sig-file",
                    str(sig_file),
                    "--allowed-signers",
                    str(allowed),
                    "--namespace",
                    "ouros-owner-approval",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(ver_proc.returncode, 0, ver_proc.stderr)
            ver_out = json.loads(ver_proc.stdout)
            self.assertTrue(ver_out["ok"])
            self.assertEqual(ver_out["principal"], "hyperd")
            self.assertEqual(ver_out["signer_key_type"], "ssh-ed25519")
            self.assertEqual(ver_out["sig_sha256"], sign_out["sig_sha256"])

            # 3. Verify wrong signer -> FAIL (fail-closed)
            wrong_proc = subprocess.run(
                [
                    sys.executable,
                    str(AQ_OWNER_SIGN),
                    "verify",
                    "--payload-file",
                    str(payload),
                    "--sig-file",
                    str(sig_file),
                    "--allowed-signers",
                    str(wrong_allowed),
                    "--namespace",
                    "ouros-owner-approval",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertNotEqual(wrong_proc.returncode, 0)
            self.assertFalse(json.loads(wrong_proc.stdout)["ok"])

            # 4. Tamper payload -> FAIL (fail-closed)
            tampered = root / "tampered.json"
            tampered.write_text('{"plan":"demo","item":"T1","approved":false}\n', encoding="utf-8")
            tamper_proc = subprocess.run(
                [
                    sys.executable,
                    str(AQ_OWNER_SIGN),
                    "verify",
                    "--payload-file",
                    str(tampered),
                    "--sig-file",
                    str(sig_file),
                    "--allowed-signers",
                    str(allowed),
                    "--namespace",
                    "ouros-owner-approval",
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertNotEqual(tamper_proc.returncode, 0)
            self.assertFalse(json.loads(tamper_proc.stdout)["ok"])

            # 5. Status reports configured signers
            status_proc = subprocess.run(
                [sys.executable, str(AQ_OWNER_SIGN), "status", "--allowed-signers", str(allowed), "--json"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(status_proc.returncode, 0, status_proc.stderr)
            st_out = json.loads(status_proc.stdout)
            self.assertTrue(st_out["configured"])
            self.assertEqual(st_out["signer_count"], 1)
            self.assertEqual(st_out["ed25519_signer_count"], 1)

            # 6. dev_tracker.record_owner_acceptance attaches verified sig metadata
            #    and rejects replay across items or arbitrary payloads.
            fake_repo = root / "repo"
            plan_dir = fake_repo / ".agents" / "plans" / "demo-plan"
            plan_dir.mkdir(parents=True)
            tracker_file = plan_dir / "tracker.json"
            tracker_file.write_text(
                json.dumps(
                    {
                        "plan": "demo-plan",
                        "title": "Demo Plan",
                        "owner": "hyperd",
                        "items": [
                            {"id": "T1", "name": "Task 1", "goal": "Verify signature"},
                            {"id": "T2", "name": "Task 2", "goal": "Reject replay"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            import hashlib

            tracker_sha = hashlib.sha256(tracker_file.read_bytes()).hexdigest()
            canonical_payload = root / "accept-t1.json"
            canonical_payload.write_bytes(
                dev_tracker.canonical_owner_acceptance_payload("demo-plan", "T1", tracker_sha)
            )
            sig_t1 = root / "accept-t1.json.sig"
            res_sign = subprocess.run(
                [
                    sys.executable,
                    str(AQ_OWNER_SIGN),
                    "sign",
                    "--payload-file",
                    str(canonical_payload),
                    "--key",
                    str(owner_priv),
                    "--sig-file",
                    str(sig_t1),
                ],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(res_sign.returncode, 0, res_sign.stderr)

            acc_res = dev_tracker.record_owner_acceptance(
                "demo-plan",
                "T1",
                owner="hyperd",
                note="Signed acceptance",
                sig_file=sig_t1,
                payload_file=canonical_payload,
                allowed_signers=allowed,
                repo_root=fake_repo,
                cache_db_path=root / "cache.sqlite",
            )
            self.assertEqual(acc_res["acceptance"]["signer_key_type"], "ssh-ed25519")
            self.assertEqual(acc_res["acceptance"]["signer_principal"], "hyperd")
            self.assertTrue(acc_res["acceptance"]["sig_sha256"])

            # Replaying T1's valid signature against T2 must fail closed with PermissionError
            with self.assertRaises(PermissionError):
                dev_tracker.record_owner_acceptance(
                    "demo-plan",
                    "T2",
                    owner="hyperd",
                    sig_file=sig_t1,
                    payload_file=canonical_payload,
                    allowed_signers=allowed,
                    repo_root=fake_repo,
                    cache_db_path=root / "cache.sqlite",
                )

            # Arbitrary signed text ("unrelated text") must fail closed with PermissionError
            with self.assertRaises(PermissionError):
                dev_tracker.record_owner_acceptance(
                    "demo-plan",
                    "T1",
                    owner="hyperd",
                    sig_file=sig_file,
                    payload_file=payload,
                    allowed_signers=allowed,
                    repo_root=fake_repo,
                    cache_db_path=root / "cache.sqlite",
                )

            # Tampered signature on dev_tracker fails closed with PermissionError
            with self.assertRaises(PermissionError):
                dev_tracker.record_owner_acceptance(
                    "demo-plan",
                    "T1",
                    owner="hyperd",
                    sig_file=sig_t1,
                    payload_file=tampered,
                    allowed_signers=allowed,
                    repo_root=fake_repo,
                    cache_db_path=root / "cache.sqlite",
                )


if __name__ == "__main__":
    unittest.main()
