# Project Mark 1

Repo: `project-mark-1`. Unreal project and module name: `Mark_1` (keep it in code, config and asset paths).

## Rules
- Git: branches, commit messages and PRs follow `.claude/rules/git.md`.
- Planning: issues, sub-issues, the board and milestones follow `.claude/rules/issues.md`.
- One session per issue: start each issue in a fresh session with `/start-issue <n>`, which also resumes work in
  progress. Open its PR with `/open-pr`, which copies the issue's metadata and runs the reviews. After the merge,
  `/finish-pr` cleans up the repo and the board and turns lessons from the review into a ticketless PR and issues,
  once the user approves.

## Build
- Build after every C++ change: `/ue-build` (`python3 .claude/skills/ue-build/build.py`). It works with the editor
  open (hot reload) or closed. Live Coding is Windows-only and not available on macOS.
- Run automation tests with `/ue-test <prefix>` (`python3 .claude/skills/ue-test/test.py`). It builds first and runs
  headless; exit 0 means all passed.
- Toolchain: Unreal Engine 5.9 (launcher build), Xcode 26.0.1, macOS on Apple silicon.
