#!/usr/bin/env python3
"""Usage:
  python3 .claude/skills/start-issue/start_issue.py info <n>
  python3 .claude/skills/start-issue/start_issue.py start <n> <branch> [--dry-run]
  python3 .claude/skills/start-issue/start_issue.py board <n> <Field>=<value> ... [--dry-run]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Homebrew's gh and git-lfs; also set for the agent's shell by the SessionStart hook in .claude/settings.json, kept
# here for runs outside a Claude session (open_pr.py and finish_pr.py import this file)
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")
ROOT = Path(__file__).resolve().parents[3]
REPO = "joshschaerer/project-mark-1"
PROJECT = "users/joshschaerer/projectsV2/1"  # the board "Project Mark 1" (issues.md)
MOVE_FROM = (None, "Backlog", "Ready", "Done")  # None: no status yet; Done: reopened
WORKFLOW = (ROOT / ".github/workflows/pr-checks.yml").read_text()


def workflow_list(key: str) -> list[str]:
    """Read a `key: |` block of single words from pr-checks.yml, as pre-push/check.py does."""
    match = re.search(rf"^\s*{key}: \|\n((?:\s+[a-z]+\n)+)", WORKFLOW, re.M)
    if not match:
        sys.exit(f"FAIL could not read `{key}` from pr-checks.yml")
    return match.group(1).split()


TYPES = workflow_list("types")


LESSONS_PREFIX = "chore/lessons-pr"  # + the merged PR's number: a lessons-learned PR (git.md "Ticketless PRs")


def lessons_pr(branch: str) -> int | None:
    """The merged PR whose lessons a `chore/lessons-pr<n>` branch applies; None for any other branch."""
    match = re.fullmatch(rf"{re.escape(LESSONS_PREFIX)}(\d+)", branch)
    return int(match.group(1)) if match else None


# GitHub's keywords that close an issue from a PR body
CLOSING = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"


def branch_pattern(number: int | None = None) -> str:
    """<type>/<number>-<topic>, with the types and topic form of pr-checks.yml. Without a number, any number is
    matched as group 1."""
    issue = r"(\d+)" if number is None else number
    return rf"(?:{'|'.join(TYPES)})/{issue}-[a-z0-9]+(?:-[a-z0-9]+)*"


def run(*cmd: str, check: bool = True, input: str | None = None) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, input=input)
    if check and proc.returncode != 0:
        sys.exit(f"FAIL {' '.join(cmd[:3])}: {(proc.stderr or proc.stdout).strip()}")
    return proc.stdout.strip()


def api(path: str, *args: str, check: bool = True):
    out = run("gh", "api", path, *args, check=check)
    return json.loads(out) if out else None


def uncommitted_changes() -> bool:
    return bool(run("git", "status", "--porcelain", "--untracked-files=no"))


def board_fields() -> list[dict]:
    """The board's single-select fields (Status, Priority, Size) with their options."""
    return [f for f in api(f"{PROJECT}/fields") if f["data_type"] == "single_select"]


def board_items(fields: list[dict], content_type: str = "Issue") -> dict[int, dict]:
    """Issue (or PullRequest) number to board item, with the values of the given fields by name."""
    ids = ",".join(str(f["id"]) for f in fields)
    items = {}
    for page in api(f"{PROJECT}/items?per_page=100&fields={ids}", "--paginate", "--slurp"):
        for entry in page:
            content = entry.get("content") or {}
            # the board is a user project: skip items of other repositories with the same number
            # (url: .../repos/<owner>/<repo>/{issues|pulls}/<n>)
            if entry.get("content_type") == content_type \
                    and content.get("url", "").rsplit("/", 2)[0].endswith(f"/repos/{REPO}"):
                values = {f["name"]: ((f.get("value") or {}).get("name") or {}).get("raw")
                          for f in entry.get("fields", [])}
                items[content["number"]] = {"id": entry["id"], "fields": values}
    return items


def field_change(fields: list[dict], name: str, value: str) -> dict:
    """One board field set to an option, as the items API takes it. Fails naming the valid fields or options."""
    field = next((f for f in fields if f["name"] == name), None)
    if field is None:
        sys.exit(f"FAIL field '{name}': not one of {', '.join(f['name'] for f in fields)}.")
    options = {o["name"]["raw"]: o["id"] for o in field["options"]}
    if value not in options:
        sys.exit(f"FAIL {name}={value}: not one of {', '.join(options)}.")
    return {"id": field["id"], "value": options[value]}


def fields_step(item_id: int, changes: list[dict]) -> tuple[list[str], str]:
    """The command and stdin that apply field changes to a board item in one request."""
    return (["gh", "api", "-X", "PATCH", f"{PROJECT}/items/{item_id}", "--input", "-"],
            json.dumps({"fields": changes}))


def status_step(fields: list[dict], item_id: int, name: str) -> tuple[list[str], str]:
    """The command and stdin that set a board item's Status to `name`."""
    return fields_step(item_id, [field_change(fields, "Status", name)])


def parent(number: int) -> dict | None:
    proc = subprocess.run(["gh", "api", f"repos/{REPO}/issues/{number}/parent"], capture_output=True, text=True)
    if proc.returncode != 0:
        if "(HTTP 404)" in proc.stderr:  # no parent: the top of the chain
            return None
        sys.exit(f"FAIL parent of #{number}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def parents(number: int) -> list[dict]:
    """Parent story, then epic (closest first)."""
    chain = []
    while (up := parent(number)) is not None:
        chain.append(up)
        number = up["number"]
    return chain


def merged_pr(branch: str) -> bool:
    return run("gh", "pr", "list", "-R", REPO, "--head", branch, "--state", "merged", "--json", "number",
               "-q", "length") not in ("", "0")


def count(range_: str) -> int:
    return int(run("git", "rev-list", "--count", range_))


def issue_branches(number: int) -> list[dict]:
    """Every local or origin branch <type>/<number>-<topic>, after a fetch.

    `merged` branches had their PR squash-merged: a reopened issue starts a new branch instead of resuming on them.
    `ahead`/`behind` compare a branch that is both local and on origin with origin.
    """
    run("git", "fetch", "--quiet", "--prune", "origin")
    refs = run("git", "branch", "--all", "--format=%(refname:short)").splitlines()
    pattern = re.compile(rf"(?:origin/)?({branch_pattern(number)})")
    names = sorted({m.group(1) for r in refs for m in [pattern.fullmatch(r)] if m})
    branches = []
    for name in names:
        local, remote = name in refs, f"origin/{name}" in refs
        both = local and remote
        branches.append({"name": name, "local": local, "remote": remote, "merged": merged_pr(name),
                         "ref": name if local else f"origin/{name}",
                         "ahead": count(f"origin/{name}..{name}") if both else 0,
                         "behind": count(f"{name}..origin/{name}") if both else 0})
    return branches


def open_issue(number: int) -> dict:
    issue = api(f"repos/{REPO}/issues/{number}")
    if "pull_request" in issue:
        sys.exit(f"FAIL #{number} is a pull request, not an issue.")
    return issue


def closing_prs(number: int) -> list[dict]:
    """PRs of this repo that close the issue (`Closes #n`, from its timeline). Merged ones mean earlier work on it;
    `Part of` and `Follow-up` mentions don't count."""
    closes = re.compile(rf"^\s*{CLOSING} #{number}\b", re.I | re.M)
    prs = {}
    for page in api(f"repos/{REPO}/issues/{number}/timeline?per_page=100", "--paginate", "--slurp"):
        for event in page:
            source = (event.get("source") or {}).get("issue") or {}
            if event.get("event") == "cross-referenced" and "pull_request" in source \
                    and source.get("repository", {}).get("full_name") == REPO \
                    and closes.search(source.get("body") or ""):
                merged = bool(source["pull_request"].get("merged_at"))
                prs[source["number"]] = {"number": source["number"], "title": source["title"],
                                         "state": "merged" if merged else source["state"]}
    return list(prs.values())


def pr_for(branch: str) -> dict | None:
    prs = json.loads(run("gh", "pr", "list", "-R", REPO, "--head", branch, "--state", "all", "--json",
                         "number,state,url,title,statusCheckRollup") or "[]")
    if not prs:
        return None
    pr = prs[0]
    owner, name = REPO.split("/")
    query = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n)"
             "{reviewThreads(first:100){nodes{isResolved}}}}}")
    threads = api("graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}", "-F", f"n={pr['number']}")
    nodes = threads["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
    pr["unresolved_threads"] = sum(1 for t in nodes if not t["isResolved"])
    pr["checks"] = {c.get("name") or c.get("context"): c.get("conclusion") or c.get("state")
                    for c in pr.pop("statusCheckRollup") or []}
    return pr


def info(number: int) -> None:
    issue = open_issue(number)
    items = board_items(board_fields())
    branches = issue_branches(number)
    for branch in branches:
        ref = branch.pop("ref")
        if not branch["merged"]:
            branch["commits_ahead_of_main"] = run("git", "log", "--oneline", f"origin/main..{ref}").splitlines()
            branch["pr"] = pr_for(branch["name"])
    out = {
        "number": number,
        "title": issue["title"],
        "state": issue["state"],
        "type": (issue.get("type") or {}).get("name"),
        "labels": [l["name"] for l in issue["labels"]],
        "milestone": (issue.get("milestone") or {}).get("title"),
        "board": items.get(number, {}).get("fields", {}),
        "parents": [{"number": p["number"], "title": p["title"], "state": p["state"],
                     "status": items.get(p["number"], {}).get("fields", {}).get("Status")} for p in parents(number)],
        "current_branch": run("git", "branch", "--show-current"),
        "uncommitted_changes": uncommitted_changes(),
        "branches": branches,
        "closing_prs": closing_prs(number),
        "body": issue.get("body") or "",
    }
    print(json.dumps(out, indent=2))


def start(number: int, branch: str, dry_run: bool) -> None:
    """Checks everything first, then switches the branch and sets the board, so a refusal changes nothing."""
    if not re.fullmatch(branch_pattern(number), branch):
        sys.exit(f"FAIL branch: '{branch}' is not <type>/{number}-<topic> with a type from pr-checks.yml "
                 f"({', '.join(TYPES)}).")
    if open_issue(number)["state"] != "open":
        sys.exit(f"FAIL #{number} is closed.")
    if run("git", "branch", "--show-current") != branch and uncommitted_changes():
        sys.exit("FAIL git: uncommitted changes to tracked files on another branch. Commit them first, or ask the "
                 "user what to do with them.")

    branches = issue_branches(number)
    unmerged = [b["name"] for b in branches if not b["merged"]]
    if unmerged and unmerged != [branch]:
        sys.exit(f"FAIL branch: #{number} has the unmerged branch(es) {', '.join(unmerged)}. Resume one; ask the "
                 f"user which if there are several.")
    target = next((b for b in branches if b["name"] == branch), None)
    if target["merged"] if target else merged_pr(branch):  # also when the merged branch was deleted
        sys.exit(f"FAIL branch: {branch} already has a merged PR. Pick another topic.")
    if target and target["ahead"] and target["behind"]:
        sys.exit(f"FAIL branch: {branch} and origin/{branch} have diverged. Ask the user how to reconcile them.")

    # (label, command, stdin); issue_branches() has fetched, so updates merge from origin without a second fetch
    steps: list[tuple[str, list[str], str | None]] = []
    if target:
        steps.append((f"check out {branch}", ["git", "switch", branch], None))
        if target["behind"]:
            steps.append((f"update {branch} from origin", ["git", "merge", "--ff-only", f"origin/{branch}"], None))
    else:
        # from the fetched origin/main: local main may be behind or carry stray commits
        steps.append((f"create {branch} from origin/main", ["git", "switch", "--no-track", "-c", branch, "origin/main"],
                      None))

    # issues.md Lifecycle 2: the issue and its open parents go In progress if they haven't started
    # or were reopened.
    # Later statuses stay: a resumed issue in review stays In review (Lifecycle 3).
    fields = board_fields()
    items = board_items(fields)
    for n in [number] + [p["number"] for p in parents(number) if p["state"] == "open"]:
        item = items.get(n)
        if item is None:
            print(f"warning: #{n} is not on the board")
            continue
        current = item["fields"].get("Status")
        if current in MOVE_FROM:
            steps.append((f"#{n}: {current} -> In progress", *status_step(fields, item["id"], "In progress")))

    for label, cmd, stdin in steps:
        if not dry_run:
            run(*cmd, input=stdin)
        print(f"{'would' if dry_run else 'ok  '} {label}")


def board(number: int, pairs: list[str], dry_run: bool) -> None:
    """Set single-select board fields of an issue or PR, e.g. Status=Ready Priority=P1 Size=S (issues.md "Fields").
    Checks every field and value first, so a typo changes nothing, then sets them in one request."""
    fields = board_fields()
    wanted = dict(pair.partition("=")[::2] for pair in pairs)
    changes = [field_change(fields, name, value) for name, value in wanted.items()]  # validates all first
    # issues and PRs share one number sequence; a new item shows up in the list a few seconds after creation
    for attempt in range(6):
        if attempt:
            time.sleep(5)
        item = board_items(fields).get(number) or board_items(fields, "PullRequest").get(number)
        if item is not None:
            break
    else:
        sys.exit(f"FAIL #{number} is not on the board after 25 s. Check that it was created with --project "
                 f"\"Project Mark 1\" (gh issue view {number} --json projectItems).")
    todo = [(name, value, change) for (name, value), change in zip(wanted.items(), changes)
            if item["fields"].get(name) != value]
    if todo and not dry_run:
        cmd, stdin = fields_step(item["id"], [change for _, _, change in todo])
        run(*cmd, input=stdin)
        # the board's "Item added to project" workflow may set its default Status after us (as in open_pr.py):
        # check, and set the fields again
        for _ in range(3):
            time.sleep(5)
            now = (board_items(fields).get(number) or board_items(fields, "PullRequest").get(number))["fields"]
            if all(now.get(name) == value for name, value, _ in todo):
                break
            run(*cmd, input=stdin)
            print(f"ok   #{number} set again (reset by a board workflow)")
        else:
            sys.exit(f"FAIL board: #{number} doesn't keep {', '.join(f'{n}={v}' for n, v, _ in todo)}. Check the "
                     f"board's workflows.")
    for name, value in wanted.items():
        current = item["fields"].get(name)
        if current == value:
            print(f"ok   #{number} {name} already {value}")
        else:
            print(f"{'would' if dry_run else 'ok  '} #{number} {name}: {current} -> {value}")


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    dry_run = "--dry-run" in sys.argv
    if len(args) >= 2 and args[1].lstrip("#").isdigit():
        number = int(args[1].lstrip("#"))
        if args[0] == "info" and len(args) == 2:
            info(number)
            return 0
        if args[0] == "start" and len(args) == 3:
            start(number, args[2], dry_run)
            return 0
        if args[0] == "board" and len(args) >= 3:
            board(number, args[2:], dry_run)
            return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
