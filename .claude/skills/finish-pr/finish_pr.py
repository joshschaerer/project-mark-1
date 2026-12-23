#!/usr/bin/env python3
"""Usage:
  python3 .claude/skills/finish-pr/finish_pr.py info [<pr>]
  python3 .claude/skills/finish-pr/finish_pr.py finish [<pr>] [--dry-run]

The PR defaults to the one of the current branch. After it merged, `finish` syncs main, deletes the PR's branch
(local, and on origin if GitHub kept it), moves the PR and its issues to Done, and closes each parent story and epic
whose sub-issues are all closed (issues.md Lifecycle 3 and 4).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # keep start-issue/ free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start-issue"))
import start_issue as gh  # noqa: E402  (GitHub, board and branch helpers)

DONE = "Done"


def find_pr(number: int | None) -> dict:
    """The PR with its closing issues; without a number, the PR of the current branch."""
    if number is None:
        branch = gh.run("git", "branch", "--show-current")
        prs = json.loads(gh.run("gh", "pr", "list", "-R", gh.REPO, "--head", branch, "--state", "all", "--json",
                                "number") or "[]")
        if not prs:
            sys.exit(f"FAIL pr: '{branch}' has no PR. Pass the PR number.")
        number = prs[0]["number"]
    return json.loads(gh.run("gh", "pr", "view", str(number), "-R", gh.REPO, "--json",
                             "number,title,url,state,mergedAt,headRefName,headRefOid,closingIssuesReferences"))


def closed_issues(pr: dict) -> list[int]:
    return [i["number"] for i in pr["closingIssuesReferences"]
            if f"{i['repository']['owner']['login']}/{i['repository']['name']}".lower() == gh.REPO]


def sub_issues(number: int) -> list[dict]:
    pages = gh.api(f"repos/{gh.REPO}/issues/{number}/sub_issues?per_page=100", "--paginate", "--slurp")
    return [{"number": s["number"], "title": s["title"], "state": s["state"]} for page in pages for s in page]


def issue_state(number: int, wait: bool) -> str:
    """GitHub closes `Closes #n` issues shortly after the merge: wait for it when asked."""
    for attempt in range(6 if wait else 1):
        state = gh.open_issue(number)["state"]
        if state == "closed" or not wait:
            return state
        time.sleep(5)
    return state


def parents_to_close(issues: list[int], closing: set[int]) -> list[dict]:
    """The parents (story, then epic) that are open and whose sub-issues are all closed, counting `closing` (the
    issues and parents this run closes) as closed. Each parent is checked once, closest first."""
    result, seen = [], set()
    for number in issues:
        for up in gh.parents(number):
            if up["number"] in seen:
                continue
            seen.add(up["number"])
            if up["state"] != "open":
                continue
            still_open = [s["number"] for s in sub_issues(up["number"])
                          if s["state"] == "open" and s["number"] not in closing]
            if still_open:
                break  # an open story keeps its epic open too
            result.append({"number": up["number"], "title": up["title"]})
            closing.add(up["number"])
    return result


def local_branch(pr: dict) -> dict:
    """The PR's local branch: whether it exists, is checked out, and holds only what the PR merged."""
    branch = pr["headRefName"]
    gh.run("git", "fetch", "--quiet", "--prune", "origin")
    if not gh.run("git", "branch", "--list", branch):
        return {"name": branch, "exists": False}
    head = gh.run("git", "rev-parse", branch)
    pushed = head == pr["headRefOid"]
    if not pushed:  # an older local head is fine; GitHub keeps the PR head as pull/<n>/head
        gh.run("git", "fetch", "--quiet", "origin", f"pull/{pr['number']}/head")
        pushed = subprocess.run(["git", "merge-base", "--is-ancestor", branch, "FETCH_HEAD"],
                                cwd=gh.ROOT).returncode == 0
    return {"name": branch, "exists": True, "current": gh.run("git", "branch", "--show-current") == branch,
            "only_merged_commits": pushed}


def review(pr: dict) -> dict:
    """What the PR's reviews and comments said, for the lessons learned."""
    owner, name = gh.REPO.split("/")
    query = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){"
             "reviewThreads(first:100){nodes{isResolved path line comments(first:50){nodes{author{login} body}}}}"
             "comments(first:100){nodes{author{login} body}}"
             "commits(first:100){nodes{commit{messageHeadline}}}}}}")
    data = gh.api("graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}",
                  "-F", f"n={pr['number']}")["data"]["repository"]["pullRequest"]
    return {
        "threads": [{"path": t["path"], "line": t["line"], "resolved": t["isResolved"],
                     "comments": [f"{(c['author'] or {}).get('login')}: {c['body']}" for c in t["comments"]["nodes"]]}
                    for t in data["reviewThreads"]["nodes"]],
        "comments": [f"{(c['author'] or {}).get('login')}: {c['body']}" for c in data["comments"]["nodes"]],
        "commits": [c["commit"]["messageHeadline"] for c in data["commits"]["nodes"]],
    }


def info(number: int | None) -> None:
    pr = find_pr(number)
    fields = gh.board_fields()
    items = gh.board_items(fields)
    pr_items = gh.board_items(fields, "PullRequest")
    issues = closed_issues(pr)
    chain = {}
    for n in issues:
        for up in gh.parents(n):
            chain.setdefault(up["number"], {"number": up["number"], "title": up["title"], "state": up["state"],
                                            "status": items.get(up["number"], {}).get("fields", {}).get("Status"),
                                            "sub_issues": sub_issues(up["number"])})
    out = {
        "pr": {"number": pr["number"], "title": pr["title"], "url": pr["url"], "state": pr["state"],
               "status": pr_items.get(pr["number"], {}).get("fields", {}).get("Status")},
        "issues": [{"number": n, "state": gh.open_issue(n)["state"],
                    "status": items.get(n, {}).get("fields", {}).get("Status")} for n in issues],
        "parents": list(chain.values()),
        "branch": local_branch(pr),
        "current_branch": gh.run("git", "branch", "--show-current"),
        "uncommitted_changes": gh.uncommitted_changes(),
        "review": review(pr),
    }
    print(json.dumps(out, indent=2))


def finish(number: int | None, dry_run: bool) -> None:
    """Checks everything first, then cleans up git, closes the finished parents and sets the board."""
    pr = find_pr(number)
    if pr["state"] != "MERGED":
        sys.exit(f"FAIL pr: #{pr['number']} is {pr['state'].lower()}, not merged.")
    branch = local_branch(pr)
    current = gh.run("git", "branch", "--show-current")
    switch = current == branch["name"]
    if switch and gh.uncommitted_changes():  # on another branch, main is updated without a checkout
        sys.exit(f"FAIL git: uncommitted changes to tracked files on {current}. Ask the user what to do with them.")
    if branch["exists"] and not branch["only_merged_commits"]:
        sys.exit(f"FAIL branch: {branch['name']} has commits the PR didn't merge. Ask the user what to do with them.")
    if gh.run("git", "branch", "--list", "main") and gh.count("origin/main..main"):
        sys.exit("FAIL main: local main has commits that origin/main lacks. Ask the user what to do with them.")
    issues = closed_issues(pr)
    still_open = [f"#{n}" for n in issues if issue_state(n, wait=not dry_run) != "closed"]
    if still_open and not dry_run:
        sys.exit(f"FAIL issues: {', '.join(still_open)} still open after the merge. Check the PR's References.")
    parents = parents_to_close(issues, set(issues))

    steps: list[tuple[str, list[str]]] = []
    if switch or current == "main":
        if switch:
            steps.append(("switch to main", ["git", "switch", "main"]))
        steps.append(("update main from origin", ["git", "merge", "--ff-only", "origin/main"]))
    else:  # work on another branch goes on: update main without checking it out (fast-forward only)
        steps.append(("update main from origin", ["git", "fetch", "--quiet", "origin", "main:main"]))
    if branch["exists"]:
        # squash merges leave the branch unmerged for git: -D, after checking its commits are in the PR
        steps.append((f"delete local branch {branch['name']}", ["git", "branch", "-D", branch["name"]]))
    if gh.run("git", "branch", "--remotes", "--list", f"origin/{branch['name']}"):
        steps.append((f"delete origin/{branch['name']}", ["git", "push", "origin", "--delete", branch["name"]]))
    for p in parents:  # issues.md Lifecycle 4
        steps.append((f"close #{p['number']} ({p['title']}): all sub-issues closed",
                      ["gh", "issue", "close", str(p["number"]), "-R", gh.REPO, "--reason", "completed"]))
    for label, cmd in steps:
        if not dry_run:
            gh.run(*cmd)
        print(f"{'would' if dry_run else 'ok  '} {label}")

    # board (issues.md Lifecycle 3): the PR, its issues and the closed parents go Done; the board's workflows
    # usually got there first
    fields = gh.board_fields()
    items = gh.board_items(fields)
    targets = [(f"PR #{pr['number']}", gh.board_items(fields, "PullRequest").get(pr["number"]))]
    targets += [(f"#{n}", items.get(n)) for n in issues + [p["number"] for p in parents]]
    missing = []
    for name, item in targets:
        if item is None:
            missing.append(name)
            print(f"warning: {name} is not on the board")
        elif item["fields"].get("Status") == DONE:
            print(f"ok   {name} already {DONE}")
        else:
            if not dry_run:
                cmd, stdin = gh.status_step(fields, item["id"], DONE)
                gh.run(*cmd, input=stdin)
            print(f"{'would' if dry_run else 'ok  '} {name}: {item['fields'].get('Status')} -> {DONE}")
    if not parents:
        print("ok   no parent to close")
    if missing and not dry_run:
        sys.exit(f"FAIL board: {', '.join(missing)} not on the board. Add them to \"Project Mark 1\" as {DONE}.")


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if args and args[0] in ("info", "finish") and len(args) <= 2:
        number = None
        if len(args) == 2:
            if not re.fullmatch(r"#?\d+", args[1]):
                sys.exit(__doc__)
            number = int(args[1].lstrip("#"))
        if args[0] == "info":
            info(number)
        else:
            finish(number, "--dry-run" in sys.argv)
        return 0
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
