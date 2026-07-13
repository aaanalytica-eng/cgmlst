"""cgmlst/pipeline.py.

C6 / original Todo14: transactional pipeline orchestrator.

Delegates legacy stage invocations through cgmlst_run adapters while
providing transactional SQLite state, checkpoint-based resume, and
semantic run identity verification.
"""

from __future__ import annotations

import csv
import hashlib
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING

from cgmlst.state import (
    BatchCommit,
    GenomeState,
    RunIdentity,
    StateError,
    commit_batch,
    create_checkpoint,
    initialize_state,
    restore_newest_valid_checkpoint,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

STAGES: list[str] = [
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

_GENOME_GLOBS = ("*.fasta", "*.fa", "*.fna", "*.fas")
_CHUNK = 1024 * 1024


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    """Typed configuration for one pipeline run (C6)."""

    genomes_dir: Path
    alleles_dir: Path
    ref_fasta: Path
    output_dir: Path
    state_db: Path
    run_id: str
    schema_fingerprint: str
    schema_code: str
    min_identity: float = 90.0
    min_qcov: int = 80
    sensitivity_mode: str = "standard"
    register_novel: bool = False
    novel_overlay_dir: Path | None = None
    novel_registry: Path | None = None
    workers: int = 1
    chunk_size: int = 50
    min_contig: int = 200
    blastn_fallback: str = "off"
    final_validation: str = "off"
    extra: dict[str, str] = field(default_factory=dict)


class Pipeline:
    """Sole orchestrator (C6). Resume only committed checkpoints."""

    def __init__(self, config: PipelineConfig) -> None:
        """Initialize with a resolved PipelineConfig."""
        self.config = config

    def run(self) -> None:
        """Run full or partial pipeline transactionally."""
        import cgmlst_run  # noqa: PLC0415

        cfg = self.config
        run = RunIdentity(
            run_id=cfg.run_id,
            schema_fingerprint=cfg.schema_fingerprint,
            semantic_config_sha256=self._semantic_hash(),
        )
        initialize_state(cfg.state_db, run)

        genome_files = self._discover_genomes()
        if not genome_files:
            msg = f"no genome files found in {cfg.genomes_dir}"
            raise ValueError(msg)

        batch_idx = self._resume_or_start()
        for idx in range(batch_idx * cfg.chunk_size, len(genome_files), cfg.chunk_size):
            batch_files = genome_files[idx : idx + cfg.chunk_size]
            bi = idx // cfg.chunk_size
            self._process_batch(cgmlst_run, run, bi, batch_files)

    def _process_batch(
        self, cgmlst_run: object, run: RunIdentity, batch_idx: int,
        batch_files: Sequence[Path],
    ) -> None:
        """Run one batch: staging, search, type, commit, checkpoint."""
        cfg = self.config
        batch_dir = cfg.output_dir / f"batch_{batch_idx}"
        merged_dir = batch_dir / "merged"
        index_dir = batch_dir / "index"
        output = batch_dir / "results.tsv"
        untyped = batch_dir / "untyped.tsv"

        cgmlst_run.stage_merge(list(batch_files), merged_dir, min_contig=cfg.min_contig)
        cgmlst_run.stage_index(merged_dir, index_dir)
        search_out = batch_dir / "search.tsv"
        cgmlst_run.stage_search(
            index_dir, cfg.ref_fasta, search_out,
            min_identity=cfg.min_identity, min_qcov=cfg.min_qcov,
        )
        cgmlst_run.stage_type(
            search_out, merged_dir, cfg.alleles_dir, cfg.ref_fasta,
            output, untyped, min_identity=cfg.min_identity,
            register_novel=cfg.register_novel, overlay_dir=cfg.novel_overlay_dir,
        )

        final_calls = self._collect_final_calls(output)
        genomes = self._genome_states(batch_files)
        batch_id = f"batch_{batch_idx}"
        commit_batch(
            cfg.state_db,
            BatchCommit(
                batch_id=batch_id, run_id=run.run_id, ordinal=batch_idx,
                genomes=genomes, final_calls=final_calls,
                ledger_path=str(output), ledger_sha256=self._file_hash(output),
            ),
        )
        checkpoint_dir = cfg.output_dir / "checkpoints"
        create_checkpoint(cfg.state_db, checkpoint_dir, batch_id)

    def _discover_genomes(self) -> list[Path]:
        """Find all genome FASTA files in the input directory."""
        files: list[Path] = []
        for pattern in _GENOME_GLOBS:
            files.extend(self.config.genomes_dir.glob(pattern))
        return sorted(set(files))

    def _resume_or_start(self) -> int:
        """Restore latest checkpoint or return 0 for a fresh start."""
        checkpoint_dir = self.config.output_dir / "checkpoints"
        try:
            restore_newest_valid_checkpoint(checkpoint_dir, self.config.state_db)
        except StateError:
            return 0
        with sqlite3.connect(self.config.state_db) as conn:
            row = conn.execute(
                "SELECT MAX(ordinal) FROM batch WHERE status = 'committed'"
            ).fetchone()
            return (row[0] + 1) if row and row[0] is not None else 0

    def _collect_final_calls(self, output: Path) -> tuple:
        """Read result rows and convert to FinalCall objects for state commit."""
        from cgmlst.models import (  # noqa: PLC0415
            FinalCall,
            FinalStatus,
            GenomeIdentity,
            QcResult,
            SchemaIdentity,
            SequenceDigest,
        )

        schema = SchemaIdentity(
            schema_fingerprint=SequenceDigest(self.config.schema_fingerprint),
            schema_code=self.config.schema_code,
        )
        status_map = {
            "known": FinalStatus.KNOWN, "registered": FinalStatus.REGISTERED,
            "paralog": FinalStatus.PARALOG, "low_identity": FinalStatus.LOW_IDENTITY,
            "invalid": FinalStatus.INVALID, "novel_candidate": FinalStatus.MISSING,
            "genome_not_found": FinalStatus.MISSING,
        }
        with output.open(encoding="utf-8") as f:
            calls = [
                FinalCall(
                    genome=GenomeIdentity(
                        genome=row["genome"], input_sha256=SequenceDigest(""),
                    ),
                    schema=schema, locus=row["locus"],
                    allele_id=row.get("allele_id", ""),
                    status=status_map.get(row["status"], FinalStatus.MISSING),
                    length=int(row.get("length") or 0),
                    pident=row.get("pident", ""), qcov=row.get("qcov", ""),
                    extended=row.get("extended", "").lower() == "true",
                    strand=row.get("strand", ""),
                    genome_start=int(row.get("genome_start") or 0),
                    genome_end=int(row.get("genome_end") or 0),
                    md5=row.get("md5", ""), qc=QcResult.empty(),
                    note=row.get("note", ""), contig="",
                    contig_start=0, contig_end=0, engine="",
                    engine_round="", candidate_id="",
                    alignment_cigar="", alignment_score=0,
                    decision_reason=row.get("note", ""),
                    sequence_sha256=SequenceDigest(""),
                )
                for row in csv.DictReader(f, delimiter="\t")
            ]
        return tuple(calls)

    def _genome_states(self, files: Sequence[Path]) -> tuple[GenomeState, ...]:
        """Build GenomeState tuples from file paths."""
        return tuple(
            GenomeState(
                genome_id=f.stem, input_path=str(f),
                input_sha256=self._file_hash(f),
            )
            for f in files
        )

    def _semantic_hash(self) -> str:
        """Hash the semantic config for resume identity verification."""
        parts = [
            self.config.schema_fingerprint, str(self.config.min_identity),
            str(self.config.min_qcov), self.config.sensitivity_mode,
            str(self.config.register_novel), str(self.config.min_contig),
        ]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()

    def _file_hash(self, path: Path) -> str:
        """Compute SHA-256 of a file."""
        hasher = hashlib.sha256()
        with path.open("rb") as f:
            while chunk := f.read(_CHUNK):
                hasher.update(chunk)
        return hasher.hexdigest()


def run_pipeline(config: PipelineConfig) -> None:
    """Convenience entry that delegates to Pipeline."""
    Pipeline(config).run()


__all__ = ["STAGES", "Pipeline", "PipelineConfig", "run_pipeline"]

