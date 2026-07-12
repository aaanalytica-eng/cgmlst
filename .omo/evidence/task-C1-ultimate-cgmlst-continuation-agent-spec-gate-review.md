# C1 Gate Review

recommendation: REJECT

## originalIntent

Independently verify C1 for the continuation plan in `C:/Users/dmist/cgmlst_chatgpt`. C1 is a recovery-baseline task: it must inventory original Todos 10-20, keep all original and C1 checkboxes open, add characterization/guard tests, narrow Ruff ignores for new v2 tests, and avoid scientific behavior changes except fail-closed placeholder allele guard and characterization tests.

## desiredOutcome

The shipped artifact should support an `AdversarialVerify` `confirmed` verdict only if:
- Machine-readable status covers original Todos 10-20 and correctly reports 10-12 partial, 13 skeleton, 14-20 not-started.
- `.omo/plans/ultimate-cgmlst-reliability.md` original Todos 10-20 and `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md` C1 remain unchecked.
- `global_<locus>_<sha-prefix>` and `placeholder_local_id` cannot be returned by production allele paths.
- BLASTN stage characterization proves resolver output is ignored by compatibility behavior without claiming it is fixed.
- New C1 v2 tests are linted, not hidden by a broad `tests/**/*.py = ["ALL"]` ignore.
- The mixed resolver test is actually split into focused tests, without leaving unresolved overfit/slop.
- Required review artifacts support the same `remove-ai-slops` and `programming` perspectives.

## userOutcomeReview

Core C1 safety assertions are mostly satisfied: evidence is machine-readable, checkboxes are still open, placeholder allele APIs now raise, the BLASTN test characterizes ignored resolver output, and local gates pass.

The user-visible outcome is still not confirmable because C1 explicitly required splitting the mixed resolver test, but the old mixed mega-test remains in `tests/test_paralog_dedup.py`. This is an unresolved slop/overfit blocker under `remove-ai-slops` and `programming`: one test imports private resolver internals, combines many unrelated When/Then clauses, simulates implementation internals, and keeps placeholder-era comments/assertions. A C1-specific code review/manual QA/notepad artifact with explicit slop and programming coverage is also absent.

## checkedArtifactPaths

- `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md`
- `.omo/plans/ultimate-cgmlst-reliability.md`
- `.omo/evidence/task-C1-ultimate-cgmlst-continuation-agent-spec.txt`
- `.omo/evidence/todos-10-13-code-review.md`
- `cgmlst/alleles.py`
- `cgmlst/resolver.py`
- `cgmlst_run.py`
- `tests/test_alleles_guard_v2.py`
- `tests/test_resolver_v2.py`
- `tests/test_blastn_stage_resolver_ignore_v2.py`
- `tests/test_paralog_dedup.py`
- `pyproject.toml`

## blockers

1. C1 split requirement is incomplete.
   - Requirement: `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md:105` says to "Split the mixed resolver test into focused ranking, clustering, status and integration tests."
   - Focused tests were added in `tests/test_resolver_v2.py:103-155`.
   - But the old mixed resolver mega-test remains in `tests/test_paralog_dedup.py:70-305`, including private imports at `tests/test_paralog_dedup.py:91`, many unrelated assertions inside `test_resolver_stub_import_and_basic_call_structure` at `tests/test_paralog_dedup.py:158-305`, implementation-mirroring filters/ranking at `tests/test_paralog_dedup.py:182-207` and `tests/test_paralog_dedup.py:248-270`, and placeholder-era comments at `tests/test_paralog_dedup.py:175-185`.
   - Direct slop pass result: unresolved overfit/false-confidence test remains. This violates the C1 split/anti-slop intent even though the new focused tests pass.

2. Required C1 review artifact coverage is missing.
   - Gate requirement: before approval, direct and report-backed `remove-ai-slops` and `programming` checks must exist; absent/missing/unsupported report coverage rejects.
   - Search evidence: `rg -n "task-C1|C1.*review|review.*C1|manual QA matrix|notepad|gate-review" .omo/evidence .omo/start-work .omo/plans` found only C1 plan/evidence references and unrelated prior gate-review artifacts, not a C1-specific code review report, manual QA matrix, or notepad path.
   - Existing `.omo/evidence/todos-10-13-code-review.md:12-13` actually flags `tests/test_paralog_dedup.py:152-298` as smoke/placeholder/mega-test slop. C1 did not remove that blocker.

## positiveEvidence

- Machine-readable C1 status exists in `.omo/evidence/task-C1-ultimate-cgmlst-continuation-agent-spec.txt:24-90`, with Todos 10-12 partial, 13 skeleton, and 14-20 not-started.
- Checkboxes remain open:
  - `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md:104`
  - `.omo/plans/ultimate-cgmlst-reliability.md:185-278`
- Placeholder allele guard is fail-closed:
  - `cgmlst/alleles.py:53-71` raises `PlaceholderAlleleIdError` from `NovelAlleleStore.register` and `get_global_allele_id`.
  - `rg -n "placeholder_local_id|global_\\{|global_|get_global_allele_id|NovelAlleleStore|PlaceholderAlleleIdError" .` found no remaining `placeholder_local_id` or `global_<locus>_<sha-prefix>` return path in `cgmlst/alleles.py`.
- BLASTN characterization is scoped accurately:
  - Production compatibility path calls and ignores resolver at `cgmlst_run.py:2342-2346`, then continues legacy write-back at `cgmlst_run.py:2363-2428`.
  - `tests/test_blastn_stage_resolver_ignore_v2.py:133-242` asserts the result row contains `legacy_7` and not `resolver_only_99`.
- New C1 tests are not hidden by broad test ignore:
  - `pyproject.toml:84-86` gives narrow ignores for the three new v2 tests.
  - No `tests/**/*.py = ["ALL"]` entry remains; legacy tests still have explicit per-file `["ALL"]` ignores at `pyproject.toml:87-119`.

## commandsRun

- `git status --short --branch` -> exit 1, `fatal: not a git repository (or any of the parent directories): .git`.
- `$env:PYTHONPATH='.'; python -m pytest -q tests/test_alleles_guard_v2.py tests/test_resolver_v2.py tests/test_blastn_stage_resolver_ignore_v2.py --tb=short` -> exit 0, `8 passed in 0.99s`.
- `$env:PYTHONPATH='.'; python -m pytest -q` -> exit 0, `109 passed in 3.20s`.
- `uv run --frozen ruff check cgmlst tests` -> exit 0, `All checks passed!`.
- `uv run --frozen basedpyright cgmlst` -> exit 0, `0 errors, 0 warnings, 0 notes`.

## evidenceGaps

- No C1-specific code review report with explicit `remove-ai-slops` overfit/slop criterion coverage and `programming` perspective coverage.
- No separate C1 manual QA matrix artifact.
- No C1 notepad path was supplied or found.
- No Git diff is available because the workspace is not a Git repository; review is based on current files, plan/evidence, searches, and executed commands.

## requiredFixes

- Remove or refactor the stale mixed resolver mega-test in `tests/test_paralog_dedup.py:70-305` so C1's split is real, not additive-only. Keep the two legacy `_filter_paralogs` tests if still relevant, but move resolver behavior to focused tests that assert observable contracts and avoid private implementation imports.
- Produce a C1-specific code review artifact that explicitly applies `remove-ai-slops` and `programming` criteria, including overfit/slop coverage for production code, tests, and config.
- Provide or record the C1 manual QA matrix and notepad path, or explicitly document why each is unavailable and what artifact replaces it.

