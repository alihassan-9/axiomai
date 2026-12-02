"""Orchestrator: Google ADK workflow driving the audit pipeline.

The pipeline is modelled as an ADK ``SequentialAgent`` (the supervisor) whose
sub-agents are deterministic workflow agents, one per stage:

    extraction -> math_audit -> controls -> policy_check -> correction -> risk -> report

Each sub-agent reads and writes the shared **session state** (ADK's
``session.state`` is our :class:`AuditState`) and emits an ADK **event** that
we mirror to Redis so the frontend can stream the run. State is the durable
working memory, events are the observable timeline.

The ADK sub-agents wrap the *same* pure functions used everywhere else
(``extraction.run`` etc.), so the result is identical whether the audit runs
under ADK or the plain sequential loop. The sequential loop is used only if ADK
cannot be imported or fails at runtime, and every audit records which engine
ran, why any fallback happened, and a per-step trace (``state["orchestration"]``).
A run that did not complete every step is treated as failed.
"""
from __future__ import annotations

import asyncio
import copy
import inspect
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import structlog

from app.agents import controls, correction, extraction, math_audit, policy_compliance, report, risk
from app.agents.state import AuditState
from app.services.events import publish_progress

log = structlog.get_logger(__name__)

# (name, function, progress%) - single source of truth for both ADK and fallback.
# extraction -> math_audit -> controls -> policy_check -> correction -> risk -> report
_STEPS: list[tuple[str, Callable[[AuditState], AuditState], int]] = [
    ("extraction", extraction.run, 20),
    ("math_audit", math_audit.run, 35),
    ("controls", controls.run, 50),
    ("policy_check", policy_compliance.run, 62),
    ("correction", correction.run, 74),
    ("risk", risk.run, 86),
    ("report", report.run, 95),
]

_STATE_KEY = "audit"  # where the AuditState lives inside ADK session.state


def _instrumented(name: str, fn: Callable[[AuditState], AuditState], progress: int):
    """Wrap a stage function so it publishes start/finish progress to Redis."""

    def node(state: AuditState) -> AuditState:
        publish_progress(state["audit_id"], name, "running", f"Agent '{name}' started", progress - 10)
        started = time.perf_counter()
        result = fn(state)
        # Execution trace: which agents ran, in what order, how long each took.
        result.setdefault("trace", []).append(
            {"step": name, "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
        publish_progress(state["audit_id"], name, "completed", f"Agent '{name}' finished", progress)
        return result

    return node


# --------------------------------------------------------------------------- #
# Google ADK path
# --------------------------------------------------------------------------- #
def _build_adk_agent(blob: bytes | None = None, steps: list | None = None):
    """Build the ADK SequentialAgent. Raises ImportError if ADK is absent.

    ``blob`` is the original document. ADK copies session state on every event, and
    carrying a multi-page PDF through it made one audit take minutes (measured: 47.8 s
    against 3.9 s for the same stages run directly), so the bytes are handed to each
    stage here instead of living in session state."""
    from collections.abc import AsyncGenerator

    from google.adk.agents import BaseAgent, SequentialAgent
    from google.adk.agents.invocation_context import InvocationContext
    from google.adk.events import Event, EventActions

    class _StageAgent(BaseAgent):
        """A deterministic ADK workflow agent wrapping one pipeline stage.

        Reads the AuditState from session state, runs the stage function, and
        writes the mutated state back via an event ``state_delta`` - the
        ADK-idiomatic way to make state changes observable and replayable.
        """

        # BaseAgent is a pydantic model; allow our plain callable as a field.
        model_config = {"arbitrary_types_allowed": True}
        fn: Callable[[AuditState], AuditState]
        progress: int
        blob: bytes | None = None

        async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
            state: AuditState = dict(ctx.session.state.get(_STATE_KEY, {}))  # type: ignore[assignment]
            if self.blob is not None:
                state["pdf_bytes"] = self.blob
            # Stage functions are sync/CPU-bound (SymPy, regex) - keep the event
            # loop responsive by running them in a worker thread.
            updated = dict(await asyncio.to_thread(
                _instrumented(self.name, self.fn, self.progress), state
            ))
            updated.pop("pdf_bytes", None)
            yield Event(
                author=self.name,
                actions=EventActions(state_delta={_STATE_KEY: updated}),
            )

    sub_agents = [
        _StageAgent(name=name, fn=fn, progress=progress, blob=blob)
        for name, fn, progress in (_STEPS if steps is None else steps)
    ]
    return SequentialAgent(name="audit_orchestrator", sub_agents=sub_agents)


def warm_up() -> None:
    """Import Google ADK ahead of the first audit.

    Importing ``google.adk.agents`` pulls in the Vertex AI SDK and was measured at
    46 s on a developer laptop; paid inside the first audit, that is what a user
    waits for. Call this in a background thread at process start."""
    started = time.perf_counter()
    try:
        _build_adk_agent()
        from google.adk.runners import Runner  # noqa: F401
        from google.adk.sessions import InMemorySessionService  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - warm-up is an optimisation; the audit path handles ADK errors
        log.info("adk_warm_up_skipped", error=str(exc))
        return
    log.info("adk_warm_up_done", seconds=round(time.perf_counter() - started, 1))


def warm_up_in_background() -> None:
    import threading
    threading.Thread(target=warm_up, name="adk-warm-up", daemon=True).start()


async def _maybe_await(value):
    """ADK's session service is synchronous in 0.3.x and async in later releases."""
    return await value if inspect.isawaitable(value) else value


async def _run_adk_async(initial: AuditState) -> AuditState:
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    initial = dict(initial)  # type: ignore[assignment]
    blob = initial.pop("pdf_bytes", None)  # type: ignore[misc]
    agent = _build_adk_agent(blob, _remaining(initial))
    session_service = InMemorySessionService()
    app_name, user_id = "auditor", initial["org_id"]
    session = await _maybe_await(session_service.create_session(
        app_name=app_name,
        user_id=user_id,
        session_id=initial["audit_id"],
        state={_STATE_KEY: initial},
    ))
    runner = Runner(agent=agent, app_name=app_name, session_service=session_service)
    trigger = types.Content(role="user", parts=[types.Part(text="run audit")])
    async for _ in runner.run_async(
        user_id=user_id, session_id=session.id, new_message=trigger
    ):
        pass  # progress is streamed via Redis inside each stage; events drive state
    final = await _maybe_await(session_service.get_session(
        app_name=app_name, user_id=user_id, session_id=session.id
    ))
    result = dict(final.state.get(_STATE_KEY, initial))
    if blob is not None:
        result["pdf_bytes"] = blob
    return result  # type: ignore[return-value]


def _run_adk(initial: AuditState) -> AuditState:
    """Drive the async ADK pipeline from a sync caller.

    The Celery worker has no event loop, so ``asyncio.run`` works directly.
    Under ``INLINE_AUDIT_EXECUTION`` the call happens inside FastAPI's running
    loop, where ``asyncio.run`` is illegal - there we run it in a worker thread
    with its own loop. ImportError (ADK not installed) propagates either way so
    ``run_pipeline`` can fall back to sequential execution.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_run_adk_async(initial))  # no loop running (worker)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(_run_adk_async(initial))).result()


# --------------------------------------------------------------------------- #
# Fallback path (no framework) - identical stage functions, run in order.
# --------------------------------------------------------------------------- #
def run_stage(name: str, state: AuditState) -> AuditState:
    """Run one named stage ahead of the pipeline. ``run_pipeline`` then skips it
    (it is in the trace) and still requires it, so the audit stays complete."""
    for step, fn, progress in _STEPS:
        if step == name:
            return _instrumented(step, fn, progress)(state)
    raise KeyError(name)


def _remaining(state: AuditState) -> list:
    done = {t["step"] for t in state.get("trace", [])}
    return [s for s in _STEPS if s[0] not in done]


def _run_sequential(initial: AuditState) -> AuditState:
    state = initial
    for name, fn, progress in _remaining(initial):
        state = _instrumented(name, fn, progress)(state)
    return state


def run_pipeline(initial: AuditState) -> AuditState:
    """Execute the full agent pipeline.

    Prefers the Google ADK orchestration; if ``google-adk`` is unavailable (or
    its runtime errors), falls back to plain sequential execution of the same
    stage functions. Either way the result is one fully-populated AuditState.
    """
    publish_progress(initial["audit_id"], "orchestrator", "running", "Pipeline started", 5)
    try:
        engine, fallback_reason = "google-adk", ""
        try:
            final: dict[str, Any] = dict(_run_adk(copy.deepcopy(initial)))
        except ImportError as exc:
            engine, fallback_reason = "sequential", f"google-adk not importable: {exc}"
        except Exception as exc:  # noqa: BLE001 - ADK runtime fault: rerun on the plain loop, recorded below
            engine, fallback_reason = "sequential", f"google-adk runtime error: {exc}"
        if engine == "sequential":
            log.warning("orchestrator_fallback_sequential", audit_id=initial.get("audit_id"),
                        reason=fallback_reason)
            final = dict(_run_sequential(copy.deepcopy(initial)))

        ran = [t["step"] for t in final.get("trace", [])]
        expected = [name for name, _, _ in _STEPS]
        if ran != expected:
            raise RuntimeError(f"pipeline incomplete: ran {ran}, expected {expected}")
        # Recorded on every audit, so a fallback can never happen silently.
        final["orchestration"] = {"engine": engine, "fallback_reason": fallback_reason,
                                  "steps": final.get("trace", [])}
        publish_progress(initial["audit_id"], "done", "completed", "Audit complete", 100)
        return final  # type: ignore[return-value]
    except Exception as exc:
        log.exception("pipeline_failed", audit_id=initial.get("audit_id"))
        publish_progress(initial["audit_id"], "error", "failed", str(exc), 100)
        initial["error"] = str(exc)
        return initial
