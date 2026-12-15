"""Execution environments (Local, Docker Sandbox, and Git Checkpoints/Worktrees)."""

from tcs_harness.env.base import CommandResult, ExecutionEnvironment
from tcs_harness.env.docker_sandbox import DockerSandboxEnvironment
from tcs_harness.env.git_ops import CheckpointInfo, GitCheckpointManager, GitWorktreeSandbox
from tcs_harness.env.local import LocalEnvironment, WorkspaceBoundaryError

__all__ = [
    "CheckpointInfo",
    "CommandResult",
    "DockerSandboxEnvironment",
    "ExecutionEnvironment",
    "GitCheckpointManager",
    "GitWorktreeSandbox",
    "LocalEnvironment",
    "WorkspaceBoundaryError",
]
