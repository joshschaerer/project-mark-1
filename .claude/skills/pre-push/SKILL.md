---
name: pre-push
description: Run before every push of a feature branch in Project Mark 1. Replays the required PR checks locally and reviews with /code-review until clean, so the PR only gets a confirming review.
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

## 2. Simplify
Once per branch, before the first review round, run `/simplify`. `/code-review` only looks for bugs; `/simplify`
looks at the changed code for reuse, simpler structure and efficiency, and applies its changes directly.
Read what it changed, keep what makes the code simpler and drop the rest, rerun the tests or commands that cover it,
and commit (`refactor(<scope>): ...` or the branch's type). Don't run it again in later rounds: its changes would
restart the review instead of converging.

## 3. Silent review loop
Review until the code is clean, so the public review in git.md only confirms it.

1. With the branch checked out, run `/code-review medium <branch> --max-findings all`. Use the same level that the
   public review will use (`medium` unless the change warrants more), so a clean round here predicts a clean PR.
   `--max-findings all` lifts the cap on reported findings; the level still decides how hard it looks.
   The review agent can't use `gh`, so it reviews the checkout.
2. Verify every finding against the code. Dismiss false positives with a reason. Also dismiss findings about code or
   structures that don't exist yet (a module, layout or caller nobody has written); if the concern is real for later,
   note it as a proposed follow-up issue (created only after asking, see "4. Push").
3. If a dismissed finding is likely to come back (the next review agent starts fresh and can't see the reason), add a
   short code comment at that spot explaining the decision.
4. Fix all confirmed findings of the round together. Before committing, check the fix itself: rerun the tests or
   commands that cover it, and ask whether it adds complexity that the next round will review. Prefer the simpler fix.
   Commit the fixes and any comments from step 3 (one-line messages, see git.md), rerun the checks, and start the
   next round. A round that changed anything is never the last one: the pushed head must be the reviewed one.

**Clean:** a round with no confirmed `important` findings that also changed nothing. Only `important` findings
(bugs the change adds) block; some models also report `nit` and `pre_existing` findings, which you may fix if they
are trivial (that round then isn't the last) or leave, noting them in the tally.
Keep going on your own, also when a round finds new, unrelated findings. Stop and ask the user, with a
recommendation, only when:
- a finding needs a design or scope decision;
- the loop doesn't converge: the same findings come back, or fixes keep causing new ones (the approach may be wrong);
- 8 rounds have passed (emergency brake).

Post nothing to the PR during this loop. Keep a tally: rounds, findings fixed, findings dismissed.

## 4. Push
Push only once the checks pass and the last review round was clean. Ask first, as git.md requires, and say whether the
branch is ready: "review clean, ready to push", or what is still open and why. Include any proposed follow-up
issues and out-of-scope fixes, and create them only once the user agrees. Then run the public review from
git.md "Code review" at the same level. Its summary comment starts with the tally, e.g.
`Pre-review: 2 rounds, 1 finding fixed, 2 dismissed.`

One topic per PR: if the review turns up a fix in another tool or area, don't make it during the loop, unless this
change can't work without it. Stay on the reviewed branch, note the fix, and propose a separate branch and PR with
the push question (git.md: ask before creating PRs).
