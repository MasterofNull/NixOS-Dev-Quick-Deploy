#!/usr/bin/env python3
"""Generate and serve a review page for eval results.

Reads the workspace directory, discovers runs (directories with outputs/),
embeds output data into a self-contained HTML page, and serves it via
a tiny HTTP server. Feedback auto-saves to feedback.json in the workspace.

Usage:
    python generate_review.py <workspace-path> [--port PORT] [--skill-name NAME]
    python generate_review.py <workspace-path> --previous-workspace /path/to/old/workspace
    python generate_review.py render-eval-review --eval-set FILE --skill-name N --description D --run-id ID --out PATH

No dependencies beyond the Python stdlib are required.
"""

import argparse
import base64
import contextlib
import fcntl
import json
import mimetypes
import os
import re
import stat
import sys
import tempfile
import webbrowser
from functools import partial
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import cast

# Files to exclude from output listings
METADATA_FILES = {"transcript.md", "user_notes.md", "metrics.json"}

# Extensions we render as inline text
TEXT_EXTENSIONS = {
    ".txt", ".md", ".json", ".csv", ".py", ".js", ".ts", ".tsx", ".jsx",
    ".yaml", ".yml", ".xml", ".html", ".css", ".sh", ".rb", ".go", ".rs",
    ".java", ".c", ".cpp", ".h", ".hpp", ".sql", ".r", ".toml",
}

# Extensions we render as inline images
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}

# MIME type overrides for common types
MIME_OVERRIDES = {
    ".svg": "image/svg+xml",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# Resource budgets: every page request re-reads the workspace, so each limit is enforced before reading.
MAX_TEXT_FULL = 1 << 20            # text up to this size is embedded whole
MAX_TEXT_PREVIEW = 64 << 10        # larger text gets this many leading bytes
MAX_BINARY_EMBED = 2 << 20         # images/pdf/binary larger than this are listed, not embedded
MAX_WORKSPACE_BYTES = 32 << 20     # total raw bytes embedded per page
MAX_FILES_TOTAL = 1000             # files listed per page
MAX_RUNS = 500
MAX_JSON_BYTES = 1 << 20           # metadata / grading / feedback / benchmark files
MAX_BODY_BYTES = 1 << 20           # POST body
MAX_DEPTH = 12
SOCKET_TIMEOUT = 10.0
RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def get_mime_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in MIME_OVERRIDES:
        return MIME_OVERRIDES[ext]
    mime, _ = mimetypes.guess_type(str(path))
    return mime or "application/octet-stream"


class Budget:
    """Per-page budgets shared by every read of one discovery pass."""

    def __init__(self) -> None:
        self.bytes_left = MAX_WORKSPACE_BYTES
        self.files_left = MAX_FILES_TOTAL
        self.runs_left = MAX_RUNS

    def take_bytes(self, n: int) -> bool:
        if n > self.bytes_left:
            return False
        self.bytes_left -= n
        return True


# ---------------------------------------------------------------------------
# Contained reads: never follow a link, never leave the workspace root
# ---------------------------------------------------------------------------

def _regular_lstat(path: Path, root: Path) -> os.stat_result | None:
    """lstat of path if it is a regular file (not a link) whose real path stays inside root."""
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return None
        if not Path(os.path.realpath(path)).is_relative_to(root):
            return None
        return st
    except OSError:
        return None


def read_regular_bytes(path: Path, root: Path, limit: int) -> tuple[bytes, int] | None:
    """Read at most limit bytes of a contained regular file; returns (data, full_size) or None."""
    if _regular_lstat(path, root) is None:
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(limit), st.st_size
    except OSError:
        return None
    finally:
        os.close(fd)


def read_json_contained(path: Path, root: Path) -> object | None:
    """Parse a contained regular JSON file of at most MAX_JSON_BYTES; None if absent, unsafe, or invalid."""
    got = read_regular_bytes(path, root, MAX_JSON_BYTES)
    if got is None or got[1] > MAX_JSON_BYTES:
        return None
    try:
        return json.loads(got[0])
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def read_text_contained(path: Path, root: Path, limit: int = MAX_JSON_BYTES) -> str | None:
    got = read_regular_bytes(path, root, limit)
    return None if got is None else got[0].decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Run discovery
# ---------------------------------------------------------------------------

def _sort_key(run: dict) -> tuple:
    eid = run.get("eval_id")
    numeric = eid if isinstance(eid, (int, float)) and not isinstance(eid, bool) else None
    return (numeric is None, numeric if numeric is not None else 0, run["id"])


def find_runs(workspace: Path, budget: Budget | None = None) -> list[dict]:
    """Find run directories (those with a real outputs/ directory), anchored at workspace.

    Directory symlinks are never followed, each directory is visited once, and every read is
    contained in the workspace. Raises ValueError when two runs would get the same ID.
    """
    budget = budget or Budget()
    root = Path(os.path.realpath(workspace))
    runs: list[dict] = []
    visited: set[tuple[int, int]] = set()
    skip = {"node_modules", ".git", "__pycache__", "skill", "inputs"}
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        current, depth = stack.pop()
        try:
            st = os.lstat(current)
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode) or (st.st_dev, st.st_ino) in visited:
            continue
        visited.add((st.st_dev, st.st_ino))

        outputs_dir = current / "outputs"
        try:
            has_outputs = stat.S_ISDIR(os.lstat(outputs_dir).st_mode)
        except OSError:
            has_outputs = False
        if has_outputs:
            if budget.runs_left <= 0:
                print(f"Warning: run limit ({MAX_RUNS}) reached; remaining runs not listed", file=sys.stderr)
                break
            budget.runs_left -= 1
            run = build_run(root, current, budget)
            if run:
                runs.append(run)
            continue

        if depth >= MAX_DEPTH:
            continue
        try:
            children = sorted(
                (e for e in os.scandir(current) if e.is_dir(follow_symlinks=False) and e.name not in skip),
                key=lambda e: e.name,
                reverse=True,  # stack pops last first, so this visits in name order
            )
        except OSError:
            continue
        for e in children:
            stack.append((Path(e.path), depth + 1))

    ids: set[str] = set()
    for r in runs:
        if r["id"] in ids:
            raise ValueError(f"duplicate run id {r['id']!r}")
        ids.add(r["id"])
    runs.sort(key=_sort_key)
    return runs


def build_run(root: Path, run_dir: Path, budget: Budget | None = None) -> dict | None:
    """Build a run dict with prompt, outputs, and grading data. All reads are contained in root."""
    budget = budget or Budget()
    prompt = ""
    eval_id = None

    for candidate in [run_dir / "eval_metadata.json", run_dir.parent / "eval_metadata.json"]:
        metadata = read_json_contained(candidate, root)
        if isinstance(metadata, dict):
            p = metadata.get("prompt", "")
            prompt = p if isinstance(p, str) else ""
            eid = metadata.get("eval_id")
            eval_id = eid if isinstance(eid, (int, float)) and not isinstance(eid, bool) else None
            if prompt:
                break

    if not prompt:
        for candidate in [run_dir / "transcript.md", run_dir / "outputs" / "transcript.md"]:
            text = read_text_contained(candidate, root)
            if text is not None:
                match = re.search(r"## Eval Prompt\n\n([\s\S]*?)(?=\n##|$)", text)
                if match:
                    prompt = match.group(1).strip()
            if prompt:
                break

    if not prompt:
        prompt = "(No prompt found)"

    # Relative POSIX path: injective, unlike flattening separators to hyphens.
    run_id = run_dir.relative_to(root).as_posix()

    outputs_dir = run_dir / "outputs"
    output_files: list[dict] = []
    try:
        entries = sorted(os.scandir(outputs_dir), key=lambda e: e.name)
    except OSError:
        entries = []
    for e in entries:
        if e.name in METADATA_FILES:
            continue
        if e.is_symlink():
            print(f"Warning: skipping {e.path}: symbolic link", file=sys.stderr)
            continue
        if not e.is_file(follow_symlinks=False):
            continue
        if budget.files_left <= 0:
            output_files.append({"name": "(more files)", "type": "omitted", "size": 0,
                                 "content": "(file-count budget reached; remaining files not listed)"})
            break
        budget.files_left -= 1
        output_files.append(embed_file(Path(e.path), budget, root))

    grading = None
    for candidate in [run_dir / "grading.json", run_dir.parent / "grading.json"]:
        g = read_json_contained(candidate, root)
        if g:
            grading = g
            break

    return {
        "id": run_id,
        "prompt": prompt,
        "eval_id": eval_id,
        "outputs": output_files,
        "grading": grading,
    }


def script_safe_json(obj: object) -> str:
    """Serialize for an inline <script>: no </script>, <!--, or JS line terminators."""
    return (
        json.dumps(obj)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _omitted(name: str, size: int, why: str) -> dict:
    return {"name": name, "type": "omitted", "size": size, "content": f"({size} bytes; {why})"}


def embed_file(path: Path, budget: Budget | None = None, root: Path | None = None) -> dict:
    """Return an embedded representation of path, within the per-file and per-page budgets."""
    budget = budget or Budget()
    root = root or Path(os.path.realpath(path.parent))
    ext = path.suffix.lower()
    mime = get_mime_type(path)
    st = _regular_lstat(path, root)
    if st is None:
        return {"name": path.name, "type": "error", "content": "(Error reading file)"}
    size = st.st_size

    if ext in TEXT_EXTENSIONS:
        limit = MAX_TEXT_FULL if size <= MAX_TEXT_FULL else MAX_TEXT_PREVIEW
        limit = min(limit, max(budget.bytes_left, 0))
        if limit <= 0 and size > 0:
            return _omitted(path.name, size, "page budget reached; open the file directly")
        got = read_regular_bytes(path, root, limit)
        if got is None:
            return {"name": path.name, "type": "error", "content": "(Error reading file)"}
        data = got[0]
        budget.take_bytes(len(data))
        content = data.decode("utf-8", errors="replace")
        truncated = size > len(data)
        if truncated:
            content += f"\n\n[truncated: showing first {len(data)} of {size} bytes]"
        out: dict[str, str | bool] = {"name": path.name, "type": "text", "content": content}
        if truncated:
            out["truncated"] = True
        return out

    if size > MAX_BINARY_EMBED:
        return _omitted(path.name, size, f"exceeds the {MAX_BINARY_EMBED}-byte embed limit; open the file directly")
    # base64 inflates by 4/3; charge the encoded size
    if not budget.take_bytes(size * 4 // 3 + 4):
        return _omitted(path.name, size, "page budget reached; open the file directly")
    got = read_regular_bytes(path, root, MAX_BINARY_EMBED)
    if got is None:
        return {"name": path.name, "type": "error", "content": "(Error reading file)"}
    b64 = base64.b64encode(got[0]).decode("ascii")
    if ext in IMAGE_EXTENSIONS:
        return {"name": path.name, "type": "image", "mime": mime, "data_uri": f"data:{mime};base64,{b64}"}
    if ext == ".pdf":
        return {"name": path.name, "type": "pdf", "data_uri": f"data:{mime};base64,{b64}"}
    if ext == ".xlsx":
        return {"name": path.name, "type": "xlsx", "data_b64": b64}
    return {"name": path.name, "type": "binary", "mime": mime, "data_uri": f"data:{mime};base64,{b64}"}


# ---------------------------------------------------------------------------
# Feedback schema
# ---------------------------------------------------------------------------

STATUSES = {"in_progress", "complete"}
MAX_REVIEWS = 5000
MAX_FEEDBACK_CHARS = 200_000


def validate_feedback(data: object, *, require_status: bool) -> dict:
    """Validate a feedback document; returns the cleaned dict or raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("feedback must be a JSON object")
    allowed = {"reviews", "status", "base_revision", "revision"}
    extra = set(data) - allowed
    if extra:
        raise ValueError(f"unknown keys: {sorted(extra)}")
    reviews = data.get("reviews")
    if not isinstance(reviews, list) or len(reviews) > MAX_REVIEWS:
        raise ValueError(f"'reviews' must be a list of at most {MAX_REVIEWS} entries")
    status = data.get("status")
    if status is None and not require_status:
        status = None
    elif status not in STATUSES:
        raise ValueError(f"'status' must be one of {sorted(STATUSES)}")
    seen: set[str] = set()
    clean: list[dict] = []
    for i, r in enumerate(reviews):
        if not isinstance(r, dict):
            raise ValueError(f"reviews[{i}] must be an object")
        if set(r) - {"run_id", "feedback", "timestamp"}:
            raise ValueError(f"reviews[{i}] has unknown keys")
        run_id, fb, ts = r.get("run_id"), r.get("feedback"), r.get("timestamp", "")
        if not isinstance(run_id, str) or not 1 <= len(run_id) <= 512:
            raise ValueError(f"reviews[{i}].run_id must be a non-empty string")
        if not isinstance(fb, str) or len(fb) > MAX_FEEDBACK_CHARS:
            raise ValueError(f"reviews[{i}].feedback must be a string of at most {MAX_FEEDBACK_CHARS} chars")
        if not isinstance(ts, str) or len(ts) > 64:
            raise ValueError(f"reviews[{i}].timestamp must be a short string")
        if run_id in seen:
            raise ValueError(f"duplicate run_id {run_id!r}")
        seen.add(run_id)
        clean.append({"run_id": run_id, "feedback": fb, "timestamp": ts})
    out: dict = {"reviews": clean}
    if status is not None:
        out["status"] = status
    rev = data.get("revision", 0)
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
        raise ValueError("'revision' must be a non-negative integer")
    out["revision"] = rev
    return out


def load_feedback_file(feedback_path: Path, root: Path) -> tuple[dict | None, str | None]:
    """Read feedback.json as a contained regular file. Returns (validated data or None, warning or None)."""
    try:
        os.lstat(feedback_path)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, f"cannot stat feedback.json: {e}"
    got = read_regular_bytes(feedback_path, root, MAX_JSON_BYTES)
    if got is None:
        return None, "feedback.json is not a regular file inside the workspace; ignoring it"
    if got[1] > MAX_JSON_BYTES:
        return None, "feedback.json is too large; ignoring it"
    try:
        return validate_feedback(json.loads(got[0]), require_status=False), None
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as e:
        return None, f"feedback.json is malformed ({e}); saving will replace it"


@contextlib.contextmanager
def feedback_lock(workspace: Path):
    """Exclusive workspace-scoped lock held across the revision read, check and atomic replace, so two
    viewer processes on one workspace cannot both pass the revision check (lost update)."""
    fd = os.open(workspace / ".viewer.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing releases the flock


def write_feedback_atomic(feedback_path: Path, data: dict) -> None:
    """Write through a private temp file in the same directory, then atomically replace."""
    fd, tmp = tempfile.mkstemp(dir=feedback_path.parent, prefix=".feedback.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, feedback_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_previous_iteration(workspace: Path) -> dict[str, dict]:
    """Load previous iteration's feedback and outputs.

    Returns a map of run_id -> {"feedback": str, "outputs": list[dict]}.
    """
    result: dict[str, dict] = {}
    root = Path(os.path.realpath(workspace))

    feedback_map: dict[str, str] = {}
    data, warning = load_feedback_file(root / "feedback.json", root)
    if warning:
        print(f"Warning: previous workspace: {warning}", file=sys.stderr)
    if data:
        feedback_map = {r["run_id"]: r["feedback"] for r in data["reviews"] if r["feedback"].strip()}

    for run in find_runs(root):
        result[run["id"]] = {
            "feedback": feedback_map.get(run["id"], ""),
            "outputs": run.get("outputs", []),
        }

    for run_id, fb in feedback_map.items():
        if run_id not in result:
            result[run_id] = {"feedback": fb, "outputs": []}

    return result


def generate_html(
    runs: list[dict],
    skill_name: str,
    previous: dict[str, dict] | None = None,
    benchmark: dict | None = None,
) -> str:
    """Generate the complete standalone HTML page with embedded data."""
    template_path = Path(__file__).parent / "viewer.html"
    template = template_path.read_text()

    previous_feedback: dict[str, str] = {}
    previous_outputs: dict[str, list[dict]] = {}
    if previous:
        for run_id, data in previous.items():
            if data.get("feedback"):
                previous_feedback[run_id] = data["feedback"]
            if data.get("outputs"):
                previous_outputs[run_id] = data["outputs"]

    embedded = {
        "skill_name": skill_name,
        "runs": runs,
        "previous_feedback": previous_feedback,
        "previous_outputs": previous_outputs,
    }
    if benchmark:
        embedded["benchmark"] = benchmark

    data_json = script_safe_json(embedded)

    return template.replace("/*__EMBEDDED_DATA__*/", f"const EMBEDDED_DATA = {data_json};")


# ---------------------------------------------------------------------------
# Eval-set editor (assets/eval_review.html): the only renderer for that template
# ---------------------------------------------------------------------------

_EVAL_PLACEHOLDERS = (
    "__EVAL_DATA_PLACEHOLDER__",
    "__SKILL_NAME_PLACEHOLDER__",
    "__SKILL_DESCRIPTION_PLACEHOLDER__",
    "__RUN_ID_PLACEHOLDER__",
)


def render_eval_review(eval_items: object, skill_name: str, description: str, run_id: str) -> str:
    """Render assets/eval_review.html. Each value becomes script-safe JSON in a script context;
    the template assigns name and description with textContent. Validates every input."""
    if not isinstance(eval_items, list):
        raise ValueError("eval set must be a list")
    items: list[dict] = []
    for i, it in enumerate(eval_items):
        if not isinstance(it, dict) or not isinstance(it.get("query"), str) or not isinstance(it.get("should_trigger"), bool):
            raise ValueError(f"eval set item {i} needs a string 'query' and a boolean 'should_trigger'")
        items.append({"query": it["query"], "should_trigger": it["should_trigger"]})
    if not isinstance(skill_name, str) or not isinstance(description, str):
        raise ValueError("skill name and description must be strings")
    if not isinstance(run_id, str) or not RUN_ID_RE.match(run_id):
        raise ValueError("run_id must match [A-Za-z0-9_-]{8,64}")
    template = (Path(__file__).resolve().parent.parent / "assets" / "eval_review.html").read_text()
    for ph in _EVAL_PLACEHOLDERS:
        if template.count(ph) != 1:
            raise ValueError(f"template must contain {ph} exactly once")
    values = {
        "__EVAL_DATA_PLACEHOLDER__": script_safe_json(items),
        "__SKILL_NAME_PLACEHOLDER__": script_safe_json(skill_name),
        "__SKILL_DESCRIPTION_PLACEHOLDER__": script_safe_json(description),
        "__RUN_ID_PLACEHOLDER__": script_safe_json(run_id),
    }
    # One pass: injected data is never rescanned for placeholders.
    return re.sub("|".join(_EVAL_PLACEHOLDERS), lambda m: values[m.group(0)], template)


# ---------------------------------------------------------------------------
# HTTP server (stdlib only, zero dependencies)
# ---------------------------------------------------------------------------

LOOPBACK_HOSTS = ("127.0.0.1", "localhost")


def _is_local_origin(value: str, port: int) -> bool:
    """True if value (an Origin or Host header) names this server: loopback host and our port."""
    value = value.strip()
    if value.startswith("http://"):
        value = value[len("http://"):]
    return any(value == f"{h}:{port}" for h in LOOPBACK_HOSTS)


class ReviewHandler(BaseHTTPRequestHandler):
    """Serves the review HTML and handles feedback saves.

    Regenerates the HTML on each page load so that refreshing the browser
    picks up new eval outputs without restarting the server.
    """

    timeout = SOCKET_TIMEOUT  # a stalled client cannot hold the single-threaded server

    def __init__(
        self,
        workspace: Path,
        skill_name: str,
        feedback_path: Path,
        previous: dict[str, dict],
        benchmark_path: Path | None,
        *args,
        **kwargs,
    ):
        self.workspace = Path(os.path.realpath(workspace))
        self.skill_name = skill_name
        self.feedback_path = self.workspace / Path(feedback_path).name
        self.previous = previous
        self.benchmark_path = benchmark_path
        super().__init__(*args, **kwargs)

    def _host_ok(self) -> bool:
        port = cast(HTTPServer, self.server).server_port
        return _is_local_origin(self.headers.get("Host", ""), port)

    def do_GET(self) -> None:
        # DNS-rebinding guard: only answer requests addressed to our own loopback host:port.
        if not self._host_ok():
            self._send_json(403, {"error": "bad Host header"})
            return
        if self.path == "/" or self.path == "/index.html":
            # Regenerate HTML on each request (re-scans workspace for new outputs)
            try:
                runs = find_runs(self.workspace)
            except ValueError as e:
                self._send_json(500, {"error": str(e)})
                return
            benchmark = load_benchmark(self.benchmark_path)
            html = generate_html(runs, self.skill_name, self.previous, benchmark)
            content = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/api/feedback":
            data, warning = load_feedback_file(self.feedback_path, self.workspace)
            payload: dict = data or {"reviews": [], "revision": 0}
            if warning:
                payload = {**payload, "warning": warning}
            self._send_json(200, payload)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/api/feedback":
            self.send_error(404)
            return
        port = cast(HTTPServer, self.server).server_port
        origin = self.headers.get("Origin")
        if (origin is not None and not _is_local_origin(origin, port)) or not self._host_ok():
            self._send_json(403, {"error": "cross-origin request rejected"})
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self._send_json(415, {"error": "Content-Type must be application/json"})
            return
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            self._send_json(411, {"error": "Content-Length required"})
            return
        if not raw_len.isascii() or not raw_len.isdigit():
            self._send_json(400, {"error": "invalid Content-Length"})
            return
        length = int(raw_len)
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": f"body exceeds {MAX_BODY_BYTES} bytes"})
            self.close_connection = True
            return
        try:
            body = self.rfile.read(length)
        except (TimeoutError, OSError):
            self._send_json(408, {"error": "timed out reading request body"})
            self.close_connection = True
            return
        if len(body) != length:
            self._send_json(400, {"error": "short request body"})
            self.close_connection = True
            return
        try:
            submitted = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            self._send_json(400, {"error": f"invalid JSON: {e}"})
            return
        if not isinstance(submitted, dict):
            self._send_json(400, {"error": "feedback must be a JSON object"})
            return
        # The browser viewer always sends base_revision. Scripted clients may omit it (and status),
        # which makes their write last-writer-wins.
        base = submitted.get("base_revision")
        if base is not None and (isinstance(base, bool) or not isinstance(base, int) or base < 0):
            self._send_json(400, {"error": "'base_revision' must be a non-negative integer"})
            return
        try:
            clean = validate_feedback(
                {k: v for k, v in submitted.items() if k != "base_revision"}, require_status=False
            )
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
            return
        clean.setdefault("status", "in_progress")
        try:
            with feedback_lock(self.workspace):
                current, _warning = load_feedback_file(self.feedback_path, self.workspace)
                current_rev = current["revision"] if current else 0
                if base is not None and base != current_rev:
                    self._send_json(409, {"error": "stale revision", "revision": current_rev})
                    return
                clean["revision"] = current_rev + 1
                write_feedback_atomic(self.feedback_path, clean)
        except OSError as e:
            self._send_json(500, {"error": f"could not save feedback: {e.strerror or 'I/O error'}"})
            return
        self._send_json(200, {"ok": True, "revision": clean["revision"]})

    def _send_json(self, status: int, payload: dict) -> None:
        resp = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp)))
        self.end_headers()
        self.wfile.write(resp)

    def log_message(self, format: str, *args: object) -> None:
        # Suppress request logging to keep terminal clean
        pass


def load_benchmark(path: Path | None) -> dict | None:
    """Read the benchmark file named on the command line (a regular file, size-bounded)."""
    if path is None:
        return None
    got = read_regular_bytes(path, Path(os.path.realpath(path)).parent, MAX_JSON_BYTES * 4)
    if got is None:
        return None
    try:
        data = json.loads(got[0])
    except (json.JSONDecodeError, UnicodeDecodeError):
        print(f"Warning: benchmark file {path} is not valid JSON; ignoring it", file=sys.stderr)
        return None
    return data if isinstance(data, dict) else None


def render_eval_review_cli(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="generate_review.py render-eval-review")
    parser.add_argument("--eval-set", type=Path, required=True, help="JSON list of {query, should_trigger}")
    parser.add_argument("--skill-name", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", type=Path, required=True, help="Output HTML path (must not exist)")
    args = parser.parse_args(argv)
    try:
        page = render_eval_review(json.loads(args.eval_set.read_text()), args.skill_name, args.description, args.run_id)
    except (ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    fd = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Eval review page written to {args.out}", file=sys.stderr)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "render-eval-review":
        render_eval_review_cli(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="Generate and serve eval review")
    parser.add_argument("workspace", type=Path, help="Path to workspace directory")
    parser.add_argument("--port", "-p", type=int, default=3117, help="Server port (default: 3117)")
    parser.add_argument("--skill-name", "-n", type=str, default=None, help="Skill name for header")
    parser.add_argument(
        "--previous-workspace", type=Path, default=None,
        help="Path to previous iteration's workspace (shows old outputs and feedback as context)",
    )
    parser.add_argument(
        "--benchmark", type=Path, default=None,
        help="Path to benchmark.json to show in the Benchmark tab",
    )
    parser.add_argument(
        "--static", "-s", type=Path, default=None,
        help="Write standalone HTML to this path instead of starting a server",
    )
    args = parser.parse_args()

    workspace = args.workspace.resolve()
    if not workspace.is_dir():
        print(f"Error: {workspace} is not a directory", file=sys.stderr)
        sys.exit(1)

    try:
        runs = find_runs(workspace)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    if not runs:
        print(f"No runs found in {workspace}", file=sys.stderr)
        sys.exit(1)

    skill_name = args.skill_name or workspace.name.replace("-workspace", "")
    feedback_path = workspace / "feedback.json"
    _fb, fb_warning = load_feedback_file(feedback_path, workspace)
    if fb_warning:
        print(f"Warning: {fb_warning}", file=sys.stderr)

    previous: dict[str, dict] = {}
    if args.previous_workspace:
        previous = load_previous_iteration(args.previous_workspace.resolve())

    benchmark_path = args.benchmark.resolve() if args.benchmark else None
    benchmark = load_benchmark(benchmark_path)

    if args.static:
        html = generate_html(runs, skill_name, previous, benchmark)
        args.static.parent.mkdir(parents=True, exist_ok=True)
        args.static.write_text(html)
        print(f"\n  Static viewer written to: {args.static}\n")
        sys.exit(0)

    # Never signal the port's owner: try to bind, else fall back to a free port.
    port = args.port
    handler = partial(ReviewHandler, workspace, skill_name, feedback_path, previous, benchmark_path)
    try:
        server = HTTPServer(("127.0.0.1", port), handler)
    except OSError:
        # Port in use: leave its owner alone and take a free one
        server = HTTPServer(("127.0.0.1", 0), handler)

    port = server.server_port  # actual bound port (also covers --port 0)
    url = f"http://localhost:{port}"
    print("\n  Eval Viewer")
    print("  ─────────────────────────────────")
    print(f"  URL:       {url}")
    print(f"  Workspace: {workspace}")
    print(f"  Feedback:  {feedback_path}")
    if previous:
        print(f"  Previous:  {args.previous_workspace} ({len(previous)} runs)")
    if benchmark_path:
        print(f"  Benchmark: {benchmark_path}")
    print("\n  Press Ctrl+C to stop.\n")
    # Redirected stdout (nohup ... > viewer.log) is block-buffered; callers poll the log for the URL line.
    sys.stdout.flush()

    webbrowser.open(url)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        server.server_close()


if __name__ == "__main__":
    main()
