# Git conventions

## Branches
- Never commit directly to `main`. Every change goes on a feature branch and is merged with a squash-merged pull request.
- Branch names are `<type>/<issue#>-<short-topic>`, e.g. `feat/12-player-dash`, `fix/20-door-pathing`.
  Use `<type>/<short-topic>` only for a ticketless PR (see "Ticketless PRs").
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
- One topic per PR: fixes to another tool or area found along the way go into their own PR, unless this PR can't work
  without them.
- The title matches the final squash commit: `type(scope): summary`.
- The description follows `.github/pull_request_template.md`. In its References section, link issues one per line:
  `Closes #n` (closes on merge, one line per issue), `Part of #n` (links the story or epic without closing it),
  `Follow-up: #n` (new work found along the way).
  An issue branch (`<type>/<n>-<topic>`) must reference `#n` there with `Closes` or `Part of`. A ticketless PR writes
  `none` (see "Ticketless PRs").
  Its Testing section shows evidence: commands with their output in a ``` block, or screenshots (checked by CI).
- Open PRs with `/open-pr`, which copies the metadata below from the issues.
- A PR mirrors the issues it closes:
  - Labels: the same `area:*`, `discipline:*` and flag labels. If it closes several issues, use the union.
  - Milestone: the same milestone (`gh pr create --milestone <name>`).
  - Project: always "Project Mark 1", Status `In review` (`gh pr create --project "Project Mark 1"`; `/open-pr` sets
    the Status).
  - Assignee: `@me` (`gh pr create --assignee @me`).
  - A ticketless PR still gets labels, milestone, project and assignee, chosen as for an issue.
- Required checks: PR title, PR metadata, Repo hygiene, C++ format (`.github/workflows/pr-checks.yml`) and
  `code-review` (a commit status, see below). When changing types, scopes, label groups or the workflow file list,
  update that workflow too.
- Reviewers: none. The review is done with `/code-review` (see "Code review" below).
- The squash-merge commit message is the PR title only.

## Ticketless PRs
A PR may skip the issue only if all three hold:
- it changes workflow files only: `.claude/`, `.github/`, `CLAUDE.md`, `README.md`, `docs/`, `.gitignore`,
  `.gitattributes`, `.clang-format`, `.mcp.json` (the list lives in `WORKFLOW_FILES` in `pr-checks.yml`).
  `Source/`, `Content/`, `Config/` and `Mark_1.uproject` always need an issue;
- it needs no decision from the user;
- it fits in one session and one PR.

Its branch is `chore/<topic>` (or another type), its References are `none` plus any `Follow-up: #n` lines, and no
`Closes` or `Part of` lines. CI fails a branch without an issue number whose References lack `none`, and a `none` PR
that touches files outside the list. Open it with `/open-pr`, which
stops when the change no longer meets the rule; then propose an issue (issues.md "Asking first") and move the work to
its branch.

A lessons-learned PR (`/finish-pr` step 3) is a ticketless PR named after the merged PR whose review the lessons come
from: branch `chore/lessons-pr<pr#>`, title `chore(<scope>): apply lessons from #<pr#>`, and References `none`,
`Lessons from #<pr#>` and a `Follow-up: #n` per issue created with it. The number goes after the topic, since a
leading `<n>-` reads as an issue branch.

## Code review
Every PR needs a `code-review` commit status on its head commit before it can merge. A new push removes it.
Branch protection also blocks merging while any review thread is unresolved.
Before every push, run `/pre-push` (`.claude/skills/pre-push/`), so the PR only gets a confirming review.

Both reviews, the silent one in `/pre-push` and the public one below, follow the same rules:
- Run `/code-review <level> <branch> --max-findings all` with the branch checked out (the review agent can't use
  `gh`). The level is `medium`, or higher if the change warrants it; both reviews of a PR use the same level.
- Verify every finding against the code. Only confirmed `important` findings block. Some models also report `nit`
  and `pre_existing` findings: fix those only together with other fixes, otherwise note them.
- Dismiss false positives with a reason, and findings about code or structures that don't exist yet. If a concern is
  real for later, propose a follow-up issue (issues.md).
- If a dismissed finding is likely to come back (each review agent starts fresh), add a short code comment at that
  spot with the reason.
- If a dismissed finding comes back despite such a comment, treat the dismissal as wrong: fix it (preferably in code
  rather than more text), or ask the user.

Public review:
1. Post the confirmed findings as inline review comments:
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
- Exception: invoking `/open-pr` approves what its steps do for that branch's PR in this session: the commits
  (`/pre-push` and review fixes), the pushes, and creating or updating the PR. It still asks when `/pre-push` reports
  open items, or after 3 pushes without a clean public review (no confirmed `important` findings). Invoking `/finish-pr`
  approves its `finish` step, and the user's answer to its lessons-learned proposal approves what they chose: the
  issues, the commits, and pushing and opening the lessons PR with `/open-pr`'s steps. Everything else needs an OK.
