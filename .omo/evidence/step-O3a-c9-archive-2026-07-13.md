# Wave O3a — C9 archive v2 evidence

Date: 2026-07-13
Wave: O3a (C9: archive v2 with manifest version and member hashes)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Created `cgmlst/archive.py` — archive v2 format with embedded
`archive_manifest.json` containing archive_version, schema metadata,
created_utc, and per-member SHA-256 hashes for integrity validation.

### Code changes (cgmlst/archive.py — new file)

1. **ARCHIVE_VERSION = 2**: constant for version dispatch

2. **ArchiveManifest dataclass**: archive_version, schema_fingerprint,
   schema_code, created_utc, members (dict[arcname -> sha256])

3. **ArchiveError**: raised on integrity validation failure (missing manifest,
   unsupported version, missing member, hash mismatch, bad zip)

4. **write_archive_v2()**: writes a ZIP with embedded archive_manifest.json
   - Recursively collects all files in run_dir
   - Normalizes arcnames to forward-slash (Windows compatibility)
   - Computes SHA-256 per member before archiving
   - Writes manifest JSON as first member
   - Atomic temp + replace

5. **read_archive_manifest()**: reads and parses archive_manifest.json
   - Raises ArchiveError if manifest missing, malformed, or unsupported version
   - Returns ArchiveManifest with all fields

6. **validate_archive()**: full integrity validation
   - Reads manifest, verifies all member hashes match
   - Raises ArchiveError on any mismatch or missing member
   - Returns manifest on success

7. Helpers: `_sha256_file`, `_sha256_bytes`

### Key design decisions

- Arcnames normalized to forward-slash for cross-platform ZIP compatibility
  (Windows Path.relative_to produces backslashes)
- Manifest written as JSON (human-readable, matches run_manifest.json pattern)
- Version dispatch: readers reject unknown major versions per plan
- Atomic write via temp + replace (same pattern as export.py)
- v1 archives still readable via existing archive_merge.py (no change)

### Test changes

- `tests/test_archive_c9.py` (new): 5 tests
  - `test_write_archive_v2_embeds_manifest`: ZIP contains archive_manifest.json
  - `test_read_archive_manifest_returns_v2_metadata`: parses version/schema/members
  - `test_validate_archive_passes_intact`: intact archive validates OK
  - `test_validate_archive_detects_corruption`: modified member -> hash mismatch
  - `test_read_archive_rejects_missing_manifest`: no manifest -> ArchiveError

- `pyproject.toml`: added test_archive_c9.py to per-file-ignores

## Verified commands

- `pytest tests/test_archive_c9.py` -> 5 passed in 0.16s
- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **183 passed, 2 deselected in 6.06s** (was 178; +5 new C9 tests)
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst/archive.py` -> OK

## Residual

- C9 checkbox not flipped per guardrails (require independent confirmed verdict)
- archive.py not yet wired into colab_job_archive.py (future integration)
- v1 archive reading via archive_merge.py unchanged (backward compat preserved)
- Archive merge for v2 not yet implemented (future C9+ work)
