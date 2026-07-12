from __future__ import annotations

import csv
import gzip
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TextIO

AUDIT_HEADER = [
    "run_id",
    "batch_id",
    "genome",
    "locus",
    "engine",
    "engine_round",
    "query_id",
    "query_kind",
    "candidate_rank",
    "candidate_group",
    "raw_pident",
    "raw_qcov",
    "raw_bitscore",
    "raw_evalue",
    "raw_qlen",
    "raw_alen",
    "raw_qstart",
    "raw_qend",
    "raw_sstart",
    "raw_send",
    "raw_strand",
    "contig",
    "window_start",
    "window_end",
    "target_start",
    "target_end",
    "target_strand",
    "target_length",
    "target_sequence_md5",
    "target_sequence_source",
    "canonical_allele_id",
    "overlay_allele_id",
    "assigned_allele_id",
    "call_status",
    "acceptance_status",
    "reject_reason",
    "qc_overall",
    "qc_query_covered",
    "qc_len_ok",
    "qc_no_ambig",
    "qc_in_frame",
    "qc_start_codon",
    "qc_stop_codon",
    "qc_no_internal_stop",
    "paralog_hit_count",
    "overlap_group_id",
    "notes",
]


@dataclass(frozen=True, slots=True)
class CandidateAuditContext:
    run_id: str
    batch_id: str
    engine: str
    engine_round: str
    query_kind: str


@dataclass(frozen=True, slots=True)
class CandidateAuditRow:
    run_id: str = ""
    batch_id: str = ""
    genome: str = ""
    locus: str = ""
    engine: str = ""
    engine_round: str = ""
    query_id: str = ""
    query_kind: str = ""
    candidate_rank: str = ""
    candidate_group: str = ""
    raw_pident: str = ""
    raw_qcov: str = ""
    raw_bitscore: str = ""
    raw_evalue: str = ""
    raw_qlen: str = ""
    raw_alen: str = ""
    raw_qstart: str = ""
    raw_qend: str = ""
    raw_sstart: str = ""
    raw_send: str = ""
    raw_strand: str = ""
    contig: str = ""
    window_start: str = ""
    window_end: str = ""
    target_start: str = ""
    target_end: str = ""
    target_strand: str = ""
    target_length: str = ""
    target_sequence_md5: str = ""
    target_sequence_source: str = ""
    canonical_allele_id: str = ""
    overlay_allele_id: str = ""
    assigned_allele_id: str = ""
    call_status: str = ""
    acceptance_status: str = ""
    reject_reason: str = ""
    qc_overall: str = ""
    qc_query_covered: str = ""
    qc_len_ok: str = ""
    qc_no_ambig: str = ""
    qc_in_frame: str = ""
    qc_start_codon: str = ""
    qc_stop_codon: str = ""
    qc_no_internal_stop: str = ""
    paralog_hit_count: str = ""
    overlap_group_id: str = ""
    notes: str = ""

    def values(self) -> list[str]:
        return [str(getattr(self, field.name)) for field in fields(self)]


def acceptance_from_status(status: str, allele_id: str) -> str:
    if status == "known" and allele_id:
        return "ACCEPTED_KNOWN"
    if status == "registered" and allele_id:
        return "ACCEPTED_REGISTERED"
    if status == "novel_candidate":
        return "REJECTED_NO_EXACT_ALLELE"
    if status == "paralog":
        return "REJECTED_PARALOG"
    if status == "low_identity":
        return "REJECTED_LOW_IDENTITY"
    if status == "invalid":
        return "REJECTED_QC"
    if status == "genome_not_found":
        return "SKIPPED_NO_HIT"
    return "REJECTED_AMBIGUOUS"


def audit_row_from_result(
    result_row: Mapping[str, str],
    context: CandidateAuditContext,
) -> CandidateAuditRow:
    status = result_row.get("status", "")
    allele_id = result_row.get("allele_id", "")
    return CandidateAuditRow(
        run_id=context.run_id,
        batch_id=context.batch_id,
        genome=result_row.get("genome", ""),
        locus=result_row.get("locus", ""),
        engine=context.engine,
        engine_round=context.engine_round,
        query_id=result_row.get("locus", ""),
        query_kind=context.query_kind,
        candidate_rank="1",
        raw_pident=result_row.get("pident", ""),
        raw_qcov=result_row.get("qcov", ""),
        raw_strand=result_row.get("strand", ""),
        target_start=result_row.get("genome_start", ""),
        target_end=result_row.get("genome_end", ""),
        target_strand=result_row.get("strand", ""),
        target_length=result_row.get("length", ""),
        target_sequence_md5=result_row.get("md5", ""),
        canonical_allele_id=allele_id if status == "known" else "",
        overlay_allele_id=allele_id if status == "registered" else "",
        assigned_allele_id=allele_id,
        call_status=status,
        acceptance_status=acceptance_from_status(status, allele_id),
        reject_reason="" if status in {"known", "registered"} and allele_id else result_row.get("note", ""),
        qc_overall=result_row.get("qc_overall", ""),
        qc_query_covered=result_row.get("qc_query_covered", ""),
        qc_len_ok=result_row.get("qc_len_ok", ""),
        qc_no_ambig=result_row.get("qc_no_ambig", ""),
        qc_in_frame=result_row.get("qc_in_frame", ""),
        qc_start_codon=result_row.get("qc_start_codon", ""),
        qc_stop_codon=result_row.get("qc_stop_codon", ""),
        qc_no_internal_stop=result_row.get("qc_no_internal_stop", ""),
        notes=result_row.get("note", ""),
    )


class CandidateAuditWriter:
    def __init__(self, path: Path, append: bool = False) -> None:
        self.path = path
        self.append = append
        self._handle: TextIO | None = None
        self._writer: csv._writer | None = None

    def __enter__(self) -> CandidateAuditWriter:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        has_content = self.path.is_file() and self.path.stat().st_size > 0
        mode = "at" if self.append else "wt"
        if self.path.name.endswith(".gz"):
            self._handle = gzip.open(self.path, mode, encoding="utf-8", newline="")
        else:
            self._handle = self.path.open(mode, encoding="utf-8", newline="")
        self._writer = csv.writer(self._handle, delimiter="\t")
        if not (self.append and has_content):
            self._writer.writerow(AUDIT_HEADER)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def write(self, row: CandidateAuditRow) -> None:
        if self._writer is None:
            raise RuntimeError("CandidateAuditWriter must be opened with 'with'")
        self._writer.writerow(row.values())

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None
            self._writer = None


def write_result_rows_audit(
    results_path: Path,
    audit_path: Path,
    context: CandidateAuditContext,
    append: bool,
) -> int:
    written = 0
    with _open_text(results_path) as results_handle, CandidateAuditWriter(audit_path, append=append) as writer:
        reader = csv.DictReader(results_handle, delimiter="\t")
        for result_row in reader:
            writer.write(audit_row_from_result(result_row, context))
            written += 1
    return written


def _open_text(path: Path) -> TextIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("r", encoding="utf-8", newline="")
