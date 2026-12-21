#!/usr/bin/env python3
"""Build a Mark_1 target with UnrealBuildTool and print a short result.

Usage: python3 .claude/skills/ue-build/build.py [--target Mark_1Editor] [--config Development] [--clean]

The full UBT output goes to Saved/Logs/ue-build.log. Exit code 0 means the build succeeded.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
UPROJECT = ROOT / "Mark_1.uproject"
LOG = ROOT / "Saved" / "Logs" / "ue-build.log"
MAX_ERRORS = 10

# Compiler and UnrealHeaderTool diagnostics: "file:12:5: error: ...", "file(12,5): error: ...",
# "file.h(32): Error: ..." (UHT).
DIAG = re.compile(r"^(?P<loc>/\S.*?(?::\d+(?::\d+)?|\(\d+(?:,\d+)?\))):\s*(?:fatal )?(?P<kind>error|warning):\s*(?P<msg>.*)$",
                  re.I)
# Linker: '  "Foo()", referenced from:' after "Undefined symbols for architecture arm64:", then "ld: ...".
UNDEFINED = re.compile(r'^\s*"(?P<sym>.+)", referenced from:')
LINKER = re.compile(r"^ld: .*")
# UnrealBuildTool's own errors (missing modules, bad Build.cs, ...).
UBT_ERROR = re.compile(r"^(?:Error|ERROR): .*|.*BuildException.*")


def engine_dir() -> Path:
    if os.environ.get("UE_ENGINE_DIR"):
        return Path(os.environ["UE_ENGINE_DIR"]).expanduser()
    version = json.loads(UPROJECT.read_text())["EngineAssociation"]
    return Path(f"/Users/Shared/Epic Games/UE_{version}/Engine")


def version_tuple(text: str) -> tuple:
    return tuple(int(p) for p in re.findall(r"\d+", text)[:3])


def check_xcode(engine: Path) -> str:
    """Return the Xcode version, or exit if it is missing or outside the engine's supported range."""
    try:
        out = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True, check=True).stdout
    except (FileNotFoundError, subprocess.CalledProcessError):
        sys.exit("FAIL Xcode: xcodebuild not found. Install Xcode and run `sudo xcode-select -s /Applications/Xcode.app`.")
    xcode = out.split("\n")[0].replace("Xcode ", "").strip()
    sdk_file = engine / "Config" / "Apple" / "Apple_SDK.json"
    try:
        sdk = json.loads(sdk_file.read_text())
        lo, hi = sdk["MinVersion"], sdk["MaxVersion"]
    except (OSError, ValueError, KeyError):
        return xcode
    if not version_tuple(lo) <= version_tuple(xcode) <= version_tuple(hi):
        sys.exit(f"FAIL Xcode {xcode}: this engine supports Xcode {lo} to {hi} ({sdk_file}).")
    return xcode


def running_editors() -> list[str]:
    """Command lines of running editors (not UnrealEditor-Cmd commandlets)."""
    out = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if "/UnrealEditor.app/Contents/MacOS/UnrealEditor" in l]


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
    ap.add_argument("--clean", action="store_true", help="delete the target's intermediates first (editor must be closed)")
    args = ap.parse_args()

    engine = engine_dir()
    build_sh = engine / "Build" / "BatchFiles" / "Mac" / "Build.sh"
    if not build_sh.exists():
        sys.exit(f"FAIL engine: {build_sh} not found. Set UE_ENGINE_DIR to the engine's Engine folder.")
    xcode = check_xcode(engine)
    editors = running_editors()
    running = any(str(UPROJECT) in e for e in editors)
    # An editor opened from Finder may not have the project on its command line, so --clean refuses on any editor.
    if args.clean and editors:
        sys.exit("FAIL clean: an Unreal editor is open. A clean build deletes the modules it has loaded; close it first.")

    base = [str(build_sh), args.target, "Mac", args.config, f"-project={UPROJECT}", "-waitmutex"]
    print(f"Engine: {engine.parent.name}  Xcode: {xcode}  Target: {args.target} {args.config}")
    print("Mode: " + ("hot reload (editor open)" if running else "UnrealBuildTool (editor closed)"))

    LOG.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    with LOG.open("w") as log:
        steps = ([base[:1] + ["-Clean"] + base[1:]] if args.clean else []) + [base]
        for cmd in steps:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                                    encoding="utf-8", errors="replace")
            for line in proc.stdout:
                log.write(line)
                lines.append(line)
            code = proc.wait()
            if code != 0:
                break

    result = next((l.strip() for l in reversed(lines) if l.startswith("Result:")), "")
    # Build.sh maps some UBT exit codes to 0, so only a "Result: Succeeded" line counts as a pass.
    succeeded = code == 0 and result.startswith("Result: Succeeded")
    log_rel = LOG.relative_to(ROOT)
    if succeeded:
        # UBA prints "run N action(s)", the other executors "Building N actions with ..."; UBT prints
        # "Target is up to date" when there was nothing to do.
        built = not any("Target is up to date" in l for l in lines)
        m = next(filter(None, (re.search(r"\b(\d+) action", l) for l in lines)), None)
        print(f"PASS build ({(m.group(1) + ' actions') if m else 'built'})" if built else "PASS build (up to date)")
        if running and built:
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
