#!/usr/bin/env python3
"""Usage:
  python3 .claude/skills/open-pr/open_pr.py info [--closes <n> ...]
  python3 .claude/skills/open-pr/open_pr.py create --title <title> --body-file <file> [--closes <n> ...] [--dry-run]

The PR closes the issue in the branch name (<type>/<n>-<topic>) plus any --closes issues. Its labels, milestone,
project and assignee are copied from those issues (git.md "Pull requests"), never typed by hand.
`create` on a branch with an open PR updates that PR instead, so running it again re-syncs the metadata.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # keep start-issue/ free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start-issue"))
import start_issue as gh  # noqa: E402  (GitHub, board and branch helpers)

ROOT = gh.ROOT
REPO = gh.REPO
PROJECT = gh.PROJECT
TEMPLATE = ROOT / ".github/pull_request_template.md"
CHECK = ROOT / ".claude/skills/pre-push/check.py"
REVIEW = "In review"


def branch_issue(branch: str) -> int:
    match = re.fullmatch(rf"(?:{'|'.join(gh.TYPES)})/(\d+)-[a-z0-9]+(?:-[a-z0-9]+)*", branch)
    if not match:
        sys.exit(f"FAIL branch: '{branch}' is not <type>/<n>-<topic>. Open housekeeping PRs without an issue by hand "
                 f"(git.md \"Pull requests\").")
    return int(match.group(1))


def metadata(closes: list[int]) -> dict:
    """What the PR copies from its issues: labels (union), milestone, and the References lines."""
    issues = [gh.open_issue(n) for n in closes]
    labels = sorted({label["name"] for issue in issues for label in issue["labels"]})
    milestones = sorted({(issue.get("milestone") or {}).get("title") or "" for issue in issues})
    parents = []
    for issue in issues:
        chain = gh.parents(issue["number"])
        # "Part of" the closest parent: the story of a task, the epic of a story
        if chain and chain[0]["number"] not in closes and chain[0]["number"] not in [p["number"] for p in parents]:
            parents.append(chain[0])
    return {
        "issues": [{"number": i["number"], "title": i["title"], "state": i["state"],
                    "type": (i.get("type") or {}).get("name")} for i in issues],
        "labels": labels,
        "milestones": milestones,
        "references": [f"Closes #{n}" for n in closes] + [f"Part of #{p['number']}" for p in parents],
        "parents": [{"number": p["number"], "title": p["title"]} for p in parents],
    }


def section(body: str, heading: str) -> str | None:
    clean = re.sub(r"<!--[\s\S]*?-->", "", body)
    parts = re.split(rf"^## {re.escape(heading)}\s*$", clean, maxsplit=1, flags=re.M)
    return re.split(r"^## ", parts[1], flags=re.M)[0] if len(parts) == 2 else None


def check_body(body: str, meta: dict) -> list[str]:
    errors = []
    testing = section(body, "Testing")
    if testing is None:
        errors.append("Missing a `## Testing` section.")
    # evidence (story #42): a command with its output in a fenced block, or a screenshot
    elif not re.search(r"^\s*```|!\[[^\]]*\]\(|<img\s", testing, re.M):
        errors.append("Testing has no evidence: add the commands run with their output in a ``` block, or screenshots.")
    refs = section(body, "References")
    if refs is None:
        errors.append("Missing a `## References` section.")
    else:
        lines = {re.sub(r"\s+", " ", line.strip()) for line in refs.splitlines() if line.strip()}
        missing = [r for r in meta["references"] if r not in lines]
        if missing:
            errors.append(f"References lack: {', '.join(missing)}.")
        wanted = {int(r.split("#")[1]) for r in meta["references"] if r.startswith("Closes")}
        extra = [line for line in lines if (m := re.fullmatch(r"(?i)(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?) #(\d+)",
                                                               line)) and int(m.group(1)) not in wanted]
        if extra:
            errors.append(f"References close issues the PR doesn't mirror: {', '.join(extra)}. Pass them with "
                          f"--closes, or write `Part of`.")
    return errors


def open_pr(branch: str) -> dict | None:
    prs = json.loads(gh.run("gh", "pr", "list", "-R", REPO, "--head", branch, "--state", "open", "--json",
                            "number,url,title,labels,milestone,assignees") or "[]")
    return prs[0] if prs else None


def origin_state(branch: str) -> tuple[bool, int, int]:
    """(on origin, ahead, behind) after a fetch."""
    gh.run("git", "fetch", "--quiet", "--prune", "origin")
    remote = bool(gh.run("git", "branch", "--remotes", "--list", f"origin/{branch}"))
    if not remote:
        return False, gh.count(f"origin/main..{branch}"), 0
    return True, gh.count(f"origin/{branch}..{branch}"), gh.count(f"{branch}..origin/{branch}")


def info(closes: list[int]) -> None:
    branch = gh.run("git", "branch", "--show-current")
    numbers = [branch_issue(branch)] + [n for n in closes if n != branch_issue(branch)]
    remote, ahead, behind = origin_state(branch)
    out = {
        "branch": branch,
        "title_type": branch.split("/")[0],
        **metadata(numbers),
        "commits_ahead_of_main": gh.run("git", "log", "--oneline", f"origin/main..{branch}").splitlines(),
        "on_origin": remote, "ahead_of_origin": ahead, "behind_origin": behind,
        "uncommitted_changes": gh.uncommitted_changes(),
        "open_pr": open_pr(branch),
        "template": TEMPLATE.read_text(),
    }
    print(json.dumps(out, indent=2))


def set_status(item_id: int, fields: list[dict], name: str) -> tuple[list[str], str]:
    status = next(f for f in fields if f["name"] == "Status")
    option = next(o["id"] for o in status["options"] if o["name"]["raw"] == name)
    body = json.dumps({"fields": [{"id": status["id"], "value": option}]})
    return ["gh", "api", "-X", "PATCH", f"{PROJECT}/items/{item_id}", "--input", "-"], body


def create(title: str, body_file: Path, closes: list[int], dry_run: bool) -> None:
    """Checks everything first, then pushes, creates or updates the PR and sets the board."""
    branch = gh.run("git", "branch", "--show-current")
    number = branch_issue(branch)
    numbers = [number] + [n for n in closes if n != number]
    if gh.uncommitted_changes():
        sys.exit("FAIL git: uncommitted changes to tracked files. Commit them first.")
    meta = metadata(numbers)
    closed = [f"#{i['number']}" for i in meta["issues"] if i["state"] != "open"]
    if closed:
        sys.exit(f"FAIL issues: {', '.join(closed)} closed. Reopen them, or don't close them with this PR.")
    if len(meta["milestones"]) != 1 or not meta["milestones"][0]:
        sys.exit(f"FAIL milestone: the issues need one shared milestone, not {meta['milestones']}.")
    if not any(l.startswith("area:") for l in meta["labels"]) or not any(l.startswith("discipline:")
                                                                         for l in meta["labels"]):
        sys.exit(f"FAIL labels: the issues need `area:*` and `discipline:*` labels, have {meta['labels']}.")
    body = body_file.read_text()
    errors = check_body(body, meta)
    if errors:
        sys.exit("FAIL body:\n" + "\n".join(f"  - {e}" for e in errors))
    remote, ahead, behind = origin_state(branch)
    if behind:
        sys.exit(f"FAIL branch: origin/{branch} has {behind} commit(s) that {branch} lacks. Ask the user how to "
                 f"reconcile them.")
    if not gh.count(f"origin/main..{branch}"):
        sys.exit(f"FAIL branch: {branch} has no commits ahead of main.")
    # the pre-push checks with the planned title and body (they read the open PR's labels if there is one)
    check = subprocess.run([sys.executable, str(CHECK), "--title", title, "--body-file", str(body_file)],
                           cwd=ROOT, capture_output=True, text=True)
    if check.returncode != 0:
        sys.exit(f"FAIL pre-push checks:\n{check.stdout}{check.stderr}")

    pr = open_pr(branch)
    milestone = meta["milestones"][0]
    steps: list[tuple[str, list[str]]] = []
    if ahead or not remote:
        steps.append((f"push {branch} ({ahead} commit(s))", ["git", "push", "--set-upstream", "origin", branch]))
    if pr:
        edit = ["gh", "pr", "edit", str(pr["number"]), "-R", REPO, "--title", title, "--body-file", str(body_file),
                "--milestone", milestone, "--add-assignee", "@me"]
        have = {l["name"] for l in pr["labels"]}
        for label in sorted(set(meta["labels"]) - have):
            edit += ["--add-label", label]
        for label in sorted(have - set(meta["labels"])):  # mirror the issues: drop labels they don't have
            edit += ["--remove-label", label]
        steps.append((f"update PR #{pr['number']}: title, body, labels {meta['labels']}, milestone {milestone}", edit))
    else:
        cmd = ["gh", "pr", "create", "-R", REPO, "--base", "main", "--head", branch, "--title", title,
               "--body-file", str(body_file), "--milestone", milestone, "--assignee", "@me"]
        for label in meta["labels"]:
            cmd += ["--label", label]
        steps.append((f"create PR: labels {meta['labels']}, milestone {milestone}", cmd))

    for label, cmd in steps:
        if not dry_run:
            gh.run(*cmd)
        print(f"{'would' if dry_run else 'ok  '} {label}")

    # board (issues.md Lifecycle 3): the PR and its issues go In review
    fields = gh.board_fields()
    pr = open_pr(branch) if not dry_run else pr
    targets = [(f"#{n}", gh.board_items(fields).get(n), None) for n in numbers]
    if pr:
        item = gh.board_items(fields, "PullRequest").get(pr["number"])
        targets.insert(0, (f"PR #{pr['number']}", item, pr))
    else:
        targets.insert(0, ("the new PR", None, "new"))
    for name, item, pr_ref in targets:
        if item is None and pr_ref is None:
            print(f"warning: {name} is not on the board")
            continue
        if item and item["fields"].get("Status") == REVIEW:
            print(f"ok   {name} already {REVIEW}")
            continue
        if dry_run:
            print(f"would {name}: {'add to the board, ' if item is None else ''}"
                  f"{item['fields'].get('Status') if item else 'no status'} -> {REVIEW}")
            continue
        if item is None:  # add the PR to "Project Mark 1"
            pr_id = gh.api(f"repos/{REPO}/pulls/{pr_ref['number']}")["id"]
            item = {"id": gh.api(f"{PROJECT}/items", "-X", "POST", "-f", "type=PullRequest", "-F", f"id={pr_id}")["id"],
                    "fields": {}}
            print(f"ok   {name}: added to the board")
        cmd, stdin = set_status(item["id"], fields, REVIEW)
        gh.run(*cmd, input=stdin)
        print(f"ok   {name}: {item['fields'].get('Status')} -> {REVIEW}")
    if not dry_run:
        print(f"url  {open_pr(branch)['url']}")


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__)
    parser.add_argument("command", choices=["info", "create"])
    parser.add_argument("--closes", type=lambda s: int(s.lstrip("#")), action="append", default=[])
    parser.add_argument("--title")
    parser.add_argument("--body-file", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.command == "info":
        info(args.closes)
    elif not args.title or not args.body_file:
        sys.exit(__doc__)
    else:
        create(args.title, args.body_file.resolve(), args.closes, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
