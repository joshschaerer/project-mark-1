---
name: start-issue
description: Start or resume work on a Project Mark 1 issue. Reads the issue and its parents, sets the board status, checks out the issue branch and plans the work. Run it as the first command of a fresh session.
argument-hint: <issue number>
disable-model-invocation: true
---

# Start issue

The state of the work lives in the issue (plan comment), the branch and the PR, not in an earlier session.

```
python3 .claude/skills/start-issue/start_issue.py info <n>
python3 .claude/skills/start-issue/start_issue.py start <n> <branch> [--dry-run]
python3 .claude/skills/start-issue/start_issue.py board <n> <Field>=<value> ... [--dry-run]
```
- `info` prints the issue (body, type, labels, milestone, board fields), its parent story and epic, the current
  branch, whether tracked files have uncommitted changes, and every `<type>/<n>-*` branch (`merged` if its PR was
  merged; otherwise its commits ahead of main, how far it is ahead of or behind origin, and its PR with checks and
  unresolved review threads). `closing_prs` lists the PRs that close the issue (`Closes #n`), including merged ones
  whose branch is gone.
- `start` checks out the branch (an unmerged one, or a new one from an up-to-date `main`) and sets the board status
  as in issues.md Lifecycle 2. It checks everything before changing anything, and refuses a closed issue, uncommitted
  changes on another branch, a second branch next to an unmerged one, reusing a merged branch name, a branch that
  diverged from origin, and names that don't follow git.md.
- `board` sets the board fields (Status, Priority, Size) of an issue or PR, e.g. for a new issue (issues.md) or a
  housekeeping PR (git.md). It checks every field and value before changing anything, and waits up to 25 s for a
  new item to show up on the board.

## Steps
1. Run `info <n>` and read the issue: acceptance criteria ("Done when" or "Acceptance criteria"), notes and parents.
   Read the parent story too, since its criteria often constrain the task.
2. Stop and tell the user if:
   - the issue is closed, or it was reopened after a merged PR in `closing_prs` and doesn't say what is left to do;
   - it has the `needs-design` label, or the acceptance criteria are missing or unclear (issues.md: only Ready
     issues have clear criteria);
   - the work needs the user or the editor (`discipline:art`, `discipline:audio`, most `discipline:design`). Say what
     they need to do and what you can do around it.
3. **Resuming** (a branch in `branches` is not `merged`): run `start <n> <branch>` and summarize where the work stands:
   the commits ahead of main, the PR and its checks, unresolved review threads, and the plan comment on the issue if
   there is one. Continue from there, skipping the steps below.
4. **Starting:** pick the branch `<type>/<n>-<topic>`.
   - Type: the git.md type whose "Use for" fits the work best. The first commit's type usually matches.
   - Topic: 2–4 lowercase words from the title, joined with `-`.

   Show the branch name in one line and run `start <n> <branch>` unless the user objects. If tracked files have
   uncommitted changes, ask what to do with them; never stash or discard them yourself.
5. **Plan:**
   - Size L, or the approach isn't obvious: use plan mode. Once the user approves the plan, post it as a comment on
     the issue (`gh issue comment <n> --body-file <file>`), so a later session can resume from it.
   - Size S or M: state the approach in a few lines and start.
6. Work in small commits (git.md). Build with `/ue-build` after C++ changes and test with `/ue-test`. When the work is
   done, ask the user to run `/open-pr` (only they can start it). It runs `/pre-push`, pushes and opens the PR; later
   fixes are pushed with its steps too.

Work found along the way that's out of scope becomes a new issue under the same parent (issues.md: ask first).
