# P0 manifest fail-closed lint attribution evidence

Date: 2026-07-13
Scope: current uncommitted diff for `cgmlst_run.py` and `tests/test_manifest_fail_closed.py`.
Guard: `cgmlst_run.py` and `tests/test_manifest_fail_closed.py` were not edited by this evidence repair; no commit was created.

## Changed-line source

Command:

```powershell
git diff --unified=0 -- cgmlst_run.py tests/test_manifest_fail_closed.py
```

The new-file rows were parsed from the zero-context hunk headers using Python standard-library `re`:

```text
cgmlst_run.py: 3321-3393, 3460, 3463-3475, 3498, 3503, 3506-3516
tests/test_manifest_fail_closed.py: 20, 28-38, 86-94
```

Observed hunk headers:

```text
@@ -3320,0 +3321,73 @@
@@ -3386 +3458,0 @@
@@ -3387,0 +3460 @@
@@ -3389,0 +3463,13 @@
@@ -3411,0 +3498 @@
@@ -3415,0 +3503 @@
@@ -3418,14 +3506,11 @@
@@ -19,0 +20 @@
@@ -26,0 +28,11 @@
@@ -73,0 +86,9 @@
```

## Ruff attribution

Command:

```powershell
.\.venv\Scripts\python.exe -m ruff check --output-format json cgmlst_run.py tests/test_manifest_fail_closed.py
```

The JSON stdout was parsed with Python standard-library `json.loads`; each finding was compared by normalized filename and `location.row` to the changed rows above. No `System.IO.Path.GetRelativePath` was used.

Observed result:

```text
Ruff exit: 1
JSON parse: ok
Total findings: 541
Findings on changed lines: 0
Findings off changed lines: 541
```

Off-changed-line code histogram:

```text
cgmlst_run.py (523): ANN001 7, ANN201 4, ANN202 10, ANN204 3, ARG001 18,
B007 1, B008 1, B904 3, B905 1, BLE001 26, C401 2, C901 18, D101 6,
D102 1, D103 19, D105 2, D107 2, D205 16, D301 1, DTZ011 2, E402 33,
E501 52, E741 13, EM101 18, EM102 5, ERA001 2, F401 2, F841 6, FBT003 2,
G004 5, I001 2, N806 3, PERF401 3, PERF402 1, PGH003 11, PLC0415 27,
PLR0911 3, PLR0912 15, PLR0913 19, PLR0915 15, PLR1714 1, PLR2004 17,
PLW0602 1, PLW0603 7, PLW2901 6, PTH102 1, PTH106 2, PTH123 20, RET504 1,
RUF001 2, RUF005 2, RUF059 3, S110 16, S112 1, S311 1, S324 5, S603 2,
SIM105 13, SIM108 3, T201 8, TC003 1, TRY003 23, TRY300 2, TRY400 4, W293 1
tests/test_manifest_fail_closed.py (18): D100 1, D103 6, I001 1, PLR0913 1, S101 9
```

## Focused proof

Command and result:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_manifest_fail_closed.py
```

```text
......                                                                   [100%]
6 passed in 0.95s
exit 0
```

Command and result:

```powershell
.\.venv\Scripts\python.exe -m py_compile cgmlst_run.py
```

```text
exit 0
```

## Cleanup

The attribution parser was streamed through stdin and created no helper file. No source or test cleanup was needed; unrelated existing worktree changes were left untouched.

DoneClaim: P0 lint-evidence gap repaired with compatible changed-line Ruff attribution; zero Ruff findings land on changed rows, focused tests pass, and compilation passes.
