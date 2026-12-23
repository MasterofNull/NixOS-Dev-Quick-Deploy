---
name: rea-reverse-engineering
description: "BLOCKED: no runnable rea executable on this host (upstream @morluto/rea is macOS/Hopper-only). Reverse-engineering workflow (JS/Electron, .NET, native binaries under a bwrap no-net sandbox) to use only after the intake is re-opened and a Linux-capable server is packaged."
---

# REA: Reverse Engineer Anything Skill

> **STATUS: BLOCKED (as of 2026-12-09).** The registry candidate state is `blocked-missing-package`; `scripts/ai/mcp-rea-sandboxed` rejects at the admission gate, and the `rea` MCP server fails to connect. Root cause (docs/harness-first/evidence/2026-11-07-gate-lane-findings.md, item 6): nothing installs a `rea` executable, and the upstream npm package `@morluto/rea` is reverse-engineering automation for Hopper Disassembler. It needs macOS 12+ and the proprietary Hopper app, has no Linux package, does not expose the allowlisted tools below, and the recorded integrity pin matches neither the tarball nor npm's sha512. Do not try to run the commands in this skill until a Linux-capable REA server is packaged with a correct pin and an end-to-end launch test; the owner decides whether to drop the `rea` MCP entries or name a replacement. This skill is kept as the intended workflow, not a working one.

## Purpose

Use this skill when reverse engineering, decompiling, or inspecting native binaries, Electron/JavaScript applications, .NET assemblies, or runtime software behavior for the software dev factory.

REA connects the agentic software dev factory to deep local reverse engineering capabilities across three layers:
1. **JavaScript & Electron Applications**: Extracts modules, imports, Electron preload/IPC boundaries, and state without running untrusted code.
2. **.NET Assemblies**: Decompiles CIL bytecode, recovers types, methods, and structure.
3. **Native Binaries (x86/x64/ARM/DOS)**: Deep disassembly, decompilation, and pseudocode recovery via local analysis engines (Ghidra, Hopper, IDA).

## Tools & Tool Allowlist

The capability intake registry declares the following approved tools for REA:
- `analyze_javascript_application`: Recovers modules, imports, and IPC channels from JS/ASAR packages.
- `analyze_dotnet_assembly`: Decompiles and extracts classes/methods from .NET PE binaries.
- `analyze_native_binary`: Disassembles and decompiles native machine code into pseudocode.
- `rea_session_evidence`: Emits structured reverse engineering findings and reconstruction proofs.

## Hard Rules & Sandboxing

1. **Local-Only Analysis**:
   - All reverse engineering operations MUST execute locally. Never upload target binaries, keys, or disassembled assets to external cloud APIs or unapproved endpoints.
2. **Quarantine Scratchpad Isolation**:
   - Targets under examination must be placed in a dedicated scratchpad directory:
     `<appDataDir>/brain/<conversation-id>/scratch/rea-targets/` or isolated `/tmp/rea-quarantine/`.
   - Never decompile or mutate live host binaries in place.
3. **Secret & Credential Masking**:
   - Ambient environment credentials (`SOPS_*`, SSH agent sockets, `/run/secrets/*`) are strictly scrubbed from decompilation sub-processes.
4. **License & Ethical Use**:
   - REA analysis is strictly for lawful interoperability, defect remediation, security analysis, and software development factory reconstruction of approved targets.

## Usage & Commands

Audit candidate status:
```bash
scripts/ai/aq-capability-intake audit rea-reverse-engineering --json
```

Launcher: `scripts/ai/mcp-rea-sandboxed <cmd...>` is a launcher, not an analyzer CLI. It runs the admission gate, then execs `<cmd...>` inside `aq-confine --profile mcp-readonly --stdio --net none --scratch` (stdin/stdout pass through for the MCP stdio protocol). The MCP entry runs it as `mcp-rea-sandboxed rea mcp` (rea 7.x serves MCP over stdio from `rea mcp`; `--transport` is not a rea flag). The `analyze_*` names above are MCP tools served by the REA server, not subcommands of the launcher:
```bash
scripts/ai/mcp-rea-sandboxed rea mcp   # starts the MCP server (needs the rea-agents package on PATH)
```

## References

- Capability Registry: `config/agent-capability-intake-candidates.json`
- Intake Audit CLI: `scripts/ai/aq-capability-intake`
- Upstream: `https://github.com/morluto/rea`
