from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from cgmlst.contracts import (
    CANDIDATE_LEDGER_V1_COLUMNS,
    RESULT_V1_COLUMNS,
    RESULT_V2_COLUMNS,
    ContractParseError,
    parse_candidate_ledger_rows,
    parse_result_row,
    write_result_row,
)
from cgmlst.models import (
    Acceptance,
    AlignmentEvidence,
    CandidateCall,
    CandidateId,
    Engine,
    EngineRound,
    FailureReason,
    FinalCall,
    FinalStatus,
    GenomeIdentity,
    GenomeName,
    LocusId,
    QcResult,
    SchemaIdentity,
    SequenceDigest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "contract_baseline"


def test_result_v2_columns_preserve_v1_prefix_and_append_provenance() -> None:
    # Given: the Todo 1 header fixture is the legacy source of truth.
    fixture_header = (FIXTURES / "results_header_v1.tsv").read_text(encoding="utf-8").strip()
    v1_columns = tuple(fixture_header.split("\t"))

    # When: the new result contracts expose v1 and v2 headers.
    provenance_columns = RESULT_V2_COLUMNS[len(RESULT_V1_COLUMNS) :]

    # Then: v2 keeps all 21 legacy columns first and appends provenance only.
    assert RESULT_V1_COLUMNS == v1_columns
    assert RESULT_V2_COLUMNS[:21] == RESULT_V1_COLUMNS
    assert provenance_columns == (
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


def test_candidate_ledger_v1_columns_follow_plan_order() -> None:
    # Given / When: the candidate ledger contract is loaded.
    # Then: the minimum v1 columns match the reliability plan exactly.
    assert CANDIDATE_LEDGER_V1_COLUMNS == (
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


def test_model_contracts_are_frozen_and_typed() -> None:
    # Given: typed immutable identities and evidence records.
    genome = GenomeIdentity(
        genome=GenomeName("sample-a"),
        input_sha256=SequenceDigest("0" * 64),
    )
    schema = SchemaIdentity(
        schema_fingerprint=SequenceDigest("1" * 64),
        schema_code="ecoli",
    )
    evidence = AlignmentEvidence(
        contig="contig-1",
        contig_start=10,
        contig_end=120,
        strand="+",
        alignment_cigar="110M",
        alignment_score=215,
    )
    qc = QcResult(
        overall=True,
        query_covered=True,
        length_ok=True,
        no_ambig=True,
        in_frame=True,
        start_codon=True,
        stop_codon=True,
        no_internal_stop=True,
    )

    # When: a candidate record is assembled from the typed parts.
    candidate = CandidateCall(
        candidate_id=CandidateId("2" * 64),
        genome=genome,
        schema=schema,
        locus=LocusId("abcZ"),
        engine=Engine.LEXICMAP,
        engine_round=EngineRound.PASS1,
        query_id="abcZ_1",
        query_allele_id="1",
        raw_subject="pseudo|contig-1",
        pseudogenome_start=10,
        pseudogenome_end=120,
        reconstructed_length=110,
        sequence_md5="d41d8cd98f00b204e9800998ecf8427e",
        sequence_sha256=SequenceDigest("3" * 64),
        alignment=evidence,
        qc=qc,
        acceptance=Acceptance.ACCEPTED,
        failure_reason=FailureReason.NONE,
        decision_reason="exact_known",
        physical_cluster_id="cluster-1",
        selected=True,
    )

    # Then: model fields keep semantic types and cannot be mutated.
    assert candidate.genome.genome == GenomeName("sample-a")
    assert candidate.engine is Engine.LEXICMAP
    with pytest.raises(FrozenInstanceError):
        candidate.decision_reason = "changed"


def test_result_v2_writer_and_reader_round_trip_every_final_status() -> None:
    # Given: one final call for every closed status variant.
    calls = tuple(
        FinalCall(
            genome=GenomeIdentity(
                genome=GenomeName(f"sample-{status.value}"),
                input_sha256=SequenceDigest("4" * 64),
            ),
            schema=SchemaIdentity(
                schema_fingerprint=SequenceDigest("5" * 64),
                schema_code="ecoli",
            ),
            locus=LocusId("abcZ"),
            allele_id="1" if status in {FinalStatus.KNOWN, FinalStatus.REGISTERED} else "",
            status=status,
            length=110,
            pident="100.000",
            qcov="100.000",
            extended=False,
            strand="+",
            genome_start=10,
            genome_end=120,
            md5="d41d8cd98f00b204e9800998ecf8427e",
            qc=QcResult(
                overall=status in {FinalStatus.KNOWN, FinalStatus.REGISTERED},
                query_covered=True,
                length_ok=True,
                no_ambig=True,
                in_frame=True,
                start_codon=True,
                stop_codon=True,
                no_internal_stop=True,
            ),
            note="",
            contig="contig-1",
            contig_start=10,
            contig_end=120,
            engine=Engine.LEXICMAP,
            engine_round=EngineRound.PASS1,
            candidate_id=CandidateId("6" * 64),
            alignment_cigar="110M",
            alignment_score=220,
            decision_reason=status.value,
            sequence_sha256=SequenceDigest("7" * 64),
        )
        for status in FinalStatus
    )

    # When: each call is written as v2 and parsed back.
    parsed = tuple(parse_result_row(RESULT_V2_COLUMNS, write_result_row(call, version=2)) for call in calls)

    # Then: the observable contract survives the round trip for every status.
    assert tuple(call.status for call in parsed) == tuple(FinalStatus)
    assert parsed[0].contig == "contig-1"
    assert parsed[0].schema.schema_fingerprint == SequenceDigest("5" * 64)
    assert parsed[0].sequence_sha256 == SequenceDigest("7" * 64)


def test_result_v1_reader_uses_explicit_unknown_provenance() -> None:
    # Given: a legacy v1 row with no provenance columns.
    row = (
        "sample-a",
        "abcZ",
        "1",
        "known",
        "110",
        "100.000",
        "100.000",
        "False",
        "+",
        "10",
        "120",
        "d41d8cd98f00b204e9800998ecf8427e",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "",
    )

    # When: the v1 row crosses the parser boundary.
    call = parse_result_row(RESULT_V1_COLUMNS, row)

    # Then: provenance is explicitly unknown or empty, never fabricated.
    assert call.schema.schema_fingerprint == SequenceDigest("unknown")
    assert call.genome.input_sha256 == SequenceDigest("unknown")
    assert call.contig == ""
    assert call.engine is Engine.UNKNOWN
    assert call.engine_round is EngineRound.UNKNOWN
    assert call.candidate_id == CandidateId("")
    assert call.sequence_sha256 == SequenceDigest("")


def test_result_parser_rejects_unknown_version_and_invalid_coordinates() -> None:
    # Given: a v2 row with an unsupported schema version and one with bad coordinates.
    valid_call = FinalCall(
        genome=GenomeIdentity(genome=GenomeName("sample-a"), input_sha256=SequenceDigest("8" * 64)),
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("9" * 64), schema_code="ecoli"),
        locus=LocusId("abcZ"),
        allele_id="",
        status=FinalStatus.MISSING,
        length=0,
        pident="",
        qcov="",
        extended=False,
        strand="",
        genome_start=0,
        genome_end=0,
        md5="",
        qc=QcResult.empty(),
        note="",
        contig="contig-1",
        contig_start=50,
        contig_end=40,
        engine=Engine.UNKNOWN,
        engine_round=EngineRound.UNKNOWN,
        candidate_id=CandidateId(""),
        alignment_cigar="",
        alignment_score=0,
        decision_reason="missing",
        sequence_sha256=SequenceDigest(""),
    )
    bad_version_row = list(write_result_row(valid_call, version=2))
    bad_version_row[RESULT_V2_COLUMNS.index("results_schema_version")] = "3"

    # When / Then: both malformed inputs fail at the boundary.
    with pytest.raises(ContractParseError, match="unsupported results schema version"):
        parse_result_row(RESULT_V2_COLUMNS, tuple(bad_version_row))
    with pytest.raises(ContractParseError, match="invalid coordinate interval"):
        parse_result_row(RESULT_V2_COLUMNS, write_result_row(valid_call, version=2))


def test_candidate_ledger_parser_rejects_duplicate_candidate_ids() -> None:
    # Given: two candidate ledger rows with the same stable candidate id.
    row = (
        "1",
        "run-1",
        "batch-1",
        "sample-a",
        "a" * 64,
        "abcZ",
        "b" * 64,
        "lexicmap",
        "pass1",
        "abcZ_1",
        "1",
        "pseudo|contig-1",
        "10",
        "120",
        "contig-1",
        "10",
        "120",
        "+",
        "100.000",
        "100.000",
        "250.0",
        "220",
        "110M",
        "110",
        "d41d8cd98f00b204e9800998ecf8427e",
        "c" * 64,
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "PASS",
        "cluster-1",
        "accepted",
        "exact_known",
        "true",
    )

    # When / Then: duplicate candidate ids are rejected during ledger parsing.
    with pytest.raises(ContractParseError, match="duplicate candidate_id"):
        parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, (row, row))
