"""Declarative repository configuration loader (.tcs.yaml / tcs.yaml)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from tcs_harness.policy.engine import ApprovalMode, PolicyAction, PolicyRule


class PolicyRuleConfig(BaseModel):
    tool_name: str
    action: PolicyAction
    command_regex: str | None = None
    reason: str = ""

    def to_rule(self) -> PolicyRule:
        return PolicyRule(
            tool_name=self.tool_name,
            action=self.action,
            command_regex=self.command_regex,
            reason=self.reason,
        )


class ProjectConfig(BaseModel):
    """Repository-level declarative harness settings loaded from .tcs.yaml."""

    model: str = "gemini:gemini-2.5-flash"
    mode: ApprovalMode = ApprovalMode.AUTO_EDIT
    max_steps: int = 25
    stream: bool = False
    auto_checkpoint: bool = False
    verify_commands: list[str] = Field(default_factory=list)
    skill_dirs: list[str] = Field(default_factory=list)
    policy_rules: list[PolicyRuleConfig] = Field(default_factory=list)
    mcp_servers: dict[str, list[str]] = Field(default_factory=dict)

    def build_policy_rules(self) -> list[PolicyRule]:
        return [r.to_rule() for r in self.policy_rules]


CONFIG_FILENAMES = (".tcs.yaml", ".tcs.yml", "tcs.yaml")


def load_project_config(workspace: Path) -> ProjectConfig:
    """Load declarative .tcs.yaml from workspace if present; otherwise return defaults."""
    root = workspace.resolve()
    for fname in CONFIG_FILENAMES:
        candidate = root / fname
        if candidate.is_file():
            raw = yaml.safe_load(candidate.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return ProjectConfig.model_validate(raw)
    return ProjectConfig()
