# Git conventions

## Branches
- Never commit directly to `main`. Every change goes on a feature branch and is merged with a squash-merged pull request.
- Branch names are `<type>/<short-topic>`, e.g. `feat/player-dash`, `fix/door-pathing`, `content/arena-01`.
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
| `docs` | design docs, decisions, CLAUDE.md |
| `chore` | config, build, tooling, `.claude/` setup |

Scopes: `player`, `camera`, `combat`, `ai`, `ui`, `level`, `input`, `audio`, `vfx`, `core`, `build`, `tooling`.
They match the `area:*` labels. Omit the scope only for project-wide changes.

## Commit hygiene
- One logical change per commit.
- Keep code changes and asset changes in separate commits where possible.
- The project must compile at every commit.

## Pull requests
- The title matches the final squash commit: `type(scope): summary`.
- The description follows `.github/pull_request_template.md`.
- The squash-merge commit message is the PR title only.

## Attribution
- No AI attribution anywhere: no `Co-Authored-By` lines and no "Generated with Claude Code" footers, in commits or PRs.

## Permissions
- Ask before committing, pushing, creating or merging PRs, or creating repositories.
