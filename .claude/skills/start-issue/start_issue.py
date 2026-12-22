#!/usr/bin/env python3
"""Deterministic parts of /start-issue: read an issue's context, and start or resume work on it.

Usage:
  python3 .claude/skills/start-issue/start_issue.py info <n>
  python3 .claude/skills/start-issue/start_issue.py start <n> <branch> [--dry-run]

`info` prints the issue, its parents, its board fields and any existing branch or PR for it.
`start` checks out the issue's branch (creating it from an up-to-date main if needed) and sets the issue, and its
parent story and epic if they haven't started, to In progress on the board.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
ROOT = Path(__file__).resolve().parents[3]
REPO = "joshschaerer/project-mark-1"
PROJECT = "users/joshschaerer/projectsV2/1"  # the board "Project Mark 1" (issues.md)
NOT_STARTED = ("Backlog", "Ready")
TYPES = ("feat", "fix", "refactor", "content", "tune", "test", "docs", "chore")  # git.md Types


def run(*cmd: str, check: bool = True) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    if check and proc.returncode != 0:
        sys.exit(f"FAIL {' '.join(cmd[:3])}: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout.strip()


def api(path: str, *args: str, check: bool = True):
    out = run("gh", "api", path, *args, check=check)
    return json.loads(out) if out else None


def board_fields() -> list[dict]:
    """The board's single-select fields (Status, Priority, Size) with their options."""
    return [f for f in api(f"{PROJECT}/fields") if f["data_type"] == "single_select"]


def board_items(fields: list[dict]) -> dict[int, dict]:
    """Issue number to board item, with the values of the given fields by name."""
    ids = ",".join(str(f["id"]) for f in fields)
    items = {}
    for page in api(f"{PROJECT}/items?per_page=100&fields={ids}", "--paginate", "--slurp"):
        for entry in page:
            content = entry.get("content") or {}
            if entry.get("content_type") == "Issue" and "number" in content:
                values = {f["name"]: ((f.get("value") or {}).get("name") or {}).get("raw")
                          for f in entry.get("fields", [])}
                items[content["number"]] = {"id": entry["id"], "fields": values}
    return items


def parents(number: int) -> list[dict]:
    """Parent story, then epic (closest first)."""
    chain = []
    while True:
        parent = api(f"repos/{REPO}/issues/{number}/parent", check=False)
        if not parent or "number" not in parent:
            return chain
        chain.append(parent)
        number = parent["number"]


def existing_branch(number: int) -> str:
    """A local or remote branch named <type>/<number>-<topic>, or ''."""
    run("git", "fetch", "--quiet", "--prune", "origin")
    names = run("git", "branch", "--all", "--format=%(refname:short)").splitlines()
    pattern = re.compile(rf"^(?:origin/)?([a-z]+/{number}-[\w.-]+)$")
    found = sorted({m.group(1) for n in names for m in [pattern.match(n)] if m})
    return found[0] if found else ""


def pr_for(branch: str) -> dict | None:
    prs = json.loads(run("gh", "pr", "list", "-R", REPO, "--head", branch, "--state", "all", "--json",
                         "number,state,url,title,statusCheckRollup") or "[]")
    if not prs:
        return None
    pr = prs[0]
    query = ("query($n:Int!){repository(owner:\"joshschaerer\",name:\"project-mark-1\"){pullRequest(number:$n)"
             "{reviewThreads(first:100){nodes{isResolved}}}}}")
    threads = api("graphql", "-f", f"query={query}", "-F", f"n={pr['number']}")
    nodes = threads["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
    pr["unresolved_threads"] = sum(1 for t in nodes if not t["isResolved"])
    pr["checks"] = {c.get("name") or c.get("context"): c.get("conclusion") or c.get("state")
                    for c in pr.pop("statusCheckRollup") or []}
    return pr


def info(number: int) -> int:
    issue = api(f"repos/{REPO}/issues/{number}")
    if "pull_request" in issue:
        sys.exit(f"FAIL #{number} is a pull request, not an issue.")
    items = board_items(board_fields())
    chain = parents(number)
    branch = existing_branch(number)
    out = {
        "number": number,
        "title": issue["title"],
        "state": issue["state"],
        "type": (issue.get("type") or {}).get("name"),
        "labels": [l["name"] for l in issue["labels"]],
        "milestone": (issue.get("milestone") or {}).get("title"),
        "board": items.get(number, {}).get("fields", {}),
        "parents": [{"number": p["number"], "title": p["title"], "state": p["state"],
                     "status": items.get(p["number"], {}).get("fields", {}).get("Status")} for p in chain],
        "current_branch": run("git", "branch", "--show-current"),
        "uncommitted_changes": bool(run("git", "status", "--porcelain", "--untracked-files=no")),
        "existing_branch": branch,
        "pr": pr_for(branch) if branch else None,
        "body": issue.get("body") or "",
    }
    if branch:
        out["commits_ahead_of_main"] = run("git", "log", "--oneline", f"origin/main..{branch}", check=False).splitlines() \
            or run("git", "log", "--oneline", f"origin/main..origin/{branch}", check=False).splitlines()
    print(json.dumps(out, indent=2))
    return 0


def start(number: int, branch: str, dry_run: bool) -> int:
    if not re.fullmatch(rf"({'|'.join(TYPES)})/{number}-[a-z0-9][a-z0-9-]*", branch):
        sys.exit(f"FAIL branch: '{branch}' is not <type>/{number}-<topic> with a git.md type ({', '.join(TYPES)}).")
    issue = api(f"repos/{REPO}/issues/{number}")
    if issue["state"] != "open":
        sys.exit(f"FAIL #{number} is {issue['state']}.")
    if run("git", "status", "--porcelain", "--untracked-files=no"):
        sys.exit("FAIL git: uncommitted changes to tracked files. Commit or stash them first.")

    existing = existing_branch(number)
    if existing and existing != branch:
        sys.exit(f"FAIL branch: #{number} already has the branch {existing}. Resume it with that name.")
    local = run("git", "branch", "--list", branch)
    remote = run("git", "branch", "--remotes", "--list", f"origin/{branch}")
    steps = []
    if local:
        steps.append((f"check out {branch}", ["git", "switch", branch]))
        if remote:
            steps.append((f"update {branch} from origin", ["git", "pull", "--ff-only"]))
    elif remote:
        steps.append((f"check out {branch} from origin", ["git", "switch", "--track", f"origin/{branch}"]))
    else:
        steps += [("switch to main", ["git", "switch", "main"]),
                  ("update main", ["git", "pull", "--ff-only"]),
                  (f"create {branch}", ["git", "switch", "-c", branch])]

    fields = board_fields()
    items = board_items(fields)
    status = next(f for f in fields if f["name"] == "Status")
    options = {o["name"]["raw"]: o["id"] for o in status["options"]}
    targets = [number] + [p["number"] for p in parents(number) if p["state"] == "open"]
    for n in targets:
        item = items.get(n)
        current = item["fields"].get("Status") if item else None
        if item is None:
            print(f"warning: #{n} is not on the board")
        elif n == number and current != "In progress" or n != number and current in NOT_STARTED:
            body = json.dumps({"fields": [{"id": status["id"], "value": options["In progress"]}]})
            steps.append((f"#{n}: {current} -> In progress",
                          ["gh", "api", "-X", "PATCH", f"{PROJECT}/items/{item['id']}", "--input", "-", body]))

    for label, cmd in steps:
        if dry_run:
            print(f"would {label}")
            continue
        if cmd[-1].startswith("{"):  # board update: JSON on stdin
            proc = subprocess.run(cmd[:-1], input=cmd[-1], capture_output=True, text=True, cwd=ROOT)
            if proc.returncode != 0:
                sys.exit(f"FAIL {label}: {proc.stderr.strip()}")
        else:
            run(*cmd)
        print(f"ok   {label}")
    return 0


def main() -> int:
    args = sys.argv[1:]
    dry_run = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    if len(args) >= 2 and args[0] == "info" and args[1].lstrip("#").isdigit():
        return info(int(args[1].lstrip("#")))
    if len(args) == 3 and args[0] == "start" and args[1].lstrip("#").isdigit():
        return start(int(args[1].lstrip("#")), args[2], dry_run)
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
