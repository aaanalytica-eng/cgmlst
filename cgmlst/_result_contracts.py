from __future__ import annotations

from typing import TYPE_CHECKING

from cgmlst._contract_schema import (
    QC_COLUMN_COUNT,
    RESULT_V1_COLUMNS,
    RESULT_V2_COLUMNS,
    ContractParseError,
)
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

if TYPE_CHECKING:
    from collections.abc import Sequence


def write_result_row_impl(call: FinalCall, version: int) -> tuple[str, ...]:
    match version:
        case 1:
            return _result_v1_values(call)
        case 2:
            return (
                *_result_v1_values(call),
                "2",
                call.schema.schema_fingerprint,
                call.genome.input_sha256,
                call.contig,
                _format_int(call.contig_start),
                _format_int(call.contig_end),
                call.engine.value,
                call.engine_round.value,
                call.candidate_id,
                call.alignment_cigar,
                _format_int(call.alignment_score),
                call.decision_reason,
                call.sequence_sha256,
            )
        case _ as unreachable:
            raise ContractParseError(
                field="results_schema_version",
                value=str(unreachable),
                detail="unsupported results schema version",
            )


def parse_result_row_impl(header: Sequence[str], row: Sequence[str]) -> FinalCall:
    require_width(header, row)
    columns = tuple(header)
    match columns:
        case _ if columns == RESULT_V1_COLUMNS:
            return _parse_result_v1(row)
        case _ if columns == RESULT_V2_COLUMNS:
            version = row[RESULT_V2_COLUMNS.index("results_schema_version")]
            if version != "2":
                raise ContractParseError(
                    field="results_schema_version",
                    value=version,
                    detail="unsupported results schema version",
                )
            return _parse_result_v2(row)
        case _:
            raise ContractParseError(
                field="header",
                value="\t".join(columns),
                detail="unsupported results schema version",
            )


def _result_v1_values(call: FinalCall) -> tuple[str, ...]:
    return (
        call.genome.genome,
        call.locus,
        call.allele_id,
        call.status.value,
        _format_int(call.length),
        call.pident,
        call.qcov,
        str(call.extended),
        call.strand,
        _format_int(call.genome_start),
        _format_int(call.genome_end),
        call.md5,
        _format_qc(call.qc.overall),
        _format_qc(call.qc.query_covered),
        _format_qc(call.qc.length_ok),
        _format_qc(call.qc.no_ambig),
        _format_qc(call.qc.in_frame),
        _format_qc(call.qc.start_codon),
        _format_qc(call.qc.stop_codon),
        _format_qc(call.qc.no_internal_stop),
        call.note,
    )


def _parse_result_v1(row: Sequence[str]) -> FinalCall:
    genome_start, genome_end = parse_interval(row[9], row[10], "genome")
    return FinalCall(
        genome=GenomeIdentity(genome=GenomeName(row[0]), input_sha256=SequenceDigest("unknown")),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("unknown"), schema_code="unknown"),
        locus=LocusId(row[1]),
        allele_id=row[2],
        status=_parse_final_status(row[3]),
        length=parse_int(row[4], "length"),
        pident=row[5],
        qcov=row[6],
        extended=parse_bool(row[7], "extended"),
        strand=row[8],
        genome_start=genome_start,
        genome_end=genome_end,
        md5=row[11],
        qc=parse_qc(row[12:20]),
        note=row[20],
        contig="",
        contig_start=0,
        contig_end=0,
        engine=Engine.UNKNOWN,
        engine_round=EngineRound.UNKNOWN,
        candidate_id=CandidateId(""),
        alignment_cigar="",
        alignment_score=0,
        decision_reason="",
        sequence_sha256=SequenceDigest(""),
    )


def _parse_result_v2(row: Sequence[str]) -> FinalCall:
    base = _parse_result_v1(row[: len(RESULT_V1_COLUMNS)])
    contig_start, contig_end = parse_interval(row[25], row[26], "contig")
    return FinalCall(
        genome=GenomeIdentity(genome=base.genome.genome, input_sha256=SequenceDigest(row[23])),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest(row[22]), schema_code="unknown"),
        locus=base.locus,
        allele_id=base.allele_id,
        status=base.status,
        length=base.length,
        pident=base.pident,
        qcov=base.qcov,
        extended=base.extended,
        strand=base.strand,
        genome_start=base.genome_start,
        genome_end=base.genome_end,
        md5=base.md5,
        qc=base.qc,
        note=base.note,
        contig=row[24],
        contig_start=contig_start,
        contig_end=contig_end,
        engine=parse_engine(row[27]),
        engine_round=parse_engine_round(row[28]),
        candidate_id=CandidateId(row[29]),
        alignment_cigar=row[30],
        alignment_score=parse_int(row[31], "alignment_score"),
        decision_reason=row[32],
        sequence_sha256=SequenceDigest(row[33]),
    )


def require_width(header: Sequence[str], row: Sequence[str]) -> None:
    if len(header) != len(row):
        raise ContractParseError(
            field="row",
            value=str(len(row)),
            detail=f"expected {len(header)} columns",
        )


def parse_int(value: str, field: str) -> int:
    if value == "":
        return 0
    try:
        return int(value)
    except ValueError as exc:
        raise ContractParseError(field=field, value=value, detail="malformed integer") from exc


def parse_interval(start_value: str, end_value: str, field: str) -> tuple[int, int]:
    start = parse_int(start_value, f"{field}_start")
    end = parse_int(end_value, f"{field}_end")
    if start == 0 and end == 0:
        return (start, end)
    if start <= 0 or end <= 0 or start > end:
        raise ContractParseError(
            field=field,
            value=f"{start_value}-{end_value}",
            detail="invalid coordinate interval",
        )
    return (start, end)


def parse_bool(value: str, field: str) -> bool:
    normalized = value.lower()
    if normalized in {"true", "1", "yes", "pass"}:
        return True
    if normalized in {"false", "0", "no", "fail", ""}:
        return False
    raise ContractParseError(field=field, value=value, detail="malformed boolean")


def parse_qc(values: Sequence[str]) -> QcResult:
    if len(values) != QC_COLUMN_COUNT:
        raise ContractParseError(
            field="qc",
            value=str(len(values)),
            detail=f"expected {QC_COLUMN_COUNT} QC columns",
        )
    return QcResult(
        overall=parse_bool(values[0], "qc_overall"),
        query_covered=parse_bool(values[1], "qc_query_covered"),
        length_ok=parse_bool(values[2], "qc_len_ok"),
        no_ambig=parse_bool(values[3], "qc_no_ambig"),
        in_frame=parse_bool(values[4], "qc_in_frame"),
        start_codon=parse_bool(values[5], "qc_start_codon"),
        stop_codon=parse_bool(values[6], "qc_stop_codon"),
        no_internal_stop=parse_bool(values[7], "qc_no_internal_stop"),
    )


def _parse_final_status(value: str) -> FinalStatus:
    try:
        return FinalStatus(value)
    except ValueError as exc:
        raise ContractParseError(
            field="status",
            value=value,
            detail="unknown final status",
        ) from exc


def parse_engine(value: str) -> Engine:
    try:
        return Engine(value or Engine.UNKNOWN.value)
    except ValueError as exc:
        raise ContractParseError(field="engine", value=value, detail="unknown engine") from exc


def parse_engine_round(value: str) -> EngineRound:
    try:
        return EngineRound(value or EngineRound.UNKNOWN.value)
    except ValueError as exc:
        raise ContractParseError(
            field="engine_round",
            value=value,
            detail="unknown engine round",
        ) from exc


def _format_qc(value: bool) -> str:
    return "PASS" if value else "FAIL"


def _format_int(value: int) -> str:
    if value == 0:
        return ""
    return str(value)
