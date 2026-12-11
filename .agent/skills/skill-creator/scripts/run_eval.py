#!/usr/bin/env python3
"""Run trigger evaluation for a skill description.

Tests whether a skill's description causes Claude to trigger (read the skill)
for a set of queries. Outputs results as JSON.
"""

import argparse
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

if not __package__:
    sys.exit("Usage error: run this as a module from the skill directory: cd .agent/skills/skill-creator && python3 -m scripts.run_eval --help")

from .utils import parse_skill_md


class EvalExecutionError(RuntimeError):
    """The worker could not produce a verdict (crash, non-zero exit, timeout, limit)."""


# Stream/record bounds: an unterminated line, an oversized tool input or a flood of output is an
# execution error, never an unbounded buffer.
MAX_LINE_BYTES = 1 << 20
MAX_TOOL_INPUT_BYTES = 64 << 10
MAX_TOTAL_BYTES = 32 << 20
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def classify_outcome(
    matched: bool, terminal_ok: bool, exit_code: int | None, timed_out: bool, limit_exceeded: bool = False,
) -> str:
    """The single decision point for one worker run: triggered | not_triggered | incomplete.

    A target match is definitive. Otherwise a non-trigger counts only when the run
    finished cleanly: a non-error result event, no timeout, no limit violation, exit 0.
    """
    if matched:
        return "triggered"
    if timed_out or limit_exceeded or not terminal_ok or exit_code != 0:
        return "incomplete"
    return "not_triggered"


def normalize_eval_set(eval_set: list[dict]) -> list[dict]:
    """Validate an eval set and give every case a stable id (explicit `id`, else case-NNNN).

    Duplicate query text (same or conflicting labels) and duplicate ids are rejected up front,
    so results can be aggregated and split by id rather than by text.
    """
    if not isinstance(eval_set, list) or not eval_set:
        raise ValueError("eval set is empty: nothing to score (an empty set must never read as all passed)")
    out: list[dict] = []
    seen_ids: set[str] = set()
    seen_queries: dict[str, str] = {}
    for i, item in enumerate(eval_set):
        if not isinstance(item, dict) or not isinstance(item.get("query"), str) or not item["query"].strip():
            raise ValueError(f"eval case {i}: 'query' must be a non-empty string")
        if not isinstance(item.get("should_trigger"), bool):
            raise ValueError(f"eval case {i}: 'should_trigger' must be a boolean")
        case_id = str(item.get("id", f"case-{i:04d}"))
        if case_id in seen_ids:
            raise ValueError(f"eval case {i}: duplicate id {case_id!r}")
        if item["query"] in seen_queries:
            raise ValueError(
                f"eval case {i}: duplicate query text (also {seen_queries[item['query']]}); "
                "remove or reword it so results join by case id unambiguously"
            )
        seen_ids.add(case_id)
        seen_queries[item["query"]] = case_id
        out.append({**item, "id": case_id})
    return out


def find_project_root() -> Path:
    """Find the project root by walking up from cwd looking for .claude/.

    Mimics how Claude Code discovers its project root, so the command file
    we create ends up where claude -p will look for it.
    """
    current = Path.cwd()
    for parent in [current, *current.parents]:
        if (parent / ".claude").is_dir():
            return parent
    return current


def _tool_matches(name: str, tool_input: object, clean_name: str, command_path: str) -> bool:
    """Exact match of a completed tool input against this worker's own installed command."""
    if not isinstance(tool_input, dict):
        return False
    if name == "Skill":
        skill = tool_input.get("skill")
        return isinstance(skill, str) and skill.lstrip("/") == clean_name
    if name == "Read":
        fp = tool_input.get("file_path")
        if not isinstance(fp, str):
            return False
        base = os.path.dirname(os.path.dirname(os.path.dirname(command_path)))
        return os.path.realpath(os.path.join(base, fp)) == os.path.realpath(command_path)
    return False


def run_single_query(
    query: str,
    skill_name: str,
    skill_description: str,
    timeout: int,
    project_root: str,
    model: str | None = None,
) -> bool:
    """Run a single query and return whether the skill was triggered.

    Installs the skill as a command in a private per-worker project dir (so it appears in
    Claude's available_skills list and no other worker's copy is visible), then runs
    `claude -p` with the query on stdin. Detection is an exact match of the completed tool
    input (Skill name, or the command file path) against this worker's own copy.
    """
    if not isinstance(skill_name, str) or not SLUG_RE.fullmatch(skill_name):
        raise ValueError(f"invalid skill name for a command file: {skill_name!r}")
    unique_id = uuid.uuid4().hex[:8]
    clean_name = f"{skill_name}-skill-{unique_id}"
    # project_root is kept for API stability; the worker never touches it.
    work_dir = Path(tempfile.mkdtemp(prefix="skill-eval-"))  # private (0700), owned by this call
    project_commands_dir = work_dir / ".claude" / "commands"
    command_file = project_commands_dir / f"{clean_name}.md"

    try:
        project_commands_dir.mkdir(parents=True)
        # Use YAML block scalar to avoid breaking on quotes in description
        indented_desc = "\n  ".join(skill_description.split("\n"))
        command_content = (
            f"---\n"
            f"description: |\n"
            f"  {indented_desc}\n"
            f"---\n\n"
            f"# {skill_name}\n\n"
            f"This skill handles: {skill_description}\n"
        )
        with command_file.open("x") as fh:  # exclusive create
            fh.write(command_content)

        # The query travels on stdin, never argv (no process-list exposure, no option collisions).
        cmd = [
            "claude",
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
        ]
        if model:
            cmd.extend(["--model", model])

        # Remove CLAUDECODE env var to allow nesting claude -p inside a
        # Claude Code session. The guard is for interactive terminal conflicts;
        # programmatic subprocess usage is safe.
        env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}

        process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=work_dir,
            env=env,
        )
        stdout = process.stdout
        assert stdout is not None
        assert process.stdin is not None

        query_bytes = query.encode("utf-8")

        def send_query(stream=process.stdin, data=query_bytes) -> None:
            try:
                stream.write(data)
                stream.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

        threading.Thread(target=send_query, daemon=True).start()

        deadline = time.monotonic() + timeout
        buffer = ""
        total_bytes = 0
        matched = False        # exact target skill/command in a completed tool input
        terminal_ok = False    # a non-error `result` event arrived
        timed_out = False
        limit_exceeded = False
        # Partial tool_use input accumulated from stream events (matched only once complete)
        pending_name = ""
        accumulated_json = ""

        def observe(line: str) -> None:
            """Fold one stream-json line into the state; never decides anything."""
            nonlocal matched, terminal_ok, pending_name, accumulated_json, limit_exceeded
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return
            if not isinstance(event, dict):
                return
            etype = event.get("type")
            if etype == "stream_event":
                se = event.get("event", {})
                se_type = se.get("type", "")
                if se_type == "content_block_start":
                    cb = se.get("content_block", {})
                    is_target_tool = cb.get("type") == "tool_use" and cb.get("name", "") in ("Skill", "Read")
                    pending_name = cb.get("name", "") if is_target_tool else ""
                    accumulated_json = ""
                elif se_type == "content_block_delta" and pending_name:
                    delta = se.get("delta", {})
                    if delta.get("type") == "input_json_delta":
                        accumulated_json += delta.get("partial_json", "")
                        if len(accumulated_json) > MAX_TOOL_INPUT_BYTES:
                            limit_exceeded = True
                            pending_name = ""
                elif se_type == "content_block_stop":
                    if pending_name:
                        try:
                            tool_input = json.loads(accumulated_json)
                        except json.JSONDecodeError:
                            tool_input = None
                        if _tool_matches(pending_name, tool_input, clean_name, str(command_file)):
                            matched = True
                    pending_name = ""
            elif etype == "assistant":
                for item in event.get("message", {}).get("content", []):
                    if item.get("type") == "tool_use" and _tool_matches(
                        item.get("name", ""), item.get("input", {}), clean_name, str(command_file)
                    ):
                        matched = True
            elif etype == "result":
                subtype = event.get("subtype")
                errored = bool(event.get("is_error")) or (subtype is not None and subtype != "success")
                terminal_ok = not errored

        def feed(raw: bytes) -> None:
            nonlocal buffer, total_bytes, limit_exceeded
            total_bytes += len(raw)
            buffer += raw.decode("utf-8", errors="replace")
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if line.strip():
                    observe(line.strip())
            if len(buffer) > MAX_LINE_BYTES or total_bytes > MAX_TOTAL_BYTES:
                limit_exceeded = True
                buffer = ""

        exit_code: int | None = None
        try:
            # Read until a match, a terminal result, EOF, a limit, or the deadline; every
            # path leaves this loop by `break` and reaches the single decision below.
            while not (matched or terminal_ok or limit_exceeded):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                ready, _, _ = select.select([stdout], [], [], min(1.0, remaining))
                if not ready:
                    if process.poll() is not None:
                        # Child exited without closing the pipe: take what is buffered, then stop.
                        while (
                            not (matched or terminal_ok or limit_exceeded)
                            and time.monotonic() < deadline
                            and select.select([stdout], [], [], 0)[0]
                        ):
                            chunk = os.read(stdout.fileno(), 8192)
                            if not chunk:
                                break
                            feed(chunk)
                        break
                    continue
                chunk = os.read(stdout.fileno(), 8192)
                if not chunk:
                    break  # EOF
                feed(chunk)
            if buffer.strip() and not limit_exceeded:
                feed(b"\n")  # flush an unterminated final line

            # Reap: bounded by the remaining timeout, then terminate, then kill.
            # A match, limit or timeout does not wait for the child at all.
            wait_s = 0.0 if (matched or timed_out or limit_exceeded) else max(0.0, deadline - time.monotonic())
            try:
                process.wait(timeout=wait_s)
            except subprocess.TimeoutExpired:
                timed_out = timed_out or not matched
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            exit_code = process.returncode
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()

        outcome = classify_outcome(matched, terminal_ok, exit_code, timed_out, limit_exceeded)
        if outcome == "incomplete":
            raise EvalExecutionError(
                f"no usable verdict (terminal_ok={terminal_ok}, exit={exit_code}, "
                f"timed_out={timed_out}, limit_exceeded={limit_exceeded})"
            )
        return outcome == "triggered"
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def positive_int(value) -> int:
    """argparse type: an integer >= 1."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {value!r}") from None
    if n < 1:
        raise argparse.ArgumentTypeError(f"expected a positive integer, got {n}")
    return n


def run_eval(
    eval_set: list[dict],
    skill_name: str,
    description: str,
    num_workers: int,
    timeout: int,
    project_root: Path,
    runs_per_query: int = 1,
    trigger_threshold: float = 0.5,
    model: str | None = None,
) -> dict:
    """Run the full eval set and return results."""
    if not isinstance(runs_per_query, int) or isinstance(runs_per_query, bool) or runs_per_query < 1:
        raise ValueError(f"runs_per_query must be a positive integer, got {runs_per_query!r}")
    if not isinstance(num_workers, int) or isinstance(num_workers, bool) or num_workers < 1:
        raise ValueError(f"num_workers must be a positive integer, got {num_workers!r}")
    eval_set = normalize_eval_set(eval_set)
    results = []

    with ProcessPoolExecutor(max_workers=num_workers) as executor:
        future_to_info = {}
        for item in eval_set:
            for run_idx in range(runs_per_query):
                future = executor.submit(
                    run_single_query,
                    item["query"],
                    skill_name,
                    description,
                    timeout,
                    str(project_root),
                    model,
                )
                future_to_info[future] = (item, run_idx)

        query_triggers: dict[str, list[bool]] = {}
        query_errors: dict[str, int] = {}
        query_items: dict[str, dict] = {}
        for future in as_completed(future_to_info):
            item, _ = future_to_info[future]
            query = item["id"]  # aggregate by stable case id, never by query text
            query_items[query] = item
            query_triggers.setdefault(query, [])
            query_errors.setdefault(query, 0)
            try:
                query_triggers[query].append(future.result())
            except Exception as e:
                # An execution failure is not evidence of a non-trigger.
                print(f"Warning: query failed: {e}", file=sys.stderr)
                query_errors[query] += 1

    incomplete = []
    for query, triggers in query_triggers.items():
        item = query_items[query]
        if query_errors[query]:
            incomplete.append({
                "id": query,
                "query": query_items[query]["query"],
                "should_trigger": item["should_trigger"],
                "status": "error" if not triggers else "incomplete",
                "errors": query_errors[query],
                "runs": len(triggers) + query_errors[query],
            })
            continue
        trigger_rate = sum(triggers) / len(triggers)
        should_trigger = item["should_trigger"]
        if should_trigger:
            did_pass = trigger_rate >= trigger_threshold
        else:
            did_pass = trigger_rate < trigger_threshold
        results.append({
            "id": query,
            "query": item["query"],
            "should_trigger": should_trigger,
            "trigger_rate": trigger_rate,
            "triggers": sum(triggers),
            "runs": len(triggers),
            "pass": did_pass,
        })

    passed = sum(1 for r in results if r["pass"])
    # The denominator is the planned case count: an errored case is neither pass nor fail, but it
    # never shrinks the total (1 pass + 9 worker errors is 1/10, not 1/1).
    total = len(eval_set)
    failed = total - passed - len(incomplete)

    return {
        "skill_name": skill_name,
        "description": description,
        "results": results,
        "incomplete": incomplete,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": failed,
            "incomplete": len(incomplete),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Run trigger evaluation for a skill description")
    parser.add_argument("--eval-set", required=True, help="Path to eval set JSON file")
    parser.add_argument("--skill-path", required=True, help="Path to skill directory")
    parser.add_argument("--description", default=None, help="Override description to test")
    parser.add_argument("--num-workers", type=positive_int, default=10, help="Number of parallel workers")
    parser.add_argument("--timeout", type=int, default=30, help="Timeout per query in seconds")
    parser.add_argument("--runs-per-query", type=positive_int, default=3, help="Number of runs per query")
    parser.add_argument("--trigger-threshold", type=float, default=0.5, help="Trigger rate threshold")
    parser.add_argument("--model", default=None, help="Model to use for claude -p (default: user's configured model)")
    parser.add_argument("--verbose", action="store_true", help="Print progress to stderr")
    args = parser.parse_args()

    eval_set = json.loads(Path(args.eval_set).read_text())
    skill_path = Path(args.skill_path)

    if not (skill_path / "SKILL.md").exists():
        print(f"Error: No SKILL.md found at {skill_path}", file=sys.stderr)
        sys.exit(1)

    name, original_description, content = parse_skill_md(skill_path)
    description = args.description or original_description
    project_root = find_project_root()

    if args.verbose:
        print(f"Evaluating: {description}", file=sys.stderr)

    output = run_eval(
        eval_set=eval_set,
        skill_name=name,
        description=description,
        num_workers=args.num_workers,
        timeout=args.timeout,
        project_root=project_root,
        runs_per_query=args.runs_per_query,
        trigger_threshold=args.trigger_threshold,
        model=args.model,
    )

    if args.verbose:
        summary = output["summary"]
        print(f"Results: {summary['passed']}/{summary['total']} passed, {summary['failed']} failed, "
              f"{summary['incomplete']} incomplete", file=sys.stderr)
        for r in output["results"]:
            status = "PASS" if r["pass"] else "FAIL"
            rate_str = f"{r['triggers']}/{r['runs']}"
            print(f"  [{status}] rate={rate_str} expected={r['should_trigger']}: {r['query'][:70]}", file=sys.stderr)

    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
