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
```
- `info` prints the issue (body, type, labels, milestone, board fields), its parent story and epic, the current
  branch, whether tracked files have uncommitted changes, and an existing `<type>/<n>-*` branch with its commits and
  PR (state, checks, unresolved review threads). `linked_prs` lists every PR that mentions the issue, including merged
  ones whose branch is gone.
- `start` checks out the branch (an existing one, or a new one from an up-to-date `main`) and sets the board status
  as in issues.md Lifecycle 2. It refuses a closed issue, uncommitted changes on another branch, a second branch for
  the same issue, and names that don't follow git.md.

## Steps
1. Run `info <n>` and read the issue: acceptance criteria ("Done when" or "Acceptance criteria"), notes and parents.
   Read the parent story too, since its criteria often constrain the task.
2. Stop and tell the user if:
   - the issue is closed, or `linked_prs` has a merged PR and the issue doesn't say what is left to do (it may only
     be missing its `Closes`);
   - it has the `needs-design` label, or the acceptance criteria are missing or unclear (issues.md: only Ready
     issues have clear criteria);
   - the work needs the user or the editor (`discipline:art`, `discipline:audio`, most `discipline:design`). Say what
     they need to do and what you can do around it.
3. **Resuming** (`existing_branch` is set): run `start <n> <existing_branch>` and summarize where the work stands:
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
6. Work in small commits (git.md). Build with `/ue-build` after C++ changes and test with `/ue-test`. Before every push,
   run `/pre-push`.

Work found along the way that's out of scope becomes a new issue under the same parent (issues.md: ask first).
