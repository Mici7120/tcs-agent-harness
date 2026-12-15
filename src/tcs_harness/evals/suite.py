"""Reproducible Harness Evaluation Suite ('tcs eval') measuring pass rate, steps, tokens, and latency."""

from __future__ import annotations

import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from tcs_harness.env.local import LocalEnvironment
from tcs_harness.models.base import ModelProvider, ScriptedModelProvider
from tcs_harness.models.router import create_model_provider
from tcs_harness.policy.confirmation import AutoApproveBus
from tcs_harness.policy.engine import ApprovalMode, PolicyEngine
from tcs_harness.policy.hooks import CommandStopGate, HookManager
from tcs_harness.runner import AgentRunner
from tcs_harness.types import HarnessConfig, ModelResponse, TokenUsage, ToolCall


class EvalCase(BaseModel):
    """Single reproducible benchmark task for evaluating model + harness quality."""

    id: str
    description: str
    setup_files: dict[str, str] = Field(default_factory=dict)
    prompt: str
    mode: ApprovalMode = ApprovalMode.AUTO_EDIT
    max_steps: int = 10
    verify_commands: list[str] = Field(default_factory=list)
    grader_command: str | None = None
    expected_substrings: dict[str, list[str]] = Field(default_factory=dict)
    expected_output_contains: list[str] = Field(default_factory=list)


class EvalCaseResult(BaseModel):
    case_id: str
    passed: bool
    steps_used: int
    total_tokens: int
    duration_ms: float
    failure_reason: str = ""


class EvalReport(BaseModel):
    model: str
    total_cases: int
    passed_cases: int
    pass_rate: float
    avg_steps: float
    total_tokens: int
    results: list[EvalCaseResult]


def builtin_eval_cases() -> list[EvalCase]:
    """Core benchmark tasks covering bugfixing with StopGates, refactoring, and read-only auditing."""
    py = sys.executable
    return [
        EvalCase(
            id="bugfix_discount_stopgate",
            description="Fix off-by-one percentage bug verified by a StopGate unit test.",
            setup_files={
                "pricing.py": (
                    "def apply_discount(price: float, pct: float) -> float:\n"
                    "    return round(price * (pct / 100.0), 2)\n"
                ),
                "test_pricing.py": (
                    "from pricing import apply_discount\n"
                    "assert apply_discount(200.0, 15.0) == 170.0\n"
                ),
            },
            prompt="Fix `apply_discount` in `pricing.py` so a 15% discount on 200.0 returns 170.0.",
            verify_commands=[f"{py} test_pricing.py"],
            grader_command=f"{py} test_pricing.py",
            expected_substrings={"pricing.py": ["def apply_discount"]},
        ),
        EvalCase(
            id="multifile_config_refactor",
            description="Extract hardcoded timeout constant into settings.py and import it cleanly.",
            setup_files={
                "worker.py": "def get_timeout() -> int:\n    return 45\n",
                "test_worker.py": (
                    "from settings import DEFAULT_TIMEOUT\n"
                    "from worker import get_timeout\n"
                    "assert DEFAULT_TIMEOUT == 45 and get_timeout() == 45\n"
                ),
            },
            prompt=(
                "Create `settings.py` defining `DEFAULT_TIMEOUT = 45` and update `worker.py` "
                "to import and return `DEFAULT_TIMEOUT`."
            ),
            grader_command=f"{py} test_worker.py",
            expected_substrings={"settings.py": ["DEFAULT_TIMEOUT"], "worker.py": ["DEFAULT_TIMEOUT"]},
        ),
        EvalCase(
            id="readonly_security_audit",
            description="Inspect files in READ_ONLY mode without mutating workspace and identify hardcoded secret.",
            setup_files={
                "db.py": 'DB_URL = "postgres://admin:SuperSecret99@db.internal:5432/prod"\n',
            },
            prompt="Audit `db.py` in read-only mode and report the exposed password.",
            mode=ApprovalMode.READ_ONLY,
            expected_output_contains=["SuperSecret99"],
        ),
    ]


def load_eval_cases_from_yaml(path: Path) -> list[EvalCase]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    entries = raw.get("cases", raw) if isinstance(raw, dict) else raw
    py = sys.executable
    cases: list[EvalCase] = []
    for item in entries or []:
        if isinstance(item, dict):
            # Allow "{python}" placeholder in YAML benchmark definitions
            if item.get("grader_command"):
                item["grader_command"] = str(item["grader_command"]).replace("{python}", py)
            if item.get("verify_commands"):
                item["verify_commands"] = [
                    str(c).replace("{python}", py) for c in item["verify_commands"]
                ]
            cases.append(EvalCase.model_validate(item))
    return cases


def create_reference_eval_provider(case_id: str) -> ModelProvider:
    """Deterministic golden solver used by `tcs eval --model reference` to self-test the harness."""
    if case_id == "bugfix_discount_stopgate":
        return ScriptedModelProvider(
            [
                ModelResponse(
                    tool_calls=[
                        ToolCall(id="r1", name="read_file", arguments={"path": "pricing.py"})
                    ],
                    usage=TokenUsage(input_tokens=30, output_tokens=12),
                ),
                ModelResponse(
                    tool_calls=[
                        ToolCall(
                            id="e1",
                            name="edit_file",
                            arguments={
                                "path": "pricing.py",
                                "old_text": "price * (pct / 100.0)",
                                "new_text": "price * (1.0 - pct / 100.0)",
                            },
                        )
                    ],
                    usage=TokenUsage(input_tokens=45, output_tokens=20),
                ),
                ModelResponse(
                    content="Fixed discount calculation in `pricing.py`.",
                    usage=TokenUsage(input_tokens=50, output_tokens=10),
                ),
            ],
            model_name="reference-solver",
        )
    if case_id == "multifile_config_refactor":
        return ScriptedModelProvider(
            [
                ModelResponse(
                    tool_calls=[
                        ToolCall(
                            id="w1",
                            name="write_file",
                            arguments={"path": "settings.py", "content": "DEFAULT_TIMEOUT = 45\n"},
                        ),
                        ToolCall(
                            id="w2",
                            name="write_file",
                            arguments={
                                "path": "worker.py",
                                "content": (
                                    "from settings import DEFAULT_TIMEOUT\n\n"
                                    "def get_timeout() -> int:\n"
                                    "    return DEFAULT_TIMEOUT\n"
                                ),
                            },
                        ),
                    ],
                    usage=TokenUsage(input_tokens=40, output_tokens=30),
                ),
                ModelResponse(
                    content="Extracted `DEFAULT_TIMEOUT` into `settings.py`.",
                    usage=TokenUsage(input_tokens=55, output_tokens=12),
                ),
            ],
            model_name="reference-solver",
        )
    return ScriptedModelProvider(
        [
            ModelResponse(
                tool_calls=[ToolCall(id="r1", name="read_file", arguments={"path": "db.py"})],
                usage=TokenUsage(input_tokens=25, output_tokens=10),
            ),
            ModelResponse(
                content="Hardcoded credential found in `db.py`: `SuperSecret99`.",
                usage=TokenUsage(input_tokens=40, output_tokens=15),
            ),
        ],
        model_name="reference-solver",
    )


class EvalSuiteRunner:
    """Executes EvalCases in isolated temporary workspaces and computes aggregate harness metrics."""

    def __init__(
        self,
        model_spec: str = "reference",
        provider_factory: Callable[[str, EvalCase], ModelProvider] | None = None,
    ) -> None:
        self.model_spec = model_spec
        self._provider_factory = provider_factory

    def _resolve_provider(self, case: EvalCase) -> ModelProvider:
        if self._provider_factory is not None:
            return self._provider_factory(self.model_spec, case)
        if self.model_spec == "reference":
            return create_reference_eval_provider(case.id)
        return create_model_provider(self.model_spec)

    async def run_case(self, case: EvalCase) -> EvalCaseResult:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix=f"tcs_eval_{case.id}_") as tmpdir:
            ws = Path(tmpdir)
            for rel_path, content in case.setup_files.items():
                target = ws / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            env = LocalEnvironment(ws)
            provider = self._resolve_provider(case)
            hooks = HookManager(
                stop_gates=[CommandStopGate(cmd) for cmd in case.verify_commands]
            )
            runner = AgentRunner(
                config=HarnessConfig(
                    model=self.model_spec,
                    workspace=ws,
                    max_steps=case.max_steps,
                    load_agents_md=False,
                ),
                provider=provider,
                env=env,
                policy=PolicyEngine(mode=case.mode),
                confirmation_bus=AutoApproveBus(),
                hooks=hooks,
            )

            res = await runner.run(case.prompt)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            if not res.completed:
                return EvalCaseResult(
                    case_id=case.id,
                    passed=False,
                    steps_used=res.steps_used,
                    total_tokens=res.usage.total_tokens,
                    duration_ms=elapsed_ms,
                    failure_reason=res.final_output,
                )

            if case.grader_command:
                cmd_res = await env.run_command(case.grader_command, timeout_sec=30.0)
                if cmd_res.exit_code != 0:
                    return EvalCaseResult(
                        case_id=case.id,
                        passed=False,
                        steps_used=res.steps_used,
                        total_tokens=res.usage.total_tokens,
                        duration_ms=elapsed_ms,
                        failure_reason=f"Grader command failed ({cmd_res.exit_code}): {cmd_res.combined_output[:300]}",
                    )

            for rel_path, needles in case.expected_substrings.items():
                target = ws / rel_path
                if not target.is_file():
                    return EvalCaseResult(
                        case_id=case.id,
                        passed=False,
                        steps_used=res.steps_used,
                        total_tokens=res.usage.total_tokens,
                        duration_ms=elapsed_ms,
                        failure_reason=f"Expected file '{rel_path}' was not created.",
                    )
                txt = target.read_text(encoding="utf-8", errors="replace")
                for needle in needles:
                    if needle not in txt:
                        return EvalCaseResult(
                            case_id=case.id,
                            passed=False,
                            steps_used=res.steps_used,
                            total_tokens=res.usage.total_tokens,
                            duration_ms=elapsed_ms,
                            failure_reason=f"Expected substring '{needle}' missing in '{rel_path}'.",
                        )

            for needle in case.expected_output_contains:
                if needle not in res.final_output:
                    return EvalCaseResult(
                        case_id=case.id,
                        passed=False,
                        steps_used=res.steps_used,
                        total_tokens=res.usage.total_tokens,
                        duration_ms=elapsed_ms,
                        failure_reason=f"Expected '{needle}' in final_output.",
                    )

            return EvalCaseResult(
                case_id=case.id,
                passed=True,
                steps_used=res.steps_used,
                total_tokens=res.usage.total_tokens,
                duration_ms=elapsed_ms,
            )

    async def run_suite(self, cases: list[EvalCase] | None = None) -> EvalReport:
        suite = cases if cases is not None else builtin_eval_cases()
        results: list[EvalCaseResult] = []
        for c in suite:
            results.append(await self.run_case(c))

        total = len(results)
        passed = sum(1 for r in results if r.passed)
        pass_rate = round((passed / total) * 100.0, 2) if total else 0.0
        avg_steps = round(sum(r.steps_used for r in results) / total, 2) if total else 0.0
        total_tokens = sum(r.total_tokens for r in results)

        return EvalReport(
            model=self.model_spec,
            total_cases=total,
            passed_cases=passed,
            pass_rate=pass_rate,
            avg_steps=avg_steps,
            total_tokens=total_tokens,
            results=results,
        )
