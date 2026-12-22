# Git conventions

## Branches
- Never commit directly to `main`. Every change goes on a feature branch and is merged with a squash-merged pull request.
- Branch names are `<type>/<issue#>-<short-topic>`, e.g. `feat/12-player-dash`, `fix/20-door-pathing`.
  Use `<type>/<short-topic>` only for housekeeping that has no issue.
- Before committing, check the current branch. If it is `main`, create a branch first.

## Commit messages
- A single line, `type(scope): summary`. No body, no footers.
- Keep the summary as short as possible: imperative mood, lowercase, no trailing period.
  Good: `tune(player): shorten dash cooldown`. Bad: `Shortened the dash cooldown from 1.5s to 0.8s because...`
- Put detail (the why, how, values and testing) in the pull request description, not the commit.

Types:
| Type | Use for |
|---|---|
| `feat` | new gameplay or systems |
| `fix` | bug fixes |
| `refactor` | restructuring without behaviour change |
| `content` | asset-only changes (meshes, materials, levels, data-only Blueprints) |
| `tune` | balance and feel values |
| `test` | automation tests |
| `docs` | design docs, decisions, README |
| `chore` | config, build, tooling, CLAUDE.md and `.claude/` setup |

Scopes: `player`, `camera`, `combat`, `ai`, `ui`, `level`, `input`, `audio`, `vfx`, `core`, `build`, `tooling`.
They match the `area:*` labels. Omit the scope only for project-wide changes.

## Commit hygiene
- One logical change per commit.
- Keep code changes and asset changes in separate commits where possible.
- The project must compile at every commit.
- Format changed C++ before committing: `git clang-format` (clang-format 23.1.8, `pip install clang-format==23.1.8`,
  config in `.clang-format`). Only changed lines are checked; leave untouched code as it is.

## Pull requests
- One topic per PR. Fixes to another tool or area found along the way go into their own PR, unless this PR can't work
  without them.
- The title matches the final squash commit: `type(scope): summary`.
- The description follows `.github/pull_request_template.md`. In its References section, link issues one per line:
  `Closes #n` (closes on merge, one line per issue), `Part of #n` (links the story or epic without closing it),
  `Follow-up: #n` (new work found along the way).
  A housekeeping PR without an issue writes `none` there.
- A PR mirrors the issues it closes:
  - Labels: the same `area:*`, `discipline:*` and flag labels. If it closes several issues, use the union.
  - Milestone: the same milestone (`gh pr create --milestone <name>`).
  - Project: always "Project Mark 1", Status `In review` (`gh pr create --project "Project Mark 1"`, then set Status
    with `gh project item-edit`).
  - Assignee: `@me` (`gh pr create --assignee @me`).
  - A PR without an issue (housekeeping) still gets labels, milestone, project and assignee, chosen as for an issue.
- Required checks: PR title, PR metadata, Repo hygiene, C++ format (`.github/workflows/pr-checks.yml`) and
  `code-review` (a commit status, see below). When changing types,
  scopes or label groups, update that workflow too.
- Reviewers: none. The review is done with `/code-review` (see "Code review" below).
- The squash-merge commit message is the PR title only.

## Code review
Every PR needs a `code-review` commit status on its head commit before it can merge. A new push removes it.
Branch protection also blocks merging while any review thread is unresolved.
Before every push, run `/pre-push` (`.claude/skills/pre-push/`): it replays the CI checks, runs `/simplify` and
reviews until clean, so the PR only gets a confirming review below.
1. Check out the PR's branch, then run `/code-review <level> <branch> --max-findings all` at the level `/pre-push`
   used (`medium` or higher). The review agent can't use `gh`, so it must review the checked-out branch.
   Verify each finding, then post the confirmed `important` ones as inline review comments (nits and pre-existing
   findings only if worth fixing):
   `gh api repos/joshschaerer/project-mark-1/pulls/<n>/reviews` with `commit_id`, `comments` and `event=COMMENT`
   (without `event` the review stays pending and invisible).
2. Address every finding: fix it, or explain in its thread why it doesn't apply. Then reply in the thread
   (`Fixed in <sha>.` or the reason) and resolve it:
   `gh api graphql -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{isResolved}}}' -f t=<thread id>`.
   Resolve a thread only once it has really been addressed. This applies to every review thread, including the user's.
   After every push, review again.
3. Post a summary comment on the PR: the pre-review tally from `/pre-push`, the level, the reviewed commit, the
   findings and how each was resolved.
4. Post the status on the reviewed head commit, linking to that summary:
   `gh api repos/joshschaerer/project-mark-1/statuses/<sha> -f context=code-review -f state=success
   -f description="<level> · <n> findings, <resolution>" -f target_url=<summary comment url>`
- Only post `success` for the commit that was actually reviewed, and only once every finding is resolved.
- Use `state=failure` when findings are still open and the PR should not merge.

## Attribution
- No AI attribution anywhere: no `Co-Authored-By` lines and no "Generated with Claude Code" footers, in commits or PRs.

## Permissions
- Ask before committing, pushing, creating or merging PRs, or creating repositories.
