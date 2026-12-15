"""FastAPI + Server-Sent Events (SSE) HTTP control plane with remote ConfirmationBus."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from tcs_harness.context.session import SessionStore
from tcs_harness.context.skills import SkillRegistry
from tcs_harness.events import EventType, HarnessEvent
from tcs_harness.models.base import ModelProvider
from tcs_harness.models.router import create_model_provider
from tcs_harness.policy.confirmation import AutoApproveBus, ConfirmationRequest
from tcs_harness.policy.engine import ApprovalMode, PolicyEngine
from tcs_harness.policy.hooks import CommandStopGate, HookManager
from tcs_harness.runner import AgentRunner, RunResult
from tcs_harness.subagents.orchestrator import register_subagent_tool
from tcs_harness.types import HarnessConfig


class AsyncQueueConfirmationBus:
    """Remote ConfirmationBus awaiting HTTP approval decisions per tool_call.id."""

    def __init__(self, timeout_sec: float = 300.0) -> None:
        self.timeout_sec = timeout_sec
        self._pending_futures: dict[str, asyncio.Future[bool]] = {}
        self._pending_meta: dict[str, dict[str, Any]] = {}

    def list_pending(self) -> list[dict[str, Any]]:
        return list(self._pending_meta.values())

    def resolve(self, call_id: str, approved: bool) -> bool:
        fut = self._pending_futures.get(call_id)
        if fut is None or fut.done():
            return False
        fut.set_result(approved)
        self._pending_meta.pop(call_id, None)
        return True

    async def request_confirmation(self, req: ConfirmationRequest) -> bool:
        loop = asyncio.get_running_loop()
        call_id = req.tool_call.id
        fut: asyncio.Future[bool] = loop.create_future()
        self._pending_futures[call_id] = fut
        self._pending_meta[call_id] = {
            "call_id": call_id,
            "agent_name": req.agent_name,
            "tool": req.tool_call.name,
            "arguments": req.tool_call.arguments,
            "reason": req.reason,
        }
        try:
            return await asyncio.wait_for(fut, timeout=self.timeout_sec)
        except TimeoutError:
            return False
        finally:
            self._pending_futures.pop(call_id, None)
            self._pending_meta.pop(call_id, None)


class StartRunRequest(BaseModel):
    prompt: str
    model: str | None = None
    mode: ApprovalMode = ApprovalMode.AUTO_EDIT
    max_steps: int = 25
    stream: bool = True
    resume_session_id: str | None = None
    auto_approve: bool = False
    verify_commands: list[str] = []


class ConfirmActionRequest(BaseModel):
    call_id: str
    approved: bool


@dataclass
class ManagedRun:
    run_id: str
    session_id: str
    confirmation_bus: AsyncQueueConfirmationBus | None
    events: list[HarnessEvent] = field(default_factory=list)
    subscribers: list[asyncio.Queue[HarnessEvent | None]] = field(default_factory=list)
    result: RunResult | None = None
    error: str | None = None
    done: bool = False
    task: asyncio.Task[None] | None = None

    def push_event(self, evt: HarnessEvent) -> None:
        self.events.append(evt)
        for q in list(self.subscribers):
            q.put_nowait(evt)

    def mark_finished(self) -> None:
        self.done = True
        for q in list(self.subscribers):
            q.put_nowait(None)


def create_app(
    workspace: Path | None = None,
    default_model: str = "gemini:gemini-2.5-flash",
    provider_factory: Callable[[str], ModelProvider] | None = None,
) -> FastAPI:
    """Create the FastAPI HTTP/SSE server exposing AgentRunner, sessions, skills, and approvals."""
    root = (workspace or Path.cwd()).resolve()
    resolve_provider = provider_factory or create_model_provider
    runs: dict[str, ManagedRun] = {}

    app = FastAPI(title="tcs-agent-harness API", version="0.2.0")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": "0.2.0", "workspace": str(root)}

    @app.get("/skills")
    async def list_skills() -> dict[str, Any]:
        reg = SkillRegistry([root / "skills", root / ".agents" / "skills"])
        return {
            "skills": [
                {"name": s.name, "description": s.description, "path": str(s.skill_file)}
                for s in reg.list_skills()
            ]
        }

    @app.get("/sessions")
    async def list_sessions() -> dict[str, Any]:
        sessions_dir = root / ".tcs" / "sessions"
        return {"sessions": SessionStore.list_sessions(sessions_dir)}

    @app.get("/sessions/{session_id}")
    async def get_session(session_id: str) -> dict[str, Any]:
        sessions_dir = root / ".tcs" / "sessions"
        if not (sessions_dir / session_id).is_dir():
            raise HTTPException(status_code=404, detail=f"Session '{session_id}' not found.")
        store = SessionStore(sessions_dir, session_id=session_id)
        return {
            "session_id": session_id,
            "messages": [m.model_dump() for m in store.load_messages()],
            "events": [e.model_dump() for e in store.load_events()],
        }

    @app.post("/runs")
    async def start_run(req: StartRunRequest) -> dict[str, Any]:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        model_spec = req.model or default_model
        provider = resolve_provider(model_spec)
        session_store = SessionStore(
            root / ".tcs" / "sessions",
            session_id=req.resume_session_id,
        )
        remote_bus = None if req.auto_approve else AsyncQueueConfirmationBus()
        bus = AutoApproveBus() if req.auto_approve else remote_bus

        managed = ManagedRun(
            run_id=run_id,
            session_id=session_store.session_id,
            confirmation_bus=remote_bus,
        )
        runs[run_id] = managed

        cfg = HarnessConfig(
            model=model_spec,
            workspace=root,
            max_steps=req.max_steps,
            stream=req.stream,
        )
        hooks = HookManager(stop_gates=[CommandStopGate(c) for c in req.verify_commands])
        runner = AgentRunner(
            config=cfg,
            provider=provider,
            policy=PolicyEngine(mode=req.mode),
            confirmation_bus=bus,  # type: ignore[arg-type]
            hooks=hooks,
            session_store=session_store,
            on_event=managed.push_event,
        )
        register_subagent_tool(runner)

        async def _driver() -> None:
            try:
                managed.result = await runner.run(
                    req.prompt,
                    resume=bool(req.resume_session_id),
                )
            except Exception as exc:  # noqa: BLE001
                managed.error = str(exc)
                runner.emit(EventType.RUN_ERROR, reason=str(exc))
            finally:
                managed.mark_finished()

        managed.task = asyncio.create_task(_driver())
        return {
            "run_id": run_id,
            "session_id": session_store.session_id,
            "status": "running",
        }

    @app.get("/runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        managed = runs.get(run_id)
        if managed is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
        pending = managed.confirmation_bus.list_pending() if managed.confirmation_bus else []
        status = "error" if managed.error else ("completed" if managed.done else "running")
        payload: dict[str, Any] = {
            "run_id": managed.run_id,
            "session_id": managed.session_id,
            "status": status,
            "pending_approvals": pending,
            "event_count": len(managed.events),
        }
        if managed.error:
            payload["error"] = managed.error
        if managed.result is not None:
            payload["final_output"] = managed.result.final_output
            payload["steps_used"] = managed.result.steps_used
            payload["usage"] = managed.result.usage.model_dump()
            payload["completed"] = managed.result.completed
        return payload

    @app.post("/runs/{run_id}/confirm")
    async def confirm_tool(run_id: str, body: ConfirmActionRequest) -> dict[str, Any]:
        managed = runs.get(run_id)
        if managed is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")
        if managed.confirmation_bus is None:
            raise HTTPException(status_code=400, detail="Run uses auto_approve mode.")
        resolved = managed.confirmation_bus.resolve(body.call_id, body.approved)
        if not resolved:
            raise HTTPException(
                status_code=404,
                detail=f"No pending approval found for call_id '{body.call_id}'.",
            )
        return {"resolved": True, "call_id": body.call_id, "approved": body.approved}

    @app.get("/runs/{run_id}/events")
    async def stream_run_events(run_id: str) -> StreamingResponse:
        managed = runs.get(run_id)
        if managed is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found.")

        queue: asyncio.Queue[HarnessEvent | None] = asyncio.Queue()
        # Snapshot existing events and subscribe before yielding to avoid race gaps
        buffered = list(managed.events)
        already_done = managed.done
        if not already_done:
            managed.subscribers.append(queue)

        async def _sse_generator() -> AsyncIterator[str]:
            seen_ids: set[str] = set()
            try:
                for evt in buffered:
                    seen_ids.add(evt.event_id)
                    yield f"event: {evt.type.value}\ndata: {evt.model_dump_json()}\n\n"
                if already_done:
                    return
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    if item.event_id in seen_ids:
                        continue
                    seen_ids.add(item.event_id)
                    yield f"event: {item.type.value}\ndata: {item.model_dump_json()}\n\n"
            finally:
                if queue in managed.subscribers:
                    managed.subscribers.remove(queue)

        return StreamingResponse(_sse_generator(), media_type="text/event-stream")

    return app
