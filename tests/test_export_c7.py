"""C7 export module tests.

Verifies atomic export of results, matrix, and untyped from committed
SQLite state using temp + fsync + replace for crash safety.
"""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

from cgmlst.export import export_matrix, export_results, export_untyped
from cgmlst.state import (
    BatchCommit,
    GenomeState,
    RunIdentity,
    commit_batch,
    initialize_state,
)
from cgmlst.models import (
    FinalCall,
    FinalStatus,
    GenomeIdentity,
    GenomeName,
    LocusId,
    QcResult,
    SchemaIdentity,
    SequenceDigest,
)


def _make_db(tmp_path: Path) -> Path:
    """Create a SQLite state DB with one committed batch."""
    db = tmp_path / "state.db"
    run = RunIdentity(
        run_id="r1",
        schema_fingerprint="f" * 64,
        semantic_config_sha256="s" * 64,
    )
    initialize_state(db, run)

    calls = (
        FinalCall(
            genome=GenomeIdentity(genome=GenomeName("g1"), input_sha256=SequenceDigest("")),
            schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="test"),
            locus=LocusId("LOC1"),
            allele_id="1",
            status=FinalStatus.KNOWN,
            length=100,
            pident="100.0",
            qcov="100.0",
            extended=False,
            strand="+",
            genome_start=1,
            genome_end=100,
            md5="abc",
            qc=QcResult.empty(),
            note="",
            contig="c1",
            contig_start=1,
            contig_end=100,
            engine="lexicmap",
            engine_round="pass1",
            candidate_id="cid1",
            alignment_cigar="100M",
            alignment_score=200,
            decision_reason="finder_hit",
            sequence_sha256=SequenceDigest("a" * 64),
        ),
        FinalCall(
            genome=GenomeIdentity(genome=GenomeName("g1"), input_sha256=SequenceDigest("")),
            schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="test"),
            locus=LocusId("LOC2"),
            allele_id="",
            status=FinalStatus.PARALOG,
            length=0,
            pident="",
            qcov="",
            extended=False,
            strand="",
            genome_start=0,
            genome_end=0,
            md5="",
            qc=QcResult.empty(),
            note="paralog",
            contig="",
            contig_start=0,
            contig_end=0,
            engine="",
            engine_round="",
            candidate_id="",
            alignment_cigar="",
            alignment_score=0,
            decision_reason="paralog",
            sequence_sha256=SequenceDigest(""),
        ),
    )
    genomes = (GenomeState(genome_id="g1", input_path="/g1.fa", input_sha256="x" * 64),)
    commit_batch(
        db,
        BatchCommit(
            batch_id="b0",
            run_id="r1",
            ordinal=0,
            genomes=genomes,
            final_calls=calls,
            ledger_path="/results.tsv",
            ledger_sha256="l" * 64,
        ),
    )
    return db


def test_export_results_writes_v2_columns(tmp_path: Path) -> None:
    """export_results writes results.tsv with v2 provenance columns."""
    db = _make_db(tmp_path)
    output = tmp_path / "results.tsv"

    summary = export_results(db, output, schema_version=2)

    assert output.is_file()
    assert summary.results_rows == 2
    assert summary.results_sha256
    assert summary.untyped_pairs == 1  # LOC2 is paralog

    with output.open(encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        rows = list(reader)

    assert len(rows) == 2
    assert rows[0]["genome"] == "g1"
    assert rows[0]["locus"] == "LOC1"
    assert rows[0]["allele_id"] == "1"
    assert rows[0]["status"] == "known"
    # v2 provenance columns present
    assert "results_schema_version" in rows[0]
    assert "sequence_sha256" in rows[0]


def test_export_matrix_only_typed_alleles(tmp_path: Path) -> None:
    """export_matrix includes only known/registered allele IDs."""
    db = _make_db(tmp_path)
    ref_loci = tmp_path / "ref_loci.csv"
    ref_loci.write_text("Locus\tName\n1\tLOC1\n2\tLOC2\n", encoding="utf-8")
    matrix_out = tmp_path / "matrix.tsv"

    export_matrix(db, ref_loci, matrix_out)

    with matrix_out.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    assert len(rows) == 1
    assert rows[0]["genome"] == "g1"
    assert rows[0]["LOC1"] == "1"
    assert rows[0]["LOC2"] == ""  # paralog -> empty


def test_export_untyped_lists_untypeable_pairs(tmp_path: Path) -> None:
    """export_untyped lists genome/locus pairs with untypeable status."""
    db = _make_db(tmp_path)
    untyped_out = tmp_path / "untyped.tsv"

    export_untyped(db, untyped_out)

    lines = untyped_out.read_text(encoding="utf-8").strip().split("\n")
    assert lines[0] == "genome\tlocus"
    assert "g1\tLOC2" in lines[1]


def test_export_results_atomic_replace(tmp_path: Path) -> None:
    """export_results leaves no temp files after success."""
    db = _make_db(tmp_path)
    output = tmp_path / "results.tsv"

    export_results(db, output)

    temp_files = list(tmp_path.glob("*.tmp"))
    assert not temp_files, f"temp files left behind: {temp_files}"
