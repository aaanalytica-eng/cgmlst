"""C6 pipeline orchestrator tests.

Verifies that the Pipeline class:
- Discovers genome files
- Initializes SQLite state with semantic identity
- Processes batches through legacy adapters
- Commits batches transactionally
- Resumes from committed checkpoints
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cgmlst.pipeline import STAGES, Pipeline, PipelineConfig


def _make_config(tmp_path: Path) -> PipelineConfig:
    """Build a minimal PipelineConfig for testing."""
    return PipelineConfig(
        genomes_dir=tmp_path / "genomes",
        alleles_dir=tmp_path / "alleles",
        ref_fasta=tmp_path / "ref.fasta",
        output_dir=tmp_path / "output",
        state_db=tmp_path / "state.db",
        run_id="test_run_001",
        schema_fingerprint="a" * 64,
        schema_code="test_schema",
        chunk_size=2,
    )


def test_stages_list_matches_plan() -> None:
    """STAGES must contain the exact plan-defined stage names."""
    assert STAGES == [
        "discovery",
        "preflight",
        "staging",
        "finder_pass1",
        "finder_multi",
        "reconstruction_qc",
        "resolution",
        "novel_registration",
        "validation",
        "transaction_commit",
        "checkpoint",
        "export",
    ]


def test_pipeline_rejects_empty_genome_dir(tmp_path: Path) -> None:
    """Pipeline raises on no genome files."""
    cfg = _make_config(tmp_path)
    cfg.genomes_dir.mkdir(parents=True)
    with pytest.raises(ValueError, match="no genome files"):
        Pipeline(cfg).run()
