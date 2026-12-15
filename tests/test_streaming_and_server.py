"""Tests for live token streaming, FastAPI + SSE control plane, and remote HTTP ConfirmationBus."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from tcs_harness import (
    AgentRunner,
    HarnessConfig,
    ModelResponse,
    ScriptedModelProvider,
    ToolCall,
    create_app,
)
from tcs_harness.events import EventType


async def test_runner_emits_live_model_stream_chunks(tmp_path: Path) -> None:
    provider = ScriptedModelProvider(
        [ModelResponse(content="Streaming token chunks work cleanly.")]
    )
    runner = AgentRunner(
        config=HarnessConfig(workspace=tmp_path, stream=True),
        provider=provider,
    )
    res = await runner.run("Test streaming")

    assert res.completed is True
    chunks = [
        str(e.data["delta"])
        for e in res.events
        if e.type == EventType.MODEL_STREAM_CHUNK
    ]
    assert len(chunks) >= 4
    assert "".join(chunks) == "Streaming token chunks work cleanly."


async def test_fastapi_sse_stream_and_remote_http_confirmation_bus(tmp_path: Path) -> None:
    def _factory(_spec: str) -> ScriptedModelProvider:
        return ScriptedModelProvider(
            [
                ModelResponse(
                    tool_calls=[
                        ToolCall(
                            id="ask_bash_1",
                            name="run_bash",
                            arguments={"command": "echo approved-over-http"},
                        )
                    ]
                ),
                ModelResponse(content="Remote approval completed!"),
            ]
        )

    app = create_app(workspace=tmp_path, provider_factory=_factory)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json()["version"] == "0.2.0"

        # Start run in AUTO_EDIT mode with auto_approve=False -> run_bash will pause on remote ConfirmationBus
        start_resp = await client.post(
            "/runs",
            json={
                "prompt": "Run bash with remote approval",
                "mode": "auto_edit",
                "stream": True,
                "auto_approve": False,
            },
        )
        assert start_resp.status_code == 200
        run_id = start_resp.json()["run_id"]
        session_id = start_resp.json()["session_id"]

        # Wait briefly until run reaches pending approval state
        for _ in range(30):
            status_resp = await client.get(f"/runs/{run_id}")
            pending = status_resp.json()["pending_approvals"]
            if pending:
                assert pending[0]["call_id"] == "ask_bash_1"
                break
            await asyncio.sleep(0.02)
        else:
            raise AssertionError("Run never reached pending approval state.")

        # Approve via HTTP POST /runs/{run_id}/confirm
        confirm_resp = await client.post(
            f"/runs/{run_id}/confirm",
            json={"call_id": "ask_bash_1", "approved": True},
        )
        assert confirm_resp.status_code == 200
        assert confirm_resp.json()["resolved"] is True

        # Consume full SSE stream until termination
        sse_resp = await client.get(f"/runs/{run_id}/events")
        assert sse_resp.status_code == 200
        sse_body = sse_resp.text
        assert "event: approval_requested" in sse_body
        assert "event: model_stream_chunk" in sse_body
        assert "event: run_completed" in sse_body

        final_status = (await client.get(f"/runs/{run_id}")).json()
        assert final_status["status"] == "completed"
        assert final_status["final_output"] == "Remote approval completed!"

        sess_resp = await client.get(f"/sessions/{session_id}")
        assert sess_resp.status_code == 200
        assert any("approved-over-http" in m["content"] for m in sess_resp.json()["messages"])
