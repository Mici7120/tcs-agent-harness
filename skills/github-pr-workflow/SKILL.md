---
name: github-pr-workflow
description: Group workspace changes into atomic functional commits, run verification StopGates, push a feature branch, and open/verify a GitHub Pull Request via gh CLI.
---
# GitHub Atomic Commit & Pull Request Workflow Skill

1. **Verify Before Staging**:
   - Run the project's test and lint commands (e.g., `pytest -q` and `ruff check`) and confirm exit code `0`.
   - Inspect `git status -uall` and ensure temporary runtime directories (`.tcs/`, `.venv/`, `.env`) are ignored.
2. **Branch & Atomic Functional Commits**:
   - Never commit directly to `main` or `master`; create a descriptive branch (`feat/...`, `fix/...`, `ci/...`).
   - Group related files by subsystem using Conventional Commits (`feat(scope): ...`, `fix(scope): ...`, `test: ...`, `docs: ...`).
3. **Push & Pull Request Verification**:
   - Push with `git push -u origin <branch>`.
   - Create the PR with `gh pr create --base main --head <branch> --title "..." --body "..."`.
   - Verify GitHub Actions checks with `gh pr checks <pr-number>`; if any job fails, inspect `gh run view <run-id> --log-failed` and push a targeted fix.
