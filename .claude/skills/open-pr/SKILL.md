---
name: open-pr
description: Open the pull request for the current Project Mark 1 issue branch. Runs /pre-push, pushes, creates the PR with its metadata copied from the issue, sets it In review and runs the public review.
argument-hint: "[--closes <n> ...]"
disable-model-invocation: true
---

# Open PR

The PR closes the issue in the branch name, plus any issues passed with `--closes`. Its labels, milestone, project
and assignee come from those issues (git.md "Pull requests"). The script copies them; never set them by hand.

```
python3 .claude/skills/open-pr/open_pr.py info [--closes <n> ...]
python3 .claude/skills/open-pr/open_pr.py create --title "<title>" --body-file <file> [--closes <n> ...] [--dry-run]
```
- `info` prints the issues, the labels and milestone the PR gets, the References lines (`Closes #n`, `Part of` the
  closest parent), the commits ahead of main, the branch's state on origin, the open PR if any, and the PR template.
- `create` checks everything before it changes anything: open issues with one milestone and `area:*`/`discipline:*`
  labels, the References lines, the branch not behind origin, and the pre-push checks (`pre-push/check.py`, which
  also requires evidence in Testing: a ``` block or a screenshot, as CI does). Then it pushes, creates the PR on
  the board (or updates the open one, removing labels the issues don't have), and moves the PR and its issues to
  In review.
- Housekeeping PRs without an issue are opened by hand as git.md describes.

## Steps
1. Run `info`. Stop if there are uncommitted changes, or the work doesn't meet the issue's acceptance criteria yet.
2. Write the description to a file outside the repo (e.g. `$TMPDIR/pr-<n>.md`), following the template:
   - What, Why, How: from the issue and the commits.
   - Testing: the evidence. Commands run with their output in a ``` block, trimmed to the lines that show the result
     (for example the `/ue-test` summary). Screenshots for editor or PIE checks: ask the user for them if needed.
     Rerun anything whose output you don't have from this session; never write output you didn't see.
   - References: the lines from `info`, plus `Follow-up: #n` for new issues found along the way.
   - Title: `type(scope): summary`, the type usually `title_type` from `info`, the scope from the `area:*` label.
3. Run `/pre-push` with this title and description. Its push step is this skill's step 4.
4. If `/pre-push` left no open items (its step 4), run `create`: invoking this skill approves the push (git.md
   "Permissions"). Otherwise ask, with the pre-push result and the `create --dry-run` output.
5. Run the public review from git.md "Code review" on the new PR, starting the summary comment with the pre-push
   tally.

Later pushes (fixes from review) go through this skill too: run `/pre-push`, update the description (starting from the
PR's current body, `gh pr view --json body`, to keep edits made on GitHub), then run `create` again as in step 4. It
pushes and keeps the metadata in sync (labels go on the issues, git.md "Pull requests"). Then review again (git.md). The
invocation covers this PR's later fix pushes in the same session too; each one restarts the review, so no push skips it.
Open items for these pushes also include the user's review threads that the push doesn't address, and follow-up issues
proposed in the public review.

After the user merges the PR, they run `/finish-pr`.
