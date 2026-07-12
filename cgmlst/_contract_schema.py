"""Shared schema constants and errors for cgMLST contract codecs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

RESULT_V1_COLUMNS: Final[tuple[str, ...]] = (
    "genome",
    "locus",
    "allele_id",
    "status",
    "length",
    "pident",
    "qcov",
    "extended",
    "strand",
    "genome_start",
    "genome_end",
    "md5",
    "qc_overall",
    "qc_query_covered",
    "qc_len_ok",
    "qc_no_ambig",
    "qc_in_frame",
    "qc_start_codon",
    "qc_stop_codon",
    "qc_no_internal_stop",
    "note",
)
RESULT_V2_PROVENANCE_COLUMNS: Final[tuple[str, ...]] = (
    "results_schema_version",
    "schema_fingerprint",
    "input_sha256",
    "contig",
    "contig_start",
    "contig_end",
    "engine",
    "engine_round",
    "candidate_id",
    "alignment_cigar",
    "alignment_score",
    "decision_reason",
    "sequence_sha256",
)
RESULT_V2_COLUMNS: Final[tuple[str, ...]] = RESULT_V1_COLUMNS + RESULT_V2_PROVENANCE_COLUMNS
CANDIDATE_LEDGER_V1_COLUMNS: Final[tuple[str, ...]] = (
    "candidate_schema_version",
    "run_id",
    "batch_id",
    "genome",
    "input_sha256",
    "locus",
    "candidate_id",
    "engine",
    "engine_round",
    "query_id",
    "query_allele_id",
    "raw_subject",
    "pseudogenome_start",
    "pseudogenome_end",
    "contig",
    "contig_start",
    "contig_end",
    "strand",
    "raw_pident",
    "raw_qcov",
    "raw_bitscore",
    "alignment_score",
    "alignment_cigar",
    "reconstructed_length",
    "sequence_md5",
    "sequence_sha256",
    "qc_overall",
    "qc_query_covered",
    "qc_len_ok",
    "qc_no_ambig",
    "qc_in_frame",
    "qc_start_codon",
    "qc_stop_codon",
    "qc_no_internal_stop",
    "physical_cluster_id",
    "acceptance",
    "decision_reason",
    "selected",
)
QC_COLUMN_COUNT: Final = 8


@dataclass(frozen=True, slots=True)
class ContractParseError(Exception):
    """Typed boundary error for malformed versioned contract rows."""

    field: str
    value: str
    detail: str

    def __str__(self) -> str:
        """Render the structured parse failure for logs and pytest matches."""
        return f"{self.detail}: {self.field}={self.value!r}"
