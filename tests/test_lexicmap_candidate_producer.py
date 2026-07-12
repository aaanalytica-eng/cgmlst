from __future__ import annotations

from pathlib import Path

from cgmlst.contigs import ContigId, GenomeId, StagedGenome, StagedInterval
from cgmlst.contracts import CANDIDATE_LEDGER_V1_COLUMNS, parse_candidate_ledger_rows
from cgmlst.engines.lexicmap import (
    LexicMapPass1Context,
    produce_pass1_candidates,
)
from cgmlst.engines.lexicmap_ledger import candidate_to_ledger_row
from cgmlst.models import (
    Acceptance,
    BatchId,
    FailureReason,
    RunId,
    SchemaIdentity,
    SequenceDigest,
)


def _staged_genome() -> StagedGenome:
    spacer = "N" * 10_000
    first = "AAAACCCCGGGG"
    second = "TTTTGGGGCCCC"
    return StagedGenome(
        genome_id=GenomeId("g1"),
        pseudogenome=f"{first}{spacer}{second}",
        input_sha256="a" * 64,
        spacer_length=len(spacer),
        intervals=(
            StagedInterval(
                genome_id=GenomeId("g1"),
                contig_id=ContigId("contig_a"),
                pseudo_start=1,
                pseudo_end=len(first),
                contig_start=1,
                contig_end=len(first),
            ),
            StagedInterval(
                genome_id=GenomeId("g1"),
                contig_id=ContigId("contig_b"),
                pseudo_start=len(first) + len(spacer) + 1,
                pseudo_end=len(first) + len(spacer) + len(second),
                contig_start=1,
                contig_end=len(second),
            ),
        ),
    )


def _context() -> LexicMapPass1Context:
    staged = _staged_genome()
    return LexicMapPass1Context(
        run_id=RunId("run-1"),
        batch_id=BatchId("batch-1"),
        batch_ordinal=7,
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("b" * 64), schema_code="Ecoli"),
        staged_genomes={str(staged.genome_id): staged},
    )


def test_produce_pass1_candidates_preserves_every_hsp_and_raw_metric(tmp_path: Path) -> None:
    search_tsv = tmp_path / "search.tsv"
    search_tsv.write_text(
        "\t".join(
            (
                "query",
                "sgenome",
                "sseqid",
                "sstart",
                "send",
                "sstr",
                "pident",
                "qcovHSP",
                "bitscore",
                "qlen",
                "alenHSP",
                "qstart",
                "qend",
            ),
        )
        + "\n"
        + "LOC_A\tg1\tg1\t2\t5\t+\t99.500\t100.000\t42.5\t4\t4\t1\t4\n"
        + "LOC_A\tg1\tg1\t3\t7\t+\t98.000\t95.000\t41.0\t5\t5\t1\t5\n",
        encoding="utf-8",
    )

    produced = produce_pass1_candidates(search_tsv, _context())

    assert produced.stats.tsv_reads == 1
    assert produced.stats.total_rows == 2
    assert tuple(call.raw_pident for call in produced.candidates) == ("99.500", "98.000")
    assert tuple(call.acceptance for call in produced.candidates) == (
        Acceptance.ACCEPTED,
        Acceptance.ACCEPTED,
    )


def test_produce_pass1_candidates_rejects_cross_spacer_hit(tmp_path: Path) -> None:
    search_tsv = tmp_path / "search.tsv"
    search_tsv.write_text(
        "query\tsgenome\tsstart\tsend\tsstr\tpident\tqcovHSP\tbitscore\tqlen\talenHSP\tqstart\tqend\n"
        "LOC_A\tg1\t8\t10005\t+\t97.000\t100.000\t40.0\t9998\t9998\t1\t9998\n",
        encoding="utf-8",
    )

    produced = produce_pass1_candidates(search_tsv, _context())
    candidate = produced.candidates[0]

    assert produced.stats.rejected_rows == 1
    assert candidate.acceptance == Acceptance.REJECTED
    assert candidate.failure_reason == FailureReason.REJECTED_CONTIG_BOUNDARY
    assert candidate.decision_reason == "REJECTED_CONTIG_BOUNDARY"


def test_produce_pass1_candidates_keeps_malformed_row_as_rejected_evidence(
    tmp_path: Path,
) -> None:
    search_tsv = tmp_path / "search.tsv"
    search_tsv.write_text(
        "query\tsgenome\tsstart\tsend\tsstr\tpident\tqcovHSP\tbitscore\tqlen\talenHSP\tqstart\tqend\n"
        "LOC_A\tg1\tbad\t5\t+\tbad\t100.000\t40.0\t4\t4\t1\t4\n",
        encoding="utf-8",
    )

    produced = produce_pass1_candidates(search_tsv, _context())
    row = candidate_to_ledger_row(produced.candidates[0])
    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, (row,))

    assert produced.stats.malformed_rows == 1
    assert parsed[0].acceptance == Acceptance.REJECTED
    assert parsed[0].raw_qcov == "100.000"
    assert parsed[0].decision_reason == "parse_error:sstart"
