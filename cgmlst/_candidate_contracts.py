from __future__ import annotations

from typing import TYPE_CHECKING

from cgmlst._contract_schema import CANDIDATE_LEDGER_V1_COLUMNS, ContractParseError
from cgmlst._result_contracts import (
    parse_bool,
    parse_engine,
    parse_engine_round,
    parse_int,
    parse_interval,
    parse_qc,
    require_width,
)
from cgmlst.models import (
    Acceptance,
    AlignmentEvidence,
    BatchId,
    BatchIdentity,
    CandidateCall,
    CandidateId,
    FailureReason,
    GenomeIdentity,
    GenomeName,
    LocusId,
    RunId,
    SchemaIdentity,
    SequenceDigest,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence


def parse_candidate_ledger_rows_impl(
    header: Sequence[str],
    rows: Iterable[Sequence[str]],
) -> tuple[CandidateCall, ...]:
    if tuple(header) != CANDIDATE_LEDGER_V1_COLUMNS:
        raise ContractParseError(
            field="header",
            value="\t".join(header),
            detail="unsupported candidate schema version",
        )
    seen: set[CandidateId] = set()
    parsed: list[CandidateCall] = []
    for row in rows:
        require_width(header, row)
        version = row[CANDIDATE_LEDGER_V1_COLUMNS.index("candidate_schema_version")]
        if version != "1":
            raise ContractParseError(
                field="candidate_schema_version",
                value=version,
                detail="unsupported candidate schema version",
            )
        candidate_id = CandidateId(row[CANDIDATE_LEDGER_V1_COLUMNS.index("candidate_id")])
        if candidate_id in seen:
            raise ContractParseError(
                field="candidate_id",
                value=candidate_id,
                detail="duplicate candidate_id",
            )
        seen.add(candidate_id)
        parsed.append(_parse_candidate_row(row))
    return tuple(parsed)


def _parse_candidate_row(row: Sequence[str]) -> CandidateCall:
    genome_interval = parse_interval(row[12], row[13], "pseudogenome")
    contig_interval = parse_interval(row[15], row[16], "contig")
    return CandidateCall(
        candidate_id=CandidateId(row[6]),
        genome=GenomeIdentity(genome=GenomeName(row[3]), input_sha256=SequenceDigest(row[4])),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("unknown"), schema_code="unknown"),
        locus=LocusId(row[5]),
        engine=parse_engine(row[7]),
        engine_round=parse_engine_round(row[8]),
        query_id=row[9],
        query_allele_id=row[10],
        raw_subject=row[11],
        pseudogenome_start=genome_interval[0],
        pseudogenome_end=genome_interval[1],
        reconstructed_length=parse_int(row[23], "reconstructed_length"),
        sequence_md5=row[24],
        sequence_sha256=SequenceDigest(row[25]),
        alignment=AlignmentEvidence(
            contig=row[14],
            contig_start=contig_interval[0],
            contig_end=contig_interval[1],
            strand=row[17],
            alignment_cigar=row[22],
            alignment_score=parse_int(row[21], "alignment_score"),
        ),
        qc=parse_qc(row[26:34]),
        acceptance=_parse_acceptance(row[35]),
        failure_reason=_failure_reason(row[36]),
        decision_reason=row[36],
        physical_cluster_id=row[34],
        selected=parse_bool(row[37], "selected"),
        batch=BatchIdentity(run_id=RunId(row[1]), batch_id=BatchId(row[2]), ordinal=0),
        raw_pident=row[18],
        raw_qcov=row[19],
        raw_bitscore=row[20],
    )


def _parse_acceptance(value: str) -> Acceptance:
    try:
        return Acceptance(value)
    except ValueError as exc:
        raise ContractParseError(
            field="acceptance",
            value=value,
            detail="unknown acceptance",
        ) from exc


def _failure_reason(value: str) -> FailureReason:
    if value == "":
        return FailureReason.UNKNOWN
    if value.startswith("parse_error:"):
        return FailureReason.UNKNOWN
    if value in {
        "exact_known",
        "finder_hit",
        "candidate_reconstructed",
        "unresolved",
        "novel_candidate",
    }:
        # Accepted or neutral producer decision reasons carry no failure. The
        # resolver, not a finder/producer, assigns their eventual FinalStatus.
        return FailureReason.NONE
    try:
        return FailureReason(value)
    except ValueError:
        pass
    # Producers emit rejection reasons as the uppercase FailureReason *name*
    # (e.g. "REJECTED_CONTIG_BOUNDARY"); normalize known names to their enum
    # value. Unknown strings still raise rather than being silently weakened.
    try:
        return FailureReason[value]
    except KeyError as exc:
        raise ContractParseError(
            field="decision_reason",
            value=value,
            detail="unknown failure reason",
        ) from exc
