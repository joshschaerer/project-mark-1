# Issues and planning

All work is tracked as GitHub issues in `joshschaerer/project-mark-1`, on the board "Project Mark 1"
(https://github.com/users/joshschaerer/projects/1). Use `gh` for everything.

## Hierarchy (sub-issues)
| Level | Issue type | Title form | Parent |
|---|---|---|---|
| Epic | Epic | `Epic: Combat` | none |
| Story | Feature | `As a player I can dash` (`As a developer I can …` for tooling) | an epic |
| Task | Task | `Dash component` | a story |
| Bug | Bug | `Character clips through doors` | a story, or none |

- Small stories can skip tasks; one PR then closes the story directly.
- Link sub-issues with `gh issue edit <parent> --add-sub-issue <child>`.
- On the web, issues are created with the forms in `.github/ISSUE_TEMPLATE/`. `gh issue create` skips the forms, so
  set everything the form would, plus the fields:
  ```
  gh issue create --type <Epic|Feature|Task|Bug> --title "<title>" --body "<the form's headings, filled in>" \
    --label area:<x> --label discipline:<y> --milestone <name> --project "Project Mark 1" --assignee @me
  gh issue edit <parent> --add-sub-issue <new#>
  gh project item-edit 1 --owner joshschaerer --url <issue url> --field Status --value <status>   # then Priority, Size
  ```
  `--type` and `--add-sub-issue` need a recent gh (verified with 2.108).

## Fields
- Issue type: as in the table above.
- Milestone: `Prototype`, `Alpha`, `Beta` or `Release`, set on every issue. An epic gets the milestone it is planned
  to finish in; move it if the plan changes.
  A sub-issue's milestone is never later than its parent's. If a piece of work belongs in a later milestone, it
  goes into a story (or epic) of that milestone.
- Board fields: Status (Backlog → Ready → In progress → In review → Done), Priority (P0–P2), Size (S/M/L).
- Assignee: `@me`, set when the issue is created (solo project).

## Labels
Labels only carry what has no built-in field. Never create labels for type, status, priority, size or milestone.
| Group | Rule | Values |
|---|---|---|
| `area:*` | one or more per issue; same names as the commit scopes | player, camera, combat, ai, ui, level, input, audio, vfx, core, build, tooling |
| `discipline:*` | exactly one per issue (PRs copy their issues' labels) | code, art, audio, design |
| flags | only when they apply | `needs-playtest` (playtest before merging), `needs-design` (design decision required before work can start) |

- `discipline:code` work can be done by Claude end to end. `art`, `audio` and most `design` work needs the user or the editor.
- Add a new `area:*` label (and commit scope) only when a new game system appears. Update this file, `git.md` and the
  scope list in `.github/workflows/pr-checks.yml` with it.

## Lifecycle
1. New issues start in **Backlog**. They move to **Ready** when their acceptance criteria are clear.
2. Starting work: set **In progress**, and the parent story and epic too if they are in Backlog, Ready or (reopened)
   Done. Create the branch `<type>/<issue#>-<topic>` (e.g. `feat/12-player-dash`). `/start-issue <n>` does both.
3. When the PR is opened, it goes on the board as **In review** and its linked issues move to **In review**.
   `/open-pr` does both (the board's "Pull request linked to issue" workflow may move the issues first).
   When it merges, both move to **Done**.
4. When the last task of a story closes, close the story. When the last story of an epic closes, close the epic.
   `/finish-pr` does both after the merge (and step 3's **Done**).
5. Work discovered along the way becomes a new issue under the same parent, referenced as `Follow-up: #n` in the PR.

## Asking first
Ask before creating, closing or re-parenting issues, unless the current task explicitly covers it.
