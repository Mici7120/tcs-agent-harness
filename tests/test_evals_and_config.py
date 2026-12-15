"""Tests for Harness Evaluation Suite ('tcs eval') and declarative .tcs.yaml ProjectConfig."""

from __future__ import annotations

from pathlib import Path

from tcs_harness import (
    EvalSuiteRunner,
    PolicyAction,
    PolicyEngine,
    ToolCall,
    load_eval_cases_from_yaml,
    load_project_config,
)


async def test_eval_suite_runner_passes_yaml_and_builtin_benchmarks() -> None:
    yaml_path = Path(__file__).resolve().parents[1] / "evals" / "core_benchmark.yaml"
    cases = load_eval_cases_from_yaml(yaml_path)
    assert len(cases) == 3

    runner = EvalSuiteRunner(model_spec="reference")
    report = await runner.run_suite(cases)

    assert report.total_cases == 3
    assert report.passed_cases == 3
    assert report.pass_rate == 100.0
    assert report.total_tokens > 0


def test_declarative_project_config_loads_rules_and_stop_gates(tmp_path: Path) -> None:
    (tmp_path / ".tcs.yaml").write_text(
        """
model: gemini:gemini-2.5-pro
mode: auto_edit
max_steps: 30
stream: true
auto_checkpoint: true
verify_commands:
  - pytest -q
policy_rules:
  - tool_name: run_bash
    command_regex: "terraform\\\\s+destroy"
    action: deny
    reason: "Terraform destroy prohibited."
""",
        encoding="utf-8",
    )

    cfg = load_project_config(tmp_path)
    assert cfg.model == "gemini:gemini-2.5-pro"
    assert cfg.max_steps == 30
    assert cfg.stream is True
    assert cfg.auto_checkpoint is True
    assert cfg.verify_commands == ["pytest -q"]

    engine = PolicyEngine(mode=cfg.mode, custom_rules=cfg.build_policy_rules())
    decision = engine.evaluate(
        ToolCall(id="tf1", name="run_bash", arguments={"command": "terraform destroy -auto-approve"})
    )
    assert decision.action == PolicyAction.DENY
    assert "Terraform destroy prohibited" in decision.reason
