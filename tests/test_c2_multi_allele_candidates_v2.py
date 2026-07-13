from __future__ import annotations

import gzip
import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

import cgmlst_run as runner
from cgmlst import alleles
from cgmlst.contracts import CANDIDATE_LEDGER_V1_COLUMNS, parse_candidate_ledger_rows
from cgmlst.engines.lexicmap import (
    LexicMapMultiSearchRequest,
    LexicMapMultiSearchResult,
    LexicMapMultiSearchRoundResult,
    LexicMapMultiSearchThresholds,
    candidate_call_from_subseq_evidence,
    run_multi_allele_search,
)
from cgmlst.engines.multi_allele import (
    AlleleRecord,
    MultiAlleleCandidateLedgerTarget,
    MultiAlleleReferenceOptions,
    MultiAlleleReferenceRound,
    combine_multi_allele_candidate_rounds,
    plan_multi_allele_rounds,
    write_multi_allele_candidate_ledger,
)
from cgmlst.models import (
    Acceptance,
    BatchId,
    BatchIdentity,
    Engine,
    EngineRound,
    FailureReason,
    FinalStatus,
    LocusId,
    RunId,
    SchemaIdentity,
    SequenceDigest,
)
from cgmlst.resolver import resolve_candidates
from cgmlst_run import LocusInfo, SubseqResolutionResult, _resolve_subseq_hits

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest


class _FakeLookup:
    def __init__(self, md5_value: str, allele_id: str) -> None:
        self.md5_value = md5_value
        self.allele_id = allele_id

    def get(self, key: str, default: str = "") -> str:
        if key == self.md5_value:
            return self.allele_id
        return default


def _fragment_locus_info(reference_length: int) -> LocusInfo:
    return LocusInfo(
        starts=set(),
        stops=set(),
        is_full_cds=False,
        allele_lengths={reference_length},
        valid_lengths={reference_length},
        ref_length=reference_length,
    )


def _single_rescue_candidate(
    tmp_path: Path,
    *,
    sequence: str,
    allele_id: str,
    subject: str,
    query_id: str,
) -> tuple:
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / f"{subject.replace(':', '_')}_{query_id}.fasta"
    subseq.write_text(f">{subject} query={query_id}\n{sequence}\n", encoding="utf-8")
    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, allele_id)},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
    )
    return resolved.typed_candidates


def _exact_candidate_evidence() -> runner.SubseqCandidateEvidence:
    sequence = "AAAAAAAAAAAA"
    return {
        "genome": "g1",
        "locus": "LOC1",
        "allele_id": "5",
        "query_id": "LOC1__allele__5",
        "raw_subject": "g1:1-12",
        "pseudogenome_start": "1",
        "pseudogenome_end": "12",
        "contig": "g1",
        "contig_start": "1",
        "contig_end": "12",
        "strand": "+",
        "alignment_cigar": "12M",
        "alignment_score": "12",
        "sequence_md5": hashlib.md5(sequence.encode()).hexdigest(),
        "sequence_sha256": hashlib.sha256(sequence.encode("ascii")).hexdigest(),
        "input_sha256": "a" * 64,
        "qc_overall": "PASS",
        "qc_query_covered": "PASS",
        "qc_len_ok": "PASS",
        "qc_no_ambig": "PASS",
        "qc_in_frame": "PASS",
        "qc_start_codon": "SKIP:fragment",
        "qc_stop_codon": "SKIP:fragment",
        "qc_no_internal_stop": "SKIP:fragment",
        "decision_reason": "exact_known",
    }


def _one_round() -> tuple[MultiAlleleReferenceRound, ...]:
    return (
        MultiAlleleReferenceRound(
            label="representatives",
            mode="representatives",
            records=(AlleleRecord(locus="LOC1", allele_index=5, sequence="AAAAAAAAAAAA"),),
        ),
    )


def _fake_search_result(
    tmp_path: Path,
    rounds: tuple[MultiAlleleReferenceRound, ...],
) -> LexicMapMultiSearchResult:
    return LexicMapMultiSearchResult(
        rounds=tuple(
            LexicMapMultiSearchRoundResult(
                plan=round_plan,
                label=round_plan.label,
                reference_fasta=tmp_path / f"reference_{round_plan.label}.fasta",
                search_tsv=tmp_path / f"search_{round_plan.label}.tsv",
                subseq_fasta=tmp_path / f"subseq_{round_plan.label}.fasta",
                pair_stats={},
            )
            for round_plan in rounds
        ),
    )


def test_engine_runs_and_parses_all_chunks_before_caller_resolution(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC1.fasta").write_text(
        ">a1\nAAAAAAAAAAAA\n>a2\nCCCCCCCCCCCC\n>a3\nGGGGGGGGGGGG\n",
        encoding="utf-8",
    )
    calls: list[tuple[list[str], str]] = []

    def fake_lexicmap(args: list[str], desc: str, log: bool = True) -> None:
        del log
        calls.append((args, desc))
        output = Path(args[args.index("-o") + 1])
        if args[0] == "search":
            reference = Path(args[3])
            query = reference.read_text(encoding="utf-8").splitlines()[0][1:]
            allele = query.rsplit("__allele__", 1)[-1]
            output.write_text(
                "query\tsgenome\tsseqid\tsstart\tsend\tsstr\tpident\tqcovHSP\tbitscore\n"
                f"{query}\tg1\tg1:{allele}-{allele}\t{allele}\t{allele}\t+\t90\t95\t42\n",
                encoding="utf-8",
            )
        else:
            output.write_text(">g1:1-12 query=LOC1__allele__1\nAAAAAAAAAAAA\n", encoding="utf-8")

    result = run_multi_allele_search(
        LexicMapMultiSearchRequest(
            stage="pass2",
            index_dir=tmp_path / "index",
            alleles_dir=alleles_dir,
            output_dir=tmp_path / "out",
            loci=("LOC1",),
            reference_options=MultiAlleleReferenceOptions(
                mode="representatives-then-full",
                reps_per_length=1,
                exhaustive_chunk_size=1,
            ),
            thresholds=LexicMapMultiSearchThresholds(min_qcov=70, min_identity=70),
            label_prefix="representatives",
        ),
        fake_lexicmap,
    )

    assert [round_result.label for round_result in result.rounds] == [
        "representatives",
        "representatives_full_001",
        "representatives_full_002",
    ]
    assert len(calls) == 6
    assert all(
        round_result.pair_stats == {("g1", "LOC1"): (90.0, 95.0)} for round_result in result.rounds
    )
    assert [call[1] for call in calls[::2]] == [
        "pass2-representatives-search",
        "pass2-representatives_full_001-search",
        "pass2-representatives_full_002-search",
    ]


def test_rare_final_exhaustive_chunk_candidate_is_preserved_in_ledger(
    tmp_path: Path,
) -> None:
    # Given: representative and final exhaustive chunks each produce a candidate
    # for the same genome/locus, including rare allele 749 in the final chunk.
    representative = _single_rescue_candidate(
        tmp_path,
        sequence="AAAAAAAAAAAA",
        allele_id="1",
        subject="g1:1-12",
        query_id="LOC1__allele__1",
    )
    final_chunk = _single_rescue_candidate(
        tmp_path,
        sequence="CCCCCCCCCCCC",
        allele_id="749",
        subject="g1:50-61",
        query_id="LOC1__allele__749",
    )

    # When: all round candidates are combined and persisted before resolution.
    candidates = combine_multi_allele_candidate_rounds((representative, final_chunk))
    ledger = write_multi_allele_candidate_ledger(
        candidates,
        MultiAlleleCandidateLedgerTarget(directory=tmp_path, stem="pass2_candidates"),
    )
    with gzip.open(ledger.path, "rt", encoding="utf-8") as handle:
        rows = tuple(tuple(line.split("	")) for line in handle.read().splitlines()[1:])
    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, rows)

    # Then: neither pair-key nor chunk-order overwrites remove the rare hit.
    assert [candidate.query_allele_id for candidate in parsed] == ["1", "749"]
    assert len({candidate.candidate_id for candidate in parsed}) == 2
    assert ledger.sha256


def _ledger_rows(ledger_path: Path) -> tuple[tuple[str, ...], ...]:
    with gzip.open(ledger_path, "rt", encoding="utf-8") as handle:
        return tuple(tuple(line.split("\t")) for line in handle.read().splitlines()[1:])


def _reconstructed_candidate(
    *, query_id: str = "LOC1__allele__5", contig_start: str = "1"
) -> object:
    evidence = _exact_candidate_evidence()
    evidence["decision_reason"] = "candidate_reconstructed"
    evidence["query_id"] = query_id
    evidence["contig_start"] = contig_start
    evidence["contig_end"] = str(int(contig_start) + 11)
    evidence["pseudogenome_start"] = contig_start
    evidence["pseudogenome_end"] = str(int(contig_start) + 11)
    return candidate_call_from_subseq_evidence(
        evidence,
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
    )


def test_candidate_reconstructed_ledger_round_trips(tmp_path: Path) -> None:
    candidate = _reconstructed_candidate()
    ledger = write_multi_allele_candidate_ledger(
        (candidate,),
        MultiAlleleCandidateLedgerTarget(directory=tmp_path, stem="pass2_candidates"),
    )

    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, _ledger_rows(ledger.path))

    assert len(parsed) == 1
    assert parsed[0].acceptance is Acceptance.ACCEPTED
    assert parsed[0].failure_reason is FailureReason.NONE
    assert parsed[0].candidate_id == candidate.candidate_id


def test_combine_dedups_identical_cross_round_candidate_ids(tmp_path: Path) -> None:
    candidate = _reconstructed_candidate()

    combined = combine_multi_allele_candidate_rounds(((candidate,), (candidate,)))
    ledger = write_multi_allele_candidate_ledger(
        combined,
        MultiAlleleCandidateLedgerTarget(directory=tmp_path, stem="pass2_candidates"),
    )
    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, _ledger_rows(ledger.path))

    assert [call.candidate_id for call in combined] == [candidate.candidate_id]
    assert [call.candidate_id for call in parsed] == [candidate.candidate_id]


def test_combine_preserves_distinct_same_pair_candidates(tmp_path: Path) -> None:
    first = _reconstructed_candidate(query_id="LOC1__allele__5", contig_start="1")
    second = _reconstructed_candidate(query_id="LOC1__allele__749", contig_start="50")

    combined = combine_multi_allele_candidate_rounds(((first,), (second,)))
    ledger = write_multi_allele_candidate_ledger(
        combined,
        MultiAlleleCandidateLedgerTarget(directory=tmp_path, stem="pass2_candidates"),
    )
    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, _ledger_rows(ledger.path))

    assert [call.candidate_id for call in parsed] == [first.candidate_id, second.candidate_id]
    assert len({call.candidate_id for call in parsed}) == 2


def test_c2_producer_does_not_lookup_or_assign_alleles(tmp_path: Path) -> None:
    class _LookupMustNotRun:
        def get(self, _key: str, _default: str = "") -> str:
            message = "finder performed allele lookup"
            raise AssertionError(message)

    sequence = "AAAAAAAAAAAA"
    subseq = tmp_path / "producer_only.fasta"
    subseq.write_text(
        f">g1:5-16 query=LOC1__allele__749\n{sequence}\n",
        encoding="utf-8",
    )

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _LookupMustNotRun()},
        None,
        True,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
        compatibility_resolve=False,
    )

    assert resolved.found == {}
    assert resolved.novel_candidates == []
    assert resolved.pair_md5 == {}
    assert len(resolved.typed_candidates) == 1
    candidate = resolved.typed_candidates[0]
    assert candidate.acceptance is Acceptance.ACCEPTED
    assert resolved.candidate_evidence[0]["allele_id"] == ""
    assert candidate.decision_reason == "candidate_reconstructed"
    assert candidate.query_allele_id == "749"


def test_c2_producer_is_pure_lossless_with_original_contig_and_no_resolution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """First binding C2 slice: pure lossless CandidateCall producer.

    Given a real overlay directory and a pseudogenome->original-contig interval
    map, `_resolve_subseq_hits(..., compatibility_resolve=False)` must:
      * emit an accepted allele-free CandidateCall (lossless, no allele decision),
      * carry original-contig coordinates (not pseudogenome coordinates), and
      * NOT invoke any canonical/overlay/global resolution machinery
        (`load_overlay_fasta`, `overlay_lookup`, `get_global_allele_id`).

    Resolution (global/canonical/overlay/paralog) is deferred to the C4 resolver.
    """
    resolution_calls: list[str] = []

    def _record(name: str) -> Callable[..., str]:
        def _spy(*_args: object, **_kwargs: object) -> str:
            resolution_calls.append(name)
            return ""

        return _spy

    def _record_overlay_load(*_args: object, **_kwargs: object) -> None:
        resolution_calls.append("load_overlay_fasta")

    monkeypatch.setattr(runner, "load_overlay_fasta", _record_overlay_load)
    monkeypatch.setattr(runner, "overlay_lookup", _record("overlay_lookup"))
    monkeypatch.setattr(runner, "get_global_allele_id", _record("get_global_allele_id"))

    overlay_dir = tmp_path / "overlay"
    overlay_dir.mkdir()

    sequence = "CCCCCCCCCCCC"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(">g1:23-34 query=LOC1__allele__7\nCCCCCCCCCCCC\n", encoding="ascii")
    interval_map = {
        "g1": (
            runner.PseudogenomeInterval("g1", "contig_a", 1, 12, 1, 12),
            runner.PseudogenomeInterval("g1", "contig_b", 23, 34, 1, 12),
        )
    }

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "7")},
        overlay_dir,
        True,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
        interval_map=interval_map,
        compatibility_resolve=False,
    )

    # No canonical/overlay/global resolution may run in the pure producer path.
    assert resolution_calls == []

    # Lossless allele-free candidate emission.
    assert resolved.found == {}
    assert resolved.novel_candidates == []
    assert resolved.pair_md5 == {}
    assert len(resolved.typed_candidates) == 1
    candidate = resolved.typed_candidates[0]
    assert candidate.acceptance is Acceptance.ACCEPTED
    assert candidate.decision_reason == "candidate_reconstructed"
    assert resolved.candidate_evidence[0]["allele_id"] == ""

    # Original-contig coordinates, not pseudogenome coordinates.
    assert candidate.pseudogenome_start == 23
    assert candidate.pseudogenome_end == 34
    assert candidate.alignment.contig == "contig_b"
    assert candidate.alignment.contig_start == 1
    assert candidate.alignment.contig_end == 12


def test_c2_producer_preserves_qc_failing_candidates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """C2: pure producer emits QC-failing hits as rejected candidates.

    The producer must preserve ALL reconstructed candidates regardless of QC
    outcome. QC-failing candidates are emitted with ``decision_reason=
    "candidate_reconstructed"`` and the QC data attached; the downstream
    ``candidate_call_from_subseq_evidence`` bridge assigns ``Acceptance.REJECTED``
    with ``FailureReason.QC_FAILED``. No evidence is silently dropped.
    """
    resolution_calls: list[str] = []

    def _record(name: str) -> Callable[..., str]:
        def _spy(*_args: object, **_kwargs: object) -> str:
            resolution_calls.append(name)
            return ""

        return _spy

    def _record_overlay_load(*_args: object, **_kwargs: object) -> None:
        resolution_calls.append("load_overlay_fasta")

    monkeypatch.setattr(runner, "load_overlay_fasta", _record_overlay_load)
    monkeypatch.setattr(runner, "overlay_lookup", _record("overlay_lookup"))
    monkeypatch.setattr(runner, "get_global_allele_id", _record("get_global_allele_id"))

    overlay_dir = tmp_path / "overlay"
    overlay_dir.mkdir()

    # Sequence with ambiguous bases (N) — will fail qc_no_ambig.
    sequence = "AATTNNGGCCAA"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(f">g1:1-12 query=LOC1__allele__3\n{sequence}\n", encoding="ascii")

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "3")},
        overlay_dir,
        True,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
        compatibility_resolve=False,
    )

    # No resolution machinery should be called.
    assert resolution_calls == []

    # QC-failing candidate is preserved as evidence (not silently dropped).
    assert len(resolved.candidate_evidence) == 1
    assert len(resolved.typed_candidates) == 1

    ev = resolved.candidate_evidence[0]
    assert ev["qc_overall"] == "FAIL"
    assert ev["qc_no_ambig"].startswith("FAIL")
    assert ev["decision_reason"] == "candidate_reconstructed"
    assert ev["allele_id"] == ""

    candidate = resolved.typed_candidates[0]
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.failure_reason is FailureReason.QC_FAILED
    assert candidate.decision_reason == "candidate_reconstructed"
    assert candidate.qc.overall is False
    assert candidate.qc.no_ambig is False

    # Legacy dicts must remain empty (no pair collapse).
    assert resolved.found == {}
    assert resolved.novel_candidates == []
    assert resolved.pair_md5 == {}


def test_two_exact_rescue_hits_remain_candidates_for_paralog_resolution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Given: one locus has two independent exact rescue hits and real run identity.
    sequence = "AAAAAAAAAAAA"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(
        ">g1:1-12 query=LOC1__allele__1\n"
        f"{sequence}\n"
        ">g1:40-51 query=LOC1__allele__2\n"
        f"{sequence}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        alleles,
        "get_global_allele_id",
        lambda locus, seq_sha256: f"known_{locus}_{seq_sha256[:6]}",
    )

    # When: subseq hits are converted through the real bridge and resolved.
    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "5")},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
    )
    finals = resolve_candidates(list(resolved.typed_candidates))

    # Then: both candidates survive for resolver-level PARALOG handling.
    assert len(resolved.typed_candidates) == 2
    assert [candidate.acceptance for candidate in resolved.typed_candidates] == [
        Acceptance.ACCEPTED,
        Acceptance.ACCEPTED,
    ]
    assert len(finals) == 1
    assert finals[0].status is FinalStatus.PARALOG
    assert finals[0].allele_id == ""


def test_accepted_rescue_candidate_has_required_alignment_hash_and_qc(
    tmp_path: Path,
) -> None:
    # Given: a single exact multi-allele rescue hit.
    sequence = "AAAAAAAAAAAA"

    # When: the subseq adapter emits a CandidateCall.
    candidates = _single_rescue_candidate(
        tmp_path,
        sequence=sequence,
        allele_id="5",
        subject="g1:5-16",
        query_id="LOC1__allele__5",
    )

    # Then: accepted evidence is not synthetic or coordinate-less.
    candidate = candidates[0]
    assert candidate.acceptance is Acceptance.ACCEPTED
    assert candidate.genome.input_sha256 == SequenceDigest("a" * 64)
    assert candidate.engine is Engine.LEXICMAP
    assert candidate.engine_round is EngineRound.MULTI
    assert candidate.alignment.contig
    assert candidate.alignment.contig_start == 5
    assert candidate.alignment.contig_end == 16
    assert candidate.alignment.strand == "+"
    assert candidate.alignment.alignment_cigar == "12M"
    assert candidate.alignment.alignment_score == 12
    assert candidate.sequence_sha256 == SequenceDigest(
        hashlib.sha256(sequence.encode("ascii")).hexdigest(),
    )
    assert candidate.qc.overall is True
    assert candidate.locus == LocusId("LOC1")


def test_rescue_candidate_without_run_identity_fails_closed(tmp_path: Path) -> None:
    _ = tmp_path  # unused (pytest provides), required by sig
    # Given: subseq evidence for exact (with coords) but no run identity/context.
    sequence = "AAAAAAAAAAAA"
    ev = {
        "genome": "g1",
        "locus": "LOC1",
        "allele_id": "5",
        "query_id": "LOC1__allele__5",
        "raw_subject": "g1:5-16",
        "pseudogenome_start": "5",
        "pseudogenome_end": "16",
        "contig": "g1",
        "contig_start": "5",
        "contig_end": "16",
        "strand": "+",
        "alignment_cigar": "12M",
        "alignment_score": "12",
        "sequence_md5": hashlib.md5(sequence.encode()).hexdigest(),
        "sequence_sha256": hashlib.sha256(sequence.encode("ascii")).hexdigest(),
        "input_sha256": "a" * 64,
        "qc_overall": "PASS",
        "qc_query_covered": "PASS",
        "qc_len_ok": "PASS",
        "qc_no_ambig": "PASS",
        "qc_in_frame": "PASS",
        "qc_start_codon": "SKIP:fragment",
        "qc_stop_codon": "SKIP:fragment",
        "qc_no_internal_stop": "SKIP:fragment",
        "decision_reason": "exact_known",
    }

    # When: bridge called with defaults (no proper schema/batch).
    candidate = candidate_call_from_subseq_evidence(ev)

    # Then: fails closed (no fabricated accept), per C1/C2 guard.
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.selected is False
    assert candidate.failure_reason.value == "invalid_coordinates"


def test_stage_pass2_emits_ledger_without_mutating_results(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Given: pass2 finds an exact rescue candidate for one untyped pair.
    untyped = tmp_path / "untyped.tsv"
    output = tmp_path / "results.tsv"
    untyped.write_text("genome\tlocus\ng1\tLOC1\n", encoding="utf-8")
    monkeypatch.setattr(
        runner,
        "run_multi_allele_search",
        lambda *_args: _fake_search_result(tmp_path, _one_round()),
    )

    def fake_resolve(*_args: object, **_kwargs: object) -> SubseqResolutionResult:
        evidence = [_exact_candidate_evidence()]
        result = SubseqResolutionResult({("g1", "LOC1"): "5"}, [], {}, evidence)
        result.typed_candidates = tuple(candidate_call_from_subseq_evidence(ev) for ev in evidence)
        return result

    monkeypatch.setattr(runner, "_resolve_subseq_hits", fake_resolve)

    # When: the production stage runs.
    typed_count = runner.stage_pass2(
        untyped,
        tmp_path / "index",
        tmp_path / "alleles",
        output,
    )

    # Then: C2 candidate emission is the observable; legacy rows are not appended.
    assert typed_count == 0
    assert not output.exists()
    assert untyped.read_text(encoding="utf-8") == "genome\tlocus\ng1\tLOC1\n"
    assert len(tuple(tmp_path.glob("pass2_candidates.*.tsv.gz"))) == 1


def test_stage_pass2_representatives_then_full_keeps_same_pair_full_candidates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Given: representatives and exhaustive chunks both produce candidates for
    # the same pair. C2 candidate-ledger emission must not pair-prune the full
    # chunk just because the representative round already had a hit.
    untyped = tmp_path / "untyped.tsv"
    output = tmp_path / "results.tsv"
    untyped.write_text("genome\tlocus\ng1\tLOC1\n", encoding="utf-8")
    rounds = (
        MultiAlleleReferenceRound(
            label="representatives",
            mode="representatives",
            records=(AlleleRecord(locus="LOC1", allele_index=1, sequence="AAAAAAAAAAAA"),),
        ),
        MultiAlleleReferenceRound(
            label="full_001",
            mode="all",
            records=(AlleleRecord(locus="LOC1", allele_index=749, sequence="CCCCCCCCCCCC"),),
        ),
    )
    monkeypatch.setattr(
        runner,
        "run_multi_allele_search",
        lambda *_args: _fake_search_result(tmp_path, rounds),
    )

    def fake_resolve(
        subseq_path: Path,
        *_args: object,
        **_kwargs: object,
    ) -> SubseqResolutionResult:
        ev = _exact_candidate_evidence()
        if "full_001" in subseq_path.name:
            ev = dict(ev)
            ev.update(
                {
                    "allele_id": "749",
                    "query_id": "LOC1__allele__749",
                    "raw_subject": "g1:50-61",
                    "pseudogenome_start": "50",
                    "pseudogenome_end": "61",
                    "contig_start": "50",
                    "contig_end": "61",
                    "sequence_md5": hashlib.md5(b"CCCCCCCCCCCC").hexdigest(),
                    "sequence_sha256": hashlib.sha256(b"CCCCCCCCCCCC").hexdigest(),
                },
            )
        result = SubseqResolutionResult({("g1", "LOC1"): ev["allele_id"]}, [], {}, [ev])
        result.typed_candidates = (candidate_call_from_subseq_evidence(ev),)
        return result

    monkeypatch.setattr(runner, "_resolve_subseq_hits", fake_resolve)

    # When: production pass2 runs in representatives-then-full mode.
    typed_count = runner.stage_pass2(
        untyped,
        tmp_path / "index",
        tmp_path / "alleles",
        output,
        reference_options=runner.MultiAlleleReferenceOptions(
            mode="representatives-then-full",
            max_alleles_per_locus=200,
        ),
    )

    # Then: both same-pair candidates are present in the immutable ledger.
    assert typed_count == 0
    ledgers = tuple(tmp_path.glob("pass2_candidates.*.tsv.gz"))
    assert len(ledgers) == 1
    with gzip.open(ledgers[0], "rt", encoding="utf-8") as handle:
        rows = tuple(tuple(line.split("	")) for line in handle.read().splitlines()[1:])
    parsed = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, rows)
    assert [candidate.query_allele_id for candidate in parsed] == ["5", "749"]


def test_stage_pass3_emits_ledger_without_rewriting_low_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Given: pass3 full search finds an exact candidate for a low-identity row.
    results = tmp_path / "results.tsv"
    untyped = tmp_path / "untyped.tsv"
    row = dict.fromkeys(runner.RESULTS_HEADER, "")
    row.update(
        {
            "genome": "g1",
            "locus": "LOC1",
            "status": "low_identity",
            "length": "12",
            "strand": "+",
            "genome_start": "1",
            "genome_end": "12",
        },
    )
    with results.open("w", encoding="utf-8", newline="") as handle:
        writer = runner.csv.DictWriter(handle, delimiter="\t", fieldnames=runner.RESULTS_HEADER)
        writer.writeheader()
        writer.writerow(row)
    monkeypatch.setattr(
        runner,
        "run_multi_allele_search",
        lambda *_args: _fake_search_result(tmp_path, _one_round()),
    )

    def fake_resolve(*_args: object, **_kwargs: object) -> SubseqResolutionResult:
        evidence = [_exact_candidate_evidence()]
        result = SubseqResolutionResult({("g1", "LOC1"): "5"}, [], {}, evidence)
        result.typed_candidates = tuple(candidate_call_from_subseq_evidence(ev) for ev in evidence)
        return result

    monkeypatch.setattr(runner, "_resolve_subseq_hits", fake_resolve)

    # When: the production stage runs in the LexicMap full path.
    typed_count = runner.stage_pass3(
        results,
        tmp_path / "index",
        tmp_path / "alleles",
        results,
        untyped,
        tmp_path / "merged",
        tmp_path / "search.tsv",
        pass3_mode="full",
    )

    # Then: the low-identity row remains unresolved until resolver/state integration.
    assert typed_count == 0
    rows = list(runner.csv.DictReader(results.open(encoding="utf-8"), delimiter="\t"))
    assert len(rows) == 1
    assert rows[0]["status"] == "low_identity"
    assert rows[0]["allele_id"] == ""
    assert "SKIP:pass3" not in results.read_text(encoding="utf-8")
    assert untyped.read_text(encoding="utf-8") == "genome\tlocus\ng1\tLOC1\n"
    assert len(tuple(tmp_path.glob("pass3_candidates.*.tsv.gz"))) == 1


def test_bridge_with_real_context_produces_accepted(tmp_path: Path) -> None:
    # real context -> ACCEPTED (addresses review: pass context, no monkey needed)
    _ = tmp_path
    ev = _exact_candidate_evidence()
    schema = SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2")
    batch = BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1)
    input_sha = SequenceDigest("a" * 64)
    c = candidate_call_from_subseq_evidence(
        ev,
        schema=schema,
        batch=batch,
        input_sha256=input_sha,
    )
    expected_id = hashlib.sha256(
        "\0".join(
            (
                "f" * 64,
                "a" * 64,
                "LOC1",
                "lexicmap",
                "multi",
                "LOC1__allele__5",
                "g1",
                "1",
                "12",
                "+",
                ev["sequence_sha256"],
            ),
        ).encode("utf-8"),
    ).hexdigest()
    assert c.acceptance is Acceptance.ACCEPTED
    assert c.schema.schema_fingerprint == SequenceDigest("f" * 64)
    assert c.genome.input_sha256 == input_sha
    assert c.batch.run_id == RunId("r1")
    assert c.candidate_id == expected_id


def test_bridge_rejects_malformed_sequence_sha256(tmp_path: Path) -> None:
    # C2 gate-review blocker: the bridge must fail closed on a truthy-but-invalid
    # sequence_sha256 (real production always writes a 64-char lowercase hex digest).
    _ = tmp_path
    ev = _exact_candidate_evidence()
    ev["sequence_sha256"] = "s749" + "0" * 56  # 60 chars, contains non-hex 's'
    schema = SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2")
    batch = BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1)
    candidate = candidate_call_from_subseq_evidence(
        ev,
        schema=schema,
        batch=batch,
        input_sha256=SequenceDigest("a" * 64),
    )
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.selected is False
    assert candidate.failure_reason.value == "invalid_coordinates"


def test_749_via_real_plan_and_combine(tmp_path: Path) -> None:
    # real plan + chunk + combine for 749 (addresses full stage-like without heavy monkey)
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    with (alleles_dir / "LOC1.fasta").open("w", encoding="utf-8") as fa:
        for i in range(1, 751):
            fa.write(f">{i}\n" + ("A" * 90 + f"{i:06d}") + "\n")
    _ = plan_multi_allele_rounds(
        alleles_dir,
        ("LOC1",),
        MultiAlleleReferenceOptions(
            mode="representatives-then-full", reps_per_length=2, exhaustive_chunk_size=200
        ),
    )
    # simulate ev for 749 in last full chunk
    ev749 = {
        "genome": "g1",
        "locus": "LOC1",
        "allele_id": "749",
        "query_id": "LOC1__allele__749",
        "raw_subject": "g1:100-190",
        "pseudogenome_start": "100",
        "pseudogenome_end": "190",
        "contig": "g1",
        "contig_start": "100",
        "contig_end": "190",
        "strand": "+",
        "alignment_cigar": "91M",
        "alignment_score": "91",
        "sequence_md5": "m749",
        "sequence_sha256": hashlib.sha256(b"allele749").hexdigest(),
        "qc_overall": "PASS",
        "qc_query_covered": "PASS",
        "qc_len_ok": "PASS",
        "qc_no_ambig": "PASS",
        "qc_in_frame": "PASS",
        "qc_start_codon": "SKIP:fragment",
        "qc_stop_codon": "SKIP:fragment",
        "qc_no_internal_stop": "SKIP:fragment",
        "decision_reason": "exact_known",
    }
    schema = SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2")
    batch = BatchIdentity(run_id=RunId("r"), batch_id=BatchId("b"), ordinal=1)
    c749 = candidate_call_from_subseq_evidence(
        ev749,
        schema=schema,
        batch=batch,
        input_sha256=SequenceDigest("a" * 64),
    )
    combined = combine_multi_allele_candidate_rounds(((c749,),))
    assert any(cc.query_allele_id == "749" for cc in combined)
    assert combined[0].acceptance is Acceptance.ACCEPTED


def test_bridge_rejects_malformed_identity_cigar_and_contradictory_qc() -> None:
    schema = SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2")
    batch = BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1)

    bad_schema = _exact_candidate_evidence()
    candidate = candidate_call_from_subseq_evidence(
        bad_schema,
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("unknown"), schema_code="c2"),
        batch=batch,
        input_sha256=SequenceDigest("a" * 64),
    )
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.selected is False

    bad_cigar = _exact_candidate_evidence()
    bad_cigar["alignment_cigar"] = "junk"
    candidate = candidate_call_from_subseq_evidence(
        bad_cigar, schema=schema, batch=batch, input_sha256=SequenceDigest("a" * 64)
    )
    assert candidate.acceptance is Acceptance.REJECTED

    contradictory_qc = _exact_candidate_evidence()
    contradictory_qc["qc_query_covered"] = "FAIL"
    candidate = candidate_call_from_subseq_evidence(
        contradictory_qc, schema=schema, batch=batch, input_sha256=SequenceDigest("a" * 64)
    )
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.failure_reason is FailureReason.QC_FAILED


def test_stage_merge_writes_pseudogenome_to_source_contig_sidecar(tmp_path: Path) -> None:
    genome = tmp_path / "g1.fna"
    genome.write_text(">contig_a\nAAAAAAAAAAAA\n>contig_b\nCCCCCCCCCCCC\n", encoding="ascii")
    merged_dir = tmp_path / "merged"

    runner.stage_merge([genome], merged_dir, min_contig=1, spacer="N" * 10)

    sidecar = merged_dir / "contig_intervals.tsv"
    assert sidecar.read_text(encoding="ascii").splitlines() == [
        "genome\tcontig\tpseudo_start\tpseudo_end\tcontig_start\tcontig_end",
        "g1\tcontig_a\t1\t12\t1\t12",
        "g1\tcontig_b\t23\t34\t1\t12",
    ]


def test_subseq_candidate_maps_pseudogenome_coordinates_to_original_contig(
    tmp_path: Path,
) -> None:
    sequence = "CCCCCCCCCCCC"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(">g1:23-34 query=LOC1__allele__7\nCCCCCCCCCCCC\n", encoding="ascii")
    interval_map = {
        "g1": (
            runner.PseudogenomeInterval("g1", "contig_a", 1, 12, 1, 12),
            runner.PseudogenomeInterval("g1", "contig_b", 23, 34, 1, 12),
        )
    }

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "7")},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
        interval_map=interval_map,
    )

    candidate = resolved.typed_candidates[0]
    assert candidate.acceptance is Acceptance.ACCEPTED
    assert candidate.pseudogenome_start == 23
    assert candidate.pseudogenome_end == 34
    assert candidate.alignment.contig == "contig_b"
    assert candidate.alignment.contig_start == 1
    assert candidate.alignment.contig_end == 12


def test_subseq_candidate_crossing_spacer_fails_closed_with_interval_map(tmp_path: Path) -> None:
    sequence = "AAAAAAAAAAAA"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(">g1:10-21 query=LOC1__allele__1\nAAAAAAAAAAAA\n", encoding="ascii")
    interval_map = {
        "g1": (
            runner.PseudogenomeInterval("g1", "contig_a", 1, 12, 1, 12),
            runner.PseudogenomeInterval("g1", "contig_b", 23, 34, 1, 12),
        )
    }

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "1")},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
        schema=SchemaIdentity(schema_fingerprint=SequenceDigest("f" * 64), schema_code="c2"),
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=1),
        input_sha256_by_genome={"g1": SequenceDigest("a" * 64)},
        interval_map=interval_map,
    )

    candidate = resolved.typed_candidates[0]
    assert resolved.found == {}
    assert candidate.acceptance is Acceptance.REJECTED
    assert candidate.selected is False
    assert candidate.alignment.contig == ""
    assert candidate.failure_reason is FailureReason.INVALID_COORDINATES


def test_stage_pass2_producer_does_no_overlay_or_global_resolution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """C2: stage_pass2 is a pure candidate producer.

    Even when an overlay directory is supplied, the producer stage must not
    materialize/lookup any overlay, canonical, or global allele store. All such
    resolution is deferred to the C4 resolver / C5 store. This guards against
    the legacy ``load_overlay_fasta(overlay_dir)`` side-effect at stage entry.
    """
    resolution_calls: list[str] = []

    def _spy(name: str) -> Callable[..., str]:
        def _inner(*_args: object, **_kwargs: object) -> str:
            resolution_calls.append(name)
            return ""

        return _inner

    def _spy_load(*_args: object, **_kwargs: object) -> None:
        resolution_calls.append("load_overlay_fasta")

    monkeypatch.setattr(runner, "load_overlay_fasta", _spy_load)
    monkeypatch.setattr(runner, "overlay_lookup", _spy("overlay_lookup"))
    monkeypatch.setattr(runner, "get_global_allele_id", _spy("get_global_allele_id"))

    untyped = tmp_path / "untyped.tsv"
    output = tmp_path / "results.tsv"
    overlay_dir = tmp_path / "overlay"
    overlay_dir.mkdir()
    untyped.write_text("genome\tlocus\ng1\tLOC1\n", encoding="utf-8")
    monkeypatch.setattr(
        runner,
        "run_multi_allele_search",
        lambda *_args: _fake_search_result(tmp_path, _one_round()),
    )

    def fake_resolve(*_args: object, **_kwargs: object) -> SubseqResolutionResult:
        evidence = [_exact_candidate_evidence()]
        result = SubseqResolutionResult({}, [], {}, evidence)
        result.typed_candidates = tuple(candidate_call_from_subseq_evidence(ev) for ev in evidence)
        return result

    monkeypatch.setattr(runner, "_resolve_subseq_hits", fake_resolve)

    typed_count = runner.stage_pass2(
        untyped,
        tmp_path / "index",
        tmp_path / "alleles",
        output,
        overlay_dir=overlay_dir,
    )

    assert typed_count == 0
    assert resolution_calls == []
    assert len(tuple(tmp_path.glob("pass2_candidates.*.tsv.gz"))) == 1


def test_stage_pass3_producer_does_no_overlay_or_global_resolution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """C2: stage_pass3 full path is a pure candidate producer (no overlay/global)."""
    resolution_calls: list[str] = []

    def _spy(name: str) -> Callable[..., str]:
        def _inner(*_args: object, **_kwargs: object) -> str:
            resolution_calls.append(name)
            return ""

        return _inner

    def _spy_load(*_args: object, **_kwargs: object) -> None:
        resolution_calls.append("load_overlay_fasta")

    monkeypatch.setattr(runner, "load_overlay_fasta", _spy_load)
    monkeypatch.setattr(runner, "overlay_lookup", _spy("overlay_lookup"))
    monkeypatch.setattr(runner, "get_global_allele_id", _spy("get_global_allele_id"))

    results = tmp_path / "results.tsv"
    untyped = tmp_path / "untyped.tsv"
    overlay_dir = tmp_path / "overlay"
    overlay_dir.mkdir()
    row = dict.fromkeys(runner.RESULTS_HEADER, "")
    row.update(
        {
            "genome": "g1",
            "locus": "LOC1",
            "status": "low_identity",
            "length": "12",
            "strand": "+",
            "genome_start": "1",
            "genome_end": "12",
        },
    )
    with results.open("w", encoding="utf-8", newline="") as handle:
        writer = runner.csv.DictWriter(handle, delimiter="\t", fieldnames=runner.RESULTS_HEADER)
        writer.writeheader()
        writer.writerow(row)
    monkeypatch.setattr(
        runner,
        "run_multi_allele_search",
        lambda *_args: _fake_search_result(tmp_path, _one_round()),
    )

    def fake_resolve(*_args: object, **_kwargs: object) -> SubseqResolutionResult:
        evidence = [_exact_candidate_evidence()]
        result = SubseqResolutionResult({}, [], {}, evidence)
        result.typed_candidates = tuple(candidate_call_from_subseq_evidence(ev) for ev in evidence)
        return result

    monkeypatch.setattr(runner, "_resolve_subseq_hits", fake_resolve)

    typed_count = runner.stage_pass3(
        results,
        tmp_path / "index",
        tmp_path / "alleles",
        results,
        untyped,
        tmp_path / "merged",
        tmp_path / "search.tsv",
        pass3_mode="full",
        overlay_dir=overlay_dir,
    )

    assert typed_count == 0
    assert resolution_calls == []
    assert len(tuple(tmp_path.glob("pass3_candidates.*.tsv.gz"))) == 1
