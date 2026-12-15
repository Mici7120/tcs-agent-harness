"""tcs-agent-harness: Modular open-source AI Agent Harness (v0.2.0)."""

from tcs_harness.config import ProjectConfig, load_project_config
from tcs_harness.context import ContextCompactor, SessionStore, SkillRegistry, discover_agents_md
from tcs_harness.env import (
    CheckpointInfo,
    DockerSandboxEnvironment,
    ExecutionEnvironment,
    GitCheckpointManager,
    GitWorktreeSandbox,
    LocalEnvironment,
)
from tcs_harness.evals import (
    EvalCase,
    EvalCaseResult,
    EvalReport,
    EvalSuiteRunner,
    builtin_eval_cases,
    load_eval_cases_from_yaml,
)
from tcs_harness.events import EventType, HarnessEvent
from tcs_harness.mcp import StdioMcpClient
from tcs_harness.models import (
    AnthropicProvider,
    GeminiProvider,
    ModelProvider,
    OpenAICompatibleProvider,
    RecordingModelProvider,
    ScriptedModelProvider,
    create_model_provider,
)
from tcs_harness.policy import (
    ApprovalMode,
    AutoApproveBus,
    CallbackConfirmationBus,
    CommandStopGate,
    DenyAllBus,
    HookManager,
    PolicyAction,
    PolicyEngine,
    PolicyRule,
)
from tcs_harness.runner import AgentRunner, RunResult
from tcs_harness.server import AsyncQueueConfirmationBus, create_app
from tcs_harness.subagents import SubagentProfile, ThreeStagePipeline, register_subagent_tool
from tcs_harness.tools import ToolRegistry, register_builtin_tools
from tcs_harness.types import (
    CompactionConfig,
    HarnessConfig,
    Message,
    ModelResponse,
    Role,
    TokenUsage,
    ToolCall,
    ToolResult,
    ToolSpec,
)

__version__ = "0.2.0"

__all__ = [
    "AgentRunner",
    "AnthropicProvider",
    "ApprovalMode",
    "AsyncQueueConfirmationBus",
    "AutoApproveBus",
    "CallbackConfirmationBus",
    "CheckpointInfo",
    "CommandStopGate",
    "CompactionConfig",
    "ContextCompactor",
    "DenyAllBus",
    "DockerSandboxEnvironment",
    "EvalCase",
    "EvalCaseResult",
    "EvalReport",
    "EvalSuiteRunner",
    "EventType",
    "ExecutionEnvironment",
    "GeminiProvider",
    "GitCheckpointManager",
    "GitWorktreeSandbox",
    "HarnessConfig",
    "HarnessEvent",
    "HookManager",
    "LocalEnvironment",
    "Message",
    "ModelProvider",
    "ModelResponse",
    "OpenAICompatibleProvider",
    "PolicyAction",
    "PolicyEngine",
    "PolicyRule",
    "ProjectConfig",
    "RecordingModelProvider",
    "Role",
    "RunResult",
    "ScriptedModelProvider",
    "SessionStore",
    "SkillRegistry",
    "StdioMcpClient",
    "SubagentProfile",
    "ThreeStagePipeline",
    "TokenUsage",
    "ToolCall",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "builtin_eval_cases",
    "create_app",
    "create_model_provider",
    "discover_agents_md",
    "load_eval_cases_from_yaml",
    "load_project_config",
    "register_builtin_tools",
    "register_subagent_tool",
]
