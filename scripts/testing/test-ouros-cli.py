#!/usr/bin/env python3
"""Check the Ouros launcher and its packaged compatibility links."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/system/ouros"


def main() -> None:
    bash = shutil.which("bash")
    assert bash is not None
    subprocess.run(["bash", "-n", CLI], check=True)
    with tempfile.TemporaryDirectory() as directory:
        def run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [bash, CLI, *args],
                env={**os.environ, "PATH": directory},
                capture_output=True,
                text=True,
                check=False,
            )

        help_text = run("--help")
        assert help_text.returncode == 0 and "Start & Learn" in help_text.stdout
        listing = run("--list")
        assert listing.returncode == 0 and "maint" in listing.stdout.splitlines()
        version = run("--version")
        assert version.returncode == 0 and version.stdout.startswith("ouros ")
        unknown = run("missing")
        assert unknown.returncode == 2 and "unknown command" in unknown.stderr
        print("PASS syntax, help, list, version, unknown command")

        for target, command, flag in (
            ("ouros-maint-brief", "maint", "--json"),
            ("aq-foo-tool", "foo-tool", "--bar"),
        ):
            stub = Path(directory) / target
            stub.write_text(f"#!{bash}\nprintf '%s\\n' {target} \"$@\"\n")
            stub.chmod(0o755)
            result = run(command, flag)
            assert result.returncode == 0
            assert result.stdout == f"{target}\n{flag}\n"
        print("PASS exact dispatch arguments")

    module = (ROOT / "nix/modules/core/ouros-branding.nix").read_text()
    assert 'scripts/system/ouros} "$out/bin/ouros"' in module
    assert 'for bin in "$out"/bin/aq-*' in module
    assert "ouros-''${base#aq-}" in module
    assert 'ln -s "$(basename "$bin")" "$alias"' in module
    print("PASS Nix install and compatibility links")


if __name__ == "__main__":
    main()
