from __future__ import annotations

import csv
import gzip
from pathlib import Path

from candidate_audit import (
    AUDIT_HEADER,
    CandidateAuditContext,
    acceptance_from_status,
    audit_row_from_result,
    write_result_rows_audit,
)
from candidate_sequences import write_result_rows_candidate_fasta
from cgmlst_run import RESULTS_HEADER


def test_acceptance_from_status_maps_final_call_categories() -> None:
    assert acceptance_from_status("known", "7") == "ACCEPTED_KNOWN"
    assert acceptance_from_status("registered", "1862") == "ACCEPTED_REGISTERED"
    assert acceptance_from_status("invalid", "") == "REJECTED_QC"
    assert acceptance_from_status("paralog", "") == "REJECTED_PARALOG"
    assert acceptance_from_status("low_identity", "") == "REJECTED_LOW_IDENTITY"
    assert acceptance_from_status("novel_candidate", "") == "REJECTED_NO_EXACT_ALLELE"
    assert acceptance_from_status("genome_not_found", "") == "SKIPPED_NO_HIT"


def test_audit_row_from_result_preserves_qc_and_coordinates() -> None:
    result = {
        "genome": "g1",
        "locus": "SACOL0001",
        "allele_id": "2",
        "status": "known",
        "length": "1362",
        "pident": "100.0",
        "qcov": "100.0",
        "strand": "+",
        "genome_start": "10",
        "genome_end": "1371",
        "md5": "abc",
        "qc_overall": "PASS",
        "qc_query_covered": "PASS",
        "qc_len_ok": "PASS",
        "qc_no_ambig": "PASS",
        "qc_in_frame": "PASS",
        "qc_start_codon": "PASS",
        "qc_stop_codon": "PASS",
        "qc_no_internal_stop": "PASS",
        "note": "",
    }
    context = CandidateAuditContext(
        run_id="run1",
        batch_id="batch_1",
        engine="lexicmap_ref",
        engine_round="final_results",
        query_kind="ref_seq",
    )

    row = audit_row_from_result(result, context)

    assert row.run_id == "run1"
    assert row.batch_id == "batch_1"
    assert row.acceptance_status == "ACCEPTED_KNOWN"
    assert row.canonical_allele_id == "2"
    assert row.target_start == "10"
    assert row.target_end == "1371"
    assert row.qc_overall == "PASS"


def test_write_result_rows_audit_writes_gzip_tsv(tmp_path: Path) -> None:
    results = tmp_path / "results.tsv.gz"
    with gzip.open(results, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(RESULTS_HEADER)
        writer.writerow(
            [
                "g1",
                "SACOL0001",
                "2",
                "known",
                "1362",
                "100.0",
                "100.0",
                "False",
                "+",
                "10",
                "1371",
                "abc",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "",
            ],
        )
    audit = tmp_path / "candidate_audit.tsv.gz"
    context = CandidateAuditContext(
        run_id="run1",
        batch_id="batch_1",
        engine="lexicmap_ref",
        engine_round="final_results",
        query_kind="ref_seq",
    )

    written = write_result_rows_audit(results, audit, context, append=False)

    assert written == 1
    with gzip.open(audit, "rt", encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle, delimiter="\t"))
    assert rows[0] == AUDIT_HEADER
    assert rows[1][AUDIT_HEADER.index("genome")] == "g1"
    assert rows[1][AUDIT_HEADER.index("acceptance_status")] == "ACCEPTED_KNOWN"


def test_write_result_rows_candidate_fasta_extracts_oriented_sequences(tmp_path: Path) -> None:
    merged_dir = tmp_path / "merged"
    merged_dir.mkdir()
    (merged_dir / "g1.fna").write_text(">g1\nAAACCCGGGTTT\n", encoding="utf-8")
    results = tmp_path / "results.tsv"
    with results.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(RESULTS_HEADER)
        writer.writerow(
            [
                "g1",
                "LOC_PLUS",
                "1",
                "known",
                "3",
                "100.0",
                "100.0",
                "False",
                "+",
                "4",
                "6",
                "md5plus",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "",
            ],
        )
        writer.writerow(
            [
                "g1",
                "LOC_MINUS",
                "2",
                "known",
                "3",
                "100.0",
                "100.0",
                "False",
                "-",
                "7",
                "9",
                "md5minus",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "PASS",
                "",
            ],
        )
    fasta = tmp_path / "candidate_sequences.fasta.gz"
    context = CandidateAuditContext(
        run_id="run1",
        batch_id="batch_1",
        engine="lexicmap_ref",
        engine_round="final_results",
        query_kind="ref_seq",
    )

    written = write_result_rows_candidate_fasta(results, merged_dir, fasta, context, append=False)

    assert written == 2
    with gzip.open(fasta, "rt", encoding="utf-8", newline="") as handle:
        lines = [line.strip() for line in handle if line.strip()]
    assert lines[0].startswith(">g1|LOC_PLUS|lexicmap_ref|")
    assert lines[1] == "CCC"
    assert lines[2].startswith(">g1|LOC_MINUS|lexicmap_ref|")
    assert lines[3] == "CCC"
