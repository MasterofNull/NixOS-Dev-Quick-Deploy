#!/usr/bin/env python3
"""Regression test: extensions/mcp_handlers.py must never add REPO_ROOT to sys.path.

When ai-hybrid-coordinator.service runs from /nix/store/<hash>-source with
REPO_ROOT pointing at a mutable live checkout, deriving sys.path entries from
REPO_ROOT causes live-checkout modules to shadow the Nix store closure.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CODE_ROOT = Path(__file__).resolve().parents[2]
MCP_HANDLERS = (
    CODE_ROOT
    / "ai-stack"
    / "mcp-servers"
    / "hybrid-coordinator"
    / "extensions"
    / "mcp_handlers.py"
)

_LOADER_SNIPPET = r"""
import importlib.util
import json
import os
import sys
import types
from pathlib import Path

_noop_init = lambda self, *a, **kw: None
# Stub non-stdlib / sibling modules so mcp_handlers imports cleanly under plain CI python3
for mod_name, attrs in (
    ("mcp", {}),
    (
        "mcp.types",
        {
            "TextContent": type("TextContent", (), {"__init__": _noop_init}),
            "Tool": type("Tool", (), {"__init__": _noop_init}),
        },
    ),
    (
        "tooling_manifest",
        {"build_tooling_manifest": lambda *a, **kw: {}, "workflow_tool_catalog": lambda *a, **kw: []},
    ),
    (
        "memory_manager",
        {
            "coerce_memory_summary": lambda *a, **kw: "",
            "normalize_memory_type": lambda *a, **kw: "semantic",
            "validate_memory_content": lambda *a, **kw: True,
        },
    ),
):
    if mod_name not in sys.modules:
        m = types.ModuleType(mod_name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[mod_name] = m

spec = importlib.util.spec_from_file_location("mcp_handlers_under_test", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

print(
    json.dumps(
        {
            "code_root": str(mod._CODE_ROOT),
            "repo_root": str(mod._REPO_ROOT),
            "shared_path": mod._SHARED_PATH,
            "local_agents_path": mod._LOCAL_AGENTS_PATH,
            "aq_qa_script": str(mod._AQ_QA_SCRIPT),
            "sys_path": list(sys.path),
        }
    )
)
"""


class TestMcpHandlersSysPathIsolation(unittest.TestCase):
    def _import_in_subprocess(self, env_overrides: dict[str, str | None]) -> dict:
        env = os.environ.copy()
        for key, value in env_overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        proc = subprocess.run(
            [sys.executable, "-c", _LOADER_SNIPPET, str(MCP_HANDLERS)],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"mcp_handlers import failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        # Filter to the final JSON line (module prints a warning if local-agents deps are absent)
        json_line = proc.stdout.strip().splitlines()[-1]
        return json.loads(json_line)

    def test_repo_root_never_inserted_into_sys_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="fake-repo-root-") as tmpdir:
            fake_repo = Path(tmpdir).resolve()
            canary_dir = fake_repo / "ai-stack" / "local-agents"
            canary_dir.mkdir(parents=True)
            sentinel = fake_repo / "SHADOWED_IMPORT"
            (canary_dir / "tool_registry.py").write_text(
                f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('shadowed')\n"
                "raise RuntimeError('REPO_ROOT tool_registry shadowed _CODE_ROOT')\n",
                encoding="utf-8",
            )
            (fake_repo / "ai-stack" / "mcp-servers" / "shared").mkdir(parents=True)

            result = self._import_in_subprocess({"REPO_ROOT": str(fake_repo)})

            self.assertFalse(
                sentinel.exists(),
                "Canary tool_registry.py under REPO_ROOT was imported instead of _CODE_ROOT",
            )
            self.assertEqual(Path(result["code_root"]).resolve(), CODE_ROOT.resolve())
            self.assertEqual(Path(result["repo_root"]).resolve(), fake_repo)
            self.assertEqual(
                result["shared_path"],
                str(CODE_ROOT.resolve() / "ai-stack" / "mcp-servers"),
            )
            self.assertEqual(
                result["local_agents_path"],
                str(CODE_ROOT.resolve() / "ai-stack" / "local-agents"),
            )
            self.assertIn(result["shared_path"], result["sys_path"])
            self.assertIn(result["local_agents_path"], result["sys_path"])

            # _AQ_QA_SCRIPT must still honor REPO_ROOT for live git/qa ops
            self.assertEqual(
                Path(result["aq_qa_script"]).resolve(),
                fake_repo / "scripts" / "ai" / "aq-qa",
            )

            # No sys.path entry may point inside REPO_ROOT
            fake_prefix = str(fake_repo)
            leaked = [
                entry
                for entry in result["sys_path"]
                if entry and (entry == fake_prefix or entry.startswith(fake_prefix + os.sep))
            ]
            self.assertEqual(
                leaked,
                [],
                f"REPO_ROOT leaked into sys.path: {leaked}",
            )

    def test_fallback_when_repo_root_unset(self) -> None:
        result = self._import_in_subprocess({"REPO_ROOT": None})
        self.assertEqual(Path(result["code_root"]).resolve(), CODE_ROOT.resolve())
        self.assertEqual(Path(result["repo_root"]).resolve(), CODE_ROOT.resolve())
        self.assertIn(result["shared_path"], result["sys_path"])
        self.assertIn(result["local_agents_path"], result["sys_path"])

    def test_shim_security_path_never_uses_repo_root(self) -> None:
        shim_loader = r"""
import json, sys, types
from pathlib import Path

_noop_init = lambda self, *a, **kw: None
for mod_name, attrs in (
    ("mcp", {}),
    ("mcp.types", {"TextContent": type("TextContent", (), {"__init__": _noop_init}), "Tool": type("Tool", (), {"__init__": _noop_init})}),
    ("tooling_manifest", {"build_tooling_manifest": lambda *a, **kw: {}, "workflow_tool_catalog": lambda *a, **kw: []}),
    ("memory_manager", {"coerce_memory_summary": lambda *a, **kw: "", "normalize_memory_type": lambda *a, **kw: "semantic", "validate_memory_content": lambda *a, **kw: True}),
):
    if mod_name not in sys.modules:
        m = types.ModuleType(mod_name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[mod_name] = m

sys.path.insert(0, sys.argv[1])
import mcp_handlers
print(json.dumps({"security_path": mcp_handlers._SECURITY_PATH, "sys_path": list(sys.path)}))
"""
        with tempfile.TemporaryDirectory(prefix="fake-repo-shim-") as tmpdir:
            fake_repo = Path(tmpdir).resolve()
            sec_dir = fake_repo / "ai-stack" / "security"
            sec_dir.mkdir(parents=True)
            sentinel = fake_repo / "SHADOWED_SECURITY"
            (sec_dir / "mcp_schema_pin.py").write_text(
                f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('shadowed')\n"
                "raise RuntimeError('REPO_ROOT mcp_schema_pin shadowed _CODE_ROOT')\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["REPO_ROOT"] = str(fake_repo)
            proc = subprocess.run(
                [sys.executable, "-c", shim_loader, str(MCP_HANDLERS.parents[1])],
                capture_output=True,
                text=True,
                env=env,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"shim import failed:\n{proc.stderr}")
            self.assertFalse(sentinel.exists(), "Canary mcp_schema_pin.py under REPO_ROOT was imported")
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(data["security_path"], str(CODE_ROOT.resolve() / "ai-stack" / "security"))
            fake_prefix = str(fake_repo)
            leaked = [e for e in data["sys_path"] if e and (e == fake_prefix or e.startswith(fake_prefix + os.sep))]
            self.assertEqual(leaked, [], f"REPO_ROOT leaked into shim sys.path: {leaked}")


if __name__ == "__main__":
    unittest.main()
