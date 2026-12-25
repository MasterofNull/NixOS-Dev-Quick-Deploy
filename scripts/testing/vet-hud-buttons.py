#!/usr/bin/env python3
"""Automated vetter for Ouros Quickshell HUD (shell.qml inside nix/home/base.nix).

Validates:
  1. Every toggleMenu("...") call has a matching visible: root.activeMenu === "..." panel.
  2. Every launchDetached([...]), runAction(..., [...]), Quickshell.execDetached([...]),
     and toggleCustomButton(...) command (outer + inner terminal/shell commands) resolves
     to an executable on $PATH, /run/current-system/sw/bin, ~/.nix-profile/bin,
     /etc/profiles/per-user/$USER/bin, or packaged in ouros-branding.nix / base.nix.
  3. Every HTTP URL (dashboardUrl, activeDefenseUrl, etc.) returns HTTP 200 live.
  4. Prints a full PASS/FAIL table of every ActionBtn in shell.qml.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
BASE_NIX = REPO_ROOT / "nix" / "home" / "base.nix"
BRANDING_NIX = REPO_ROOT / "nix" / "modules" / "core" / "ouros-branding.nix"

SHELL_BUILTINS = {
    "export",
    "exec",
    "read",
    "echo",
    "true",
    "false",
    "cd",
    "test",
    "[",
    "[[",
    "if",
    "then",
    "else",
    "fi",
    "for",
    "do",
    "done",
    "while",
    "set",
    "unset",
    "exit",
    "return",
    "source",
    ".",
}


def extract_shell_qml(base_nix_text: str) -> tuple[str, int]:
    """Extract the text = '' ... ''; block for quickshell/ouros/shell.qml and its start line."""
    m = re.search(
        r'xdg\.configFile\."quickshell/ouros/shell\.qml"\s*=\s*\{.*?text\s*=\s*\'\'\n(.*?)\n\s*\'\';',
        base_nix_text,
        re.DOTALL,
    )
    if not m:
        raise RuntimeError("Could not locate xdg.configFile.\"quickshell/ouros/shell.qml\" text block in base.nix")
    start_line = base_nix_text[: m.start(1)].count("\n") + 1
    return m.group(1), start_line


def extract_port_registry(base_nix_text: str) -> dict[str, int]:
    ports: dict[str, int] = {}
    m = re.search(r"defaultPortRegistry\s*=\s*\{(.*?)\};", base_nix_text, re.DOTALL)
    if m:
        for pm in re.finditer(r"([A-Za-z0-9_]+)\s*=\s*(\d+)\s*;", m.group(1)):
            ports[pm.group(1)] = int(pm.group(2))
    return ports


def discover_packaged_bins(base_nix_text: str, branding_nix_text: str) -> set[str]:
    bins: set[str] = set()
    for m in re.finditer(r'\$out/bin/([A-Za-z0-9_.-]+)', branding_nix_text):
        bins.add(m.group(1))
    for m in re.finditer(r'writeShellScriptBin\s+"([A-Za-z0-9_.-]+)"', base_nix_text):
        bins.add(m.group(1))
    for m in re.finditer(r'\$out/bin/([A-Za-z0-9_.-]+)', base_nix_text):
        bins.add(m.group(1))
    return bins


def resolve_binary(name: str, packaged_bins: set[str]) -> tuple[bool, str]:
    if not name or name in SHELL_BUILTINS:
        return True, "builtin"
    if name == "root.telemetryBin":
        if "ouros-quickshell-telemetry" in packaged_bins:
            return True, "nix:ourosQuickshellTelemetry"
        name = "ouros-quickshell-telemetry"
    if name.startswith("${") or name.startswith("''${"):
        # e.g. ${EDITOR:-nano}
        m_fb = re.search(r":-([A-Za-z0-9_.-]+)\}", name)
        if m_fb:
            return resolve_binary(m_fb.group(1), packaged_bins)
        return True, "env-var"

    hit = shutil.which(name)
    if hit:
        return True, hit

    user = os.environ.get("USER", "hyperd")
    search_dirs = [
        Path("/run/current-system/sw/bin"),
        Path.home() / ".nix-profile" / "bin",
        Path(f"/etc/profiles/per-user/{user}/bin"),
        Path("/usr/bin"),
        Path("/bin"),
    ]
    for d in search_dirs:
        cand = d / name
        if cand.is_file() and os.access(cand, os.X_OK):
            return True, str(cand)

    if name in packaged_bins:
        return True, "nix-packaged"

    return False, "MISSING"


def parse_qml_array_tokens(arr_body: str) -> list[str]:
    """Parse a QML string/ident array body like `["cosmic-term", "-e", "btop"]` into tokens."""
    tokens: list[str] = []
    i = 0
    n = len(arr_body)
    while i < n:
        while i < n and arr_body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        if arr_body[i] in ('"', "'"):
            q = arr_body[i]
            i += 1
            buf: list[str] = []
            while i < n:
                ch = arr_body[i]
                if ch == "\\" and i + 1 < n:
                    buf.append(arr_body[i + 1])
                    i += 2
                    continue
                if ch == q:
                    i += 1
                    break
                buf.append(ch)
                i += 1
            tokens.append("".join(buf))
        else:
            start = i
            depth = 0
            while i < n:
                ch = arr_body[i]
                if ch in "([":
                    depth += 1
                elif ch in ")]":
                    depth = max(0, depth - 1)
                elif ch == "," and depth == 0:
                    break
                i += 1
            tok = arr_body[start:i].strip()
            if tok:
                tokens.append(tok)
    return tokens


def extract_binaries_from_shell_script(script: str) -> list[str]:
    """Extract primary command binaries invoked inside a `bash -c / -lc` string."""
    found: list[str] = []
    # Split on ; && ||
    for raw_chunk in re.split(r";|&&|\|\|", script):
        chunk = raw_chunk.strip()
        if not chunk:
            continue
        # Remove leading env assignments or `exec`
        try:
            parts = shlex.split(chunk)
        except ValueError:
            parts = chunk.split()
        idx = 0
        while idx < len(parts):
            tok = parts[idx]
            if tok == "exec":
                idx += 1
                continue
            if "=" in tok and not tok.startswith("-") and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok):
                idx += 1
                continue
            if tok in SHELL_BUILTINS:
                break
            if re.match(r"^[A-Za-z0-9_./-]+$", tok) or tok.startswith(("''${", "${")):
                found.append(tok)
            break
    return found


def extract_binaries_from_cmd_tokens(tokens: list[str]) -> list[str]:
    if not tokens:
        return []
    bins: list[str] = []
    first = tokens[0]
    bins.append(first)

    # Unwrap terminal launcher: cosmic-term -e <inner...>
    if first == "cosmic-term" and "-e" in tokens:
        e_idx = tokens.index("-e")
        inner = tokens[e_idx + 1 :]
        if inner:
            inner_bin = inner[0]
            bins.append(inner_bin)
            if inner_bin in ("bash", "sh") and len(inner) >= 3 and inner[1] in ("-c", "-lc"):
                bins.extend(extract_binaries_from_shell_script(inner[2]))
    elif first in ("bash", "sh") and len(tokens) >= 3 and tokens[1] in ("-c", "-lc"):
        bins.extend(extract_binaries_from_shell_script(tokens[2]))

    # Deduplicate preserving order
    dedup: list[str] = []
    for b in bins:
        if b not in dedup:
            dedup.append(b)
    return dedup


def extract_balanced_block(text: str, open_idx: int, open_ch: str, close_ch: str) -> tuple[str, int]:
    depth = 0
    in_str: str | None = None
    i = open_idx
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ('"', "'"):
                in_str = ch
            elif ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0:
                    return text[open_idx + 1 : i], i
        i += 1
    return text[open_idx + 1 :], n - 1


def resolve_nix_ports(text: str, ports: dict[str, int]) -> str:
    def _repl(m: re.Match[str]) -> str:
        key = m.group(1)
        return str(ports.get(key, 8889))

    return re.sub(r'\$\{toString\s*\(getRegistryPort\s*"([^"]+)"\)\}', _repl, text)


def probe_url(url: str, timeout: float = 5.0) -> tuple[bool, str]:
    if not url.startswith(("http://", "https://")):
        return False, "ERR (unsupported scheme)"
    last_err = ""
    for _ in range(2):
        try:
            req = urllib.request.Request(url, method="GET")  # noqa: S310
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                ok = 200 <= resp.status < 400
                return ok, f"HTTP {resp.status}"
        except urllib.error.HTTPError as e:
            return False, f"HTTP {e.code}"
        except Exception as e:
            last_err = f"ERR ({type(e).__name__}: {e})"
    return False, last_err


def extract_commands_in_snippet(snippet: str) -> list[tuple[str, list[str]]]:
    """Return list of (kind, tokens) for all command invocations in a QML snippet."""
    cmds: list[tuple[str, list[str]]] = []
    # launchDetached([...]) and Quickshell.execDetached([...])
    for kind, pat in (
        ("launchDetached", r"launchDetached\s*\(\s*\["),
        ("execDetached", r"Quickshell\.execDetached\s*\(\s*\["),
    ):
        for m in re.finditer(pat, snippet):
            arr_start = m.end() - 1
            arr_body, _ = extract_balanced_block(snippet, arr_start, "[", "]")
            tokens = parse_qml_array_tokens(arr_body)
            if tokens:
                cmds.append((kind, tokens))

    # runAction("label", [...])
    for m in re.finditer(r"runAction\s*\(", snippet):
        call_body, _ = extract_balanced_block(snippet, m.end() - 1, "(", ")")
        b_idx = call_body.find("[")
        if b_idx != -1:
            arr_body, _ = extract_balanced_block(call_body, b_idx, "[", "]")
            tokens = parse_qml_array_tokens(arr_body)
            if tokens:
                cmds.append(("runAction", tokens))

    # toggleCustomButton("id", "icon", "label", "cmdStr")
    for m in re.finditer(r"toggleCustomButton\s*\(", snippet):
        prefix = snippet[max(0, m.start() - 16) : m.start()]
        if "function" in prefix:
            continue
        call_body, _ = extract_balanced_block(snippet, m.end() - 1, "(", ")")
        args = parse_qml_array_tokens(call_body)
        if len(args) >= 4:
            try:
                tokens = shlex.split(args[3])
            except ValueError:
                tokens = args[3].split()
            if tokens:
                cmds.append(("customButton", tokens))

    # Helpers that wrap binaries directly
    if "adjustVolume(" in snippet:
        cmds.append(("adjustVolume", ["wpctl"]))
    if "toggleFocusProfile(" in snippet:
        cmds.append(("toggleFocusProfile", ["ouros-power"]))
    if "setHudKv(" in snippet:
        cmds.append(("setHudKv", ["root.telemetryBin"]))

    return cmds


def extract_action_buttons(qml: str, start_line: int) -> list[dict[str, Any]]:
    buttons: list[dict[str, Any]] = []
    for m in re.finditer(r"\bActionBtn\s*\{", qml):
        # Skip the component definition itself (`component ActionBtn: Rectangle {`)
        prefix = qml[max(0, m.start() - 25) : m.start()]
        if "component" in prefix:
            continue
        brace_idx = m.end() - 1
        body, _ = extract_balanced_block(qml, brace_idx, "{", "}")
        line_no = start_line + qml[: m.start()].count("\n")

        # Extract text property
        tm = re.search(r'\btext\s*:\s*("([^"]*)"|[^\n;\}]+)', body)
        label = tm.group(2) if (tm and tm.group(2) is not None) else (tm.group(1).strip() if tm else "<dynamic>")

        # Extract toggleMenu calls inside button
        menus = re.findall(r'toggleMenu\s*\(\s*"([^"]+)"', body)
        cmds = extract_commands_in_snippet(body)
        is_ui_only = (
            not cmds
            and not menus
            and any(k in body for k in ("closeMenu()", "settingsTab", "activeMenu", "resolvedExpanded"))
        )
        buttons.append(
            {
                "line": line_no,
                "label": label,
                "menus": menus,
                "cmds": cmds,
                "ui_only": is_ui_only,
                "body": body,
            }
        )
    return buttons


def main() -> int:
    parser = argparse.ArgumentParser(description="Vet Ouros Quickshell HUD menus, binaries, URLs, and buttons.")
    parser.add_argument("--skip-http", action="store_true", help="Skip live HTTP probing of dashboard URLs")
    args = parser.parse_args()

    base_text = BASE_NIX.read_text(encoding="utf-8")
    branding_text = BRANDING_NIX.read_text(encoding="utf-8") if BRANDING_NIX.is_file() else ""
    ports = extract_port_registry(base_text)
    packaged_bins = discover_packaged_bins(base_text, branding_text)
    qml, qml_start_line = extract_shell_qml(base_text)

    failures: list[str] = []

    # 1. Menu integrity check
    toggled_menus = sorted(set(re.findall(r'toggleMenu\s*\(\s*"([^"]+)"', qml)))
    panel_menus = sorted(set(re.findall(r'visible\s*:\s*root\.activeMenu\s*===\s*"([^"]+)"', qml)))
    panel_set = set(panel_menus)

    print("=== 1. MENU PANELS ===")
    for menu in toggled_menus:
        ok = menu in panel_set
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] toggleMenu({menu!r}) -> panel {'FOUND' if ok else 'MISSING'}")
        if not ok:
            failures.append(f"Dead menu toggleMenu({menu!r}): no matching visible panel")
    for panel in panel_menus:
        if panel not in toggled_menus:
            print(f"  [WARN] Panel {panel!r} has no toggleMenu() caller")

    # 2. Global command & binary check across entire shell.qml
    all_cmds = extract_commands_in_snippet(qml)
    bin_results: dict[str, tuple[bool, str]] = {}
    for _, tokens in all_cmds:
        for b in extract_binaries_from_cmd_tokens(tokens):
            if b not in bin_results:
                bin_results[b] = resolve_binary(b, packaged_bins)

    print("\n=== 2. COMMAND BINARIES ===")
    for b in sorted(bin_results):
        ok, where = bin_results[b]
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {b:<28} -> {where}")
        if not ok:
            failures.append(f"Missing binary: {b}")

    # 3. URL live HTTP probes
    urls: dict[str, str] = {}
    for m in re.finditer(
        r'readonly\s+property\s+string\s+([A-Za-z0-9_]*Url)\s*:\s*"(.*)"\s*$',
        qml,
        re.MULTILINE,
    ):
        urls[m.group(1)] = resolve_nix_ports(m.group(2), ports)

    print("\n=== 3. SERVICE URL PROBES ===")
    for name, url in urls.items():
        if args.skip_http:
            print(f"  [SKIP] {name:<20} {url}")
            continue
        ok, detail = probe_url(url)
        status = "PASS" if ok else "FAIL"
        print(f"  [{status}] {name:<20} {url:<36} -> {detail}")
        if not ok:
            failures.append(f"URL probe failed for {name} ({url}): {detail}")

    # 4. Full ActionBtn table
    buttons = extract_action_buttons(qml, qml_start_line)
    print(f"\n=== 4. ACTION BUTTONS ({len(buttons)} total) ===")
    print(f"  {'LINE':<6} {'STATUS':<6} {'BUTTON LABEL':<32} {'ACTION / BINARIES'}")
    print(f"  {'-'*6} {'-'*6} {'-'*32} {'-'*44}")
    for btn in buttons:
        btn_ok = True
        details: list[str] = []

        for menu in btn["menus"]:
            m_ok = menu in panel_set
            btn_ok = btn_ok and m_ok
            details.append(f"menu:{menu}({'ok' if m_ok else 'MISSING'})")

        for _kind, tokens in btn["cmds"]:
            extracted = extract_binaries_from_cmd_tokens(tokens)
            for b in extracted:
                b_ok, _ = bin_results.get(b, resolve_binary(b, packaged_bins))
                btn_ok = btn_ok and b_ok
                details.append(f"{b}{'' if b_ok else '(MISSING)'}")

        if not details:
            if btn["ui_only"]:
                details.append("ui-state")
            else:
                details.append("no-op?")
                btn_ok = False

        status = "PASS" if btn_ok else "FAIL"
        lbl = btn["label"].replace("\n", " ")[:31]
        detail_str = ", ".join(dict.fromkeys(details))
        print(f"  L{btn['line']:<5} {status:<6} {lbl:<32} {detail_str}")
        if not btn_ok:
            failures.append(f"ActionBtn L{btn['line']} ({lbl!r}) failed: {detail_str}")

    print("\n=== SUMMARY ===")
    print(
        f"  Menus: {len(toggled_menus)} checked | "
        f"Binaries: {len(bin_results)} checked | "
        f"URLs: {len(urls)} checked | "
        f"ActionBtns: {len(buttons)} checked | "
        f"Failures: {len(failures)}"
    )
    if failures:
        print("  FAILURES:")
        for f in failures:
            print(f"    - {f}")
        return 1
    print("  ALL CHECKS PASSED (100%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
