"""Zero-noise Git Checkpoints ('tcs undo') and isolated Git Worktree sandboxes."""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Self


@dataclass(slots=True)
class CheckpointInfo:
    checkpoint_id: str
    commit_sha: str
    created_at: str
    label: str


class GitCheckpointManager:
    """Snapshots workspace state (tracked + untracked) into refs/tcs/checkpoints/* without polluting git log."""

    REF_PREFIX = "refs/tcs/checkpoints"

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()

    async def _git(
        self, *args: str, extra_env: dict[str, str] | None = None, check: bool = True
    ) -> tuple[int, str, str]:
        env = {**os.environ, "LC_ALL": "C", **(extra_env or {})}
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(self.workspace),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out_b, err_b = await proc.communicate()
        code = proc.returncode or 0
        out = out_b.decode("utf-8", errors="replace").strip()
        err = err_b.decode("utf-8", errors="replace").strip()
        if check and code != 0:
            raise RuntimeError(f"git {' '.join(args)} failed ({code}): {err or out}")
        return code, out, err

    async def is_git_repo(self) -> bool:
        code, out, _ = await self._git("rev-parse", "--is-inside-work-tree", check=False)
        return code == 0 and out == "true"

    async def create_checkpoint(self, label: str = "pre-run") -> CheckpointInfo:
        if not await self.is_git_repo():
            raise RuntimeError(f"Workspace '{self.workspace}' is not inside a Git repository.")

        cp_id = datetime.now(UTC).strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_index = Path(tmpdir) / "index"
            _, git_dir_raw, _ = await self._git("rev-parse", "--git-dir")
            real_index = (self.workspace / git_dir_raw).resolve() / "index"
            if real_index.is_file():
                shutil.copy2(real_index, tmp_index)

            idx_env = {
                "GIT_INDEX_FILE": str(tmp_index),
                "GIT_AUTHOR_NAME": "tcs-agent-harness",
                "GIT_AUTHOR_EMAIL": "harness@local",
                "GIT_COMMITTER_NAME": "tcs-agent-harness",
                "GIT_COMMITTER_EMAIL": "harness@local",
            }
            await self._git("add", "-A", "--", ".", ":!.tcs", extra_env=idx_env)
            _, tree_sha, _ = await self._git("write-tree", extra_env=idx_env)
            _, commit_sha, _ = await self._git(
                "commit-tree", tree_sha, "-m", label, extra_env=idx_env
            )
            await self._git("update-ref", f"{self.REF_PREFIX}/{cp_id}", commit_sha)

        return CheckpointInfo(
            checkpoint_id=cp_id,
            commit_sha=commit_sha,
            created_at=datetime.now(UTC).isoformat(),
            label=label,
        )

    async def list_checkpoints(self) -> list[CheckpointInfo]:
        if not await self.is_git_repo():
            return []
        _, out, _ = await self._git(
            "for-each-ref",
            self.REF_PREFIX,
            "--sort=-creatordate",
            "--format=%(refname)|%(objectname)|%(creatordate:iso-strict)|%(subject)",
        )
        items: list[CheckpointInfo] = []
        prefix = f"{self.REF_PREFIX}/"
        for line in out.splitlines():
            if not line.strip():
                continue
            refname, sha, created, subject = line.split("|", 3)
            cp_id = refname.removeprefix(prefix)
            items.append(
                CheckpointInfo(
                    checkpoint_id=cp_id,
                    commit_sha=sha,
                    created_at=created,
                    label=subject,
                )
            )
        return items

    async def restore_checkpoint(self, checkpoint_id: str | None = None) -> CheckpointInfo:
        checkpoints = await self.list_checkpoints()
        if not checkpoints:
            raise RuntimeError("No checkpoints found in repository.")

        target: CheckpointInfo | None = None
        if checkpoint_id is None:
            target = checkpoints[0]
        else:
            for cp in checkpoints:
                if cp.checkpoint_id == checkpoint_id:
                    target = cp
                    break
        if target is None:
            raise KeyError(f"Checkpoint '{checkpoint_id}' not found.")

        # 1. Determine exact file set in snapshot tree
        _, tree_files_raw, _ = await self._git("ls-tree", "-r", "--name-only", target.commit_sha)
        snapshot_files = set(tree_files_raw.splitlines()) if tree_files_raw else set()

        # 2. Remove current non-ignored workspace files that were added after the checkpoint
        _, current_files_raw, _ = await self._git(
            "ls-files", "--cached", "--others", "--exclude-standard"
        )
        current_files = set(current_files_raw.splitlines()) if current_files_raw else set()
        for rel in current_files - snapshot_files:
            if rel == ".tcs" or rel.startswith(".tcs/"):
                continue
            candidate = (self.workspace / rel).resolve()
            if candidate.is_file() or candidate.is_symlink():
                candidate.unlink(missing_ok=True)

        # 3. Materialize exact file contents from snapshot commit without mutating HEAD or index
        if snapshot_files:
            archive_proc = await asyncio.create_subprocess_shell(
                f"git archive {target.commit_sha} | tar -x",
                cwd=str(self.workspace),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, err_b = await archive_proc.communicate()
            if archive_proc.returncode != 0:
                raise RuntimeError(
                    f"Failed restoring checkpoint '{target.checkpoint_id}': "
                    f"{err_b.decode('utf-8', errors='replace')}"
                )

        return target


class GitWorktreeSandbox:
    """Creates an isolated Git worktree for safe parallel or autonomous task execution."""

    def __init__(
        self,
        repo_workspace: Path,
        name: str | None = None,
        cleanup_on_exit: bool = False,
    ) -> None:
        self.repo_workspace = repo_workspace.resolve()
        self.name = name or f"run-{uuid.uuid4().hex[:6]}"
        self.branch_name = f"tcs/{self.name}"
        self.worktree_path = self.repo_workspace / ".tcs" / "worktrees" / self.name
        self.cleanup_on_exit = cleanup_on_exit

    async def _git(self, *args: str, check: bool = True) -> None:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            cwd=str(self.repo_workspace),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err_b = await proc.communicate()
        if check and proc.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} failed: {err_b.decode('utf-8', errors='replace').strip()}"
            )

    async def create(self) -> Path:
        self.worktree_path.parent.mkdir(parents=True, exist_ok=True)
        await self._git("worktree", "add", "-B", self.branch_name, str(self.worktree_path), "HEAD")
        return self.worktree_path

    async def remove(self) -> None:
        if self.worktree_path.exists():
            await self._git("worktree", "remove", "--force", str(self.worktree_path), check=False)
        await self._git("branch", "-D", self.branch_name, check=False)

    async def __aenter__(self) -> Self:
        await self.create()
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self.cleanup_on_exit:
            await self.remove()
