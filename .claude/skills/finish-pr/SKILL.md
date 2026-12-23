---
name: finish-pr
description: Finish a merged Project Mark 1 pull request. Syncs main, deletes the branch, sets the board to Done, closes the parent story and epic when their last child closed, and proposes rule changes from the PR's review findings.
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
  sub-issues, the local branch, and the PR's review threads, comments and commits.
- `finish` checks everything before it changes anything: the PR merged, its issues closed, no local commits the PR
  didn't merge (on its branch or on main), and no uncommitted changes when it has to switch away from the PR's
  branch. Then it updates main (switching to it if the PR's branch is checked out), deletes the branch locally and
  on origin if GitHub kept it, closes each parent story and epic whose sub-issues are all closed (issues.md
  Lifecycle 4), and moves the PR, its issues and those parents to Done.

## Steps
1. Run `info`. Stop if the PR isn't merged. If there are uncommitted changes on the PR's branch, ask what to do with
   them; never stash or discard them yourself.
2. Run `finish`. Invoking this skill covers closing the finished parents. Report what it did.
3. Lessons learned: go through the review threads, the comments (the review summary lists the pre-push and public
   findings), the fix commits, and the user's corrections in this session if there are any. Look for findings that
   point to a missing or unclear rule, and mistakes made twice (in this PR, or already in a rule's history).
   - For each, propose the change: the file (`.claude/rules/`, CLAUDE.md, or a skill), the wording, and the finding
     it comes from. Ask before editing; the edits go on a `chore/<topic>` branch as a housekeeping PR (git.md).
   - If nothing points to a rule, say that no rule changes are needed, in one line.
4. Name the next step: the next open sub-issue of the story (or of the epic if the story closed), to start in a
   fresh session with `/start-issue <n>`.
