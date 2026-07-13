# P0 Manifest Fail-Closed Gate Review

recommendation: REJECT

## originalIntent

Ship a narrow P0 `stage_manifest` guard that treats resource identity and final-validation evidence as publication preconditions, emits their metadata, preserves `off` behavior, and propagates manifest write failures.

## desiredOutcome

No run manifest is published when the resource manifest is missing/malformed, resource identity is incomplete or conflicts with the requested schema, the final-validation mode is invalid, or `sample`/`all` lacks a regular nonempty hashable report. A valid manifest contains schema identity and validation metadata, while write errors remain visible to callers.

## recommendation

REJECT. The implementation accepts a missing `resource_manifest.json`, emits a run manifest without `schema_identity`, and therefore violates criterion A1.

## blockers

- violatedCriterion: A1 — malformed/missing `resource_manifest` fails closed; identity contains nonempty `schema_code`, `schema_name`, and `schema_fingerprint`.
  evidencePointer: `cgmlst_run.py:3322-3349`, especially `return None` at line 3349; optional checks at `cgmlst_run.py:3461` and `cgmlst_run.py:3500`; independent API-driver output `MISSING_RESOURCE_ERROR=NONE` and `MISSING_RESOURCE_OUTPUT_EXISTS=True` from this gate run.
  observation: Absence is modeled as `None`, and `stage_manifest` conditionally skips both schema matching and identity emission instead of rejecting publication.

## userOutcomeReview

The patch does satisfy the independently exercised missing-report and valid-report paths: a missing report raised `CgmlstError` before output, while a valid report produced metadata whose SHA-256 matched an independently calculated digest and included all three nonempty identity fields. The targeted tests and compile check pass. However, the user's central fail-closed outcome is not met because a missing resource manifest still produces output. Approval is therefore not possible.

## criterionReview

- A1: FAIL — missing resource manifest is accepted. Malformed JSON and missing/blank identity fields are rejected by inspection and targeted coverage, but absence is not.
- A2: PASS by direct code inspection — when identity exists, `schema` must equal the resource code or name.
- A3: PASS by direct code inspection — only `off`, `sample`, and `all` are accepted.
- A4: PASS for the exercised missing-report path and by ordering inspection — validation is computed before `manifest_out.parent.mkdir`/write; report metadata requires an existing file, positive size, and SHA-256. `Path.is_file()` enforces regular-file semantics.
- A5: PASS for the valid API-driver path — emitted validation mode/report metadata and schema identity were observed.
- A6: PARTIAL — `off` remains writable, but the observed no-resource `off` success is incompatible with A1.
- A7: PASS by inspection — the broad catch-and-warn around manifest writing was removed, so mkdir/open/JSON errors propagate.

## independentEvidence

- `\.\.venv\Scripts\python.exe -m pytest -q tests/test_manifest_fail_closed.py`: PASS, `5 passed in 0.88s`.
- `\.\.venv\Scripts\python.exe -m py_compile cgmlst_run.py`: PASS, exit 0 with no output.
- Temporary direct-API driver: missing report raised and left no output; valid report wrote output with independently calculated SHA-256 match and schema identity; missing resource wrote output without error; `TEMP_CLEANED=True`.
- Ruff: current root file reported 521 findings; HEAD-through-stdin reported 519. Changed-line inspection found a newly added `E402` at `cgmlst_run.py:53`; moving `json` to module scope removed one prior `PLC0415`. Two `RUF001` findings at unchanged lines 5617/5627 account for an encoding-sensitive discrepancy in the stdin baseline. The unchanged targeted test file has 16 findings. Ruff debt is a NOTE, not an acceptance blocker.

## slopAndProgrammingPass

- Direct overfit/slop review found no deletion-only or requested-removal-only tests and no tautological assertions; tests exercise `stage_manifest` outputs/errors.
- Coverage is too narrow for A1: no test asserts rejection and no output when `resource_manifest.json` is absent. Several helper calls intentionally omit it, which masks the required fail-closed contract.
- No tests directly cover invalid validation mode, empty/non-file report, matching schema name, `off` metadata with valid identity, or write-error propagation. These are evidence gaps, not additional blockers because inspection did not prove those criteria fail.
- `_discover_resource_schema` and `_validation_metadata` are single-caller raw-dict helpers and add maintenance/type burden under the programming lens. This is a NOTE only; it does not violate a stated acceptance criterion.
- `cgmlst_run.py` remains an oversized legacy root module with substantial Ruff debt. Scope constraints prohibit treating that pre-existing architecture debt as a blocker.

## checkedArtifactPaths

- `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py`
- `C:\Users\dmist\cgmlst_chatgpt\tests\test_manifest_fail_closed.py`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-2026-07-13.txt`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-gate-review-2026-07-13.md`
- ULW status command returned `ULW_LOOP_PLAN_MISSING`, so the required fallback evidence directory was used.

## exactEvidenceGaps

- No patch-specific code-review report was supplied or found.
- No separate patch-specific manual-QA matrix was supplied; the executor evidence text contains prior manual-QA prose, which was independently reproduced here.
- No notepad path was supplied.
- Targeted tests omit the missing-resource fail-closed case and the other acceptance edge cases listed in the slop pass.

This review does not claim broader C4/O1 completion.
