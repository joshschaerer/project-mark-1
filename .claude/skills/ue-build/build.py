#!/usr/bin/env python3
"""Build a Mark_1 target with UnrealBuildTool and print a short result.

Usage: python3 .claude/skills/ue-build/build.py [--target Mark_1Editor] [--config Development] [--clean]

The full UBT output goes to Saved/Logs/ue-build.log. Exit code 0 means the build succeeded.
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
LOG = ROOT / "Saved" / "Logs" / "ue-build.log"
MAX_ERRORS = 10
# A numbered module ("libUnrealEditor-Mark_1-0001.dylib") is only linked when UBT builds for a running editor.
HOT_RELOAD_MODULE = re.compile(r"libUnrealEditor-(?P<module>\w+)-\d{4}\.dylib")
# Executor summaries: "run N action(s)" (UBA) or "Building N actions with M processes" (others).
ACTIONS = re.compile(r"(?:run|Building) (\d+) action")

# Compiler and UnrealHeaderTool diagnostics: "file:12:5: error: ...", "file(12,5): error: ...",
# "file.h(32): Error: ..." (UHT).
DIAG = re.compile(r"^(?P<loc>/\S.*?(?::\d+(?::\d+)?|\(\d+(?:,\d+)?\))):\s*(?:fatal )?(?P<kind>error|warning):\s*(?P<msg>.*)$",
                  re.I)
# Linker: '  "Foo()", referenced from:' after "Undefined symbols for architecture arm64:", then "ld: ...".
UNDEFINED = re.compile(r'^\s*"(?P<sym>.+)", referenced from:')
LINKER = re.compile(r"^ld: (?!warning).*")
# UnrealBuildTool's own errors (missing modules, bad Build.cs, ...).
UBT_ERROR = re.compile(r"^(?:Error|ERROR): .*|.*BuildException.*")


def engine_dir() -> Path:
    if os.environ.get("UE_ENGINE_DIR"):
        return Path(os.environ["UE_ENGINE_DIR"]).expanduser()
    try:
        version = json.loads(UPROJECT.read_text())["EngineAssociation"]
    except (OSError, ValueError, KeyError):
        version = ""
    if not re.fullmatch(r"\d+\.\d+", version):
        sys.exit(f"FAIL engine: EngineAssociation '{version}' is not a launcher version. "
                 "Set UE_ENGINE_DIR to the engine's Engine folder.")
    return Path(f"/Users/Shared/Epic Games/UE_{version}/Engine")


def version_tuple(text: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", text))


def version_in_range(version: str, lo: str, hi: str) -> bool:
    """Compare on as many parts as each bound has, so a maximum of 27.9 includes 27.9.1."""
    v, low, high = version_tuple(version), version_tuple(lo), version_tuple(hi)
    return (v + (0,) * 3)[:len(low)] >= low and v[:len(high)] <= high


def check_xcode(engine: Path) -> str:
    """Return the Xcode version, or exit if it is missing or outside the engine's supported range."""
    try:
        out = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:
        sys.exit("FAIL Xcode: xcodebuild not found. Install Xcode and run `sudo xcode-select -s /Applications/Xcode.app`.")
    except subprocess.CalledProcessError as e:
        sys.exit(f"FAIL Xcode: {e.stderr.strip() or 'xcodebuild -version failed'} "
                 "(if xcode-select points to the Command Line Tools: `sudo xcode-select -s /Applications/Xcode.app`).")
    xcode = out.split("\n")[0].replace("Xcode ", "").strip()
    sdk_file = engine / "Config" / "Apple" / "Apple_SDK.json"
    try:
        sdk = json.loads(sdk_file.read_text())
        lo, hi = sdk["MinVersion"], sdk["MaxVersion"]
    except (OSError, ValueError, KeyError):
        return xcode
    if not version_in_range(xcode, lo, hi):
        sys.exit(f"FAIL Xcode {xcode}: this engine supports Xcode {lo} to {hi} ({sdk_file}).")
    return xcode


def running_editors() -> list[str]:
    """Command lines of running editors of any configuration (not UnrealEditor-Cmd commandlets)."""
    out = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if re.search(r"/UnrealEditor(-Mac-\w+)?\.app/Contents/MacOS/", l)]


def sync_manifest() -> str:
    """Point UnrealEditor.modules at each project module's newest build, if UBT left it on an older one.

    UBT only rewrites the manifest when it runs its WriteMetadata action, and a hot reload build sometimes links a new
    numbered module without it. The open editor loads the new module anyway, but anything started later from the
    manifest (UnrealEditor-Cmd for /ue-test) would load the old one. After a successful build the newest
    libUnrealEditor-<Module>[-NNNN].dylib is the last one UBT linked, so the manifest is pointed there.
    """
    manifest = ROOT / "Binaries" / "Mac" / "UnrealEditor.modules"
    if not manifest.exists():
        return ""
    try:
        data = json.loads(manifest.read_text())
    except (OSError, ValueError):
        return f"Warning: could not read {manifest.name}; /ue-test may load an old module."
    modules = data.setdefault("Modules", {})
    changed = {}
    for name in project_modules():
        own = re.compile(rf"libUnrealEditor-{re.escape(name)}(-\d{{4}})?\.dylib")
        builds = [p for p in manifest.parent.glob(f"libUnrealEditor-{name}*.dylib") if own.fullmatch(p.name)]
        if builds:
            newest = max(builds, key=lambda p: p.stat().st_mtime).name
            if modules.get(name) != newest:
                changed[name] = newest
    if not changed:
        return ""
    modules.update(changed)
    manifest.write_text(json.dumps(data, indent="\t"))
    return f"Updated {manifest.name} to {', '.join(changed.values())} (UBT left it on an older build)."


def project_modules() -> dict[str, Path]:
    """Module name to folder, for every Source/<Module>/<Module>.Build.cs."""
    return {d.name: d for d in (ROOT / "Source").iterdir() if (d / f"{d.name}.Build.cs").exists()}


def kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def on_timeout(proc: subprocess.Popen, timed_out: threading.Event) -> None:
    if proc.poll() is None:  # the build may have finished just before the timer fired
        timed_out.set()
        kill_group(proc)


def summarize(lines: list[str]) -> list[str]:
    errors, seen = [], set()
    for line in lines:
        text = line.strip()
        m = DIAG.match(text)
        u = UNDEFINED.match(line)
        if m and m.group("kind").lower() == "error":
            loc = m.group("loc").replace(str(ROOT) + "/", "")
            item = f"{loc}: {m.group('msg')}"
        elif u:
            item = f"linker: undefined symbol {u.group('sym')}"
        elif LINKER.match(text) or UBT_ERROR.match(text):
            item = text
        else:
            continue
        if item not in seen:
            seen.add(item)
            errors.append(item)
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", default="Mark_1Editor")
    ap.add_argument("--config", default="Development", choices=["Debug", "DebugGame", "Development", "Shipping", "Test"])
    ap.add_argument("--clean", action="store_true",
                    help="delete the target's intermediates and binaries first (no editor may be open)")
    ap.add_argument("--timeout", type=int, default=3600, help="stop the build after this many seconds (default 3600)")
    args = ap.parse_args()

    engine = engine_dir()
    build_sh = engine / "Build" / "BatchFiles" / "Mac" / "Build.sh"
    if not build_sh.exists():
        sys.exit(f"FAIL engine: {build_sh} not found. Set UE_ENGINE_DIR to the engine's Engine folder.")
    xcode = check_xcode(engine)
    editors = running_editors()
    # An editor opened from Finder may not have the project on its command line, so --clean refuses on any editor.
    if args.clean and editors:
        sys.exit("FAIL clean: an Unreal editor is open. A clean build deletes the modules it has loaded; close it first.")

    base = [str(build_sh), args.target, "Mac", args.config, f"-project={UPROJECT}", "-waitmutex"]
    print(f"Engine: {engine.parent.name}  Xcode: {xcode}  Target: {args.target} {args.config}")
    print(f"Editors open: {len(editors)}")

    LOG.parent.mkdir(parents=True, exist_ok=True)
    timed_out = threading.Event()
    with LOG.open("w") as log:
        steps = ([base[:1] + ["-Clean"] + base[1:]] if args.clean else []) + [base]
        deadline = time.monotonic() + args.timeout  # one budget for the clean and build steps together
        relinked = False
        while steps:
            cmd = steps.pop(0)
            lines: list[str] = []  # only the last step's output decides the result
            # Build.sh runs UBT as a child, so it gets its own process group and the whole group is killed.
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                                    encoding="utf-8", errors="replace", start_new_session=True)
            timer = threading.Timer(max(0.0, deadline - time.monotonic()), on_timeout, (proc, timed_out))
            timer.start()
            try:
                for line in proc.stdout:
                    log.write(line)
                    lines.append(line)
                code = proc.wait()
            except KeyboardInterrupt:
                kill_group(proc)
                raise
            finally:
                timer.cancel()
            if code != 0 or timed_out.is_set():
                break
            # UBT notices a deleted source file but does not relink, so the old module keeps e.g. a deleted test
            # alive. Touch each module's main file so the next build relinks.
            if (not steps and not relinked and any(re.search(r"\(source (file|directory) removed\)", l) for l in lines)
                    and not any(re.search(r"\] Link ", l) for l in lines)):
                relinked = True
                touched = [f for name, folder in project_modules().items()
                           for f in [next(folder.rglob(f"{name}.cpp"), None) or next(folder.rglob("*.cpp"), None)] if f]
                for f in touched:
                    f.touch()
                if touched:
                    print("A source file was removed; relinking.")
                    steps.append(base)
                else:
                    print("Warning: a source file was removed, but no .cpp was found to force a relink.")
            elif relinked and not steps and not any("] Link " in l for l in lines):
                print("Warning: the relink did not link; the module may still contain the removed file's code.")

    log_rel = LOG.relative_to(ROOT)
    if timed_out.is_set():
        print(f"FAIL build: stopped after {args.timeout}s. -waitmutex waits for any other UnrealBuildTool run "
              f"(the editor or another session). Log: {log_rel}")
        return 1

    result = next((l.strip() for l in reversed(lines) if l.startswith("Result:")), "")
    # Build.sh maps some UBT exit codes to 0, so only a "Result: Succeeded" line counts as a pass.
    succeeded = code == 0 and result.startswith("Result: Succeeded")
    if succeeded:
        # UBA prints "run N action(s)", the other executors "Building N actions with ..."; UBT prints
        # "Target is up to date" when there was nothing to do.
        built = not any("Target is up to date" in l for l in lines)
        m = next(filter(None, (ACTIONS.search(l) for l in lines)), None)
        n = m.group(1) if m else ""
        detail = f"{n} action{'' if n == '1' else 's'}" if n else "built"
        print(f"PASS build ({detail})" if built else "PASS build (up to date)")
        # Only the Development editor uses UnrealEditor.modules; other targets and configs have their own files.
        note = sync_manifest() if (args.target, args.config) == ("Mark_1Editor", "Development") else ""
        if note:
            print(note)
        if any("] Link " in l and HOT_RELOAD_MODULE.search(l) for l in lines):
            print("The editor hot reloads the new module (LogHotReload in its log). After changes to "
                  "UCLASS/USTRUCT/UPROPERTY/UFUNCTION declarations or constructors, restart the editor before "
                  "trusting the result.")
        print(f"Log: {log_rel}")
        return 0

    errors = summarize(lines)
    if errors:
        print(f"FAIL build (exit {code}). First errors:")
    else:
        print(f"FAIL build (exit {code}). No error lines recognized; last log lines:")
    for e in errors[:MAX_ERRORS] or [l.rstrip() for l in lines[-15:]]:
        print(f"  {e}")
    if len(errors) > MAX_ERRORS:
        print(f"  ... {len(errors) - MAX_ERRORS} more")
    print(f"Log: {log_rel}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
