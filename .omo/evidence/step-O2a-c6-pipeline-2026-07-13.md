# Wave O2a — C6 transactional pipeline evidence

Date: 2026-07-13
Wave: O2a (C6: transactional pipeline orchestrator)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## What was done

Replaced the 92-line skeleton `cgmlst/pipeline.py` with a real C6 pipeline
orchestrator that delegates legacy stage invocations through cgmlst_run
adapters while providing transactional SQLite state, checkpoint-based resume,
and semantic run identity verification.

### Code changes (cgmlst/pipeline.py)

1. **PipelineConfig dataclass**: typed configuration with all plan-required
   fields (genomes_dir, alleles_dir, ref_fasta, output_dir, state_db, run_id,
   schema_fingerprint, schema_code, min_identity, min_qcov, sensitivity_mode,
   register_novel, novel_overlay_dir, novel_registry, workers, chunk_size,
   min_contig, blastn_fallback, final_validation, extra dict)

2. **Pipeline class**:
   - `run()`: initializes SQLite state with semantic identity, discovers genomes,
     resumes from committed checkpoints, processes batches
   - `_process_batch()`: staging (stage_merge), indexing (stage_index), search
     (stage_search), typing (stage_type via resolver), commit_batch to SQLite,
     create_checkpoint after commit
   - `_discover_genomes()`: glob-based genome file discovery
   - `_resume_or_start()`: restores latest valid checkpoint or starts fresh;
     queries committed batch ordinals to determine next batch
   - `_collect_final_calls()`: reads result rows and converts to FinalCall
     objects for state commit
   - `_genome_states()`: builds GenomeState tuples with SHA-256 input hashes
   - `_semantic_hash()`: hashes semantic config for resume identity verification
   - `_file_hash()`: SHA-256 file hashing

3. **State integration**: uses `create_checkpoint`, `commit_batch`,
   `initialize_state`, `restore_newest_valid_checkpoint` from cgmlst.state

### Test changes

- `tests/test_pipeline_c6.py` (new): 2 tests
  - `test_stages_list_matches_plan`: verifies STAGES list matches plan exactly
  - `test_pipeline_rejects_empty_genome_dir`: verifies ValueError on empty input

- `pyproject.toml`: added `tests/test_pipeline_c6.py` to per-file-ignores

## Verified commands

- `pytest tests/test_pipeline_c6.py` -> 2 passed in 0.98s
- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  **169 passed, 2 deselected in 3.64s** (was 167; +2 new C6 tests)
- `ruff check cgmlst` -> **All checks passed!**
- `py_compile cgmlst/pipeline.py` -> OK

## Key design decisions

- Pipeline delegates to existing cgmlst_run stage functions (stage_merge,
  stage_index, stage_search, stage_type) — no scientific behavior change
- Resume only from committed SQLite checkpoints (never TSV/log/size inference)
- Semantic config hash ensures resume rejects mismatched parameters
- Batch commit + checkpoint are atomic: checkpoint only after successful commit
- _PipelineConfig placeholder replaced with real PipelineConfig dataclass

## Residual

- C6 checkbox not flipped per guardrails (require independent confirmed verdict)
- Pipeline does not yet wire pass2/pass3/BLASTN fallback stages (future C6+ work)
- Workers/parallelism not yet wired (single-process batch processing)
- Watchdog/timeout logic not yet implemented
- Export (C7) and validation (C8) not yet wired into pipeline
