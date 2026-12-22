#!/usr/bin/env python3
"""Run Mark_1 automation tests headless and print pass/fail per test with the failing assertions.

Usage: python3 .claude/skills/ue-test/test.py [filter ...] [--no-build] [--timeout 1800]

Filters are test path prefixes, e.g. `Mark_1.Player`; several are combined. The report and the full log go to
Saved/Automation/ue-test/. Exit code: 0 all passed, 1 a test failed, 2 nothing ran (no match, build or run error).
"""
import argparse
import itertools
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
UPROJECT = ROOT / "Mark_1.uproject"
OUT = ROOT / "Saved" / "Automation" / "ue-test"
BUILD = ROOT / ".claude" / "skills" / "ue-build" / "build.py"
MANIFEST = ROOT / "Binaries" / "Mac" / "UnrealEditor.modules"
MAX_EVENTS = 5  # per failing test


def fail_setup(msg: str) -> None:
    """Exit 2 (nothing ran), never 1, which means a test failed."""
    print(msg)
    sys.exit(2)


def engine_dir() -> Path:
    if os.environ.get("UE_ENGINE_DIR"):
        return Path(os.environ["UE_ENGINE_DIR"]).expanduser()
    try:
        version = json.loads(UPROJECT.read_text())["EngineAssociation"]
    except (OSError, ValueError, KeyError):
        version = ""
    if not re.fullmatch(r"\d+\.\d+", version):
        fail_setup(f"FAIL engine: EngineAssociation '{version}' is not a launcher version. "
                 "Set UE_ENGINE_DIR to the engine's Engine folder.")
    return Path(f"/Users/Shared/Epic Games/UE_{version}/Engine")


def stale_module() -> str:
    """Name a newer project module than the one the manifest loads, or return ''.

    A build for an open editor links numbered modules (hot reload). A headless run loads whatever the manifest names,
    so a stale manifest would test old code.
    """
    try:
        loaded = json.loads(MANIFEST.read_text())["Modules"]
    except (OSError, ValueError, KeyError):
        return ""
    for name, dylib in loaded.items():
        own = re.compile(rf"libUnrealEditor-{re.escape(name)}(-\d{{4}})?\.dylib")  # not Mark_1Tests for Mark_1
        builds = sorted((p for p in MANIFEST.parent.glob(f"libUnrealEditor-{name}*.dylib") if own.fullmatch(p.name)),
                        key=lambda p: p.stat().st_mtime)
        if builds and builds[-1].name != dylib:
            return f"{MANIFEST.name} loads {dylib}, but {builds[-1].name} is newer"
    return ""


def source_index() -> list[tuple[Path, list[str]]]:
    files = [p for ext in ("cpp", "h") for p in (ROOT / "Source").rglob(f"*.{ext}")]
    return [(p, p.read_text(errors="replace").splitlines()) for p in files]


IMPLEMENT = re.compile(r"IMPLEMENT_\w*AUTOMATION_TEST\(\s*(\w+)")
TEST_DEF = re.compile(r"IMPLEMENT_\w*AUTOMATION_TEST|::RunTest\b|TEST_METHOD\(|TEST_CLASS\w*\(")
CLASS_DEF = re.compile(r"TEST_CLASS\w*\(")


def next_def(lines: list[str], start: int, pattern: re.Pattern) -> int:
    """Index of the next line after start that matches pattern: where the current test or class ends."""
    return next((i for i in range(start + 1, len(lines)) if pattern.search(lines[i])), len(lines))


def assertion_line(lines: list[str], start: int, message: str) -> int:
    """The line in this test (start up to the next test) quoting a description from the message, else start."""
    end = next_def(lines, start, TEST_DEF)
    for desc in re.findall(r"'([^']+)'", message):
        hit = next((i for i in range(start, end) if f'"{desc}"' in lines[i]), None)
        if hit is not None:
            return hit
    return start


def locate(path: str, message: str, index: list[tuple[Path, list[str]]]) -> str:
    """Best-effort file:line for a failure: the assertion if its description is found, else the test itself.

    macOS reports no file and line for automation events without debug symbol files, so the source is searched:
    - IMPLEMENT_*_AUTOMATION_TEST(FClass, "<path>", ...): the FClass::RunTest body, or the macro line.
    - CQTest TEST_CLASS(Class, "<dir>") with TEST_METHOD(Method): the path is <dir>.<Class>.<Method>.
    """
    for file, lines in index:
        for i, line in enumerate(lines):
            m = IMPLEMENT.search(line)
            # The macro may be wrapped over a few lines, but must not reach into the next test's macro.
            window = [lines[i]] + list(itertools.takewhile(lambda l: not IMPLEMENT.search(l), lines[i + 1:i + 4]))
            if m and f'"{path}"' in " ".join(window):
                run_test = re.compile(r"\b" + re.escape(m.group(1)) + r"::RunTest\b")
                body = next((j for j, l in enumerate(lines) if run_test.search(l)), i)
                return f"{file.relative_to(ROOT)}:{assertion_line(lines, body, message) + 1}"
    parts = path.split(".")
    if len(parts) < 3:
        return ""
    folder, cls, method = ".".join(parts[:-2]), parts[-2], parts[-1]
    class_re = re.compile(r"TEST_CLASS\w*\(\s*" + re.escape(cls) + r'\s*,\s*"' + re.escape(folder) + '"')
    method_re = re.compile(r"TEST_METHOD\(\s*" + re.escape(method) + r"\s*\)")
    fallback = ""
    for file, lines in index:
        for i, line in enumerate(lines):
            if not class_re.search(line):
                continue
            at = next((j for j in range(i, next_def(lines, i, CLASS_DEF)) if method_re.search(lines[j])), None)
            if at is not None:
                return f"{file.relative_to(ROOT)}:{assertion_line(lines, at, message) + 1}"
            fallback = fallback or f"{file.relative_to(ROOT)}:{i + 1}"
    return fallback


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("filters", nargs="*", default=["Mark_1"], help="test path prefixes (default: Mark_1)")
    ap.add_argument("--no-build", action="store_true", help="skip /ue-build before testing")
    ap.add_argument("--timeout", type=int, default=1800, help="stop the run after this many seconds (default 1800)")
    args = ap.parse_args()

    if not args.no_build:
        build = subprocess.run([sys.executable, str(BUILD)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if build.returncode != 0:
            print(build.stdout.rstrip())
            print("FAIL tests: the build failed, nothing ran.")
            return 2
        for line in build.stdout.splitlines():
            if line.startswith(("Warning", "A source file", "Updated", "The editor hot reloads")):
                print(f"Build: {line}")
        if "relink did not link" in build.stdout or "no .cpp was found to force a relink" in build.stdout:
            print("FAIL tests: the module may still contain removed code, so nothing ran. Fix the build first.")
            return 2
    stale = stale_module()
    if stale:
        print(f"FAIL tests: {stale}. Run /ue-build, then test again.")
        return 2

    editor_cmd = engine_dir() / "Binaries" / "Mac" / "UnrealEditor-Cmd"
    if not editor_cmd.exists():
        fail_setup(f"FAIL engine: {editor_cmd} not found. Set UE_ENGINE_DIR to the engine's Engine folder.")
    report_dir = OUT / "report"
    log_file = OUT / "ue-test.log"
    if report_dir.exists():
        for f in report_dir.iterdir():
            if f.is_file():
                f.unlink()
    report_dir.mkdir(parents=True, exist_ok=True)

    # RunTests matches anywhere in the path by default; "^" anchors a filter to the start.
    test_filter = "+".join(f if f.startswith(("^", "StartsWith:", "Group:")) else "^" + f for f in args.filters)
    cmd = [str(editor_cmd), str(UPROJECT), f"-ExecCmds=Automation RunTests {test_filter}",
           "-TestExit=Automation Test Queue Empty", f"-ReportExportPath={report_dir}",
           "-unattended", "-nopause", "-nosplash", "-NullRHI", "-NoSound", "-stdout", "-FullStdOutLogOutput"]
    print(f"Running: {test_filter} (headless, about a minute to start)")
    started = time.monotonic()
    timed_out = threading.Event()
    no_match = False
    tests_started: list[str] = []
    completed: set[str] = set()
    progress = re.compile(r"Test (Started|Completed)\..*Path=\{(.+?)\}")
    with log_file.open("w") as log:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                                encoding="utf-8", errors="replace", start_new_session=True)

        def on_timeout() -> None:
            if proc.poll() is None:
                timed_out.set()
                kill_group(proc)

        timer = threading.Timer(args.timeout, on_timeout)
        timer.start()
        try:
            for line in proc.stdout:
                log.write(line)
                p = progress.search(line)
                if p:
                    (tests_started.append if p.group(1) == "Started" else completed.add)(p.group(2))
                if "No automation tests matched" in line:
                    no_match = True
                    kill_group(proc)  # nothing will run; don't wait for the editor to quit
            exit_code = proc.wait()
        except KeyboardInterrupt:
            kill_group(proc)
            raise
        finally:
            timer.cancel()

    log_rel = log_file.relative_to(ROOT)
    if no_match:
        print(f"FAIL tests: no automation tests matched '{test_filter}'. Log: {log_rel}")
        return 2
    if timed_out.is_set():
        hung = [t for t in tests_started if t not in completed]
        if hung:  # a test that never finished is a failing test, not a setup problem
            print(f"HUNG     {hung[-1]}\n\nFAIL tests: {hung[-1]} did not finish within {args.timeout}s. Log: {log_rel}")
            return 1
        if not tests_started:
            print(f"FAIL tests: stopped after {args.timeout}s before any test started. Log: {log_rel}")
            return 2
        # Every test finished and the editor hung on shutdown: read the results; the exit code check fails the run.
    try:
        report = json.loads((report_dir / "index.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        crashed = [t for t in tests_started if t not in completed]
        if crashed:  # the run died inside a test, so it is a test failure, not a setup problem
            print(f"CRASHED  {crashed[-1]}\n\nFAIL tests: the run crashed during {crashed[-1]} "
                  f"({len(completed)} tests finished before). See the end of the log: {log_rel}")
            return 1
        if tests_started:  # between tests or while writing the report
            print(f"FAIL tests: the run crashed after {tests_started[-1]} without writing a report "
                  f"(exit code {exit_code}). See the end of the log: {log_rel}")
            return 1
        print(f"FAIL tests: no report was written and no test started. Log: {log_rel}")
        return 2

    index = source_index()
    tests = sorted(report.get("tests", []), key=lambda t: t["fullTestPath"])
    # States: Success, Fail, InProcess (crashed mid-test), NotRun and Skipped (neither passed nor failed).
    failed = [t for t in tests if t["state"] in ("Fail", "InProcess")]
    skipped = [t for t in tests if t not in failed and t["state"] != "Success"]
    for t in tests:
        warn = f" ({t['warnings']} warnings)" if t.get("warnings") else ""
        label = {"Success": "PASS", "Fail": "FAIL", "InProcess": "CRASHED"}.get(t["state"], "SKIPPED")
        print(f"{label:8} {t['fullTestPath']}{warn}")
    for t in failed:
        print(f"\n{t['fullTestPath']}:")
        errors = [e for e in t.get("entries", []) if e["event"]["type"] == "Error"]
        for e in errors[:MAX_EVENTS]:
            msg = e["event"]["message"]
            where = (f"{e['filename']}:{e['lineNumber']}" if e.get("filename") not in (None, "", "Unknown")
                     else locate(t["fullTestPath"], msg, index))
            print(f"  {where + ': ' if where else ''}{msg}")
        if len(errors) > MAX_EVENTS:
            print(f"  ... {len(errors) - MAX_EVENTS} more")
        if not errors:
            print(f"  state {t['state']}, no error entries (see the log)")

    passed = len(tests) - len(failed) - len(skipped)
    skip_note = f", {len(skipped)} skipped" if skipped else ""
    print(f"\n{'PASS' if not failed and passed else 'FAIL'} tests: {passed} passed, {len(failed)} failed{skip_note} "
          f"({time.monotonic() - started:.0f}s). Report: {(report_dir / 'index.html').relative_to(ROOT)}  Log: {log_rel}")
    if not passed and not failed:
        return 2
    if exit_code != 0:  # UnrealEditor-Cmd exits 0 even when tests fail, so this is a crash or an error exit
        print(f"FAIL tests: UnrealEditor-Cmd exited with code {exit_code} after the tests (e.g. a crash on shutdown). "
              f"See the end of the log: {log_rel}")
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
