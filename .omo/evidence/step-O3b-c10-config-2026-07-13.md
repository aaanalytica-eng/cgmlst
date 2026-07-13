# Wave O3b — C10 Colab interop config contract evidence

Date: 2026-07-13
Wave: O3b (C10: single config-source contract for notebook/CLI/local CLI)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Created `cgmlst/config.py` — single config-source contract shared by
notebook, Colab CLI, and local CLI. Presets (standard/high/ultimate) map
to concrete parameter values. Versioned and hashable for resume identity.

### Code changes (cgmlst/config.py — new file)

1. **CONFIG_VERSION = 1**: constant for version dispatch

2. **CgmlstConfig dataclass** (frozen, slots): config_version, run_id,
   schema_fingerprint, schema_code, sensitivity_mode, min_identity,
   min_qcov, lexicmap_min_pident, min_contig, min_genome_typing,
   batch_size, multi_allele_ref_mode, multi_allele_reps_per_length,
   pass3_mode, blastn_fallback, final_validation, register_novel,
   workers, chunk_size, extra dict

3. **PRESETS dict**: standard/high/ultimate with concrete values:
   - standard: min_identity=90, blastn_fallback=off
   - high: min_identity=90, blastn_fallback=auto
   - ultimate: min_identity=80, blastn_fallback=auto, final_validation=sample

4. **config_from_preset()**: builds CgmlstConfig from named preset with
   optional overrides via dataclasses.replace

5. **config_to_json() / config_from_json()**: JSON serialization with
   version dispatch (rejects unsupported versions)

6. **config_semantic_hash()**: hashes scientific parameters only (not run_id
   or extra dict) for resume identity verification

### Key design decisions

- Uses dataclasses.replace (not NamedTuple._replace) for slots=True compatibility
- Semantic hash excludes run_id and extra dict — only scientific parameters
- Version dispatch: readers reject unknown major versions per plan
- Presets are frozen CgmlstConfig instances (immutable, shareable)
- CPU-only contract: no GPU/network parameters in the config

### Test changes

- `tests/test_config_c10.py` (new): 8 tests
  - `test_presets_contain_standard_high_ultimate`: all three presets exist
  - `test_ultimate_preset_enables_blastn_and_validation`: ultimate has blastn+validation
  - `test_config_from_perset_with_overrides`: overrides applied on preset
  - `test_config_from_preset_rejects_unknown`: unknown preset -> ValueError
  - `test_config_json_roundtrip`: to_json + from_json preserves fields
  - `test_config_from_json_rejects_wrong_version`: wrong version -> ValueError
  - `test_config_semantic_hash_stable_for_same_config`: same params -> same hash
  - `test_config_semantic_hash_differs_for_different_params`: diff params -> diff hash

- `pyproject.toml`: added test_config_c10.py to per-file-ignores

## Verified commands

- `pytest tests/test_config_c10.py` -> 8 passed in 0.12s
- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **191 passed, 2 deselected in 4.49s** (was 183; +8 new C10 tests)
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst/config.py` -> OK

## Residual

- C10 checkbox not flipped per guardrails (require independent confirmed verdict)
- config.py not yet wired into colab_cli_args.py / colab_job_config.py (future integration)
- Notebook parity not yet verified (notebook still uses its own config format)
- Watcher hash policy not yet implemented
