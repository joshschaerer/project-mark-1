---
name: pre-push
description: Run before every push of a feature branch in Project Mark 1. Replays the required PR checks locally and runs a silent /code-review loop until clean, so the PR only gets the final review.
---

# Pre-push

Run this before every `git push` of a feature branch. Nothing in this skill posts to GitHub.

## 1. Replay the CI checks
Commit everything first; the script refuses uncommitted changes to tracked files. Then run:
```
python3 .claude/skills/pre-push/check.py [--title "<PR title>"] [--body-file <file>]
```
- It replays PR title, PR metadata, Repo hygiene and C++ format from `.github/workflows/pr-checks.yml`, and reads
  the types and scopes from that file.
- With an open PR for the branch, it checks the PR's title, body, labels, milestone and assignees. Before the PR
  exists, pass the planned title and description. Labels, milestone and assignee are set with `gh pr create`
  (`.claude/rules/git.md`).
- The first run installs clang-format 23.1.8 into `~/.cache/project-mark-1/`.
- Fix every `FAIL` and run it again until everything passes. For C++ format, run the printed `git-clang-format`
  command, then commit.

## 2. Silent review loop
1. With the branch checked out, run `/code-review medium <branch>` (or higher if the change warrants it).
   The review agent can't use `gh`, so it reviews the checkout.
2. Verify every finding against the code. Drop false positives, and note why for each.
3. Fix the confirmed findings, commit them (one-line messages, see git.md), and rerun step 1.
4. Repeat until a round has no confirmed findings. After 3 rounds, stop and ask the user.

Post nothing to the PR during this loop. Keep a tally: rounds, findings fixed, findings dismissed.

## 3. Push
Push only once the checks pass and the last review round was clean. Ask first, as git.md requires. Then run the
public review from git.md "Code review". Its summary comment starts with the tally, e.g.
`Pre-review: 2 rounds, 1 finding fixed, 2 dismissed.`
