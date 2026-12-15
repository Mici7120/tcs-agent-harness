# AGENTS.md — `tcs-agent-harness`

## Map of the Repository
- `src/tcs_harness/types.py`, `events.py` & `config.py`: Core Pydantic models, immutable `HarnessEvent` stream, and declarative `.tcs.yaml` project loader.
- `src/tcs_harness/models/`: Multi-LLM Gateway with batch + streaming (`generate_stream`) across `GeminiProvider` (`google-genai`), `AnthropicProvider`, `OpenAICompatibleProvider` (OpenAI/Ollama/vLLM), `ScriptedModelProvider` & `RecordingModelProvider`.
- `src/tcs_harness/env/`: `LocalEnvironment`, `DockerSandboxEnvironment`, `GitCheckpointManager` (`refs/tcs/checkpoints/*` undo), and `GitWorktreeSandbox`.
- `src/tcs_harness/policy/`: `PolicyEngine` (`ALLOW`/`ASK`/`DENY`), `ConfirmationBus`, and `HookManager` (`CommandStopGate` sensors).
- `src/tcs_harness/context/`: Hierarchical `AGENTS.md` loader, progressive `SkillRegistry` (`SKILL.md`), `ContextCompactor`, and resumable JSONL `SessionStore`.
- `src/tcs_harness/tools/` & `mcp/`: Minimal-core surgical tools + `StdioMcpClient` JSON-RPC 2.0 adapter.
- `src/tcs_harness/subagents/`, `runner.py`, `server/`, & `evals/`: `AgentRunner` turn loop, isolated subagents, `ThreeStagePipeline`, FastAPI + SSE control plane (`tcs serve`), and reproducible benchmark runner (`tcs eval`).

## Engineering Invariants ("Guides & Sensors")
1. **Minimal Core Toolset**: Keep built-in tools small and orthogonal; prefer adding domain capabilities via `skills/<name>/SKILL.md` or MCP servers.
2. **Never Bypass PolicyEngine**: Every tool call emitted by an LLM must flow through `HookManager.run_before_tool` -> `PolicyEngine.evaluate` -> `ConfirmationBus`.
3. **Deterministic Verification**: Always run `.venv/bin/pytest -q`, `.venv/bin/ruff check src tests`, and `.venv/bin/tcs eval --model reference` after modifying any module.
