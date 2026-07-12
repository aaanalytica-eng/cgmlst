# C1 Code Review and Slop Check

Date: 2026-07-11

Scope reviewed:

- `cgmlst/alleles.py`
- `tests/test_alleles_guard_v2.py`
- `tests/test_resolver_v2.py`
- `tests/test_blastn_stage_resolver_ignore_v2.py`
- `tests/test_paralog_dedup.py`
- `pyproject.toml`
- `.omo/evidence/task-C1-ultimate-cgmlst-continuation-agent-spec.txt`

Verdict: local root fallback review only. This is not an independent `lazycodex-gate-reviewer` pass because the workspace is out of subagent credits.

## Findings

No blocking code finding in the current disk state.

The original gate blocker about `tests/test_paralog_dedup.py` is resolved on disk: the file now contains only the two legacy `_filter_paralogs` characterization tests and no resolver imports. Resolver coverage lives in `tests/test_resolver_v2.py` as focused public-surface tests for ranking, empty batches, QC exclusion, clustering, paralog status, multi-locus grouping and order determinism.

The placeholder allele ID risk is guarded fail-closed: `cgmlst/alleles.py` raises `PlaceholderAlleleIdError` from both `NovelAlleleStore.register(...)` and `get_global_allele_id(...)`. No production path now returns `placeholder_local_id` or a fabricated `global_<locus>_<sha-prefix>` value.

The BLASTN characterization intentionally documents current compatibility behavior: the stage still ignores resolver output and writes legacy decisions. This is a C1 baseline, not a scientific fix.

## Programming Rule Check

- No new broad exception swallowing observed in the reviewed files.
- No `Any`, `type: ignore`, or fake allele ID return was introduced in the reviewed code.
- New resolver tests use public `resolve_candidates`; private resolver helper imports were removed from the old mixed test.
- Pure LOC after the split is below the hard 250 LOC ceiling for reviewed files: `tests/test_paralog_dedup.py` 56, `tests/test_resolver_v2.py` 162, `cgmlst/alleles.py` 51.

## Slop / Overfit Check

- The stale mega-test was removed rather than kept behind additive v2 tests.
- Resolver tests assert observable `FinalCall` outcomes instead of private helper internals.
- The C1 BLASTN test is intentionally a characterization of current ignored resolver output; it does not assert that the future design is already implemented.
- `pyproject.toml` no longer uses a global `tests/**/*.py = ["ALL"]`; new C1 tests have narrow per-file ignores and are visible to Ruff.

## Verification

Passed:

- `uv run --frozen ruff check cgmlst tests` with `UV_CACHE_DIR=.uv_cache`: `All checks passed!`
- `uv run --frozen basedpyright cgmlst` with `UV_CACHE_DIR=.uv_cache`: `0 errors, 0 warnings, 0 notes`
- Placeholder guard smoke: `PASS placeholder_guard PlaceholderAlleleIdError imports=cgmlst_run,cgmlst.resolver,cgmlst.alleles`

Blocked in the current root sandbox:

- Focused and full pytest commands fail in pytest temp setup/cleanup with `PermissionError: [WinError 5] Access is denied` for `pytest-of-dmist` or workspace `--basetemp`. The failure occurs in pytest tmp path handling, not in C1 assertions. The earlier executor done-claim recorded `109 passed`; this fallback review cannot independently reproduce that because of sandbox temp permissions.

## Gate Status

C1 should remain unchecked until an independent gate reviewer can be rerun or the user explicitly accepts this root fallback evidence. The subagent pool currently reports: `Your workspace is out of credits`.
