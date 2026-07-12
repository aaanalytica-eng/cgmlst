from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from cgmlst.models import (
    CandidateId,
    Engine,
    EngineRound,
    FinalCall,
    FinalStatus,
    GenomeIdentity,
    GenomeName,
    LocusId,
    QcResult,
    SchemaIdentity,
    SequenceDigest,
)
from cgmlst.state import (
    BatchCommit,
    GenomeState,
    RunIdentity,
    StateError,
    assert_run_matches,
    commit_batch,
    create_checkpoint,
    initialize_state,
    restore_newest_valid_checkpoint,
)


def _final_call(genome: str, locus: str = "LOC_A") -> FinalCall:
    return FinalCall(
        genome=GenomeIdentity(genome=GenomeName(genome), input_sha256=SequenceDigest("a" * 64)),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("b" * 64), schema_code="Ecoli"),
        locus=LocusId(locus),
        allele_id="1",
        status=FinalStatus.KNOWN,
        length=9,
        pident="100.000",
        qcov="100.000",
        extended=False,
        strand="+",
        genome_start=1,
        genome_end=9,
        md5="d41d8cd98f00b204e9800998ecf8427e",
        qc=QcResult(
            overall=True,
            query_covered=True,
            length_ok=True,
            no_ambig=True,
            in_frame=True,
            start_codon=True,
            stop_codon=True,
            no_internal_stop=True,
        ),
        note="",
        contig="contig1",
        contig_start=1,
        contig_end=9,
        engine=Engine.LEXICMAP,
        engine_round=EngineRound.PASS1,
        candidate_id=CandidateId("c" * 64),
        alignment_cigar="9=",
        alignment_score=9,
        decision_reason="exact_known",
        sequence_sha256=SequenceDigest("d" * 64),
    )


def _run() -> RunIdentity:
    return RunIdentity(
        run_id="run-1",
        schema_fingerprint="schema-sha",
        semantic_config_sha256="config-sha",
    )


def test_initialize_state_rejects_semantic_mismatch(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    initialize_state(db_path, _run())

    with sqlite3.connect(db_path) as connection:
        with pytest.raises(StateError, match="semantic identity mismatch"):
            assert_run_matches(
                connection,
                RunIdentity(
                    run_id="run-1",
                    schema_fingerprint="other",
                    semantic_config_sha256="config-sha",
                ),
            )


def test_commit_batch_is_transactional_and_requires_final_calls(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    initialize_state(db_path, _run())
    genome = GenomeState(genome_id="g1", input_path="g1.fna", input_sha256="a" * 64)

    with pytest.raises(StateError, match="no final calls"):
        commit_batch(
            db_path,
            BatchCommit(
                batch_id="batch-1",
                run_id="run-1",
                ordinal=1,
                genomes=(genome,),
                final_calls=(),
                ledger_path="ledger.tsv.gz",
                ledger_sha256="e" * 64,
            ),
        )

    commit_batch(
        db_path,
        BatchCommit(
            batch_id="batch-1",
            run_id="run-1",
            ordinal=1,
            genomes=(genome,),
            final_calls=(_final_call("g1"),),
            ledger_path="ledger.tsv.gz",
            ledger_sha256="e" * 64,
        ),
    )

    with sqlite3.connect(db_path) as connection:
        genome_count = connection.execute("SELECT COUNT(*) FROM genome").fetchone()[0]
        call_count = connection.execute("SELECT COUNT(*) FROM final_call").fetchone()[0]

    assert genome_count == 1
    assert call_count == 1


def test_commit_batch_rejects_genome_without_final_call(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    initialize_state(db_path, _run())

    with pytest.raises(StateError, match="genome has no final calls"):
        commit_batch(
            db_path,
            BatchCommit(
                batch_id="batch-1",
                run_id="run-1",
                ordinal=1,
                genomes=(
                    GenomeState(genome_id="g1", input_path="g1.fna", input_sha256="a" * 64),
                    GenomeState(genome_id="g2", input_path="g2.fna", input_sha256="b" * 64),
                ),
                final_calls=(_final_call("g1"),),
                ledger_path="ledger.tsv.gz",
                ledger_sha256="e" * 64,
            ),
        )


def test_restore_newest_valid_checkpoint_falls_back_from_corrupt_newest(tmp_path: Path) -> None:
    db_path = tmp_path / "state.sqlite3"
    checkpoints = tmp_path / "checkpoints"
    initialize_state(db_path, _run())
    first_genome = GenomeState(genome_id="g1", input_path="g1.fna", input_sha256="a" * 64)
    commit_batch(
        db_path,
        BatchCommit(
            batch_id="batch-1",
            run_id="run-1",
            ordinal=1,
            genomes=(first_genome,),
            final_calls=(_final_call("g1"),),
            ledger_path="ledger-1.tsv.gz",
            ledger_sha256="e" * 64,
        ),
    )
    first_checkpoint = create_checkpoint(db_path, checkpoints, "batch-1")
    second_genome = GenomeState(genome_id="g2", input_path="g2.fna", input_sha256="b" * 64)
    commit_batch(
        db_path,
        BatchCommit(
            batch_id="batch-2",
            run_id="run-1",
            ordinal=2,
            genomes=(second_genome,),
            final_calls=(_final_call("g2"),),
            ledger_path="ledger-2.tsv.gz",
            ledger_sha256="f" * 64,
        ),
    )
    second_checkpoint = create_checkpoint(db_path, checkpoints, "batch-2")
    second_checkpoint.snapshot_path.write_bytes(b"corrupt")

    restored = restore_newest_valid_checkpoint(checkpoints, tmp_path / "restored.sqlite3")

    assert restored.checkpoint_id == first_checkpoint.checkpoint_id
    with sqlite3.connect(tmp_path / "restored.sqlite3") as connection:
        genomes = connection.execute("SELECT genome_id FROM genome ORDER BY genome_id").fetchall()
    assert genomes == [("g1",)]
