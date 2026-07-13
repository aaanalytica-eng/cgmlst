# P0 Manifest Fail-Closed Final Verdict

recommendation: REJECT

AdversarialVerify verdict: NEEDS_FIX

## originalIntent

Ship the narrow P0 `stage_manifest` fail-closed guard: require valid resource identity, require valid final-validation evidence for `sample`/`all`, record schema/report metadata, preserve valid `off` behavior, and propagate publication failures. This verdict is P0-only and does not claim C4/O1 completion.

## desiredOutcome

The focused behavioral contract passes, and Ruff has no finding attributed to a line changed by the current P0 patch. Pre-existing root-module lint debt outside changed lines is explicitly out of scope.

## recommendation

REJECT. Runtime behavior is confirmed, but the exact changed-line Ruff condition is not satisfied. Independent JSON attribution found five Ruff findings on changed rows, contradicting `.omo/evidence/task-P0-manifest-fail-closed-lint-2026-07-13.md`, which reports zero.

## blockers

- violatedCriterion: R5 / user gate condition — no changed-line Ruff finding exists.
  evidencePointer: independent command `\.venv/Scripts/python.exe -m ruff check --output-format json cgmlst_run.py tests/test_manifest_fail_closed.py`, mapped against `git diff --unified=0`; observed `RUFF_TOTAL=541`, `RUFF_CHANGED=5`, `RUFF_OFF_CHANGED=536`.
  observation: Changed-line findings are `cgmlst_run.py:3322 PLC0415`, `cgmlst_run.py:3460 PLC0415`, `cgmlst_run.py:3506 PTH123`, `tests/test_manifest_fail_closed.py:86 D103`, and `tests/test_manifest_fail_closed.py:92 S101`.

- violatedCriterion: R5 evidence accuracy — the lint attribution artifact must truthfully establish the changed-line result.
  evidencePointer: `.omo/evidence/task-P0-manifest-fail-closed-lint-2026-07-13.md` says `Findings on changed lines: 0`, while the independent mapper attributed the five findings above to the artifact's own listed changed rows.
  observation: The repaired lint evidence is materially incorrect and cannot support confirmation.

## userOutcomeReview

The P0 runtime outcome itself is reproduced successfully. The focused suite passed (`6 passed in 0.96s`). A direct temporary API driver observed `CgmlstError`, no manifest, and no publication directory for missing resource, malformed resource, and missing validation report cases. A valid matching resource/report case wrote a manifest with `schema_code=Ecoli`, `validation.mode=sample`, and a report SHA256 matching an independent digest. Source inspection confirms validation precedes `mkdir`/`open`, and the old broad catch-and-warning around manifest writing is removed.

The requested final confirmation nevertheless requires both the exact P0 behavior and zero changed-line Ruff findings. The latter is false, so the actionable verdict is `NEEDS_FIX`. The 536 off-changed-line findings are pre-existing/out-of-scope debt and are not blockers.

## criterionReview

- A1-A7: PASS based on current source, six focused tests, and direct runtime exercise.
- R5: FAIL. Five Ruff findings are on changed rows.

## slopAndProgrammingPass

- The missing-resource regression is behavioral and exercises the production API; it is not deletion-only, tautological, requested-text pinning, or implementation-mirroring.
- The suite contains no mocks, sleeps, snapshots, speculative dependency, or removal-only test.
- The fixture's default valid resource manifest isolates the new prerequisite without weakening the explicit missing-resource case.
- The production helpers add some type/maintenance burden in an oversized legacy module, but that does not violate a stated P0 criterion and remains a NOTE only.
- The prior gate reports explicitly contain direct overfit/slop and programming-perspective coverage; this verdict independently repeated that pass.

## checkedArtifactPaths

- `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py`
- `C:\Users\dmist\cgmlst_chatgpt\tests\test_manifest_fail_closed.py`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-2026-07-13.txt`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-gate-review-2026-07-13.md`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-final-gate-review-2026-07-13.md`
- `C:\Users\dmist\cgmlst_chatgpt\.omo\evidence\task-P0-manifest-fail-closed-lint-2026-07-13.md`

## exactEvidenceGaps

- No trustworthy zero-finding changed-line Ruff evidence exists; the current lint artifact is contradicted by independent Ruff JSON attribution.
- No separate notepad path or manual-QA matrix was supplied. This is not an additional blocker because the direct runtime matrix was independently reproduced.
- ULW status returned `ULW_LOOP_PLAN_MISSING`, so the requested fallback `.omo/evidence/` path is used.

## residualNotes

- No broad cleanup of the 536 off-changed-line Ruff findings is requested or required.
- No full-suite, C4, or O1 completion claim is made.
