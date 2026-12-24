#!/usr/bin/env python3
"""Model-fetch units run the model safety check from the Nix store, never from the repo checkout.

Regression: llama-cpp-small-resident-model-fetch exited 127 after downloading because it ran
<repoPath>/scripts/testing/verify-model-safety.sh, which did not exist (and a system service must not
execute out of a user checkout anyway).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/testing/verify-model-safety.sh"
NIX = (ROOT / "nix/modules/roles/ai-stack.nix").read_text()


def check(ok: bool, msg: object) -> None:
    if not ok:
        print(f"FAIL: {msg}")
        sys.exit(1)


check(SCRIPT.is_file(), f"{SCRIPT} must exist (units package it into the store)")

# static: the only reference to the script is the packaged derivation's readFile
refs = [l.strip() for l in NIX.splitlines() if "verify-model-safety.sh" in l]
check(len(refs) == 1 and "builtins.readFile" in refs[0], f"unexpected verify-model-safety references: {refs}")
check("writeShellApplication" in NIX and "aq-verify-model-safety" in NIX, "safety check must be a writeShellApplication")

# static: every fetch unit invokes the store binary, none reference the repo checkout
calls = [l for l in NIX.splitlines() if "bin/aq-verify-model-safety" in l]
check(len(calls) == 1, f"shared model publisher must use the store binary, found {len(calls)} calls")
publisher = NIX.split("publish_verified_model() (", 1)[1].split("write_model_source_meta()", 1)[0]
check('--published-path "$model" "$stage"' in publisher,
      "the verifier must record the installed path while hashing the staged file")
check('chown root:llama "$stage"' in publisher and 'mv -fT -- "$stage" "$model"' in publisher,
      "the publisher must secure the staged file before publishing it")
check(publisher.index('mv -fT -- "$stage" "$model"') <
      publisher.index('mv -fT -- "$receipt_dir/provenance.json" "$STATE_DIRECTORY/provenance.json"'),
      "the provenance receipt must replace the previous receipt only after model publication")
units = re.findall(r"systemd\.services\.llama-cpp[\w-]*model-fetch = \{.*?\n      \};", NIX, re.S)
check(len(units) == 3, "expected all three model fetch units")
provenance_directories = set()
for unit in units:
    check("repoPath" not in unit, "model-fetch unit references the repo checkout")
    directory = re.search(r'StateDirectory = "(aq-model-provenance-[\w-]+)";', unit)
    if directory is None:
        raise AssertionError("each fetcher must declare a provenance state directory")
    check('StateDirectoryMode = "0700";' in unit,
          "each fetcher needs a root-only provenance directory")
    provenance_directories.add(directory.group(1))
    check('publish_verified_model "$tmp" "$model"' in unit,
          "each fetcher must publish with the packaged verifier and its own state directory")
check(len(provenance_directories) == len(units), "fetcher provenance directories must be distinct")
sr_match = re.search(r"systemd\.services\.llama-cpp-small-resident-model-fetch = \{.*?\n      \};", NIX, re.S)
if sr_match is None:
    raise AssertionError("expected the small-resident fetch unit")
sr = sr_match.group(0)
check('"d /var/lib/llama-cpp/models 0750 root llama -"' in NIX, "model directory must be root-controlled and llama-readable")
check('StateDirectory = "llama-cpp";' not in NIX, "services must not recursively chown the root-controlled model parent")
check(
    NIX.count('StateDirectory = "llama-cpp/runtime";') + NIX.count('StateDirectory = ["llama-cpp/runtime"') == 4,
    "all llama services must use the nested writable runtime state directory",
)
check('check_model_directory "$model_dir" yes' in sr, "fetch must validate the destination tree")
check('trusted_model_file "$model"' in sr and 'cp --reflink=auto -- "$model" "$tmp"' in sr,
      "legacy files must be copied into a fresh inode before being verified")
check('trusted_model_file "$model"' in NIX[NIX.index('ExecCondition = pkgs.writeShellScript "llama-small-resident-verify"'):],
      "direct starts must reject files left writable by the old service")
check("systemd.paths.llama-cpp-small-resident" not in NIX and "PathExists = sr.model" not in NIX,
      "small-resident must not retrigger its fetcher while the model exists")

# behavior: valid GGUF passes + records provenance; non-GGUF and pickle headers fail
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    good = d / "good.gguf"
    good.write_bytes(b"GGUF" + b"\x03" * 2 * 1024 * 1024)
    prov = d / "prov"
    installed = d / "installed.gguf"
    r = subprocess.run(["bash", str(SCRIPT), "--hf-repo", "o/r", "--hf-commit", "abc", "--provenance-dir", str(prov),
                        "--published-path", str(installed), str(good)], capture_output=True, text=True)
    check(r.returncode == 0 and (prov / "provenance.json").is_file(), ("valid gguf", r.returncode, r.stderr))
    receipt = json.loads((prov / "provenance.json").read_text())
    check(receipt["model"] == "installed" and receipt["model_path"] == str(installed), "receipt must identify the installed file")
    check(receipt["sha256"] == hashlib.sha256(good.read_bytes()).hexdigest(), "receipt must hash the staged file")
    sentinel = d / "must-not-change"
    sentinel.write_text("unchanged")
    (prov / "provenance.json").unlink()
    (prov / "provenance.json").symlink_to(sentinel)
    r = subprocess.run(["bash", str(SCRIPT), "--hf-repo", "o/r", "--hf-commit", "abc", "--provenance-dir", str(prov), str(good)],
                       capture_output=True, text=True)
    check(r.returncode == 0 and sentinel.read_text() == "unchanged" and not (prov / "provenance.json").is_symlink(),
          ("provenance symlink must be replaced, not followed", r.returncode, r.stderr))
    bad = d / "bad.gguf"
    bad.write_bytes(b"NOPE" + b"\x00" * 2 * 1024 * 1024)
    r = subprocess.run(["bash", str(SCRIPT), "--provenance-dir", str(prov), str(bad)], capture_output=True, text=True)
    check(r.returncode == 1, ("bad magic must fail", r.returncode))
    pk = d / "pickle.gguf"
    pk.write_bytes(b"GGUF" + b"\x01\x80\x04\x95" + b"\x01" * 2 * 1024 * 1024)
    r = subprocess.run(["bash", str(SCRIPT), "--provenance-dir", str(prov), str(pk)], capture_output=True, text=True)
    check(r.returncode == 1 and "Pickle" in r.stderr, ("pickle must fail", r.returncode, r.stderr))

    fp = d / "straddle.gguf"  # bytes 18 00 41 spell "8004" only when the hex is concatenated
    fp.write_bytes(b"GGUF" + b"\x18\x00\x41" + b"\x01" * 2 * 1024 * 1024)
    r = subprocess.run(["bash", str(SCRIPT), "--provenance-dir", str(prov), str(fp)], capture_output=True, text=True)
    check(r.returncode == 0, ("byte-straddling hex must not look like a pickle", r.returncode, r.stderr))

print("test-model-safety-packaging: all checks passed")
