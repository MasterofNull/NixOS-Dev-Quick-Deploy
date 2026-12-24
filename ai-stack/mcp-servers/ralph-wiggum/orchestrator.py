import asyncio
import logging
import random
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any

import httpx

# Configure logging
logger = logging.getLogger("ralph_orchestrator")


def _backend_to_profile(backend: str) -> str:
    """Map Ralph backend names onto hybrid coordinator delegation profiles."""
    normalized = str(backend or "").strip().lower()
    if normalized in {"aider", "goose", "autogpt", "langchain"}:
        return "local-tool-calling"
    if normalized in {"continue", "continue-server"}:
        return "default"
    return "default"


def _extract_delegate_content(payload: Dict[str, Any]) -> str:
    """Pull assistant text from ai-coordinator delegate responses."""
    if not isinstance(payload, dict):
        return ""

    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict):
            return str(message.get("content") or "").strip()

    result = payload.get("result")
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()

    content = payload.get("content")
    if isinstance(content, str):
        return content.strip()

    return ""


@dataclass
class TaskResult:
    success: bool
    iterations: int
    output: str
    metadata: Dict[str, Any]


class RalphOrchestrator:
    """
    Layer 1 Orchestrator: Ralph Wiggum
    Manages iterative tasks and delegates to Hybrid Coordinator (Layer 2) and AIDB (Layer 3).
    """

    def __init__(self, hybrid_client, aidb_client, learning_client=None):
        self.hybrid = hybrid_client  # Layer 2: Router
        self.aidb = aidb_client  # Layer 3: Knowledge
        self.learning = learning_client  # Cross-cutting: Telemetry

    async def execute_agent(
        self,
        backend: str,
        prompt: str,
        context: Optional[Dict[str, Any]] = None,
        iteration: int = 1,
    ) -> Dict[str, Any]:
        """
        Execute a single agent iteration via nested orchestration.

        1. Retrieve context from AIDB (Layer 3)
        2. Route via Hybrid Coordinator (Layer 2)
        3. Return the combined result

        Returns:
            {
                "exit_code": int,
                "output": str,
                "completed": bool,
                "error": str | None,
                "route": str,
            }
        """
        try:
            # Step 1: Fetch context from AIDB
            aidb_context = {}
            try:
                search_results = await self.aidb.vector_search(
                    query=prompt, collection="error-solutions", limit=3
                )
                aidb_context = {"search_results": search_results}
            except Exception as e:
                logger.warning("aidb_context_fetch_failed: %s", e)

            # Merge task context with AIDB context
            merged_context = {**(context or {}), **aidb_context, "iteration": iteration}

            # Step 2: Delegate through Hybrid Coordinator with jittered backoff
            # on transient 503/429 slot saturation before falling back to route_search.
            delegate_result: Dict[str, Any] = {}
            response_text = ""
            route = "delegate"
            max_attempts = 3
            for attempt in range(1, max_attempts + 1):
                try:
                    delegate_result = await self.hybrid.delegate_task(
                        task=prompt,
                        profile=_backend_to_profile(backend),
                        prefer_local=True,
                        context=merged_context,
                    )
                    response_text = _extract_delegate_content(delegate_result)
                    break
                except httpx.HTTPStatusError as e:
                    status = e.response.status_code if e.response is not None else 0
                    if status in (429, 502, 503, 504) and attempt < max_attempts:
                        delay = (1.5 * (2 ** (attempt - 1))) + random.uniform(0.1, 0.6)
                        logger.warning(
                            "delegate_transient_http_%d attempt=%d/%d backoff=%.2fs",
                            status, attempt, max_attempts, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    if status in (429, 502, 503, 504):
                        logger.warning(
                            "delegate_saturated_fallback_route_search status=%d backend=%s",
                            status, backend,
                        )
                        response_text = ""
                        break
                    raise
                except httpx.TimeoutException:
                    if attempt < max_attempts:
                        delay = (1.5 * (2 ** (attempt - 1))) + random.uniform(0.1, 0.6)
                        logger.warning(
                            "delegate_timeout attempt=%d/%d backoff=%.2fs",
                            attempt, max_attempts, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    raise

            # Fall back to retrieval only if delegation produced no usable text.
            if not response_text:
                routing_result = await self.hybrid.route_search(
                    prompt=prompt,
                    prefer_local=True,
                    context=merged_context,
                )
                route = routing_result.get("backend", "unknown")
                response_text = routing_result.get("response", "")

            logger.info(
                "agent_iteration_completed backend=%s route=%s iteration=%d resp_len=%d",
                backend, route, iteration, len(response_text),
            )

            # Step 3: Telemetry
            if self.learning:
                try:
                    await self.learning.submit_event(
                        layer="ralph",
                        event_type="agent_iteration",
                        data={
                            "backend": backend,
                            "route": route,
                            "iteration": iteration,
                            "prompt_length": len(prompt),
                            "response_length": len(response_text),
                        },
                    )
                except Exception as e:
                    logger.debug("telemetry_submit_failed: %s", e)

            try:
                lib_dir = str(Path(__file__).resolve().parents[3] / "scripts" / "ai" / "lib")
                if lib_dir not in sys.path:
                    sys.path.insert(0, lib_dir)
                import nats_events  # type: ignore

                await asyncio.to_thread(
                    nats_events.publish,
                    "ouros.agent.iteration",
                    {
                        "backend": backend,
                        "route": route,
                        "iteration": iteration,
                        "completed": bool(response_text),
                        "prompt_length": len(prompt),
                        "response_length": len(response_text),
                    },
                    "ralph-wiggum",
                )
            except Exception:
                pass

            return {
                "exit_code": 0,
                "output": response_text,
                "completed": bool(response_text),
                "error": None,
                "route": route,
            }

        except httpx.ConnectError as e:
            logger.error("agent_connection_error backend=%s: %s", backend, e)
            return {
                "exit_code": 1,
                "output": "",
                "completed": False,
                "error": f"Connection failed: {e}",
            }
        except httpx.TimeoutException as e:
            logger.error("agent_timeout backend=%s: %s", backend, e)
            return {
                "exit_code": 1,
                "output": "",
                "completed": False,
                "error": f"Timeout: {e}",
            }
        except Exception as e:
            logger.error("agent_execution_error backend=%s: %s", backend, e)
            return {
                "exit_code": 1,
                "output": "",
                "completed": False,
                "error": str(e),
            }

    async def execute_task(
        self, task_description: str, backend: str = "aider", max_iterations: int = 10
    ) -> TaskResult:
        """
        Execute a full task using nested orchestration.
        Iterates calling execute_agent until success or max_iterations.
        """
        task_id = str(uuid.uuid4())
        logger.info("starting_task task_id=%s desc=%s", task_id, task_description[:50])

        iteration = 0
        final_output = ""
        success = False

        while iteration < max_iterations:
            iteration += 1
            result = await self.execute_agent(
                backend=backend,
                prompt=task_description,
                iteration=iteration,
            )

            if result.get("exit_code") == 0 and result.get("completed"):
                success = True
                final_output = result.get("output", "")
                break

        return TaskResult(
            success=success,
            iterations=iteration,
            output=final_output,
            metadata={"task_id": task_id},
        )
