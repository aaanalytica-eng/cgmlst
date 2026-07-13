# Wave O2c — C8 validation gate evidence

Date: 2026-07-13
Wave: O2c (C8: final validation gate that blocks publication)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Created `cgmlst/validation.py` — final validation gate that parses a
validation report and blocks publication when FAIL/ERROR/MISMATCH verdicts
are found. Supports modes: off, sample, all.

### Code changes (cgmlst/validation.py — new file)

1. **ValidationReport dataclass**: mode, report_path, report_sha256,
   total_rows, pass_count, fail_count, error_count, mismatches tuple

2. **ValidationError**: raised when validation blocks publication; stores
   reason and optional report

3. **validate_report()**: parses a validation report TSV (genome, locus,
   verdict columns), classifies verdicts:
   - PASS/OK → pass_count
   - ERROR → error_count (checked before FAIL to avoid double-counting)
   - FAIL/MISMATCH → fail_count
   Returns a ValidationReport with SHA-256 of the report file

4. **gate_publication()**: raises ValidationError if fail_count > 0 or
   error_count > 0. Optionally checks that expected genomes have at least
   one PASS verdict.

5. Helper: `_sha256_file` for report integrity

### Key design decisions

- ERROR counted separately from FAIL (checked first in elif chain)
- Report SHA-256 included in ValidationReport for manifest provenance
- gate_publication is a pure function — no side effects, raises on failure
- Modes off/sample/all handled by caller (P0 manifest already validates mode)

### Test changes

- `tests/test_validation_c8.py` (new): 5 tests
  - `test_validate_report_all_pass`: all PASS → zero failures
  - `test_validate_report_with_failures`: FAIL + ERROR counted correctly
  - `test_gate_publication_blocks_on_fail`: ValidationError raised
  - `test_gate_publication_passes_all_ok`: no raise when all PASS
  - `test_validate_report_missing_file`: ValidationError for missing report

- `pyproject.toml`: added test_validation_c8.py to per-file-ignores

## Verified commands

- `pytest tests/test_validation_c8.py` -> 5 passed in 0.09s
- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **178 passed, 2 deselected in 3.56s** (was 173; +5 new C8 tests)
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst/validation.py` -> OK

## Residual

- C8 checkbox not flipped per guardrails (require independent confirmed verdict)
- validation.py not yet wired into cgmlst_run.py CLI flow (future integration)
- Expected-genomes check in gate_publication needs report row data (currently
  uses mismatches only — full row iteration would need report re-read)
