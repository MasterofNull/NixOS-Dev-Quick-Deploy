#!/usr/bin/env python3
"""Regression guard: inline onclick handlers in dashboard.html must not call IIFE-trapped functions.

Parses dashboard.html for inline onclick="fnName(...)" handlers and assets/dashboard.js for
IIFE-scoped function definitions. Fails if any onclick handler calls a function defined inside
an IIFE that is neither defined at top-level global scope nor exported via window.<fn> = or
globalThis.<fn> =.
"""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(os.environ.get("DASHBOARD_TRUTH_ROOT") or Path(__file__).resolve().parents[2])
DASHBOARD_HTML = REPO_ROOT / "dashboard.html"
DASHBOARD_JS = REPO_ROOT / "assets" / "dashboard.js"

_JS_KEYWORDS = frozenset({
    "if",
    "for",
    "while",
    "switch",
    "catch",
    "return",
    "function",
    "typeof",
    "void",
    "new",
    "delete",
    "throw",
    "await",
})

_ONCLICK_ATTR_RE = re.compile(r"""\bonclick\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_CALL_RE = re.compile(r"""(?<!\.)\b(?:(?:window|globalThis)\.)?([A-Za-z_$][A-Za-z0-9_$]*)\s*\(""")
_EXPORT_RE = re.compile(r"""\b(?:window|globalThis)\.([A-Za-z_$][A-Za-z0-9_$]*)\s*=""")
_FUNC_DECL_RE = re.compile(r"""\b(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(""")
_FUNC_VAR_RE = re.compile(
    r"""\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][A-Za-z0-9_$]*\s*=>)"""
)
_IIFE_HEAD_RE = re.compile(
    r"""\(\s*(?:async\s+)?(?:function(?:\s+[A-Za-z_$][A-Za-z0-9_$]*)?\s*\([^)]*\)|\([^)]*\)\s*=>)\s*\{"""
)


def _strip_js_comments_and_strings(js_source: str) -> str:
    """Replace JS comments and string/template contents with spaces, preserving indices and newlines."""
    out: list[str] = []
    n = len(js_source)
    i = 0
    while i < n:
        ch = js_source[i]
        nxt = js_source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            while i < n and js_source[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            out.append(" ")
            out.append(" ")
            i += 2
            while i < n:
                if js_source[i] == "*" and i + 1 < n and js_source[i + 1] == "/":
                    out.append(" ")
                    out.append(" ")
                    i += 2
                    break
                out.append("\n" if js_source[i] == "\n" else " ")
                i += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                cur = js_source[i]
                if cur == "\\" and i + 1 < n:
                    out.append(" ")
                    out.append("\n" if js_source[i + 1] == "\n" else " ")
                    i += 2
                    continue
                if cur == quote:
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if cur == "\n" else " ")
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def extract_onclick_functions(html_source: str) -> set[str]:
    """Return function identifiers invoked directly by inline onclick handlers."""
    called: set[str] = set()
    for match in _ONCLICK_ATTR_RE.finditer(html_source):
        expr = match.group(1) if match.group(1) is not None else (match.group(2) or "")
        for call in _CALL_RE.finditer(expr):
            name = call.group(1)
            if name not in _JS_KEYWORDS:
                called.add(name)
    return called


def find_iife_spans(cleaned_js: str) -> list[tuple[int, int]]:
    """Locate (start, end) character spans of top-level IIFE blocks in comment/string-stripped JS."""
    spans: list[tuple[int, int]] = []
    depth = 0
    i = 0
    n = len(cleaned_js)
    while i < n:
        ch = cleaned_js[i]
        if depth == 0 and ch == "(":
            head = _IIFE_HEAD_RE.match(cleaned_js, i)
            if head is not None:
                brace_open = head.end() - 1
                inner_depth = 1
                j = brace_open + 1
                while j < n and inner_depth > 0:
                    if cleaned_js[j] == "{":
                        inner_depth += 1
                    elif cleaned_js[j] == "}":
                        inner_depth -= 1
                    j += 1
                spans.append((brace_open, j))
                i = j
                continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        i += 1
    return spans


def find_trapped_onclick_handlers(html_source: str, js_source: str) -> list[str]:
    """Return sorted onclick function names defined inside an IIFE without a window/globalThis export."""
    cleaned = _strip_js_comments_and_strings(js_source)
    iife_spans = find_iife_spans(cleaned)
    if not iife_spans:
        return []

    def _in_any_iife(pos: int) -> bool:
        return any(start <= pos < end for start, end in iife_spans)

    iife_defs: set[str] = set()
    global_defs: set[str] = set()
    for pattern in (_FUNC_DECL_RE, _FUNC_VAR_RE):
        for match in pattern.finditer(cleaned):
            name = match.group(1)
            if _in_any_iife(match.start()):
                iife_defs.add(name)
            else:
                global_defs.add(name)

    exports = {m.group(1) for m in _EXPORT_RE.finditer(cleaned)}
    onclick_fns = extract_onclick_functions(html_source)

    return sorted(
        fn for fn in onclick_fns if fn in iife_defs and fn not in global_defs and fn not in exports
    )


class TestDashboardOnclickExports(unittest.TestCase):
    def test_detects_iife_trapped_onclick(self) -> None:
        html = '<button onclick="hiddenHandler(1)">Go</button>'
        js = """
        (function () {
          function hiddenHandler(x) { return x; }
        })();
        """
        self.assertEqual(find_trapped_onclick_handlers(html, js), ["hiddenHandler"])

    def test_allows_window_and_globalthis_exported_iife_fns(self) -> None:
        html = """
        <button onclick="exportedViaWindow()">A</button>
        <button onclick="exportedViaGlobalThis()">B</button>
        """
        js = """
        (function () {
          async function exportedViaWindow() {}
          const exportedViaGlobalThis = () => {};
          window.exportedViaWindow = exportedViaWindow;
          globalThis.exportedViaGlobalThis = exportedViaGlobalThis;
        })();
        """
        self.assertEqual(find_trapped_onclick_handlers(html, js), [])

    def test_ignores_method_calls_and_comments(self) -> None:
        html = '<button onclick="navigator.clipboard.writeText(\'ok\')">Copy</button>'
        js = """
        (function () {
          // function writeText() {}
          function helper() {}
        })();
        """
        self.assertEqual(find_trapped_onclick_handlers(html, js), [])

    def test_dashboard_repo_has_no_iife_trapped_onclick_handlers(self) -> None:
        html_source = DASHBOARD_HTML.read_text(encoding="utf-8")
        js_source = DASHBOARD_JS.read_text(encoding="utf-8")
        trapped = find_trapped_onclick_handlers(html_source, js_source)
        self.assertEqual(
            trapped,
            [],
            f"dashboard.html onclick handlers call IIFE-scoped functions missing window.* export: {trapped}",
        )


if __name__ == "__main__":
    unittest.main()
