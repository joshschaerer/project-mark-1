#!/usr/bin/env python3
"""Run Mark_1 automation tests headless and print pass/fail per test with the failing assertions.

Usage: python3 .claude/skills/ue-test/test.py [filter ...] [--no-build] [--timeout 1800]

Filters are test path prefixes, e.g. `Project.Player`; several are combined. The report and the full log go to
Saved/Automation/ue-test/. Exit code: 0 all passed, 1 a test failed, 2 nothing ran (no match, build or run error).
"""
import argparse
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


# Where one test ends: the next test (or CQTest class) definition.
TEST_DEF = re.compile(r"IMPLEMENT_\w*AUTOMATION_TEST|TEST_METHOD\(|TEST_CLASS\w*\(")
CLASS_DEF = re.compile(r"TEST_CLASS\w*\(")


def next_def(lines: list[str], start: int, pattern: re.Pattern) -> int:
    return next((i for i in range(start + 1, len(lines)) if pattern.search(lines[i])), len(lines))


def locate(path: str, message: str, index: list[tuple[Path, list[str]]]) -> str:
    """Best-effort file:line for a failure: the assertion if its description is found, else the test definition.

    macOS reports no file and line for automation events without debug symbol files, so the source is searched for
    the test path literal (IMPLEMENT_*_AUTOMATION_TEST, or the CQTest TEST_CLASS prefix plus TEST_METHOD name).
    """
    parts = path.split(".")
    method = re.compile(r"TEST_METHOD\(\s*" + re.escape(parts[-1]) + r"\s*\)")
    for cut in range(len(parts), 0, -1):
        literal = '"' + ".".join(parts[:cut]) + '"'
        fallback = ""
        for file, lines in index:
            start = next((i for i, l in enumerate(lines) if literal in l), None)
            if start is None:
                continue
            rel = file.relative_to(ROOT)
            if cut < len(parts):  # CQTest: the class path, with the method declared below it, in that class
                class_end = next_def(lines, start, CLASS_DEF)
                at = next((i for i in range(start, class_end) if method.search(lines[i])), None)
                if at is None:  # another class with the same path; keep looking
                    if cut > 1:  # a bare "Project" literal alone says nothing
                        fallback = fallback or f"{rel}:{start + 1}"
                    continue
                start = at
            elif cut == 1:
                continue
            for desc in re.findall(r"'([^']+)'", message):
                needle = f'"{desc}"'
                hit = next((i for i in range(start, next_def(lines, start, TEST_DEF)) if needle in lines[i]), None)
                if hit is not None:
                    return f"{rel}:{hit + 1}"
            return f"{rel}:{start + 1}"
        if fallback:
            return fallback
    return ""


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("filters", nargs="*", default=["Project"], help="test path prefixes (default: Project)")
    ap.add_argument("--no-build", action="store_true", help="skip /ue-build before testing")
    ap.add_argument("--timeout", type=int, default=1800, help="stop the run after this many seconds (default 1800)")
    args = ap.parse_args()

    if not args.no_build:
        build = subprocess.run([sys.executable, str(BUILD)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if build.returncode != 0:
            print(build.stdout.rstrip())
            print("FAIL tests: the build failed, nothing ran.")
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
                if "No automation tests matched" in line:
                    no_match = True
                    kill_group(proc)  # nothing will run; don't wait for the editor to quit
            proc.wait()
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
        print(f"FAIL tests: stopped after {args.timeout}s. Log: {log_rel}")
        return 2
    try:
        report = json.loads((report_dir / "index.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        print(f"FAIL tests: no report was written (the run crashed or never started tests). Log: {log_rel}")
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
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
