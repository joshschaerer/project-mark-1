---
name: open-pr
description: Open the pull request for the current Project Mark 1 issue branch or ticketless branch. Runs /pre-push, pushes, creates the PR with its metadata copied from the issue, sets it In review and runs the public review.
argument-hint: "[--closes <n> ...] | [--label <label> ... --milestone <name>]"
disable-model-invocation: true
---

# Open PR

The PR closes the issue in the branch name, plus any issues passed with `--closes`. Its labels, milestone, project
and assignee come from those issues (git.md "Pull requests"). The script copies them; never set them by hand.

A ticketless branch (`<type>/<topic>`, git.md "Ticketless PRs") has no issue to copy from: pass its labels and milestone
with `--label` and `--milestone`, chosen as for an issue, to `info` and `create` alike.

```
python3 .claude/skills/open-pr/open_pr.py info [--closes <n> ...]
python3 .claude/skills/open-pr/open_pr.py create --title "<title>" --body-file <file> [--closes <n> ...] [--dry-run] \
  [--remove-labels]
# ticketless branch: replace --closes with
  --label area:<x> --label discipline:<y> --milestone <name>
```
- `info` prints the issues, the labels and milestone the PR gets, the References lines (`Closes #n`, `Part of` the
  closest parent), the commits ahead of main, the branch's state on origin, the open PR if any, and the PR template.
- `create` checks everything before it changes anything: open issues with one milestone and `area:*`/`discipline:*`
  labels, the References lines, the branch not behind origin, the pre-push checks (`pre-push/check.py`, which also
  requires evidence in Testing: a ``` block or a screenshot, as CI does), and that an open PR has no labels its issues
  lack (it fails unless `--remove-labels` is passed; ask the user first). Then it pushes, creates the PR on the board
  (or updates the open one), and moves the PR and its issues to In review.
- On a ticketless branch, `info` adds `outside_workflow_files`: changed files a ticketless PR may not touch. The
  References lines are `none` (plus `Lessons from #n` on `chore/lessons-pr<n>`), and `create` refuses any such file,
  `--closes`, and closing keywords in the body.

## Steps
1. Run `info`. Stop if there are uncommitted changes, or the work doesn't meet the issue's acceptance criteria yet.
   On a ticketless branch, check the rule again (git.md "Ticketless PRs"): `outside_workflow_files` is empty, the
   change needs no decision from the user, and it fits this one PR. If it no longer does, stop and propose an issue
   (title, type, parent, what's left); once the user approves it, create it (issues.md) and move the work to its
   branch `<type>/<n>-<topic>` before continuing here.
2. Write the description to a file outside the repo (e.g. `$TMPDIR/pr-<n>.md`), following the template. If `info`
   shows an open PR, start from its current body (`gh pr view --json body`) to keep edits made on GitHub:
   - What, Why, How: from the issue and the commits.
   - Testing: the evidence. Commands run with their output in a ``` block, trimmed to the lines that show the result
     (for example the `/ue-test` summary). Screenshots for editor or PIE checks: ask the user for them if needed.
     Rerun anything whose output you don't have from this session; never write output you didn't see.
   - References: the lines from `info`, plus `Follow-up: #n` for new issues found along the way.
   - Title: `type(scope): summary`, the type usually `title_type` from `info`, the scope from the `area:*` label. A
     lessons-learned PR's title is `chore(<scope>): apply lessons from #<pr#>`.
3. Run `/pre-push` with this title and description. Its push step is this skill's step 4.
4. Run `create`; invoking this skill approves it (git.md "Permissions"). Ask first instead, with the pre-push result and
   the `create --dry-run` output, if `/pre-push` reported open items (its step 4) or this would be the 4th push without
   a clean public review.
5. Run the public review from git.md "Code review" on the new PR, starting the summary comment with the pre-push
   tally.

Later pushes (fixes from review) go through this skill too: run `/pre-push`, update the description (step 2), run
`create` as in step 4, then review again (git.md). For these pushes, the user's review threads that the push doesn't
address are open items too.

After the user merges the PR, they run `/finish-pr`.
