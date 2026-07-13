from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import cgmlst_run
import pytest
from blastn_fallback import BlastnHit, BlastnOptions
from cgmlst.models import (
    CandidateCall,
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
    import logging
    from pathlib import Path

EXPECTED_ZERO = 0
EXPECTED_ONE = 1


def _options() -> BlastnOptions:
    return BlastnOptions(
        mode="auto",
        blastn_bin=None,
        tools_dir=None,
        word_size=11,
        reward=1,
        penalty=-1,
        gapopen=5,
        gapextend=2,
        max_target_seqs=20,
        scope="unresolved",
    )


def _write_results(path: Path) -> None:
    row = dict.fromkeys(cgmlst_run.RESULTS_HEADER, "")
    row.update({"genome": "g1", "locus": "LOC1", "status": "low_identity"})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=cgmlst_run.RESULTS_HEADER)
        writer.writeheader()
        writer.writerow(row)


def _read_result(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    assert len(rows) == EXPECTED_ONE
    return rows[0]


def _hit() -> BlastnHit:
    return BlastnHit(
        genome="g1",
        locus="LOC1",
        pident=99.0,
        qcov=100.0,
        bitscore=250.0,
        evalue="1e-50",
        qlen=41,
        alen=41,
        qstart=1,
        qend=41,
        sstart=100,
        send=140,
        strand="+",
    )


def _resolver_final() -> FinalCall:
    qc = QcResult.empty()
    genome = GenomeIdentity(genome=GenomeName("g1"), input_sha256=SequenceDigest("input"))
    schema = SchemaIdentity(schema_fingerprint=SequenceDigest("schema"), schema_code="test")
    return FinalCall(
        genome=genome,
        schema=schema,
        locus=LocusId("LOC1"),
        allele_id="resolver_only_99",
        status=FinalStatus.KNOWN,
        length=41,
        pident="100.000",
        qcov="100.000",
        extended=False,
        strand="+",
        genome_start=100,
        genome_end=140,
        md5="",
        qc=qc,
        note="",  # exercise the 'or "blastn_fallback_resolved"' marker in updates
        contig="contig1",
        contig_start=100,
        contig_end=140,
        engine=Engine.BLASTN,
        engine_round=EngineRound.BLASTN,
        candidate_id=CandidateId("9" * 64),
        alignment_cigar="41M",
        alignment_score=999,
        decision_reason="resolver_should_be_ignored",
        sequence_sha256=SequenceDigest("9" * 64),
    )


def _legacy_row() -> list[str]:
    row = dict.fromkeys(cgmlst_run.RESULTS_HEADER, "")
    row.update(
        {
            "genome": "g1",
            "locus": "LOC1",
            "allele_id": "legacy_7",
            "status": "known",
            "pident": "99.000",
            "qcov": "100.000",
            "strand": "+",
            "genome_start": "100",
            "genome_end": "140",
            "note": "legacy_type_one_hit",
        }
    )
    return [row[key] for key in cgmlst_run.RESULTS_HEADER]


@pytest.mark.parametrize(
    ("resolver_output", "expected_typed", "expected_allele_id", "expected_status", "expected_note"),
    [
        pytest.param(
            (_resolver_final(),),
            EXPECTED_ONE,
            "resolver_only_99",
            "known",
            "blastn_fallback_resolved",
            id="resolver-emits-update",
        ),
        pytest.param(
            (),
            EXPECTED_ZERO,
            "",
            "low_identity",
            "",
            id="resolver-omits-update",
        ),
    ],
)
def test_blastn_stage_uses_only_resolver_updates_for_blastn_adapter_pairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resolver_output: tuple[FinalCall, ...],
    expected_typed: int,
    expected_allele_id: str,
    expected_status: str,
    expected_note: str,
) -> None:
    # Given an unresolved pair that emits a BLASTN candidate.
    pair = ("g1", "LOC1")
    resolver_seen: list[list[CandidateCall]] = []
    legacy_call_count = EXPECTED_ZERO

    results = tmp_path / "results.tsv"
    untyped = tmp_path / "untyped.tsv"
    ref_fasta = tmp_path / "ref.fasta"
    merged_dir = tmp_path / "merged"
    alleles_dir = tmp_path / "alleles"
    work_dir = tmp_path / "work"
    merged_dir.mkdir()
    alleles_dir.mkdir()
    _write_results(results)
    untyped.write_text("genome\tlocus\ng1\tLOC1\n", encoding="utf-8")
    ref_fasta.write_text(">LOC1\nATGC\n", encoding="utf-8")

    def fake_collect(
        results_path: Path,
        untyped_path: Path,
        genome_ids: set[str],
        ref_loci: set[str],
        scope: str,
    ) -> set[tuple[str, str]]:
        _ = (results_path, untyped_path, genome_ids, ref_loci, scope)
        return {pair}

    def fake_run(
        pairs: set[tuple[str, str]],
        merged_path: Path,
        reference_path: Path,
        work_path: Path,
        options: BlastnOptions,
        logger: logging.Logger,
        *,
        explicit_blastn: str | None = None,
    ) -> dict[tuple[str, str], list[BlastnHit]]:
        _ = (pairs, merged_path, reference_path, work_path, options, logger, explicit_blastn)
        return {pair: [_hit()]}

    def fake_resolve(calls: list[CandidateCall]) -> list[FinalCall]:
        resolver_seen.append(calls)
        return list(resolver_output)

    def fake_type_one_hit(
        row: cgmlst_run.HitRow,
        gseq: str | None,
        locus_info_entry: cgmlst_run.LocusInfo,
        lmdb_lookup: cgmlst_run.LmdbLookup | None,
        overlay_dir: Path | None,
        min_identity: float,
        alleles_path: Path,
    ) -> tuple[list[str], dict[str, str] | None]:
        nonlocal legacy_call_count
        _ = (row, gseq, locus_info_entry, lmdb_lookup, overlay_dir, min_identity, alleles_path)
        legacy_call_count += 1
        return _legacy_row(), None

    def fake_load_genomes(merged_path: Path, genomes: set[str]) -> dict[str, str]:
        _ = (merged_path, genomes)
        return {"g1": "A" * 200}

    def fake_load_locus_info(
        alleles_path: Path,
        locus: str,
        *,
        novel_trust_catalog_qc: bool,
    ) -> cgmlst_run.LocusInfo:
        _ = (alleles_path, locus, novel_trust_catalog_qc)
        return cgmlst_run.LocusInfo(
            starts=set(),
            stops=set(),
            is_full_cds=False,
            allele_lengths=set(),
            valid_lengths=set(),
        )

    def fake_load_lmdb(alleles_path: Path, locus: str) -> None:
        _ = (alleles_path, locus)

    monkeypatch.setattr(cgmlst_run, "collect_blastn_pairs", fake_collect)
    monkeypatch.setattr(cgmlst_run, "run_blastn_fallback_search", fake_run)
    monkeypatch.setattr(cgmlst_run, "_resolve_candidates", fake_resolve)
    monkeypatch.setattr(cgmlst_run, "_load_genome_sequences_for", fake_load_genomes)
    monkeypatch.setattr(cgmlst_run, "load_locus_info", fake_load_locus_info)
    monkeypatch.setattr(cgmlst_run, "load_allele_lmdb", fake_load_lmdb)
    monkeypatch.setattr(cgmlst_run, "_type_one_hit", fake_type_one_hit)

    # When the BLASTN stage resolves the emitted candidate calls.
    typed = cgmlst_run.stage_blastn_fallback(
        results,
        untyped,
        [tmp_path / "g1.fasta"],
        merged_dir,
        alleles_dir,
        ref_fasta,
        work_dir,
        options=_options(),
        min_identity=90.0,
        overlay_dir=None,
        novel_registry=None,
        register_novel=False,
        novel_lmdb=False,
        novel_trust_catalog_qc=False,
        novel_warn_identity=99.0,
    )

    # Then only a resolver-emitted FinalCall may update the result row.
    result = _read_result(results)
    assert typed == expected_typed
    assert len(resolver_seen) == EXPECTED_ONE
    assert len(resolver_seen[0]) == EXPECTED_ONE
    assert legacy_call_count == EXPECTED_ZERO
    assert result["allele_id"] == expected_allele_id
    assert result["status"] == expected_status
    assert (result.get("note") or "") == expected_note
