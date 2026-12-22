---
name: ue-build
description: Build Project Mark 1's C++ (the Mark_1Editor target) on macOS and report success or the first compile errors. Use after every C++ change, before committing, and whenever you need to know whether the project compiles.
---

# UE build

```
python3 .claude/skills/ue-build/build.py [--target Mark_1Editor] [--config Development] [--clean]
```
- Builds with UnrealBuildTool (`Engine/Build/BatchFiles/Mac/Build.sh`), engine found from the `.uproject`'s
  `EngineAssociation` (`/Users/Shared/Epic Games/UE_<version>/Engine`; override with `UE_ENGINE_DIR`, which points to
  the `Engine` folder).
- Checks that the installed Xcode is in the range the engine supports (`Engine/Config/Apple/Apple_SDK.json`).
- Prints `PASS build` or `FAIL build` with the first 10 errors as `file:line:col: message`. Exit code 0 or 1.
- The full UBT output is in `Saved/Logs/ue-build.log`. Read it when the summary is not enough (linker errors,
  UnrealHeaderTool errors).

## Editor open or closed
Live Coding is Windows-only, so on macOS the Live Coding toolset never becomes ready. Use this script in both cases:
- **Editor closed:** a normal UBT build.
- **Editor open:** UBT detects the editor and builds in "hot reload from IDE" mode. It writes a numbered module
  (`libUnrealEditor-Mark_1-0001.dylib`) that the editor loads by itself; the script then prints the restart hint.
  Confirm with the `LogHotReload` lines in the editor log (`Engine.LogSubsystem` `GetLogEntries`, pattern `LogHotReload|HotReload took`).
  The numbered modules pile up in `Binaries/` (ignored) until the next editor start.
  UBT sometimes leaves `Binaries/Mac/UnrealEditor.modules` naming the previous module; the script then points it at
  the new one, so `/ue-test` (which loads modules from that file) tests the current code.
  Hot reload is fine for function bodies. After changes to reflected declarations (`UCLASS`, `USTRUCT`, `UPROPERTY`,
  `UFUNCTION`) or constructors, tell the user to restart the editor; never close it yourself.
- `--clean` deletes the target's intermediates and binaries first, and refuses to run while any Unreal editor is
  open.
- `--timeout` (default 3600 s) stops a build that hangs, e.g. waiting on another UnrealBuildTool run.

## When it fails
1. Fix the first error first; later ones are often follow-ons.
2. Rebuild until `PASS build`. The project must compile at every commit (git.md).

## Versions (verified)
| | Version |
|---|---|
| Unreal Engine | 5.9.0 (launcher build, CL 61469031) |
| Xcode | 26.0.1 (engine supports 15.2 to 27.9) |
| macOS SDK | 26.0, minimum target macOS 14 |
| macOS | 26.6, Apple silicon |
