#!/usr/bin/env python3
"""Live Temporal durable agent runner with explicit fail-closed step-journal fallback.

Connects to the local Temporal server configured by `nix/modules/services/temporal.nix`
(`TEMPORAL_ADDRESS` env var, or `TEMPORAL_LISTEN_ADDRESS` + `TEMPORAL_PORT`, or parsed
defaults from `nix/modules/services/temporal.nix`).

Backend selection is strictly honest:
1. ``temporal_sdk`` — when the upstream ``temporalio`` SDK is installed AND the
   Temporal gRPC endpoint is reachable. Executes real ``start_workflow``, ``describe``,
   and ``query`` RPCs against ``DurableAgentWorkflow``.
2. ``temporal_cli`` — when ``temporalio`` is not installed, the packaged ``temporal``
   CLI is available, AND the Temporal gRPC endpoint is reachable. Executes real
   ``temporal workflow start|describe|list|query`` commands against the live server.
3. ``durable_step_journal_fallback`` — when Temporal is unreachable (for example in
   offline unit tests) and ``fail_closed`` is False. Persists idempotent step records
   via ``scripts/ai/lib/durable_step_journal.py`` and ALWAYS labels
   ``backend="durable_step_journal_fallback"`` (never fakes Temporal).
"""
from __future__ import annotations

import asyncio
import datetime
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import durable_step_journal as dsj

_TEMPORAL_NIX_REL = Path("nix/modules/services/temporal.nix")
_DEFAULT_TASK_QUEUE = "ouros-agent-tasks"
_DEFAULT_NAMESPACE = "default"
_WORKFLOW_TYPE = "DurableAgentWorkflow"


class TemporalUnavailableError(RuntimeError):
    """Raised when Temporal is unreachable and ``fail_closed=True``."""


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="milliseconds")


def _find_repo_root(start: Path | None = None) -> Path | None:
    env_root = os.environ.get("REPO_ROOT", "").strip()
    if env_root:
        candidate = Path(env_root)
        if candidate.is_dir():
            return candidate
    cur = (start or Path(__file__).resolve()).parent
    for parent in (cur, *cur.parents):
        if (parent / _TEMPORAL_NIX_REL).is_file():
            return parent
    return None


def _parse_temporal_nix_defaults(repo_root: Path | None = None) -> tuple[str, int]:
    """Read default listenAddress and port from ``nix/modules/services/temporal.nix``."""
    host = os.environ.get("TEMPORAL_LISTEN_ADDRESS", "").strip() or "127.0.0.1"
    port_env = os.environ.get("TEMPORAL_PORT", "").strip()
    if port_env.isdigit():
        return host, int(port_env)

    root = repo_root or _find_repo_root()
    if root is not None:
        nix_path = root / _TEMPORAL_NIX_REL
        if nix_path.is_file():
            try:
                text = nix_path.read_text(encoding="utf-8", errors="replace")
                m_host = re.search(
                    r"listenAddress\s*=\s*lib\.mkOption\s*\{[^}]*default\s*=\s*\"([^\"]+)\"",
                    text,
                    re.DOTALL,
                )
                m_port = re.search(
                    r"\bport\s*=\s*lib\.mkOption\s*\{[^}]*default\s*=\s*(\d+)",
                    text,
                    re.DOTALL,
                )
                if m_host and not os.environ.get("TEMPORAL_LISTEN_ADDRESS"):
                    host = m_host.group(1)
                if m_port:
                    return host, int(m_port.group(1))
            except OSError:
                pass
    # Fallback to Temporal standard gRPC port when nix module is absent (e.g. standalone install).
    return host, int(os.environ.get("TEMPORAL_DEFAULT_PORT", "7233"))


def resolve_temporal_address(address: str | None = None, repo_root: Path | None = None) -> str:
    """Resolve Temporal gRPC ``host:port`` from explicit arg, env, or Nix module SSOT."""
    if address and address.strip():
        return address.strip()
    env_addr = os.environ.get("TEMPORAL_ADDRESS", "").strip()
    if env_addr:
        return env_addr
    host, port = _parse_temporal_nix_defaults(repo_root=repo_root)
    return f"{host}:{port}"


def _split_host_port(address: str) -> tuple[str, int]:
    cleaned = address.strip()
    if cleaned.startswith("[") and "]:" in cleaned:
        host_part, port_part = cleaned[1:].rsplit("]:", 1)
        return host_part, int(port_part)
    if ":" not in cleaned:
        raise ValueError(f"Invalid Temporal address (expected host:port): {address!r}")
    host_part, port_part = cleaned.rsplit(":", 1)
    return host_part, int(port_part)


def _sdk_available() -> bool:
    return importlib.util.find_spec("temporalio") is not None


def _cli_path() -> str | None:
    override = os.environ.get("TEMPORAL_CLI_BIN", "").strip()
    if override:
        return override if Path(override).is_file() else None
    return shutil.which("temporal")


def probe_temporal_tcp(address: str, timeout_s: float = 1.5) -> tuple[bool, str | None]:
    """Perform a bounded TCP connect probe to the Temporal gRPC port."""
    try:
        host, port = _split_host_port(address)
    except ValueError as exc:
        return False, str(exc)
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, None
    except OSError as exc:
        return False, str(exc)


@dataclass
class AgentWorkflowInput:
    """Serializable input payload for ``DurableAgentWorkflow``."""

    workflow_id: str
    task: str
    lane: str
    submitted_at: str = field(default_factory=_utc_now_iso)
    metadata: dict[str, Any] = field(default_factory=dict)


def _build_temporal_workflow_class() -> type:
    """Return a ``temporalio``-decorated workflow class when SDK is installed, else plain class."""
    if _sdk_available():
        from temporalio import workflow  # type: ignore[import-not-found]

        @workflow.defn(name=_WORKFLOW_TYPE)
        class _SdkDurableAgentWorkflow:
            def __init__(self) -> None:
                self._state: dict[str, Any] = {"status": "initialized", "steps": []}

            @workflow.run
            async def run(self, payload: dict[str, Any]) -> dict[str, Any]:
                self._state = {
                    "status": "running",
                    "workflow_id": payload.get("workflow_id", ""),
                    "task": payload.get("task", ""),
                    "lane": payload.get("lane", ""),
                    "steps": ["accepted"],
                }
                self._state["status"] = "completed"
                return self._state

            @workflow.query
            def status(self) -> dict[str, Any]:
                return dict(self._state)

        return _SdkDurableAgentWorkflow

    class _PlainDurableAgentWorkflow:
        workflow_type: str = _WORKFLOW_TYPE

        def __init__(self) -> None:
            self._state: dict[str, Any] = {"status": "initialized", "steps": []}

        def run(self, payload: dict[str, Any]) -> dict[str, Any]:
            self._state = {
                "status": "completed",
                "workflow_id": payload.get("workflow_id", ""),
                "task": payload.get("task", ""),
                "lane": payload.get("lane", ""),
                "steps": ["accepted"],
            }
            return dict(self._state)

        def status(self) -> dict[str, Any]:
            return dict(self._state)

    return _PlainDurableAgentWorkflow


DurableAgentWorkflow = _build_temporal_workflow_class()


def execute_durable_step(
    workflow_id: str,
    step_id: str,
    fn: Callable[..., Any],
    *args: Any,
    journal_dir: str | Path | None = None,
    address: str | None = None,
    fail_closed: bool = False,
    **kwargs: Any,
) -> dict[str, Any]:
    """Execute a single idempotent durable step with honest backend reporting.

    Always journals the step idempotently via ``StepJournal`` so crashes replay
    cleanly without duplicating side effects. Reports whether Temporal is live
    or whether execution ran strictly on ``durable_step_journal_fallback``.
    """
    resolved_addr = resolve_temporal_address(address)
    reachable, err = probe_temporal_tcp(resolved_addr)
    if fail_closed and not reachable:
        raise TemporalUnavailableError(
            f"Temporal server unreachable at {resolved_addr}: {err}"
        )

    journal = dsj.StepJournal(workflow_id, journal_dir=journal_dir)
    result = journal.run_step(step_id, fn, *args, **kwargs)

    if reachable and _sdk_available():
        backend = "temporal_sdk"
    elif reachable and _cli_path():
        backend = "temporal_cli"
    else:
        backend = "durable_step_journal_fallback"

    return {
        "ok": True,
        "workflow_id": workflow_id,
        "step_id": step_id,
        "backend": backend,
        "temporal_address": resolved_addr,
        "temporal_reachable": reachable,
        "fallback_reason": None if reachable else (err or "temporal_unreachable"),
        "result": result,
        "journal_summary": journal.summary(),
    }


class TemporalAgentRunner:
    """Client & bridge for live Temporal workflows with honest step-journal fallback."""

    def __init__(
        self,
        *,
        address: str | None = None,
        namespace: str | None = None,
        task_queue: str | None = None,
        journal_dir: str | Path | None = None,
        timeout_s: float = 3.0,
        repo_root: Path | None = None,
    ) -> None:
        self.repo_root = repo_root or _find_repo_root()
        self.address = resolve_temporal_address(address, repo_root=self.repo_root)
        self.namespace = (
            namespace
            or os.environ.get("TEMPORAL_NAMESPACE", "").strip()
            or _DEFAULT_NAMESPACE
        )
        self.task_queue = (
            task_queue
            or os.environ.get("TEMPORAL_TASK_QUEUE", "").strip()
            or _DEFAULT_TASK_QUEUE
        )
        self.journal_dir = (
            Path(journal_dir) if journal_dir is not None else dsj.default_journal_dir()
        )
        self.timeout_s = float(timeout_s)

    def _select_backend(self) -> tuple[str, bool, str | None]:
        reachable, err = probe_temporal_tcp(self.address, timeout_s=min(self.timeout_s, 1.5))
        if reachable and _sdk_available():
            return "temporal_sdk", True, None
        if reachable and _cli_path():
            return "temporal_cli", True, None
        reason = err if not reachable else "temporal_sdk_and_cli_unavailable"
        return "durable_step_journal_fallback", False, reason

    def status(self) -> dict[str, Any]:
        backend, temporal_active, fallback_reason = self._select_backend()
        cli_bin = _cli_path()
        sdk_ok = _sdk_available()
        journal_latest = dsj.latest_journal_summary(self.journal_dir)
        journal_count = (
            len(list(self.journal_dir.glob("*.jsonl")))
            if self.journal_dir.is_dir()
            else 0
        )

        namespace_registered: bool | None = None
        if backend == "temporal_cli" and cli_bin:
            proc = subprocess.run(
                [
                    cli_bin,
                    "operator",
                    "namespace",
                    "describe",
                    self.namespace,
                    "--address",
                    self.address,
                ],
                capture_output=True,
                text=True,
                timeout=max(2.0, self.timeout_s),
                check=False,
            )
            namespace_registered = proc.returncode == 0
        elif backend == "temporal_sdk":
            namespace_registered = True

        return {
            "ok": True,
            "backend": backend,
            "temporal_address": self.address,
            "namespace": self.namespace,
            "task_queue": self.task_queue,
            "temporal_reachable": temporal_active,
            "namespace_registered": namespace_registered,
            "sdk_available": sdk_ok,
            "cli_available": bool(cli_bin),
            "fallback_reason": fallback_reason,
            "journal_dir": str(self.journal_dir),
            "journal_workflows": journal_count,
            "latest_journal": journal_latest,
        }

    def _submit_via_sdk(self, wf_input: AgentWorkflowInput) -> dict[str, Any]:
        from temporalio.client import Client  # type: ignore[import-not-found]

        async def _run() -> dict[str, Any]:
            client = await Client.connect(self.address, namespace=self.namespace)
            handle = await client.start_workflow(
                DurableAgentWorkflow.run,
                asdict(wf_input),
                id=wf_input.workflow_id,
                task_queue=self.task_queue,
            )
            desc = await handle.describe()
            return {
                "workflow_id": handle.id,
                "run_id": handle.first_execution_run_id,
                "status": str(getattr(desc, "status", "RUNNING")),
            }

        return asyncio.run(_run())

    def _submit_via_cli(self, wf_input: AgentWorkflowInput) -> dict[str, Any]:
        cli_bin = _cli_path()
        if not cli_bin:
            raise TemporalUnavailableError("temporal CLI not found in PATH")
        cmd = [
            cli_bin,
            "workflow",
            "start",
            "--address",
            self.address,
            "--namespace",
            self.namespace,
            "--workflow-id",
            wf_input.workflow_id,
            "--type",
            _WORKFLOW_TYPE,
            "--task-queue",
            self.task_queue,
            "--input",
            json.dumps(asdict(wf_input), separators=(",", ":")),
            "--output",
            "json",
        ]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(5.0, self.timeout_s),
            check=False,
        )
        if proc.returncode != 0:
            raise TemporalUnavailableError(
                f"temporal workflow start failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
            )
        run_id = ""
        raw = proc.stdout.strip()
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    run_id = str(parsed.get("runId") or parsed.get("run_id") or "")
            except json.JSONDecodeError:
                m = re.search(r"RunId\s+([0-9a-fA-F-]+)", raw)
                if m:
                    run_id = m.group(1)
        return {
            "workflow_id": wf_input.workflow_id,
            "run_id": run_id,
            "status": "QUEUED_NO_WORKER",
        }

    def submit(
        self,
        *,
        task: str,
        lane: str,
        workflow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        fail_closed: bool = False,
    ) -> dict[str, Any]:
        clean_task = task.strip()
        clean_lane = lane.strip()
        if not clean_task:
            raise ValueError("task must be non-empty")
        if not clean_lane:
            raise ValueError("lane must be non-empty")

        wf_id = (
            workflow_id.strip()
            if workflow_id and workflow_id.strip()
            else f"ouros-{clean_lane}-{uuid.uuid4().hex[:12]}"
        )
        wf_input = AgentWorkflowInput(
            workflow_id=wf_id,
            task=clean_task,
            lane=clean_lane,
            metadata=dict(metadata or {}),
        )
        backend, temporal_active, fallback_reason = self._select_backend()
        if fail_closed and not temporal_active:
            raise TemporalUnavailableError(
                f"Temporal unavailable at {self.address} ({fallback_reason}); fail_closed=True"
            )

        # Always record an idempotent local step-journal submission anchor as well.
        journal = dsj.StepJournal(wf_id, journal_dir=self.journal_dir)

        if backend == "temporal_sdk":
            res = self._submit_via_sdk(wf_input)
            journal.run_step("submit", lambda: {"backend": "temporal_sdk", **res, "task": clean_task, "lane": clean_lane})
            return {
                "ok": True,
                "backend": "temporal_sdk",
                "temporal_address": self.address,
                "namespace": self.namespace,
                "task_queue": self.task_queue,
                "workflow_id": res["workflow_id"],
                "run_id": res.get("run_id", ""),
                "status": "QUEUED_NO_WORKER",
                "worker_active": False,
                "note": "Submitted to Temporal task queue; no Temporal worker is registered in this repo to execute DurableAgentWorkflow.",
                "lane": clean_lane,
                "task": clean_task,
                "fallback_reason": None,
            }

        if backend == "temporal_cli":
            res = self._submit_via_cli(wf_input)
            journal.run_step("submit", lambda: {"backend": "temporal_cli", **res, "task": clean_task, "lane": clean_lane})
            return {
                "ok": True,
                "backend": "temporal_cli",
                "temporal_address": self.address,
                "namespace": self.namespace,
                "task_queue": self.task_queue,
                "workflow_id": res["workflow_id"],
                "run_id": res.get("run_id", ""),
                "status": "QUEUED_NO_WORKER",
                "worker_active": False,
                "note": "Submitted to Temporal task queue; no Temporal worker is registered in this repo to execute DurableAgentWorkflow.",
                "lane": clean_lane,
                "task": clean_task,
                "fallback_reason": None,
            }

        # Honest fallback to durable_step_journal.py (never claims Temporal execution).
        journal.run_step(
            "submit",
            lambda: {
                "backend": "durable_step_journal_fallback",
                "workflow_id": wf_id,
                "lane": clean_lane,
                "task": clean_task,
                "metadata": wf_input.metadata,
                "submitted_at": wf_input.submitted_at,
            },
        )
        return {
            "ok": True,
            "backend": "durable_step_journal_fallback",
            "temporal_address": self.address,
            "namespace": self.namespace,
            "task_queue": self.task_queue,
            "workflow_id": wf_id,
            "run_id": "",
            "status": "JOURNALED_FALLBACK",
            "lane": clean_lane,
            "task": clean_task,
            "fallback_reason": fallback_reason or "temporal_unreachable",
            "journal_path": str(journal.journal_path),
        }

    def describe(self, workflow_id: str) -> dict[str, Any]:
        backend, temporal_active, fallback_reason = self._select_backend()
        if backend == "temporal_sdk":
            from temporalio.client import Client  # type: ignore[import-not-found]

            async def _desc() -> dict[str, Any]:
                client = await Client.connect(self.address, namespace=self.namespace)
                handle = client.get_workflow_handle(workflow_id)
                desc = await handle.describe()
                return {
                    "ok": True,
                    "backend": "temporal_sdk",
                    "workflow_id": workflow_id,
                    "run_id": getattr(desc, "run_id", ""),
                    "status": str(getattr(desc, "status", "")),
                    "workflow_type": str(getattr(desc, "workflow_type", _WORKFLOW_TYPE)),
                }

            return asyncio.run(_desc())

        if backend == "temporal_cli":
            cli_bin = _cli_path()
            if cli_bin:
                proc = subprocess.run(
                    [
                        cli_bin,
                        "workflow",
                        "describe",
                        "--address",
                        self.address,
                        "--namespace",
                        self.namespace,
                        "--workflow-id",
                        workflow_id,
                        "--output",
                        "json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=max(5.0, self.timeout_s),
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    try:
                        parsed = json.loads(proc.stdout)
                    except json.JSONDecodeError:
                        parsed = {"raw": proc.stdout.strip()}
                    return {
                        "ok": True,
                        "backend": "temporal_cli",
                        "workflow_id": workflow_id,
                        "temporal_description": parsed,
                    }

        journal = dsj.StepJournal(workflow_id, journal_dir=self.journal_dir)
        return {
            "ok": journal.journal_path.is_file(),
            "backend": "durable_step_journal_fallback",
            "workflow_id": workflow_id,
            "temporal_reachable": temporal_active,
            "fallback_reason": fallback_reason,
            "journal_summary": journal.summary(),
        }

    def query(self, workflow_id: str, query_name: str = "status") -> dict[str, Any]:
        backend, temporal_active, fallback_reason = self._select_backend()
        if backend == "temporal_sdk":
            from temporalio.client import Client  # type: ignore[import-not-found]

            async def _q() -> dict[str, Any]:
                client = await Client.connect(self.address, namespace=self.namespace)
                handle = client.get_workflow_handle(workflow_id)
                result = await handle.query(query_name)
                return {
                    "ok": True,
                    "backend": "temporal_sdk",
                    "workflow_id": workflow_id,
                    "query": query_name,
                    "result": result,
                }

            return asyncio.run(_q())

        if backend == "temporal_cli":
            cli_bin = _cli_path()
            if cli_bin:
                proc = subprocess.run(
                    [
                        cli_bin,
                        "workflow",
                        "query",
                        "--address",
                        self.address,
                        "--namespace",
                        self.namespace,
                        "--workflow-id",
                        workflow_id,
                        "--name",
                        query_name,
                        "--output",
                        "json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=max(5.0, self.timeout_s),
                    check=False,
                )
                if proc.returncode == 0:
                    return {
                        "ok": True,
                        "backend": "temporal_cli",
                        "workflow_id": workflow_id,
                        "query": query_name,
                        "result": proc.stdout.strip(),
                    }

        journal = dsj.StepJournal(workflow_id, journal_dir=self.journal_dir)
        return {
            "ok": journal.journal_path.is_file(),
            "backend": "durable_step_journal_fallback",
            "workflow_id": workflow_id,
            "query": query_name,
            "temporal_reachable": temporal_active,
            "fallback_reason": fallback_reason,
            "result": journal.summary(),
        }

    def list_workflows(self, *, limit: int = 50) -> dict[str, Any]:
        backend, temporal_active, fallback_reason = self._select_backend()
        workflows: list[dict[str, Any]] = []

        if backend == "temporal_sdk":
            from temporalio.client import Client  # type: ignore[import-not-found]

            async def _list() -> list[dict[str, Any]]:
                client = await Client.connect(self.address, namespace=self.namespace)
                items: list[dict[str, Any]] = []
                async for wf in client.list_workflows():
                    items.append(
                        {
                            "workflow_id": wf.id,
                            "run_id": wf.run_id,
                            "workflow_type": wf.workflow_type,
                            "status": str(wf.status),
                            "task_queue": wf.task_queue,
                        }
                    )
                    if len(items) >= limit:
                        break
                return items

            workflows = asyncio.run(_list())
            return {
                "ok": True,
                "backend": "temporal_sdk",
                "temporal_address": self.address,
                "namespace": self.namespace,
                "count": len(workflows),
                "workflows": workflows,
            }

        if backend == "temporal_cli":
            cli_bin = _cli_path()
            if cli_bin:
                proc = subprocess.run(
                    [
                        cli_bin,
                        "workflow",
                        "list",
                        "--address",
                        self.address,
                        "--namespace",
                        self.namespace,
                        "--limit",
                        str(max(1, int(limit))),
                        "--output",
                        "json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=max(5.0, self.timeout_s),
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    try:
                        raw_items = json.loads(proc.stdout)
                    except json.JSONDecodeError:
                        raw_items = []
                    if isinstance(raw_items, list):
                        for item in raw_items[:limit]:
                            if not isinstance(item, dict):
                                continue
                            exe = item.get("execution") or {}
                            wtype = item.get("type") or {}
                            workflows.append(
                                {
                                    "workflow_id": exe.get("workflowId") or item.get("workflowId", ""),
                                    "run_id": exe.get("runId") or item.get("runId", ""),
                                    "workflow_type": wtype.get("name") or item.get("type", ""),
                                    "status": str(item.get("status", "")),
                                    "task_queue": item.get("taskQueue", ""),
                                }
                            )
                return {
                    "ok": True,
                    "backend": "temporal_cli",
                    "temporal_address": self.address,
                    "namespace": self.namespace,
                    "count": len(workflows),
                    "workflows": workflows,
                }

        # Honest fallback: list step-journal files.
        if self.journal_dir.is_dir():
            for entry in sorted(self.journal_dir.glob("*.jsonl"))[:limit]:
                journal = dsj.StepJournal(entry.stem, journal_dir=self.journal_dir)
                workflows.append(journal.summary())
        return {
            "ok": True,
            "backend": "durable_step_journal_fallback",
            "temporal_address": self.address,
            "namespace": self.namespace,
            "temporal_reachable": temporal_active,
            "fallback_reason": fallback_reason or "temporal_unreachable",
            "count": len(workflows),
            "workflows": workflows,
        }

    def reconcile(self, *, check_pids: bool = True) -> dict[str, Any]:
        backend, temporal_active, fallback_reason = self._select_backend()
        journal_report = dsj.reconcile_boot_journals(
            self.journal_dir,
            check_pids=check_pids,
        )
        temporal_listed: int | None = None
        if temporal_active:
            listed = self.list_workflows(limit=100)
            temporal_listed = int(listed.get("count", 0))
        return {
            "ok": True,
            "backend": backend,
            "temporal_address": self.address,
            "temporal_reachable": temporal_active,
            "fallback_reason": fallback_reason,
            "temporal_workflows_observed": temporal_listed,
            "journal_reconcile": journal_report,
        }
