---
name: ue-test
description: Run Project Mark 1's automation tests headless, filtered by test path, and report pass/fail per test with the failing assertions and file:line. Use after C++ changes that have tests, before committing, and when writing tests first.
---

# UE test

```
python3 .claude/skills/ue-test/test.py [filter ...] [--no-build] [--timeout 1800]
```
- Filters are test path prefixes (`Mark_1.Player.Dash`, anchored with `^`); several are combined. The default is
  `Mark_1`, the root of all project tests. Name tests `Mark_1.<Area>.<Subject>`: the engine uses `Project.*` for its
  own tests (maps, editor, functional tests), so that root would run them too.
- Builds first with `/ue-build` so the tests never run stale code; `--no-build` skips that.
- Runs `UnrealEditor-Cmd` headless (`-ExecCmds="Automation RunTests <filter>"`, `-NullRHI`). Startup takes 20 to 50 s.
  It works with the editor open or closed. With the editor open, the build step hot reloads it; pass on the
  printed restart hint after reflection or constructor changes.
- Prints `PASS` or `FAIL` per test, then each failing assertion as `file:line: message`, then a summary.
- Exit code: `0` all passed, `1` a test failed, crashed or hung, `2` nothing ran (no test matched, the build
  failed, or a timeout before any test started). UnrealEditor-Cmd itself exits 0 even when tests fail, so only this
  script's exit code counts.
- The HTML/JSON report is in `Saved/Automation/ue-test/report/`, the full log in `Saved/Automation/ue-test/ue-test.log`.

## Where failures point
macOS reports no file and line for automation events without debug symbol files. The script searches `Source/` for
the test path literal (`IMPLEMENT_SIMPLE_AUTOMATION_TEST`, or a CQTest `TEST_CLASS` plus `TEST_METHOD`), then for the
description quoted in the message (`TestEqual(TEXT("dash cooldown"), ...)`). So give every assertion a unique
description; without one, the location is the test itself.

## When it fails
1. Exit 2: read the printed reason. A "no automation tests matched" usually means a wrong prefix, or a test file
   that is not compiled into the module.
2. Exit 1: fix the code (or the test, if the test is wrong), then run the same filter again until it passes.
3. Before committing, run the whole `Mark_1` filter once.
