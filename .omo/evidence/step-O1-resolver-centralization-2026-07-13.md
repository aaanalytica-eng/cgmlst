# Wave O1 — Resolver centralization (C4) evidence

Date: 2026-07-13
Wave: O1 (resolver centralization / C4)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Made `resolve_candidates` the sole scientific decision-maker for pass1 typing,
removing the legacy dual-decision-path hazard.

### Code changes (cgmlst_run.py)

1. **Removed `_`-prefix indirection**: `resolve_candidates` imported directly
   (was `resolve_candidates as _resolve_candidates` with TODO comment).
   BLASTN stage call site updated from `_resolve_candidates` to `resolve_candidates`.

2. **New resolver-driven pass1 typing path** (`_resolve_pass1_to_rows`):
   - Produces pass1 candidates via `produce_pass1_candidates` (existing engine adapter)
   - Enriches candidates with alignment-based QC (`_enrich_pass1_candidate_qc`):
     extracts oriented sequence from staged pseudogenome, runs `align_global` +
     `evaluate_target_qc`, separates finder threshold from acceptance threshold
   - Loads canonical + overlay FASTA for resolver exact allele lookup
   - Writes authoritative pass1 candidate ledger (replaces shadow ledger)
   - Calls `resolve_candidates` as sole decision-maker
   - Converts `FinalCall` → result row via `_final_call_to_result_row`

3. **`stage_type` modified**:
   - Replaced legacy `_type_chunk` + ProcessPoolExecutor worker path with
     `_resolve_pass1_to_rows` call
   - Removed legacy `_filter_paralogs` call (resolver already detects paralog
     via IoU clustering: multiple accepted clusters → FinalStatus.PARALOG)
   - Removed shadow `_emit_pass1_candidate_ledger` call (now authoritative in
     `_resolve_pass1_to_rows`)
   - Novel registration + back-fill + results.tsv writing + untyped logic preserved

4. **New helper functions**:
   - `_extract_candidate_sequence`: oriented sequence from staged pseudogenome
   - `_enrich_pass1_candidate_qc`: alignment-based QC enrichment with
     low_identity/QC_FAILED rejection paths
   - `_final_status_to_legacy`: FinalStatus enum → legacy AlleleStatus string
   - `_final_call_to_result_row`: FinalCall → RESULTS_HEADER-ordered row

5. **New imports**: `replace` (dataclasses), `load_canonical_fasta` (alleles),
   `align_global` (alignment), `evaluate_target_qc` (qc),
   `FailureReason`, `FinalCall`, `FinalStatus`, `QcResult` (models)

### Test changes

- `tests/test_blastn_stage_resolver_ignore_v2.py`: updated `_resolve_candidates`
  → `resolve_candidates` references (2 monkeypatch sites)
- `tests/test_c4_pass1_candidate_ledger_stage_v2.py`: renamed test from
  "shadow" to "authoritative" pass1 candidate ledger; updated docstring/comments

## Verified commands

- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **167 passed, 2 deselected in 5.23s**
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst_run.py blastn_fallback.py` -> OK (exit 0)

## Key design decisions

- The resolver groups by `(schema_fingerprint, input_sha256, genome, locus)` and
  produces exactly one `FinalCall` per group — no legacy paralog filter needed.
- QC enrichment separates finder threshold (70%) from acceptance threshold (90%):
  low-identity candidates are rejected before QC computation.
- The authoritative pass1 candidate ledger replaces the shadow ledger: it now
  contains enriched candidates with real QC values (not `QcResult.empty()`).
- Novel candidates (FinalStatus.MISSING + qc.overall) are extracted for
  sequential registration by the existing novel-registration logic.

## Residual

- O1 is the core slice; O1b (C2 close) and O1c (C3 close) remain open.
- The legacy `_type_one_hit` / `_type_chunk` / `_filter_paralogs` functions are
  retained in the module but no longer called from the production pass1 path.
  They are still referenced by `test_seqsphere_length_qc.py` (unit test for QC
  logic) and `test_paralog_dedup.py` (unit test for filter logic).
- Workers/parallelism is not yet wired into the resolver path (single-process);
  future C6 pipeline will handle parallel candidate production + central resolution.
