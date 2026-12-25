---
name: finish-pr
description: Finish a merged Project Mark 1 pull request. Syncs main, deletes the branch, sets the board to Done, closes the parent story and epic when their last child closed, and turns the PR's lessons learned into a ticketless PR and issues once the user approves.
argument-hint: "[<pr number>]"
disable-model-invocation: true
---

# Finish PR

Run it after the PR merged. The PR defaults to the one of the current branch.

```
python3 .claude/skills/finish-pr/finish_pr.py info [<pr>]
python3 .claude/skills/finish-pr/finish_pr.py finish [<pr>] [--dry-run]
```
- `info` prints the PR and its board status, the issues it closed, their parent story and epic with their
  sub-issues, the local branch, the PR's review threads, comments and commits, and `lessons`: whether step 3 is
  skipped (`skip`, on a lessons PR), the lessons branch name and the issues to comment on.
- `finish` checks everything before it changes anything: the PR merged, its issues closed, no local commits the PR
  didn't merge (on its branch or on main), and no uncommitted changes when it has to switch away from the PR's
  branch. Then it updates main (switching to it if the PR's branch is checked out), deletes the branch locally and
  on origin if GitHub kept it, closes each parent story and epic whose sub-issues are all closed (issues.md
  Lifecycle 4), and moves the PR, its issues and those parents to Done.

## Steps
1. Run `info`. Stop if the PR isn't merged. If there are uncommitted changes on the PR's branch, ask what to do with
   them; never stash or discard them yourself.
2. Run `finish`. Invoking this skill covers closing the finished parents. Report what it did.
3. Lessons learned: propose, let the user choose, implement. Skip this step if `lessons.skip` is true (a lessons PR
   proposes none of its own).
   - Go through the review threads, the comments (the review summary lists the pre-push and public findings), the fix
     commits, and the user's corrections in this session if there are any. Look for findings that point to a missing
     or unclear rule, and mistakes made twice (in this PR, or already in a rule's history).
   - For each lesson, choose the strongest fix: a check (CI, `pre-push/check.py`, a script refusing), then a fix in a
     skill's script, then a test or code helper, and rule text only if nothing else fits.
   - Propose them in two groups, numbered so the user can pick:
     - **A. Workflow fixes**, which go into one ticketless PR (git.md "Ticketless PRs"): the file, the change, and
       the finding it comes from.
     - **B. Need an issue**: fixes in `Source/`, `Content/`, `Config/` or `Mark_1.uproject`, or ones that need a
       decision: the title, type, parent and the finding.
     - If nothing points to a fix, say "no changes needed" in one line and go to step 4.
   - The user approves all, picks items, or declines, in one answer. That answer approves the steps below for what
     they chose (git.md "Permissions"). Then, in one go:
     1. Create the approved B issues (issues.md), with `Found in #<pr>` in their notes.
     2. If any A fix was approved: create `lessons.branch` from an up-to-date main (`git switch -c <branch>
        origin/main` after a fetch), and implement the fixes, one commit per lesson (git.md).
     3. Open the PR with `/open-pr`'s steps (its `SKILL.md`, on a ticketless branch), including `/pre-push` and the
        public review. Title `chore(<scope>): apply lessons from #<pr>`; References `none`, `Lessons from #<pr>`
        and `Follow-up: #n` per B issue. With only B approved, there is no PR.
     4. Comment on each issue in `lessons.comment_on` (closed by now):
        `gh issue comment <n> --body "Lessons learned (from #<pr>): PR #<x>; follow-ups #<a>, #<b>"`, with `none`
        for a part without any.
4. Name the next step: the next open sub-issue of the story (or of the epic if the story closed), to start in a
   fresh session with `/start-issue <n>`.
