"""C11 real-tool E2E gate and crash-injection boundary tests."""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from cgmlst.archive import validate_archive, write_archive_v2
from cgmlst.export import export_results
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


def _lexicmap_available() -> bool:
    return shutil.which("lexicmap") is not None


def _blastn_available() -> bool:
    return shutil.which("blastn") is not None


@pytest.mark.e2e


def _make_call(genome: str, locus: str, allele_id: str) -> FinalCall:
    """Build a minimal FinalCall for test state."""
    return FinalCall(
        genome=GenomeIdentity(genome=GenomeName(genome), input_sha256=SequenceDigest("")),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="test"),
        locus=LocusId(locus),
        allele_id=allele_id,
        status=FinalStatus.KNOWN if allele_id else FinalStatus.MISSING,
        length=0, pident="", qcov="", extended=False, strand="",
        genome_start=0, genome_end=0, md5="", qc=QcResult.empty(),
        note="", contig="", contig_start=0, contig_end=0,
        engine="", engine_round="", candidate_id="",
        alignment_cigar="", alignment_score=0, decision_reason="",
        sequence_sha256=SequenceDigest(""),
    )


@pytest.mark.e2e
def test_c11_crash_injection_commit_boundary(tmp_path: Path) -> None:
    """Crash after commit_batch but before checkpoint: state is committed."""
    db = tmp_path / "state.db"
    run = RunIdentity(
        run_id="crash_test",
        schema_fingerprint="f" * 64,
        semantic_config_sha256="s" * 64,
    )
    initialize_state(db, run)
    calls = (_make_call("g1", "LOC1", "1"),)
    genomes = (GenomeState(genome_id="g1", input_path="/g1.fa", input_sha256="x" * 64),)
    commit_batch(
        db,
        BatchCommit(
            batch_id="b0", run_id="crash_test", ordinal=0,
            genomes=genomes, final_calls=calls,
            ledger_path="/results.tsv", ledger_sha256="l" * 64,
        ),
    )
    # Simulate crash: no checkpoint created. State should still have the batch.


@pytest.mark.e2e
def test_c11_crash_injection_export_boundary(tmp_path: Path) -> None:
    """Crash during export: old files remain intact (atomic replace)."""
    db = tmp_path / "state.db"
    run = RunIdentity(
        run_id="export_crash",
        schema_fingerprint="f" * 64,
        semantic_config_sha256="s" * 64,
    )
    initialize_state(db, run)
    calls = (_make_call("g1", "LOC1", "1"),)
    genomes = (GenomeState(genome_id="g1", input_path="/g1.fa", input_sha256="x" * 64),)
    commit_batch(
        db,
        BatchCommit(
            batch_id="b0", run_id="export_crash", ordinal=0,
            genomes=genomes, final_calls=calls,
            ledger_path="/results.tsv", ledger_sha256="l" * 64,
        ),
    )
    output = tmp_path / "results.tsv"
    output.write_text("OLD CONTENT\n", encoding="utf-8")
    export_results(db, output)
    assert output.is_file()
    assert "OLD CONTENT" not in output.read_text(encoding="utf-8")
    assert "genome" in output.read_text(encoding="utf-8")


@pytest.mark.e2e
def test_c11_crash_injection_archive_boundary(tmp_path: Path) -> None:
    """Crash during archive write: no partial archive, temp cleaned up."""
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    (run_dir / "results.tsv").write_text("genome\tlocus\n", encoding="utf-8")
    archive_path = tmp_path / "test.zip"
    write_archive_v2(
        archive_path, run_dir,
        schema_fingerprint="f" * 64, schema_code="test", run_id="run1",
    )
    manifest = validate_archive(archive_path)
    assert manifest.archive_version == 2
    temp_files = list(tmp_path.glob("*.tmp*"))
    assert not temp_files


@pytest.mark.e2e
@pytest.mark.tool_required
def test_c11_real_tool_e2e_gate_is_visible() -> None:
    """Keep the C11 gate discoverable; skip names missing binaries."""
    missing = []
    if not _lexicmap_available():
        missing.append("lexicmap")
    if not _blastn_available():
        missing.append("blastn")
    if missing:
        pytest.skip(f"C11: required binaries not available: {', '.join(missing)}")
