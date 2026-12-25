#!/usr/bin/env python3
"""Replay the required PR checks from .github/workflows/pr-checks.yml locally.

Usage: python3 .claude/skills/pre-push/check.py [--title TITLE] [--body-file FILE] [--ignore-pr]

If the current branch has an open PR, its title, body, labels, milestone and assignees are checked.
--title and --body-file override the PR's values (use them before the PR exists).
--ignore-pr skips the open PR's labels, milestone and assignees (open-pr sets them from the issues).
Exit code 0 when every check passes, 1 otherwise.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import venv
from pathlib import Path

CLANG_FORMAT_VERSION = "23.1.8"  # keep in sync with pr-checks.yml
CPP_EXTENSIONS = "h,hpp,cpp,inl"
MAX_FILE_BYTES = 5 * 1024 * 1024
GENERATED = re.compile(r"(^|/)(Binaries|Intermediate|Saved|DerivedDataCache)/")

# Apps started from the macOS GUI (the Unreal editor, and agents it launches) lack Homebrew on PATH.
os.environ["PATH"] = os.pathsep.join(["/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "")])


# From this file, not the cwd: open_pr.py imports this module, so importing it must not depend on or change the cwd.
ROOT = Path(__file__).resolve().parents[3]


def run(*cmd, check=True, input=None):
    return subprocess.run(cmd, capture_output=True, text=True, check=check, input=input, cwd=ROOT)


WORKFLOW = (ROOT / ".github/workflows/pr-checks.yml").read_text()


def workflow_list(key):
    """Read a `key: |` block of single words from the workflow (types, scopes)."""
    match = re.search(rf"^\s*{key}: \|\n((?:\s+[a-z]+\n)+)", WORKFLOW, re.M)
    if not match:
        sys.exit(f"Could not read `{key}` from pr-checks.yml")
    return match.group(1).split()


TYPES = workflow_list("types")
SCOPES = workflow_list("scopes")
BRANCH = re.compile(rf"({'|'.join(TYPES)})/(?:(\d+)-)?[a-z0-9]+(-[a-z0-9]+)*")
_workflow_files = re.search(r"^([ \t]*)WORKFLOW_FILES: \|\n((?:\1[ \t]+\S+\n)+)", WORKFLOW, re.M)
if not _workflow_files:
    sys.exit("Could not read `WORKFLOW_FILES` from pr-checks.yml")
WORKFLOW_FILES = _workflow_files.group(2).split()  # a ticketless PR may change only these (git.md)
SUBJECT = re.compile(re.search(r"^\s*subjectPattern: (.+)$", WORKFLOW, re.M).group(1).strip())


class Results:
    def __init__(self):
        self.rows = []

    def add(self, name, errors, note=""):
        self.rows.append((name, errors, note))

    def report(self):
        failed = False
        for name, errors, note in self.rows:
            status = "FAIL" if errors else "ok"
            failed |= bool(errors)
            print(f"{name:<14} {status:<5} {note}")
            for error in errors:
                print(f"{'':<20} - {error}")
        return 1 if failed else 0


def current_pr():
    """The open PR for this branch. `gh pr view` also returns merged or closed PRs, so check the state."""
    try:
        result = run("gh", "pr", "view", "--json", "number,state,title,body,labels,milestone,assignees", check=False)
    except FileNotFoundError:
        sys.exit("gh is not installed: brew install gh, then gh auth login.")
    if result.returncode != 0:
        if "no pull requests found" in result.stderr:
            return None
        sys.exit(f"gh pr view failed, so the PR can't be checked: {result.stderr.strip()}")
    pr = json.loads(result.stdout)
    return pr if pr["state"] == "OPEN" else None


def check_title(title):
    if title is None:
        return ["No PR yet: pass --title \"<planned title>\"."]
    # Like action-semantic-pull-request: optional `!` before the colon, several scopes separated by commas.
    match = re.fullmatch(rf"({'|'.join(TYPES)})(?:\(([^)]+)\))?!?: (.+)", title)
    if not match:
        return [f"Title must be `type(scope): summary` with a type from: {', '.join(TYPES)}."]
    errors = []
    for scope in match.group(2).split(",") if match.group(2) else []:
        if scope.strip() not in SCOPES:
            errors.append(f"Unknown scope `{scope.strip()}`; use one of: {', '.join(SCOPES)}.")
    if not SUBJECT.search(match.group(3)):
        errors.append(f"Summary \"{match.group(3)}\" must start lowercase and must not end with a period.")
    return errors


def section(body, heading):
    """The text of `## heading` up to the next heading, without comments; None if missing."""
    clean = re.sub(r"<!--[\s\S]*?-->", "", body)
    parts = re.split(rf"^## {heading}\s*$", clean, maxsplit=1, flags=re.M)
    return re.split(r"^## ", parts[1], flags=re.M)[0] if len(parts) == 2 else None


def is_workflow_file(path):
    return any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in WORKFLOW_FILES)


def outside_workflow_files(base):
    """The changed files (both names of a rename, as GitHub lists them) that a ticketless PR may not change."""
    files = run("git", "diff", "-z", "--name-only", "--no-renames", base, "HEAD").stdout.split("\0")
    return sorted({f for f in files if f and not is_workflow_file(f)})


def check_body(body, branch, base):
    errors = []
    testing = section(body, "Testing")
    if testing is None:
        errors.append("Missing a `## Testing` section.")
    elif not re.search(r"^\s*```|!\[[^\]]*\]\(|<img\s", testing, re.M):
        errors.append("Testing needs evidence: commands with their output in a ``` block, or screenshots.")
    refs = section(body, "References")
    if refs is None:
        errors.append("Missing a `## References` section.")
        return errors
    issue_refs = re.findall(r"^(?:Closes|Part of) #(\d+)\s*$", refs, re.M | re.I)
    ticketless = re.search(r"^none\s*$", refs, re.M | re.I)
    if not (issue_refs or ticketless or re.search(r"^Follow-up:? #\d+\s*$", refs, re.M | re.I)):
        errors.append("References must contain at least one `Closes #n`, `Part of #n` or `Follow-up: #n` line (or `none`).")
        return errors
    # Ticketless PRs: .claude/rules/git.md
    match = BRANCH.fullmatch(branch)
    issue = match and match.group(2)
    if issue and issue not in issue_refs:
        errors.append(f"Branch `{branch}` is for issue #{issue}: References need `Closes #{issue}` or `Part of #{issue}`.")
    if match and not issue and not ticketless:
        errors.append(f"Branch `{branch}` has no issue number, so the PR is ticketless: References need `none`.")
    if ticketless and issue_refs:
        errors.append("`none` in References goes only with `Follow-up: #n` lines, not with `Closes` or `Part of`.")
    if ticketless and (outside := outside_workflow_files(base)):
        errors.append(f"A ticketless PR (References `none`) may change workflow files only, but this one changes: "
                      f"{', '.join(outside[:10])}{', …' if len(outside) > 10 else ''}. Open an issue for it "
                      f"(.claude/rules/git.md \"Ticketless PRs\").")
    return errors


def check_metadata(branch, pr, body, base):
    errors = []
    if not BRANCH.fullmatch(branch):
        errors.append(f"Branch `{branch}` must be named `<type>/<issue#>-<topic>` (issue number optional for ticketless PRs).")
    if body is None:
        errors.append("No PR yet: pass --body-file <file> to check the Testing and References sections.")
    else:
        errors += check_body(body, branch, base)
    if pr is None:
        return errors, "labels, milestone and assignee are checked once the PR exists"
    labels = [label["name"] for label in pr["labels"]]
    if not any(label.startswith("area:") for label in labels):
        errors.append("Missing an `area:*` label.")
    if not any(label.startswith("discipline:") for label in labels):
        errors.append("Missing a `discipline:*` label.")
    if not pr["milestone"]:
        errors.append("Missing a milestone.")
    if not pr["assignees"]:
        errors.append("Missing an assignee.")
    return errors, f"PR #{pr['number']}"


def check_hygiene():
    """Check the committed blobs at HEAD, as CI does with `lfs: false` (the working tree holds downloaded LFS files)."""
    errors = []
    entries = []
    for entry in run("git", "ls-tree", "-r", "-z", "-l", "HEAD").stdout.split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, kind, sha, size = meta.split()
        if kind == "blob":
            entries.append((path, sha, int(size)))

    generated = [path for path, _, _ in entries if GENERATED.search(path)]
    if generated:
        errors.append("Generated folders are tracked: " + ", ".join(generated[:5]))

    attrs = run("git", "check-attr", "-z", "--stdin", "filter", input="\0".join(p for p, _, _ in entries) + "\0").stdout.split("\0")
    lfs = {attrs[i] for i in range(0, len(attrs) - 2, 3) if attrs[i + 2] == "lfs"}

    # Read the first bytes of the blobs that need it: LFS-tracked ones and large ones.
    wanted = [(path, sha, size) for path, sha, size in entries if size and (path in lfs or size > MAX_FILE_BYTES)]
    heads = {}
    if wanted:
        batch = subprocess.run(["git", "cat-file", "--batch"], input="".join(f"{sha}\n" for _, sha, _ in wanted).encode(), capture_output=True, check=True, cwd=ROOT).stdout
        pos = 0
        for path, sha, size in wanted:
            header_end = batch.index(b"\n", pos)
            pos = header_end + 1
            heads[path] = batch[pos:pos + 40]
            pos += size + 1

    for path, _, size in wanted:
        is_pointer = heads[path].startswith(b"version https://git-lfs")
        if path in lfs and not is_pointer:
            errors.append(f"{path}: committed as a raw binary instead of through Git LFS.")
        elif size > MAX_FILE_BYTES and not is_pointer:
            errors.append(f"{path}: {size // 1048576} MB file outside LFS (limit 5 MB). Add its type to .gitattributes.")
    return errors, f"{len(lfs)} LFS-tracked files"


def clang_format_bin():
    """Use (and create on first run) a venv with the pinned clang-format, outside the repo."""
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "project-mark-1" / f"clang-format-{CLANG_FORMAT_VERSION}"
    bin_dir = cache / "bin"
    if not (bin_dir / "git-clang-format").exists():
        print(f"Installing clang-format {CLANG_FORMAT_VERSION} into {cache} ...", file=sys.stderr)
        venv.create(cache, with_pip=True)
        run(str(bin_dir / "pip"), "install", "--quiet", f"clang-format=={CLANG_FORMAT_VERSION}")
    return bin_dir


def check_format(base):
    bin_dir = clang_format_bin()
    result = run(str(bin_dir / "git-clang-format"), "--binary", str(bin_dir / "clang-format"), "--diff",
                 "--extensions", CPP_EXTENSIONS, base, "--", "Source", check=False)
    out = result.stdout + result.stderr
    if re.search(r"^diff --git", out, re.M):
        return [f"Changed C++ lines are not formatted. Run: {bin_dir / 'git-clang-format'} --binary {bin_dir / 'clang-format'} {base}\n{out}"], ""
    if result.returncode != 0 or not re.search(r"no modified files to format|clang-format did not modify any files", out):
        return [f"clang-format did not run cleanly (exit {result.returncode}): {out.strip()}"], ""
    return [], out.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--title", help="PR title (overrides the open PR's)")
    parser.add_argument("--body-file", type=Path, help="PR description file (overrides the open PR's)")
    parser.add_argument("--ignore-pr", action="store_true", help="check as if no PR were open")
    args = parser.parse_args()

    branch = run("git", "branch", "--show-current").stdout.strip()
    if branch in ("", "main"):
        sys.exit("Check out the feature branch first; never push to main.")
    if run("git", "status", "--porcelain", "--untracked-files=no").stdout.strip():
        sys.exit("Commit or stash your changes first: the checks run on what will be pushed.")

    pr = None if args.ignore_pr else current_pr()
    title = args.title if args.title is not None else (pr["title"] if pr else None)
    body = args.body_file.read_text() if args.body_file else (pr["body"] if pr else None)

    run("git", "fetch", "--quiet", "origin", "main")
    base = run("git", "merge-base", "origin/main", "HEAD").stdout.strip()

    results = Results()
    results.add("PR title", check_title(title), title or "")
    results.add("PR metadata", *check_metadata(branch, pr, body, base))
    results.add("Repo hygiene", *check_hygiene())
    results.add("C++ format", *check_format(base))
    status = results.report()
    print(f"{'code-review':<14} {'-':<5} not replayed: run the review loop in SKILL.md")
    return status


if __name__ == "__main__":
    sys.exit(main())
