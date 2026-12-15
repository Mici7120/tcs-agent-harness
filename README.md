# `tcs-agent-harness` (v0.2.0)

Motor modular open-source de **Agent Harness Engineering** en Python 3.12+, diseñado sintetizando la arquitectura real de los principales repositorios de **Google** y grandes referentes de la industria:

- **Google ADK (`google/adk-python`)**: Flujo inmutable de eventos (`HarnessEvent`), persistencia/reanudación de sesiones `.jsonl`, compactación automática de contexto (`ContextCompactor`) y suite reproducible de evaluación (`tcs eval`).
- **Google Gemini CLI (`google-gemini/gemini-cli`)**: Separación estricta entre core y UI, `PolicyEngine` declarativo (`ALLOW` / `ASK` / `DENY`), `ConfirmationBus` local o remoto por HTTP y decoradores (`ScriptedModelProvider`, `RecordingModelProvider`).
- **Pi (`earendil-works/pi`), `OpenCode` & `SWE-agent/mini-swe-agent`**: Núcleo quirúrgico de herramientas mínimas (`read_file`, `write_file`, `edit_file`, `search_files`, `run_bash`), streaming de tokens en vivo y servidor HTTP + Server-Sent Events (`tcs serve`).
- **OpenAI Codex (`openai/codex`)**: Descubrimiento jerárquico de guías `AGENTS.md`, checkpoints reversibles en Git (`tcs undo`) y aislamiento en `git worktree` / Docker.
- **Anthropic (`claude-code` & 3-Agent Harness Pattern)**: Carga progresiva bajo demanda de `SKILL.md` (`activate_skill`), sensores `CommandStopGate`, subagentes con contexto aislado y `ThreeStagePipeline` (`Planner → Worker → Evaluator`).

---

## Subsistemas Principales

| Subsistema | Módulo | Responsabilidad |
| :--- | :--- | :--- |
| **1. Event Protocol & Config** | `events`, `config` | Stream `HarnessEvent` (`.jsonl`) + configuración declarativa de repositorio en `.tcs.yaml`. |
| **2. Streaming Model Gateway** | `models` | `generate()` + `generate_stream()` nativo en **Google Gemini**, **Anthropic**, **OpenAI / Ollama / vLLM** y mocks. |
| **3. Context, Skills & Resume** | `context` | `AGENTS.md`, catálogo progresivo `SKILL.md` (4 skills incluidos), `ContextCompactor` y `--resume <session_id>`. |
| **4. Minimal Tools + MCP** | `tools`, `mcp` | 5 herramientas base con truncado *spill-to-disk* + cliente **MCP JSON-RPC 2.0 stdio**. |
| **5. Policy & StopGates** | `policy` | 4 modos (`read_only`, `strict_ask`, `auto_edit`, `autonomous`), `ConfirmationBus` y sensores `CommandStopGate`. |
| **6. Environments & Git Undo** | `env` | `LocalEnvironment`, `DockerSandboxEnvironment`, `GitCheckpointManager` (`tcs undo`) y `GitWorktreeSandbox`. |
| **7. Subagents, API & Evals** | `subagents`, `server`, `evals` | Subagentes aislados, `ThreeStagePipeline`, servidor **FastAPI + SSE (`tcs serve`)** y benchmark **`tcs eval`**. |

---

## Instalación Rápida

```bash
uv venv --allow-existing .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

Diagnóstico, catálogo de skills y suite de evaluación del harness:

```bash
.venv/bin/tcs doctor
.venv/bin/tcs skills
.venv/bin/tcs eval --model reference --suite evals/core_benchmark.yaml
```

---

## Uso desde CLI (`tcs`)

```bash
# 1. Ejecutar tarea con streaming en vivo, checkpoint reversible en Git y sensor StopGate
export GEMINI_API_KEY="tu-api-key"
tcs run "Agrega validación de entrada en utils.py y su test unitario" \
  --model gemini:gemini-2.5-flash \
  --stream \
  --checkpoint \
  --verify-cmd "pytest -q"

# 2. Reanudar una sesión previa o deshacer cambios al último checkpoint Git
tcs sessions
tcs chat --resume <SESSION_ID> --stream
tcs checkpoints
tcs undo

# 3. Ejecutar en un Git Worktree aislado o contenedor Docker (--network none)
tcs run "Experimenta refactorizando el módulo de caché" --worktree refactor-cache -y
tcs run "Analiza y corrige el script" --docker -y

# 4. Levantar el servidor HTTP + SSE con ConfirmationBus remoto (para Web UI / IDE / Slack)
tcs serve --host 127.0.0.1 --port 8420 --model gemini:gemini-2.5-flash

# 5. Medir el rendimiento de cualquier modelo en la suite de evaluación del harness
tcs eval --model gemini:gemini-2.5-flash --suite evals/core_benchmark.yaml --json-out eval_report.json
```

---

## API HTTP + Server-Sent Events (`tcs serve`)

- `GET /health` — Estado y versión del servidor.
- `GET /skills` — Catálogo de `SKILL.md` descubiertos en el workspace.
- `GET /sessions` y `GET /sessions/{session_id}` — Historial JSONL completo de mensajes y eventos.
- `POST /runs` — Inicia una ejecución asíncrona (`stream`, `mode`, `resume_session_id`, `verify_commands`).
- `GET /runs/{run_id}/events` — Stream SSE (`text/event-stream`) en tiempo real con `model_stream_chunk`, `approval_requested`, `tool_result` y `run_completed`.
- `POST /runs/{run_id}/confirm` — Aprueba o rechaza remotamente una herramienta pausada en estado `ASK` (`{"call_id": "...", "approved": true}`).

---

## Configuración Declarativa por Repositorio (`.tcs.yaml`)

Copia [.tcs.yaml.example](file:///home/antigravity/Mici7120/tcs-agent-harness/.tcs.yaml.example) a `.tcs.yaml` para definir modelo por defecto, `verify_commands` (StopGates automáticos), reglas regex de `PolicyEngine` (por ejemplo bloquear `terraform destroy`) y servidores MCP del proyecto.

---

## Pruebas y Calidad

```bash
.venv/bin/pytest -v
.venv/bin/ruff check src tests
.venv/bin/tcs eval --model reference --suite evals/core_benchmark.yaml
```