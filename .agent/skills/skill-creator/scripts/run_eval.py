#!/usr/bin/env python3
"""Run trigger evaluation for a skill description.

Tests whether a skill's description causes Claude to trigger (read the skill)
for a set of queries. Outputs results as JSON.
"""

import argparse
import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from .utils import parse_skill_md


class EvalExecutionError(RuntimeError):
    """The worker could not produce a verdict (crash, non-zero exit, timeout)."""


def classify_outcome(matched: bool, terminal_ok: bool, exit_code: int | None, timed_out: bool) -> str:
    """The single decision point for one worker run: triggered | not_triggered | incomplete.

    A target match is definitive. Otherwise a non-trigger counts only when the run
    finished cleanly: a non-error result event, no timeout, and exit status 0.
    """
    if matched:
        return "triggered"
    if timed_out or not terminal_ok or exit_code != 0:
        return "incomplete"
    return "not_triggered"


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


def run_single_query(
    query: str,
    skill_name: str,
    skill_description: str,
    timeout: int,
    project_root: str,
    model: str | None = None,
) -> bool:
    """Run a single query and return whether the skill was triggered.

    Creates a command file in .claude/commands/ so it appears in Claude's
    available_skills list, then runs `claude -p` with the raw query.
    Uses --include-partial-messages to detect triggering early from
    stream events (content_block_start) rather than waiting for the
    full assistant message, which only arrives after tool execution.
    """
    unique_id = uuid.uuid4().hex[:8]
    clean_name = f"{skill_name}-skill-{unique_id}"
    # Isolated per-worker project dir: parallel workers never share a .claude/commands, so the
    # model can only see this worker's copy of the skill (project_root is kept for API stability).
    work_dir = Path(tempfile.mkdtemp(prefix="skill-eval-"))
    project_commands_dir = work_dir / ".claude" / "commands"
    command_file = project_commands_dir / f"{clean_name}.md"

    try:
        project_commands_dir.mkdir(parents=True, exist_ok=True)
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
        command_file.write_text(command_content)

        cmd = [
            "claude",
            "-p", query,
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
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=work_dir,
            env=env,
        )
        stdout = process.stdout
        assert stdout is not None

        start_time = time.time()
        deadline = start_time + timeout
        buffer = ""
        matched = False        # target skill/command seen in a tool call
        terminal_ok = False    # a non-error `result` event arrived
        timed_out = False
        # Partial tool_use input accumulated from stream events
        pending_tool = False
        accumulated_json = ""

        def observe(line: str) -> None:
            """Fold one stream-json line into the state; never decides anything."""
            nonlocal matched, terminal_ok, pending_tool, accumulated_json
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                return
            etype = event.get("type")
            if etype == "stream_event":
                se = event.get("event", {})
                se_type = se.get("type", "")
                if se_type == "content_block_start":
                    cb = se.get("content_block", {})
                    pending_tool = cb.get("type") == "tool_use" and cb.get("name", "") in ("Skill", "Read")
                    accumulated_json = ""
                elif se_type == "content_block_delta" and pending_tool:
                    delta = se.get("delta", {})
                    if delta.get("type") == "input_json_delta":
                        accumulated_json += delta.get("partial_json", "")
                        if clean_name in accumulated_json:
                            matched = True
                elif se_type == "content_block_stop":
                    if pending_tool and clean_name in accumulated_json:
                        matched = True
                    pending_tool = False
            elif etype == "assistant":
                for item in event.get("message", {}).get("content", []):
                    if item.get("type") != "tool_use":
                        continue
                    name = item.get("name", "")
                    tool_input = item.get("input", {})
                    if name == "Skill" and clean_name in tool_input.get("skill", ""):
                        matched = True
                    elif name == "Read" and clean_name in tool_input.get("file_path", ""):
                        matched = True
            elif etype == "result":
                subtype = event.get("subtype")
                errored = bool(event.get("is_error")) or (subtype is not None and subtype != "success")
                terminal_ok = not errored

        def feed(text: str) -> None:
            nonlocal buffer
            buffer += text
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                if line.strip():
                    observe(line.strip())

        exit_code: int | None = None
        try:
            # Read until a match, a terminal result, EOF, or the deadline; every
            # path leaves this loop by `break` and reaches the single decision below.
            while not (matched or terminal_ok):
                remaining = deadline - time.time()
                if remaining <= 0:
                    timed_out = True
                    break
                ready, _, _ = select.select([stdout], [], [], min(1.0, remaining))
                if not ready:
                    if process.poll() is not None:
                        # Child exited without closing the pipe: take what is buffered, then stop.
                        while select.select([stdout], [], [], 0)[0]:
                            chunk = os.read(stdout.fileno(), 8192)
                            if not chunk:
                                break
                            feed(chunk.decode("utf-8", errors="replace"))
                        break
                    continue
                chunk = os.read(stdout.fileno(), 8192)
                if not chunk:
                    break  # EOF
                feed(chunk.decode("utf-8", errors="replace"))
            if buffer.strip():
                feed("\n")  # flush an unterminated final line

            # Reap: bounded by the remaining timeout, then terminate, then kill.
            # A match or timeout does not wait for the child at all.
            wait_s = 0.0 if (matched or timed_out) else max(0.0, deadline - time.time())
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

        outcome = classify_outcome(matched, terminal_ok, exit_code, timed_out)
        if outcome == "incomplete":
            raise EvalExecutionError(
                f"no usable verdict (terminal_ok={terminal_ok}, exit={exit_code}, timed_out={timed_out})"
            )
        return outcome == "triggered"
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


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
            query = item["query"]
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
                "query": query,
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
            "query": query,
            "should_trigger": should_trigger,
            "trigger_rate": trigger_rate,
            "triggers": sum(triggers),
            "runs": len(triggers),
            "pass": did_pass,
        })

    passed = sum(1 for r in results if r["pass"])
    total = len(results)

    return {
        "skill_name": skill_name,
        "description": description,
        "results": results,
        "incomplete": incomplete,
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "incomplete": len(incomplete),
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Run trigger evaluation for a skill description")
    parser.add_argument("--eval-set", required=True, help="Path to eval set JSON file")
    parser.add_argument("--skill-path", required=True, help="Path to skill directory")
    parser.add_argument("--description", default=None, help="Override description to test")
    parser.add_argument("--num-workers", type=int, default=10, help="Number of parallel workers")
    parser.add_argument("--timeout", type=int, default=30, help="Timeout per query in seconds")
    parser.add_argument("--runs-per-query", type=int, default=3, help="Number of runs per query")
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
        print(f"Results: {summary['passed']}/{summary['total']} passed", file=sys.stderr)
        for r in output["results"]:
            status = "PASS" if r["pass"] else "FAIL"
            rate_str = f"{r['triggers']}/{r['runs']}"
            print(f"  [{status}] rate={rate_str} expected={r['should_trigger']}: {r['query'][:70]}", file=sys.stderr)

    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
