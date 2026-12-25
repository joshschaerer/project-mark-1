#!/usr/bin/env python3
"""Usage:
  python3 .claude/skills/finish-pr/finish_pr.py info [<pr>]
  python3 .claude/skills/finish-pr/finish_pr.py finish [<pr>] [--dry-run]

The PR defaults to the one of the current branch. After it merged, `finish` syncs main, deletes the PR's branch
(local, and on origin if GitHub kept it), moves the PR and its issues to Done, and closes each parent story and epic
whose sub-issues are all closed (issues.md Lifecycle 3 and 4).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # keep start-issue/ free of __pycache__
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "start-issue"))
import start_issue as gh  # noqa: E402  (GitHub, board and branch helpers)

DONE = "Done"
LESSONS_PREFIX = "chore/lessons-pr"  # git.md "Ticketless PRs"


def find_pr(number: int | None, current: str) -> dict:
    """The PR with its closing issues; without a number, the PR of the current branch."""
    if number is None:
        if not current:  # detached HEAD: `gh pr list --head ""` would list every PR
            sys.exit("FAIL pr: no branch checked out. Pass the PR number.")
        prs = json.loads(gh.run("gh", "pr", "list", "-R", gh.REPO, "--head", current, "--state", "all", "--json",
                                "number") or "[]")
        if not prs:
            sys.exit(f"FAIL pr: '{current}' has no PR. Pass the PR number.")
        number = prs[0]["number"]
    return json.loads(gh.run("gh", "pr", "view", str(number), "-R", gh.REPO, "--json",
                             "number,title,url,state,mergedAt,headRefName,headRefOid,closingIssuesReferences"))


def closed_issues(pr: dict) -> list[int]:
    return [i["number"] for i in pr["closingIssuesReferences"]
            if f"{i['repository']['owner']['login']}/{i['repository']['name']}".lower() == gh.REPO]


def sub_issues(number: int) -> list[dict]:
    pages = gh.api(f"repos/{gh.REPO}/issues/{number}/sub_issues?per_page=100", "--paginate", "--slurp")
    return [{"number": s["number"], "title": s["title"], "state": s["state"]} for page in pages for s in page]


def still_open(issues: list[int], wait: bool) -> list[int]:
    """The issues not closed yet. GitHub closes `Closes #n` issues shortly after the merge: wait for it when asked."""
    for attempt in range(6 if wait else 1):
        if attempt:
            time.sleep(5)
        issues = [n for n in issues if gh.open_issue(n)["state"] != "closed"]
        if not issues:
            break
    return issues


def parents_to_close(issues: list[int]) -> list[dict]:
    """The open parents (stories, epics) whose sub-issues are all closed, counting the issues and the parents closed
    by this run as closed. Repeats until nothing changes: an epic can close only after its last story did, and that
    story may come from another issue's chain."""
    ancestors = {up["number"]: up for n in issues for up in gh.parents(n) if up["state"] == "open"}
    subs = {n: sub_issues(n) for n in ancestors}
    result, closing = [], set(issues)
    while True:
        done = [up for n, up in ancestors.items() if n not in closing
                and all(s["state"] == "closed" or s["number"] in closing for s in subs[n])]
        if not done:
            return result
        result += done
        closing |= {up["number"] for up in done}


def merged(ref: str, pr: dict) -> bool:
    """Whether `ref` holds only commits the PR merged: its head, or an older one."""
    if gh.run("git", "rev-parse", ref) == pr["headRefOid"]:
        return True
    gh.run("git", "fetch", "--quiet", "origin", f"pull/{pr['number']}/head")  # GitHub keeps the PR head
    return subprocess.run(["git", "merge-base", "--is-ancestor", ref, "FETCH_HEAD"], cwd=gh.ROOT).returncode == 0


def pr_branch(pr: dict) -> dict:
    """The PR's branch, locally and on origin: whether it exists and holds only what the PR merged."""
    name = pr["headRefName"]
    gh.run("git", "fetch", "--quiet", "--prune", "origin")
    local = bool(gh.run("git", "branch", "--list", name))
    remote = bool(gh.run("git", "branch", "--remotes", "--list", f"origin/{name}"))
    return {"name": name, "local": local, "remote": remote,
            "only_merged_commits": all(merged(ref, pr) for ref, there in ((name, local), (f"origin/{name}", remote))
                                       if there)}


def status(items: dict, number: int) -> str | None:
    return items.get(number, {}).get("fields", {}).get("Status")


def review(pr: dict) -> dict:
    """What the PR's reviews and comments said, for the lessons learned."""
    owner, name = gh.REPO.split("/")
    query = ("query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){"
             "reviewThreads(first:100){nodes{isResolved path line comments(first:50){nodes{author{login} body}}}}"
             "comments(first:100){nodes{author{login} body}}"
             "commits(first:100){nodes{commit{messageHeadline}}}}}}")
    data = gh.api("graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}",
                  "-F", f"n={pr['number']}")["data"]["repository"]["pullRequest"]

    def comments(nodes: list[dict]) -> list[str]:
        return [f"{(c['author'] or {}).get('login')}: {c['body']}" for c in nodes]

    return {
        "threads": [{"path": t["path"], "line": t["line"], "resolved": t["isResolved"],
                     "comments": comments(t["comments"]["nodes"])} for t in data["reviewThreads"]["nodes"]],
        "comments": comments(data["comments"]["nodes"]),
        "commits": [c["commit"]["messageHeadline"] for c in data["commits"]["nodes"]],
    }


def info(number: int | None) -> None:
    current = gh.run("git", "branch", "--show-current")
    pr = find_pr(number, current)
    fields = gh.board_fields()
    items = gh.board_items(fields)
    issues = closed_issues(pr)
    chain = {}
    for n in issues:
        for up in gh.parents(n):
            if up["number"] not in chain:
                chain[up["number"]] = {"number": up["number"], "title": up["title"], "state": up["state"],
                                       "status": status(items, up["number"]), "sub_issues": sub_issues(up["number"])}
    out = {
        "pr": {"number": pr["number"], "title": pr["title"], "url": pr["url"], "state": pr["state"],
               "status": status(gh.board_items(fields, "PullRequest"), pr["number"])},
        "issues": [{"number": n, "state": gh.open_issue(n)["state"], "status": status(items, n)} for n in issues],
        "parents": list(chain.values()),
        "branch": pr_branch(pr),
        "current_branch": current,
        "uncommitted_changes": gh.uncommitted_changes(),
        "review": review(pr),
        # step 3: a lessons PR proposes no lessons of its own
        "lessons": {"skip": pr["headRefName"].startswith(LESSONS_PREFIX),
                    "branch": f"{LESSONS_PREFIX}{pr['number']}",
                    "comment_on": issues},
    }
    print(json.dumps(out, indent=2))


def finish(number: int | None, dry_run: bool) -> None:
    """Checks everything first, then cleans up git, closes the finished parents and sets the board."""
    current = gh.run("git", "branch", "--show-current")
    pr = find_pr(number, current)
    if pr["state"] != "MERGED":
        sys.exit(f"FAIL pr: #{pr['number']} is {pr['state'].lower()}, not merged.")
    branch = pr_branch(pr)
    switch = current == branch["name"]
    if switch and gh.uncommitted_changes():  # on another branch, main is updated without a checkout
        sys.exit(f"FAIL git: uncommitted changes to tracked files on {current}. Ask the user what to do with them.")
    if not branch["only_merged_commits"]:
        sys.exit(f"FAIL branch: {branch['name']} (local or on origin) has commits the PR didn't merge. Ask the user "
                 f"what to do with them.")
    if gh.run("git", "branch", "--list", "main") and gh.count("origin/main..main"):
        sys.exit("FAIL main: local main has commits that origin/main lacks. Ask the user what to do with them.")
    issues = closed_issues(pr)
    if open_ := [f"#{n}" for n in still_open(issues, wait=not dry_run)]:
        if not dry_run:
            sys.exit(f"FAIL issues: {', '.join(open_)} still open after the merge. Check the PR's References.")
        print(f"warning: {', '.join(open_)} still open")
    parents = parents_to_close(issues)

    # (label, command, stdin); pr_branch() has fetched, so main updates from origin/main without a second fetch
    steps: list[tuple[str, list[str], str | None]] = []
    if switch:
        steps.append(("switch to main", ["git", "switch", "main"], None))
    if switch or current == "main":
        steps.append(("update main from origin", ["git", "merge", "--ff-only", "origin/main"], None))
    else:  # work on another branch goes on: fast-forward main without checking it out
        steps.append(("update main from origin", ["git", "fetch", "--quiet", ".", "origin/main:main"], None))
    if branch["local"]:
        # squash merges leave the branch unmerged for git: -D, after checking its commits are in the PR
        steps.append((f"delete local branch {branch['name']}", ["git", "branch", "-D", branch["name"]], None))
    if branch["remote"]:
        steps.append((f"delete origin/{branch['name']}", ["git", "push", "origin", "--delete", branch["name"]], None))
    for p in parents:  # issues.md Lifecycle 4
        steps.append((f"close #{p['number']} ({p['title']}): all sub-issues closed",
                      ["gh", "issue", "close", str(p["number"]), "-R", gh.REPO, "--reason", "completed"], None))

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
            steps.append((f"{name}: {item['fields'].get('Status')} -> {DONE}",
                          *gh.status_step(fields, item["id"], DONE)))
    if not parents:
        print("ok   no parent to close")

    for label, cmd, stdin in steps:
        if not dry_run:
            gh.run(*cmd, input=stdin)
        print(f"{'would' if dry_run else 'ok  '} {label}")
    if missing and not dry_run:
        sys.exit(f"FAIL board: {', '.join(missing)} not on the board. Add them to \"Project Mark 1\" as {DONE}.")


def main() -> int:
    parser = argparse.ArgumentParser(usage=__doc__)
    parser.add_argument("command", choices=["info", "finish"])
    parser.add_argument("pr", nargs="?", type=lambda s: int(s.lstrip("#")))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.command == "info":
        info(args.pr)
    else:
        finish(args.pr, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
