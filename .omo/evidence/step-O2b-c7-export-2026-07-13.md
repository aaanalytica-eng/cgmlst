# Wave O2b — C7 atomic export evidence

Date: 2026-07-13
Wave: O2b (C7: atomic export from committed state)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Created `cgmlst/export.py` for atomic export of results, matrix, and untyped
from committed SQLite state. All exports use temp + fsync + replace for crash
safety — never partial gzip append as commit.

### Code changes (cgmlst/export.py — new file)

1. **ExportSummary dataclass**: results_path, results_sha256, results_rows,
   matrix_path, matrix_sha256, untyped_path, untyped_pairs

2. **export_results()**: reads committed final_call rows from SQLite,
   serializes via versioned contract codec (write_result_row_impl), writes
   to temp file with fsync, atomically replaces. Supports v1 and v2 schemas.

3. **export_matrix()**: reads committed state, builds genome x locus matrix
   using only known/registered allele IDs, atomic temp + replace.

4. **export_untyped()**: reads committed state, writes genome/locus pairs
   with untypeable status (invalid/low_identity/paralog), sorted + de-duped.

5. **Atomic write helpers**:
   - `_atomic_write_tsv`: temp file via mkstemp, csv.writer, flush + fsync,
     return path (not yet renamed)
   - `_atomic_write_matrix`: same pattern for matrix
   - `_atomic_write_untyped`: same pattern for untyped pairs
   - `_replace`: atomically replaces target with temp (Path.replace)
   - `_sha256_file`: SHA-256 file hashing
   - All temp files are cleaned up on exception (unlink missing_ok)

6. **_load_final_calls()**: reads all committed final_call rows from SQLite
   as typed FinalCall objects, ordered by genome_id + locus

### Key design decisions

- Uses existing versioned contract codec (write_result_row_impl) for
  serialization — preserves first 21 columns + appends provenance
- Atomic writes via tempfile.mkstemp + fsync + Path.replace (cross-platform)
- No partial gzip append — crash leaves old files intact
- Matrix includes only typed alleles (known/registered) per plan
- Untyped pairs sorted + de-duplicated for deterministic output

### Test changes

- `tests/test_export_c7.py` (new): 4 tests
  - `test_export_results_writes_v2_columns`: v2 provenance columns present
  - `test_export_matrix_only_typed_alleles`: paralog -> empty matrix cell
  - `test_export_untyped_lists_untypeable_pairs`: untypeable pairs listed
  - `test_export_results_atomic_replace`: no temp files left behind

- `pyproject.toml`: added test_export_c7.py to per-file-ignores

## Verified commands

- `pytest tests/test_export_c7.py` -> 4 passed in 0.23s
- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **173 passed, 2 deselected in 7.67s** (was 169; +4 new C7 tests)
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst/export.py` -> OK

## Residual

- C7 checkbox not flipped per guardrails (require independent confirmed verdict)
- Export does not yet support .gz output (temp + fsync + replace for plain TSV only;
  gzip atomic write needs different approach — write to temp .gz then replace)
- Candidate audit/FASTA export from immutable ledgers not yet wired
- Manifest v2 cumulative export not yet implemented (uses existing stage_manifest)
