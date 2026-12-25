#!/usr/bin/env python3
"""Usage:
  python3 .claude/skills/open-pr/open_pr.py info [--closes <n> ...]
  python3 .claude/skills/open-pr/open_pr.py create --title <title> --body-file <file> [--closes <n> ...] [--dry-run]
      [--remove-labels]
  ticketless branch (<type>/<topic>): info and create also take --label <label> ... --milestone <name>

The PR closes the issue in the branch name (<type>/<n>-<topic>) plus any --closes issues. Its labels, milestone,
project and assignee are copied from those issues (git.md "Pull requests"), never typed by hand.
A ticketless PR (git.md "Ticketless PRs") has no issue: its References are `none`, it may change workflow files only,
and its labels and milestone are passed with --label and --milestone.
`create` on a branch with an open PR updates that PR instead, so running it again re-syncs the metadata.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # keep start-issue/ free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start-issue"))
import start_issue as gh  # noqa: E402  (GitHub, board and branch helpers)

TEMPLATE = gh.ROOT / ".github/pull_request_template.md"
CHECK = gh.ROOT / ".claude/skills/pre-push/check.py"
sys.path.insert(0, str(CHECK.parent))
import check  # noqa: E402  (the ticketless rule: branch form, workflow file list)
BOARD = "Project Mark 1"
REVIEW = "In review"


def pr_issues(closes: list[int]) -> tuple[str, list[int]]:
    """The current branch and the issues its PR closes: the branch's issue first, then --closes. None for a
    ticketless branch (<type>/<topic>)."""
    branch = gh.run("git", "branch", "--show-current")
    if match := re.fullmatch(gh.branch_pattern(), branch):
        number = int(match.group(1))
        return branch, [number] + [n for n in dict.fromkeys(closes) if n != number]
    if check.BRANCH.fullmatch(branch):
        if closes:
            sys.exit(f"FAIL branch: '{branch}' is ticketless, so the PR can't close issues. Rename it to "
                     f"<type>/<n>-<topic> for the issue (git.md \"Ticketless PRs\").")
        return branch, None
    sys.exit(f"FAIL branch: '{branch}' is neither <type>/<n>-<topic> nor a ticketless <type>/<topic>.")


LESSONS = re.compile(r"chore/lessons-pr(\d+)")  # git.md "Ticketless PRs"


def ticketless(branch: str, labels: list[str], milestone: str | None) -> dict:
    """A ticketless PR's metadata: labels and milestone as passed, References `none` (and `Lessons from #n`)."""
    lessons = LESSONS.fullmatch(branch)
    return {
        "issues": [], "parents": [],
        "labels": sorted(set(labels)),
        "milestones": [milestone or ""],
        "references": ["none"] + ([f"Lessons from #{lessons.group(1)}"] if lessons else []),
    }


def outside_workflow_files(branch: str) -> list[str]:
    """The changed files a ticketless PR may not change; any of them means it needs an issue."""
    gh.run("git", "fetch", "--quiet", "origin", "main")
    base = gh.run("git", "merge-base", "origin/main", branch)
    return sorted({f for f in check.changed_files(base) if not check.is_workflow_file(f)})


def metadata(numbers: list[int]) -> dict:
    """What the PR copies from its issues: labels (union), milestone, and the References lines."""
    issues = [gh.open_issue(n) for n in numbers]
    parents = {}
    for n in numbers:
        up = gh.parent(n)  # "Part of" the closest parent: the story of a task, the epic of a story
        if up and up["number"] not in numbers:
            parents[up["number"]] = up
    return {
        "issues": [{"number": i["number"], "title": i["title"], "state": i["state"],
                    "type": (i.get("type") or {}).get("name")} for i in issues],
        "labels": sorted({label["name"] for issue in issues for label in issue["labels"]}),
        "milestones": sorted({(issue.get("milestone") or {}).get("title") or "" for issue in issues}),
        "references": [f"Closes #{n}" for n in numbers] + [f"Part of #{n}" for n in parents],
        "parents": [{"number": p["number"], "title": p["title"]} for p in parents.values()],
    }


def check_references(body: str, meta: dict) -> list[str]:
    """The References mirror the issues. The rest of the body (sections, Testing evidence) is checked by
    pre-push/check.py, as in CI."""
    clean = re.sub(r"<!--[\s\S]*?-->", "", body)
    parts = re.split(r"^## References\s*$", clean, maxsplit=1, flags=re.M)
    if len(parts) < 2:
        return ["Missing a `## References` section."]
    lines = {re.sub(r"\s+", " ", line.strip()) for line in re.split(r"^## ", parts[1], flags=re.M)[0].splitlines()}
    errors = [f"References lack: {', '.join(missing)}."] if (
        missing := [r for r in meta["references"] if r not in lines]) else []
    # GitHub closes issues named after a closing keyword anywhere in the body: `#n`, `owner/repo#n` or the issue URL,
    # also after a colon
    wanted = {i["number"] for i in meta["issues"]}
    ref = r"(?:#|([\w.-]+/[\w.-]+)#|https?://github\.com/([\w.-]+/[\w.-]+)/issues/)(\d+)"
    extra = [m.group(0) for m in re.finditer(rf"(?i)\b{gh.CLOSING}:?\s+{ref}", clean)
             if (m.group(1) or m.group(2) or gh.REPO).lower() != gh.REPO or int(m.group(3)) not in wanted]
    if extra:
        errors.append(f"The body closes issues the PR doesn't mirror: {', '.join(extra)}. " + (
            "Pass them with --closes, or reword (`Part of #n`)." if wanted else
            "A ticketless PR closes no issues: reword, or open the PR on an issue branch."))
    return errors


def open_pr(branch: str) -> dict | None:
    prs = json.loads(gh.run("gh", "pr", "list", "-R", gh.REPO, "--head", branch, "--state", "open", "--json",
                            "number,url,title,labels,milestone,assignees") or "[]")
    return prs[0] if prs else None


def origin_state(branch: str) -> tuple[bool, int, int]:
    """(on origin, commits to push, commits only on origin) after a fetch."""
    gh.run("git", "fetch", "--quiet", "--prune", "origin")
    if not gh.run("git", "branch", "--remotes", "--list", f"origin/{branch}"):
        return False, gh.count(f"origin/main..{branch}"), 0
    return True, gh.count(f"origin/{branch}..{branch}"), gh.count(f"{branch}..origin/{branch}")


def pr_metadata(closes: list[int], labels: list[str], milestone: str | None) -> tuple[str, list[int], dict]:
    """The branch, the issues the PR closes (none if ticketless) and the metadata the PR gets."""
    branch, numbers = pr_issues(closes)
    if numbers is None:
        return branch, [], ticketless(branch, labels, milestone)
    if labels or milestone:
        sys.exit("FAIL args: --label and --milestone are for ticketless branches; an issue's PR copies them from the "
                 "issues.")
    return branch, numbers, metadata(numbers)


def info(closes: list[int], labels: list[str], milestone: str | None) -> None:
    branch, numbers, meta = pr_metadata(closes, labels, milestone)
    remote, ahead, behind = origin_state(branch)
    out = {
        "branch": branch,
        "title_type": branch.split("/")[0],
        "ticketless": not numbers,
        **meta,
        **({"outside_workflow_files": outside_workflow_files(branch)} if not numbers else {}),
        "commits_ahead_of_main": gh.run("git", "log", "--oneline", f"origin/main..{branch}").splitlines(),
        "on_origin": remote, "ahead_of_origin": ahead, "behind_origin": behind,
        "uncommitted_changes": gh.uncommitted_changes(),
        "open_pr": open_pr(branch),
        "template": TEMPLATE.read_text(),
    }
    print(json.dumps(out, indent=2))


def create(title: str, body_file: Path, closes: list[int], labels: list[str], milestone: str | None, dry_run: bool,
           remove_labels: bool) -> None:
    """Checks everything first, then pushes, creates or updates the PR and sets the board."""
    branch, numbers, meta = pr_metadata(closes, labels, milestone)
    if gh.uncommitted_changes():
        sys.exit("FAIL git: uncommitted changes to tracked files. Commit them first.")
    closed = [f"#{i['number']}" for i in meta["issues"] if i["state"] != "open"]
    if closed:
        sys.exit(f"FAIL issues: {', '.join(closed)} closed. Reopen them, or don't close them with this PR.")
    if len(meta["milestones"]) != 1 or not meta["milestones"][0]:
        sys.exit(f"FAIL milestone: the issues need one shared milestone, not {meta['milestones']}." if numbers else
                 "FAIL milestone: a ticketless PR needs --milestone.")
    if not {"area", "discipline"} <= {label.split(":")[0] for label in meta["labels"]}:
        sys.exit(f"FAIL labels: the {'issues' if numbers else 'PR (--label)'} need `area:*` and `discipline:*` "
                 f"labels, have {meta['labels']}.")
    if not numbers and (outside := outside_workflow_files(branch)):
        # check.py below fails too; this names the way out
        sys.exit(f"FAIL ticketless: the branch changes files outside the workflow list: {', '.join(outside[:10])}. "
                 f"It needs an issue (git.md \"Ticketless PRs\"): propose one to the user.")
    errors = check_references(body_file.read_text(), meta)
    if errors:
        sys.exit("FAIL body:\n" + "\n".join(f"  - {e}" for e in errors))
    remote, ahead, behind = origin_state(branch)
    if behind:
        sys.exit(f"FAIL branch: origin/{branch} has {behind} commit(s) that {branch} lacks. Ask the user how to "
                 f"reconcile them.")
    if not remote and not ahead:
        sys.exit(f"FAIL branch: {branch} has no commits ahead of main.")
    # the pre-push checks (title, body incl. Testing evidence, hygiene, format) with the planned title and body;
    # an open PR's labels, milestone and assignees are not checked: the steps below set them from the issues
    check = subprocess.run([sys.executable, str(CHECK), "--title", title, "--body-file", str(body_file),
                            "--ignore-pr"],
                           cwd=gh.ROOT, capture_output=True, text=True)
    if check.returncode != 0:
        sys.exit(f"FAIL pre-push checks:\n{check.stdout}{check.stderr}")

    pr = open_pr(branch)
    extra = sorted({label["name"] for label in pr["labels"]} - set(meta["labels"])) if pr else []
    if extra and not remove_labels:
        # the user may have added them on GitHub: removing them silently would lose e.g. `needs-playtest`
        sys.exit(f"FAIL labels: PR #{pr['number']} has {extra}, which its issues lack. Add them to the issues, or "
                 f"ask the user and rerun with --remove-labels.")
    milestone = meta["milestones"][0]
    steps: list[tuple[str, list[str]]] = []
    if ahead:
        steps.append((f"push {branch} ({ahead} commit(s))", ["git", "push", "--set-upstream", "origin", branch]))
    common = ["-R", gh.REPO, "--title", title, "--body-file", str(body_file), "--milestone", milestone]
    if pr:
        have = {label["name"] for label in pr["labels"]}
        edit = ["gh", "pr", "edit", str(pr["number"]), *common, "--add-assignee", "@me", "--add-project", BOARD]
        edit += [arg for label in sorted(set(meta["labels"]) - have) for arg in ("--add-label", label)]
        # mirror the issues: drop labels they don't have (only with --remove-labels, checked above)
        edit += [arg for label in extra for arg in ("--remove-label", label)]
        steps.append((f"update PR #{pr['number']}: labels {meta['labels']}, milestone {milestone}", edit))
    else:
        create_ = ["gh", "pr", "create", *common, "--base", "main", "--head", branch, "--assignee", "@me",
                   "--project", BOARD]
        create_ += [arg for label in meta["labels"] for arg in ("--label", label)]
        steps.append((f"create PR: labels {meta['labels']}, milestone {milestone}, project {BOARD}", create_))
    for label, cmd in steps:
        if not dry_run:
            out = gh.run(*cmd)
            if cmd[:3] == ["gh", "pr", "create"]:
                # gh prints the new PR's URL; `gh pr list` may not list the PR yet
                url = out.splitlines()[-1].strip()
                pr = {"number": int(url.rstrip("/").rsplit("/", 1)[1]), "url": url}
        print(f"{'would' if dry_run else 'ok  '} {label}")

    # board (issues.md Lifecycle 3): the PR and its issues go In review
    if dry_run:
        targets = [f"PR #{pr['number']}" if pr else "the new PR"] + [f"#{n}" for n in numbers]
        print(f"would {', '.join(targets)} -> {REVIEW} (unless already)")
        return
    fields = gh.board_fields()
    issues = gh.board_items(fields)
    # a new PR shows up in the board's item list a few seconds after `gh pr create --project`
    for _ in range(6):
        if (pr_item := gh.board_items(fields, "PullRequest").get(pr["number"])) is not None:
            break
        time.sleep(5)
    targets = [(f"PR #{pr['number']}", pr_item)]
    targets += [(f"#{n}", issues.get(n)) for n in numbers]
    for name, item in targets:
        if item is None:
            print(f"warning: {name} is not on the board")
        elif item["fields"].get("Status") == REVIEW:
            print(f"ok   {name} already {REVIEW}")
        else:
            cmd, stdin = gh.status_step(fields, item["id"], REVIEW)
            gh.run(*cmd, input=stdin)
            print(f"ok   {name}: {item['fields'].get('Status')} -> {REVIEW}")
    if pr_item is not None and pr_item["fields"].get("Status") != REVIEW:
        # the board's "Item added to project" workflow may set its default Status after us: check, set it again
        for _ in range(3):
            time.sleep(5)
            status = gh.board_items(fields, "PullRequest")[pr["number"]]["fields"].get("Status")
            if status == REVIEW:
                break
            cmd, stdin = gh.status_step(fields, pr_item["id"], REVIEW)
            gh.run(*cmd, input=stdin)
            print(f"ok   PR #{pr['number']}: {status} -> {REVIEW} (reset by a board workflow)")
        else:
            sys.exit(f"FAIL board: PR #{pr['number']} doesn't stay {REVIEW}. Check the board's workflows.")
    print(f"url  {pr['url']}")
    if pr_item is None:  # the PR must reach In review (issues.md Lifecycle 3); issues off the board only warn
        sys.exit(f"FAIL board: PR #{pr['number']} is not on the board yet. Run `create` again to set its status.")


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__)
    parser.add_argument("command", choices=["info", "create"])
    parser.add_argument("--closes", type=lambda s: int(s.lstrip("#")), action="append", default=[])
    parser.add_argument("--title")
    parser.add_argument("--body-file", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--remove-labels", action="store_true")
    parser.add_argument("--label", action="append", default=[], help="ticketless branches only")
    parser.add_argument("--milestone", help="ticketless branches only")
    args = parser.parse_args()
    if args.command == "info":
        info(args.closes, args.label, args.milestone)
    elif not args.title or not args.body_file:
        sys.exit(__doc__)
    else:
        create(args.title, args.body_file.resolve(), args.closes, args.label, args.milestone, args.dry_run,
               args.remove_labels)
    return 0


if __name__ == "__main__":
    sys.exit(main())
