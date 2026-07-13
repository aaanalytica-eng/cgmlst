# P0 Manifest Fail-Closed Final Gate Review

recommendation: REJECT

## originalIntent

Ship a narrow P0 `stage_manifest` guard that treats resource identity and final-validation evidence as publication preconditions, emits their metadata, preserves valid `off` behavior, and propagates manifest write failures. This review is limited to P0 and does not claim C4/O1 completion.

## desiredOutcome

No run manifest is published when the resource manifest is missing or malformed, when resource identity is incomplete or conflicts with the requested schema, or when `sample`/`all` validation lacks a valid final report. A valid run records schema identity and an independently reproducible SHA256 for the final report. All failure preconditions execute before output-directory creation or file opening, and write failures are not caught and downgraded to warnings.

## recommendation

REJECT (`AdversarialVerify` verdict `needs-fix`). The independently executed behavioral and compilation gates passed, including the formerly missing-resource case. However, the required independent changed-line Ruff determination failed inside the attribution script before findings could be mapped to changed lines, so the final gate cannot confirm that the patch introduces no changed-line lint error or accurately report any such error.

## blockers

- violatedCriterion: R5 - independently determine Ruff findings on lines changed by this patch and report any new changed-line error while excluding pre-existing root-module debt.
  evidencePointer: final-gate command output `ruff_changed_lines`: `Method invocation failed because [System.IO.Path] does not contain a method named 'GetRelativePath'`; the output subsequently reported `RUFF_TOTAL_FINDINGS=1` and `RUFF_CHANGED_LINE_FINDINGS=0`, which are invalid attribution results because processing aborted on the first finding.
  observation: The Ruff process itself exited 1, but the compatibility failure prevented reliable changed-line classification. This is a verification blocker, not proof that the P0 runtime behavior is defective.

## userOutcomeReview

From the user's perspective, the previously reported runtime gap appears fixed. A direct `stage_manifest` driver observed `CgmlstError` and no manifest for absent and malformed resource manifests, recorded all three schema identity values plus an independently calculated report SHA256 on the valid path, and observed `CgmlstError` and no manifest for a missing final report. For all three failing scenarios, even the nested publication directory remained absent, supporting the required precondition ordering. Cleanup was observed after `TemporaryDirectory` exit.

The current source also places `_discover_resource_schema`, schema conflict validation, and `_validation_metadata` before `manifest_out.parent.mkdir` and `open`. The old broad `except Exception` catch-and-warning block around writing has been removed. These observations support criteria A1-A7, but the final recommendation remains conservative because required Ruff attribution was not completed independently.

## criterionReview

- A1: PASS. Missing and malformed `resource_manifest.json` each raised `CgmlstError`; neither created a manifest or publication directory. Required identity fields are checked as nonempty strings by inspection.
- A2: PASS by inspection. `schema` must match `schema_code` or `schema_name` before publication.
- A3: PASS by inspection. Validation mode is limited to `off`, `sample`, or `all`.
- A4: PASS. Missing final report raised `CgmlstError`; no manifest or publication directory existed. Report checks precede all output publication operations.
- A5: PASS. The valid direct driver recorded `schema_code`, `schema_name`, `schema_fingerprint`, validation mode, and a SHA256 equal to an independently calculated digest.
- A6: PASS for the exercised valid paths in the focused suite and source ordering; this review makes no broader C4/O1 claim.
- A7: PASS by inspection. No broad catch-and-warn surrounds `mkdir`, `open`, or `json.dump`.
- R5: INCOMPLETE. Independent changed-line Ruff attribution failed before classification.

## independentEvidence

- `\.\.venv\Scripts\python.exe -m pytest -q tests/test_manifest_fail_closed.py`: PASS, `6 passed in 1.05s`.
- `\.\.venv\Scripts\python.exe -m py_compile cgmlst_run.py`: PASS, exit 0.
- Direct API scenario A, no resource manifest: `CgmlstError`; `A_MANIFEST_EXISTS=False`; publication parent absent.
- Direct API scenario B, malformed resource manifest: `CgmlstError`; `B_MANIFEST_EXISTS=False`; publication parent absent.
- Direct API scenario C, valid matching resource/report: all three schema identity values recorded; independent and recorded SHA256 both `3c900227cece9bce653597a56b903468baa4272d83fb6fef0619ecf9aa7fd8ec`.
- Direct API scenario D, missing final report: `CgmlstError`; `D_MANIFEST_EXISTS=False`; publication parent absent.
- Temporary driver cleanup: `CLEANUP_CONFIRMED=True`.
- `git diff --check -- cgmlst_run.py tests/test_manifest_fail_closed.py`: PASS, aside from non-blocking LF-to-CRLF working-copy warnings.
- ULW attempt lookup via the installed Node CLI: `ULW_LOOP_PLAN_MISSING`; no `currentAttemptDir`, so the required fallback `.omo/evidence/` path was used.

## slopAndProgrammingPass

- Direct overfit review: the added missing-resource test is behavioral, calls the production API, asserts the typed failure, and asserts absence of publication. It is not deletion-only, tautological, requested-text pinning, or implementation-mirroring.
- Existing tests also exercise observable manifest identity and report-digest output. No useless extraction or normalization was added solely for tests.
- The fixture's default valid resource manifest avoids accidentally making unrelated tests fail for the new prerequisite; explicit absence remains isolated to the regression case.
- `_discover_resource_schema` and `_validation_metadata` are single-caller raw-dict helpers in an oversized legacy root module. Under the programming lens this is maintenance debt, but it does not violate a stated P0 acceptance criterion and is therefore a NOTE, not a blocker.
- No broad catch-and-warn remains around publication. Boundary parse failures are converted to `CgmlstError` rather than silently ignored.
- The focused production and test changes add no deletion-only tests, mocks, sleeps, snapshots, speculative dependencies, or unrelated scope expansion.
- The supplied prior gate report explicitly included a `slopAndProgrammingPass` with overfit criteria. No separate patch-specific code-review report was supplied; direct final-gate review provides the relevant coverage but does not replace the missing report artifact.

## checkedArtifactPaths

- `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py`
- `C:\Users\dmist\cgmlst_chatgpt\tests\test_manifest_fail_closed.py`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-2026-07-13.txt`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-gate-review-2026-07-13.md`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-final-gate-review-2026-07-13.md`

## exactEvidenceGaps

- Required independent Ruff changed-line attribution did not complete because the PowerShell/.NET runtime lacks `System.IO.Path.GetRelativePath`; no trustworthy changed-line Ruff result was produced in this gate run.
- No separate patch-specific code-review report was supplied or found. The prior gate report contains direct slop/programming coverage, and this reviewer repeated that pass.
- No separate manual-QA matrix or notepad path was supplied. The requested matrix was nevertheless independently executed through a direct temporary API driver.

## residualRisks

- Runtime behavior is strongly supported, but changed-line lint status remains unknown until Ruff JSON is re-attributed with a PowerShell-compatible relative-path calculation or another deterministic diff-line mapper.
- Only the requested focused test module was run; no full-suite claim is made.
- This report covers P0 only and never claims C4/O1 completion.
