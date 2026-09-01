# P9A-R7.1 Startup Runtime Report

Date: 2026-08-31
Scope: P0 startup environment regression only.

## Result

The current production package launches successfully after the isolation fix and a clean rebuild. The exact executable tested was:

`C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe`

The final matrix is at `C:\Users\12\Desktop\2ByteASR\tmp\p9a-r7.1-startup-final4\startup-matrix.json`.

| Case | Working directory / probe | Exit | Home UI | NumPy error | Probe error |
|---|---|---:|---|---|---|
| project-root | `C:\Users\12\Desktop\2ByteASR` | 0 | `INTERACTIVE` | no | no |
| dist-directory | `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR` | 0 | `INTERACTIVE` | no | no |
| desktop | `C:\Users\12\Desktop` | 0 | `INTERACTIVE` | no | no |
| arbitrary-cwd | isolated neutral cwd | 0 | `INTERACTIVE` | no | no |
| after-firered-gpu-probe | FireRed runtime probe, then relaunch | 0 | `INTERACTIVE` | no | no |
| after-qwen-gpu-probe | Qwen runtime probe, then relaunch | 0 | `INTERACTIVE` | no | no |
| relaunch-1 | project root | 0 | `INTERACTIVE` | no | no |
| relaunch-2 | project root | 0 | `INTERACTIVE` | no | no |

All eight cases reached the home UI, all exited with code `0`, and the matrix reports `any_numpy_startup_error=false`, `any_environment_startup_error=false`, and `any_probe_failed=false`.

## Root Cause

**FAILING INTERPRETER:** the frozen production EXE, not `.venv-main`.

**NUMPY RESOLVED PATH:** in the failing package, the top-level NumPy import was resolved from the frozen bundle while the required native extension was absent. The misleading NumPy source-tree message was raised while importing NumPy from `moss_firered_pipeline.py`.

**CWD AT FAILURE:** the failure was reproducible in the frozen production launch path and was independent of the caller cwd; the final matrix explicitly covers project root, the dist directory, Desktop, and an arbitrary neutral directory.

**PYTHONPATH:** empty in the isolated external probes and in the final packaged startup snapshot.

**PYTHONHOME:** empty in the isolated external probes and in the final packaged startup snapshot.

**SYS_PATH ROOT CAUSE:** the pre-fix production package was stale R6 output and did not contain `numpy\_core\_multiarray_umath.cp310-win_amd64.pyd`. The venv itself was healthy. This was a package/provenance problem, not a cwd shadowing problem.

## Isolation Fix

**R7 CHANGE THAT EXPOSED THE REGRESSION:** R7 introduced selected-runtime probing and real ASR imports. That exercised the frozen process's top-level NumPy import and exposed that the production `dist` output was stale and incomplete. The old launch path also allowed external runtime paths to be injected into the long-lived process, so that contamination path was removed as part of the repair.

**FIX:**

- Removed external-main-environment `site.addsitedir()` injection from `quick_start.py`.
- Added a pre-NumPy startup snapshot containing executable, prefixes, `sys.path` and hash, cwd, PATH, `PYTHONPATH`, `PYTHONHOME`, frozen/MEIPASS, and NumPy `find_spec()` origin.
- Moved Torch, FireRed, Qwen, and environment checks to child processes using the selected interpreter, `-I`, explicit project/install cwd, captured JSON stdout/stderr, and `sanitized_child_environment()`.
- Captured parent `sys.path` and cwd before and after each probe so a probe cannot silently mutate the GUI process.
- Rebuilt the actual production `dist\2ByteASR` package so the NumPy extension is embedded.

**PARENT SYS_PATH BEFORE/AFTER:**

`142d2558d6bc52b1d574736f0565213b3ec552427f3540bae673d2fe1bf07669` before and after the GPU, FireRed, and Qwen probes.

**PARENT CWD BEFORE/AFTER:**

`C:\Users\12\Desktop\2ByteASR` before and after the probes.

The direct FireRed and Qwen probe records are `after-firered-gpu-probe\firered-probe.json` and `after-qwen-gpu-probe\qwen-probe.json` under the final matrix directory. Both used `C:\Users\12\Desktop\2ByteASR\.venv-main\Scripts\python.exe`, reported CUDA-ready RTX 5070 Ti / Torch `2.11.0+cu128`, and left the parent hashes and cwd unchanged.

## Environment Evidence

`.venv-main` imports NumPy `2.2.6` from `C:\Users\12\Desktop\2ByteASR\.venv-main\lib\site-packages\numpy\__init__.py` from the project root, the dist directory, and a neutral `tmp` cwd. It imports Torch `2.11.0+cu128` with CUDA available.

`.venv-moss` remains independent: it resolves its own NumPy `2.5.2` and its `sys.path` contains no `.venv-main` entry.

The final package contains the required native extension:

`C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\numpy\_core\_multiarray_umath.cp310-win_amd64.pyd`

Production package metadata:

- Build: `P9A-R7 2026-08-31 09:08:08 UTC git a520201+`
- Source SHA256: `d57da396fa770c0e73f9155f2a1624e92d6c41752a1fe3a694df5eb130967080`
- EXE SHA256: `69B97B52FAAACA4E43A09FD3CDAD2338FD5FA63099C2753FA8DB2BC9A3D30031`
- NumPy extension SHA256: `483F5A560D2A12185DC9CF232C7C234DD68359BD6322282E501007964CD1CAB6`
- Build manifest: `C:\Users\12\Desktop\2ByteASR\build\2byteasr_build.json`

## Verification

- `py_compile` passed for the changed runtime and verification modules.
- Final packaged startup matrix: 8/8 passed.
- Direct FireRed and Qwen child-runtime probes: both passed.
- Focused environment/hardware/startup suite: relevant runtime checks passed. The broader run was `80 passed, 1 failed`; the one failure is the existing `test_staging_paths_are_role_specific_and_inside_root` repair-path expectation, where `role_paths()` resolves through the runtime registry instead of the test's monkeypatched project root. It is outside this startup regression and did not affect the packaged matrix.

**PRODUCTION EXE:** rebuilt and tested at the exact user production path above.

**LAUNCH 1:** project root, dist directory, Desktop, arbitrary cwd, and FireRed/Qwen probe-before cases all reached `INTERACTIVE` with no startup error.

**LAUNCH 2:** two explicit close/relaunch cases both reached `INTERACTIVE` with exit code `0` and no startup error.

**PACKAGED VERIFIED: YES**

**USER VERIFIED: NOT VERIFIED**

Automated evidence proves the rebuilt package and isolation behavior. A person still needs to operate the packaged GUI and confirm the normal model-configuration workflow and retained settings.
