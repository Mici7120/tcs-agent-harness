"""Tests for session resumption (--resume), GitCheckpointManager (undo), and GitWorktreeSandbox."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tcs_harness import (
    AgentRunner,
    GitCheckpointManager,
    GitWorktreeSandbox,
    HarnessConfig,
    Message,
    ModelResponse,
    ScriptedModelProvider,
    SessionStore,
    ToolSpec,
)


async def _init_git_repo(repo: Path) -> None:
    cmds = [
        ["git", "init"],
        ["git", "config", "user.name", "Test User"],
        ["git", "config", "user.email", "test@example.com"],
    ]
    for c in cmds:
        proc = await asyncio.create_subprocess_exec(*c, cwd=str(repo))
        await proc.communicate()
    (repo / "app.py").write_text("VERSION = 1\n", encoding="utf-8")
    (repo / "keep.txt").write_text("keep-me\n", encoding="utf-8")
    for c in [["git", "add", "."], ["git", "commit", "-m", "initial"]]:
        proc = await asyncio.create_subprocess_exec(*c, cwd=str(repo))
        await proc.communicate()


async def test_session_resumption_across_separate_runner_instances(tmp_path: Path) -> None:
    sessions_dir = tmp_path / ".tcs" / "sessions"
    store1 = SessionStore(sessions_dir, session_id="sess_resume_01")
    runner1 = AgentRunner(
        config=HarnessConfig(workspace=tmp_path),
        provider=ScriptedModelProvider([ModelResponse(content="Noted: secret code is ORION-7.")]),
        session_store=store1,
    )
    res1 = await runner1.run("Remember secret code ORION-7.")
    assert res1.completed is True

    captured_history_len = 0

    def _inspect_resumed(
        messages: list[Message], _tools: list[ToolSpec] | None, _sys: str
    ) -> ModelResponse:
        nonlocal captured_history_len
        captured_history_len = len(messages)
        prior_text = " ".join(m.content for m in messages)
        assert "ORION-7" in prior_text
        return ModelResponse(content="Recalled ORION-7 from resumed session!")

    store2 = SessionStore(sessions_dir, session_id="sess_resume_01")
    runner2 = AgentRunner(
        config=HarnessConfig(workspace=tmp_path),
        provider=ScriptedModelProvider(_inspect_resumed),
        session_store=store2,
    )
    res2 = await runner2.run("What was the secret code?", resume=True)
    assert res2.completed is True
    assert captured_history_len == 3
    assert "ORION-7" in res2.final_output


async def test_git_checkpoint_create_and_undo_restores_exact_workspace(tmp_path: Path) -> None:
    await _init_git_repo(tmp_path)
    (tmp_path / "draft_notes.md").write_text("untracked-before-cp\n", encoding="utf-8")

    mgr = GitCheckpointManager(tmp_path)
    cp = await mgr.create_checkpoint(label="before-experiment")

    # Mutate tracked file, delete tracked file, and add unwanted new file
    (tmp_path / "app.py").write_text("VERSION = 999  # broken\n", encoding="utf-8")
    (tmp_path / "keep.txt").unlink()
    (tmp_path / "unwanted_junk.py").write_text("raise SystemExit(1)\n", encoding="utf-8")

    checkpoints = await mgr.list_checkpoints()
    assert len(checkpoints) == 1
    assert checkpoints[0].checkpoint_id == cp.checkpoint_id

    await mgr.restore_checkpoint(cp.checkpoint_id)

    assert (tmp_path / "app.py").read_text(encoding="utf-8") == "VERSION = 1\n"
    assert (tmp_path / "keep.txt").read_text(encoding="utf-8") == "keep-me\n"
    assert (tmp_path / "draft_notes.md").read_text(encoding="utf-8") == "untracked-before-cp\n"
    assert not (tmp_path / "unwanted_junk.py").exists()


async def test_git_worktree_sandbox_isolates_edits_from_main_workspace(tmp_path: Path) -> None:
    await _init_git_repo(tmp_path)

    async with GitWorktreeSandbox(tmp_path, name="exp-feature", cleanup_on_exit=True) as wt:
        assert wt.worktree_path.is_dir()
        (wt.worktree_path / "app.py").write_text("VERSION = 2\n", encoding="utf-8")
        # Main workspace remains completely untouched!
        assert (tmp_path / "app.py").read_text(encoding="utf-8") == "VERSION = 1\n"

    assert not wt.worktree_path.exists()
