---
name: pre-push
description: Run before every push of a feature branch in Project Mark 1. Simplifies the change, replays the required PR checks locally and reviews with /code-review until clean, so the PR only gets a confirming review.
---

# Pre-push

Run this before every `git push` of a feature branch. Nothing in this skill posts to GitHub.

## 1. Simplify
Before the first push of the branch (no PR open for it yet), run `/simplify <branch>`; with the branch name it
reviews the branch's changes, not just uncommitted ones. It looks for reuse, simpler structure and efficiency
(`/code-review` only looks for bugs) and applies its changes directly. Keep what makes the code simpler, drop the
rest, rerun the tests or commands that cover it, and commit. Skip it on later pushes: its changes would restart the
review instead of converging.

## 2. Replay the CI checks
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

## 3. Silent review loop
Review and handle findings as in git.md "Code review". Post nothing to the PR during this loop.
1. Run the review.
2. Fix all confirmed findings of the round together, plus any code comments for dismissed findings. Before
   committing, check the fix itself: rerun the tests or commands that cover it, and ask whether it adds complexity
   that the next round will review. Prefer the simpler fix.
3. Commit (one-line messages, see git.md), rerun the checks from step 2, and start the next round.

**Clean:** two rounds in a row that each changed nothing and had no confirmed `important` findings. Each review is
a fresh sample, so one empty round is weak evidence; a round that changes something starts the count again.
Stop and ask the user, with a recommendation, only when:
- a finding needs a design or scope decision;
- the loop doesn't converge: the same findings come back, or fixes keep causing new ones;
- 8 rounds have passed (every round counts, the clean ones too) without the loop being clean.

Keep a tally: rounds (including the two clean ones), findings fixed, findings dismissed. Out-of-scope fixes (git.md
"One topic per PR") and proposed follow-up issues aren't made during the loop; list them as open items for step 4.

## 4. Push
Push only once the checks pass and the loop is clean (the last two rounds). Report the open items: what is still
undecided and why, out-of-scope fixes and follow-up issues to create; `/open-pr` asks only if there are any. Push with
`/open-pr`, also for later pushes: it pushes, creates the PR or keeps the open PR's metadata in sync with the issues,
and runs the public review from git.md "Code review". Only the user can start it: follow its steps if they invoked it
for this branch in this session, otherwise ask them to run `/open-pr`. Other pushes need an OK (git.md "Permissions").
The review's summary comment starts with the tally, e.g. `Pre-review: 3 rounds, 1 finding fixed, 2 dismissed.`
