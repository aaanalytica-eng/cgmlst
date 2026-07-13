# Narrow C3/O1.3 BLASTN Legacy-Fallback Gate Review

recommendation: APPROVE

blockers: []

originalIntent:
  - Review only the completed narrow C3/O1.3 implementation slice.
  - Remove every BLASTN-stage legacy decision/mutation fallback after BLASTN candidate emission.
  - Permit result updates only from `resolve_candidates` / `FinalCall` output for BLASTN-emitted pairs.
  - When the resolver emits no update, preserve the existing result row and do not call `_type_one_hit`.
  - Preserve BLASTN candidate-ledger emission and existing tests.
  - Remove `_blastn_paralog_row` if it became dead, while leaving full C3/C4 and broader O1.1 work open.

desiredOutcome:
  - `stage_blastn_fallback` emits BLASTN candidates and their ledger, resolves those candidates, and applies only resolver-produced rows.
  - An empty resolver result causes an immediate zero return without rewriting results or untyped state and without invoking the legacy typer.
  - The narrow slice is independently reproducible without claiming pass2/pass3 centralization or full C3/O1.1 closure.

userOutcomeReview:
  verdict: PASS
  confidence: HIGH
  summary: The shipped narrow slice matches the requested behavior. The old post-resolver `_type_one_hit`, BLASTN-stage novel-registration, and paralog-row mutation paths are gone. Ledger emission remains before resolution. Resolver rows are the only rows placed in `updates`; when `updates` is empty the stage returns before reading or writing result rows. The focused regression covers resolver-emits and resolver-omits outcomes, and independent runtime QA reproduced update, no-update, ledger, and no-legacy-call behavior.
  scopeBoundary: This approval is only for the narrow BLASTN-stage fallback-removal slice. C3 and C4 remain unchecked, and broader O1.1 plus pass2/pass3 centralization remain open.

criteriaReview:
  - id: C3-SLICE-RESOLVER-ONLY
    result: PASS
    evidence: `cgmlst_run.py:2471-2497` resolves only `blastn_calls`, converts returned `FinalCall` values to rows, and builds `updates` only from those resolver-derived rows. The legacy per-hit decision loop and BLASTN-stage novel registration are deleted in the scoped diff.
  - id: C3-SLICE-NO-UPDATE-PRESERVES-ROW
    result: PASS
    evidence: `cgmlst_run.py:2499-2501` returns before `_read_result_dicts`, `_write_result_dicts`, or `_rebuild_untyped` when there are no resolver updates. `tests/test_blastn_stage_resolver_ignore_v2.py:133-278` covers both resolver output variants and asserts the original low-identity row when omitted. Independent manual QA compared `results.tsv` and `untyped.tsv` bytes before/after and found both unchanged.
  - id: C3-SLICE-NO-LEGACY-TYPER
    result: PASS
    evidence: AST inspection of `stage_blastn_fallback` reported `_type_one_hit_in_stage=False`; repository search finds `_type_one_hit` only at its definition and the unrelated legacy typing call at `cgmlst_run.py:4993`. The focused test and manual driver both instrumented `_type_one_hit` and observed zero calls.
  - id: C3-SLICE-LEDGER-PRESERVED
    result: PASS
    evidence: `cgmlst_run.py:2456-2468` still writes `blastn_candidates` before resolution. The independent driver observed exactly one gzip ledger with one `(g1, LOC1)` row in both resolver-emits and resolver-omits scenarios. Existing emit-all/paralog coverage remains in `tests/test_blastn_fallback.py:147-218`.
  - id: C3-SLICE-DEAD-HELPER
    result: PASS
    evidence: The diff deletes `_blastn_paralog_row`; AST/text inspection reported `_blastn_paralog_row_occurrences=0` across `cgmlst_run.py`, and repository search found no references.
  - id: C3-SLICE-SCOPE
    result: PASS
    evidence: `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md:120,128` still has C3 and C4 unchecked. No scoped plan file is modified. `.omo/evidence/task-C3-blastn-no-legacy-fallback-final-2026-07-13.txt` explicitly states that full C3, O1.1, and pass2/pass3 work remain open.

removeAiSlopsDirectPass:
  result: PASS_WITH_NOTES
  excessiveOrUselessTests: No new redundant test matrix or unrelated cases. One parameterized behavioral boundary covers the two meaningful resolver outcomes.
  deletionOnlyOrRemovalOnlyTests: Not present. The test asserts observable typed count and result-row content in addition to the explicitly required `_type_one_hit` non-call.
  tautologicalTests: None found in the scoped test diff; expected values are concrete and mutually distinguishing.
  implementationMirroringTests: The test mocks external stage seams, but its decisive assertions are observable output state. The `_type_one_hit` call-count assertion directly corresponds to a stated success criterion and is not the sole assertion.
  unnecessaryProductionExtractionParsingNormalization: None introduced. Production changes delete the legacy helper and decision/registration machinery, then build `updates` directly from resolver rows. No new helper, abstraction, parser, normalization layer, or dependency appears.
  deadCodeAndScopeDrift: The now-unused helper is removed; no orphaned `_blastn_paralog_row` reference remains. No unrelated production behavior or plan checkbox changed.
  maintenanceNotes:
    - `cgmlst_run.py` is a pre-existing oversized legacy module (5605 pure LOC), but this slice reduces it by 116 net production lines. This is not tied to a narrow-slice success criterion and is therefore not a blocker.
    - `tests/test_blastn_stage_resolver_ignore_v2.py` is 246 pure LOC, in the programming skill warning band. The added parameterization avoids duplicating the large fixture; this is a NOTE, not a failed criterion.

programmingDirectPass:
  result: PASS_WITH_NOTES
  findings:
    - The change uses the existing typed `CandidateCall` / `FinalCall` seam and introduces no untyped public API or exception/error-path change.
    - The change removes unused lookup/cache/registration work and its cleanup block instead of preserving speculative compatibility behavior.
    - Regression behavior is concrete and independently executable; Ruff, basedpyright, pytest, AST parsing, and Python compilation are clean.
    - The root module size remains pre-existing technical debt, while the scoped change materially decreases it.

codeReviewReportCoverage:
  result: PARTIAL_REPORT_COVERAGE_DIRECT_PASS_COMPLETE
  evidence: `.omo/evidence/todos-10-13-code-review.md:9-13,59,129` explicitly states that `omo:programming` and `omo:remove-ai-slops` were applied and discusses placeholder/implementation-mirroring tests. It predates this narrow diff and does not explicitly enumerate excessive/useless, deletion-only, tautological, and unnecessary-extraction/parsing/normalization coverage for the new parameterized test.
  disposition: This is an exact evidence gap, not a blocker. The final-gate reviewer directly inspected the scoped diff, production code, and tests against every required overfit/slop class, and that direct pass supports completion.

reproducedEvidence:
  - command: `.venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider --basetemp <temp> tests/test_blastn_stage_resolver_ignore_v2.py tests/test_blastn_fallback.py`
    result: PASS, 7 passed in 2.33s.
  - command: `.venv\\Scripts\\python.exe -m pytest -q -p no:cacheprovider --basetemp <temp> -m "not e2e and not benchmark and not tool_required"`
    result: PASS, 161 passed, 2 deselected in 5.28s.
  - command: `.venv\\Scripts\\ruff.exe check --no-cache cgmlst tests/test_blastn_stage_resolver_ignore_v2.py tests/test_blastn_fallback.py`
    result: PASS, all checks passed.
  - command: `.venv\\Scripts\\basedpyright.exe cgmlst`
    result: PASS, 0 errors, 0 warnings, 0 notes.
  - command: `.venv\\Scripts\\python.exe -m py_compile cgmlst_run.py blastn_fallback.py` with `PYTHONPYCACHEPREFIX` directed to a temporary directory.
    result: PASS, exit 0.
  - command: `git diff --check -- cgmlst_run.py tests/test_blastn_stage_resolver_ignore_v2.py`
    result: PASS; only Git's LF-to-CRLF working-copy warnings were emitted.
  - command: standalone import-level driver through `cgmlst_run.stage_blastn_fallback`.
    result: PASS; resolver update applied, empty resolver preserved results/untyped bytes, one BLASTN ledger row was emitted in both scenarios, and `_type_one_hit` calls were 0.
  - command: AST inspection of `stage_blastn_fallback` and text count for `_blastn_paralog_row`.
    result: PASS; `_type_one_hit_in_stage=False`, `_blastn_paralog_row_occurrences=0`.

checkedArtifactPaths:
  - `cgmlst_run.py`
  - `tests/test_blastn_stage_resolver_ignore_v2.py`
  - `tests/test_blastn_fallback.py`
  - `.omo/evidence/task-C3-blastn-no-legacy-fallback-final-2026-07-13.txt`
  - `.omo/evidence/task-C3-blastn-no-legacy-fallback-red-2026-07-13.txt`
  - `.omo/evidence/task-C3-blastn-no-legacy-fallback-regression-green-2026-07-13.txt`
  - `.omo/evidence/task-C3-blastn-targeted-pytest-2026-07-13.txt`
  - `.omo/evidence/task-C3-blastn-non-e2e-pytest-2026-07-13.txt`
  - `.omo/evidence/todos-10-13-code-review.md`
  - `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md`
  - `.omo/plans/ultimate-cgmlst-continuation-agent-handoff-2026-07-13.md`

exactEvidenceGaps:
  - `omo ulw-loop status --json` could not run through the generated Windows wrapper because that wrapper reports a command-syntax error. Direct invocation of the installed ulw-loop Node CLI returned `ULW_LOOP_PLAN_MISSING`; therefore this report uses the required fallback `.omo/evidence/<goal>-gate-review.md` path.
  - No slice-specific code-review report exists for this exact narrow diff. The older broad C3 review applies both required skills but cannot cover the newly changed test and does not explicitly enumerate every mandated overfit class.
  - No separate manual-QA matrix or raw manual-driver artifact was supplied. The final evidence text contains the claimed manual result; this reviewer independently reproduced and strengthened it with byte-preservation and ledger assertions.
  - No notepad path was provided or discoverable in the scoped evidence set.
  - These gaps are not tied to a stated narrow-slice success criterion, and direct source, test, static, and runtime evidence supports approval.

confidence: HIGH
