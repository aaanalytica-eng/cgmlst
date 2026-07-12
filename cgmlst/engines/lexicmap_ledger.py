"""Candidate ledger serialization for LexicMap evidence."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cgmlst._contract_schema import CANDIDATE_LEDGER_V1_COLUMNS

if TYPE_CHECKING:
    from cgmlst.models import CandidateCall


def candidate_to_ledger_row(candidate: CandidateCall) -> tuple[str, ...]:
    """Serialize one candidate to the candidate ledger v1 column order."""
    row = (
        "1",
        candidate.batch.run_id,
        candidate.batch.batch_id,
        candidate.genome.genome,
        candidate.genome.input_sha256,
        candidate.locus,
        candidate.candidate_id,
        candidate.engine.value,
        candidate.engine_round.value,
        candidate.query_id,
        candidate.query_allele_id,
        candidate.raw_subject,
        str(candidate.pseudogenome_start),
        str(candidate.pseudogenome_end),
        candidate.alignment.contig,
        str(candidate.alignment.contig_start),
        str(candidate.alignment.contig_end),
        candidate.alignment.strand,
        candidate.raw_pident,
        candidate.raw_qcov,
        candidate.raw_bitscore,
        str(candidate.alignment.alignment_score),
        candidate.alignment.alignment_cigar,
        str(candidate.reconstructed_length),
        candidate.sequence_md5,
        candidate.sequence_sha256,
        _bool_text(candidate.qc.overall),
        _bool_text(candidate.qc.query_covered),
        _bool_text(candidate.qc.length_ok),
        _bool_text(candidate.qc.no_ambig),
        _bool_text(candidate.qc.in_frame),
        _bool_text(candidate.qc.start_codon),
        _bool_text(candidate.qc.stop_codon),
        _bool_text(candidate.qc.no_internal_stop),
        candidate.physical_cluster_id,
        candidate.acceptance.value,
        candidate.decision_reason,
        _bool_text(candidate.selected),
    )
    if len(row) != len(CANDIDATE_LEDGER_V1_COLUMNS):
        raise AssertionError(len(row))
    return row


def _bool_text(value: bool) -> str:
    return "true" if value else "false"
