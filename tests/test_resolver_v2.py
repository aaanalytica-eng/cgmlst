from __future__ import annotations

import itertools
from dataclasses import replace
from typing import TYPE_CHECKING

from cgmlst import alleles
from cgmlst.models import (
    Acceptance,
    AlignmentEvidence,
    BatchId,
    BatchIdentity,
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
    RunId,
    SchemaIdentity,
    SequenceDigest,
)
from cgmlst.resolver import _iou, resolve_candidates

if TYPE_CHECKING:
    import pytest

EXPECTED_ONE = 1
EXPECTED_TWO = 2
EXPECTED_ZERO = 0
HIGH_SCORE = 90
LOW_SCORE = 10


def _allow_test_allele_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    def stable_id(locus: LocusId, seq_sha256: SequenceDigest) -> str:
        return f"known_{locus}_{seq_sha256[:6]}"

    monkeypatch.setattr(alleles, "get_global_allele_id", stable_id)
    # Note: resolver wraps Placeholder (pre-C5) so qc+accepted blastn paths don't crash;
    # direct get still raises (see test_alleles_guard_v2.py)


def _passing_qc() -> QcResult:
    return QcResult(
        overall=True,
        query_covered=True,
        length_ok=True,
        no_ambig=True,
        in_frame=True,
        start_codon=True,
        stop_codon=True,
        no_internal_stop=True,
    )


def _candidate(
    *,
    candidate_id: str,
    locus: str = "LOC1",
    contig: str = "contig1",
    start: int = 100,
    end: int = 140,
    score: int = 50,
    qc: QcResult | None = None,
    engine: Engine = Engine.BLASTN,
    pident: str = "99.000",
    acceptance: Acceptance = Acceptance.ACCEPTED,
    failure_reason: FailureReason = FailureReason.NONE,
    genome_name: str = "g1",
    input_sha256: str = "input",
    schema_fingerprint: str = "schema",
) -> CandidateCall:
    return CandidateCall(
        candidate_id=CandidateId(candidate_id),
        genome=GenomeIdentity(
            genome=GenomeName(genome_name), input_sha256=SequenceDigest(input_sha256)
        ),
        schema=SchemaIdentity(
            schema_fingerprint=SequenceDigest(schema_fingerprint), schema_code="test"
        ),
        locus=LocusId(locus),
        engine=engine,
        engine_round=EngineRound.BLASTN,
        query_id=locus,
        query_allele_id="",
        raw_subject=contig,
        pseudogenome_start=start,
        pseudogenome_end=end,
        reconstructed_length=end - start + EXPECTED_ONE,
        sequence_md5="d41d8cd98f00b204e9800998ecf8427e",
        sequence_sha256=SequenceDigest(f"{candidate_id[:16]:0<64}"),
        alignment=AlignmentEvidence(
            contig=contig,
            contig_start=start,
            contig_end=end,
            strand="+",
            alignment_cigar=f"{end - start + EXPECTED_ONE}M",
            alignment_score=score,
        ),
        qc=qc or _passing_qc(),
        acceptance=acceptance,
        failure_reason=failure_reason,
        decision_reason="exact_candidate",
        physical_cluster_id="",
        selected=False,
        batch=BatchIdentity(run_id=RunId("r1"), batch_id=BatchId("b1"), ordinal=0),
        raw_pident=pident,
        raw_qcov="100.000",
        raw_bitscore=str(score),
    )


def test_resolver_ranking_prefers_higher_alignment_score_within_one_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # C4: ranking within cluster (plan rule: never infer final 'exact' solely from
    # decision_reason; real exact + allele via sequence lookup in both orients (C5)).
    # This test exercises score-based order inside one cluster.
    _allow_test_allele_ids(monkeypatch)
    low = _candidate(candidate_id="1" * 64, score=LOW_SCORE)
    high = _candidate(candidate_id="2" * 64, score=HIGH_SCORE)

    finals = resolve_candidates([low, high])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].candidate_id == high.candidate_id
    assert finals[0].alignment_score == HIGH_SCORE


def test_resolver_returns_empty_for_empty_candidate_batch() -> None:
    finals = resolve_candidates([])

    assert finals == []


def test_resolver_excludes_qc_failed_candidates_from_public_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_test_allele_ids(monkeypatch)
    failed = _candidate(candidate_id="9" * 64, score=HIGH_SCORE, qc=QcResult.empty())
    passing = _candidate(candidate_id="a" * 64, score=LOW_SCORE)

    finals = resolve_candidates([failed, passing])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].candidate_id == passing.candidate_id


def test_resolver_emits_explicit_for_group_with_no_eligible() -> None:
    # multi-cand no-eligible + perm full== for determinism (min-cid rep, not input-order)
    f1 = _candidate(candidate_id="b" * 64, qc=QcResult.empty())
    f2 = _candidate(candidate_id="a" * 64, qc=QcResult.empty())  # lower cid lexical -> chosen

    observed = []
    for perm in itertools.permutations([f1, f2]):
        finals = resolve_candidates(list(perm))
        observed.append(finals)

    assert all(o == observed[0] for o in observed)
    assert len(observed[0]) == EXPECTED_ONE
    # stricter explicit status (not 'in')
    assert observed[0][0].status == FinalStatus.INVALID
    assert observed[0][0].allele_id == ""
    # deterministic: lowest cid chosen regardless of input order
    assert observed[0][0].candidate_id == "a" * 64


def test_resolver_clustering_merges_overlapping_same_contig_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_test_allele_ids(monkeypatch)
    first = _candidate(candidate_id="3" * 64, start=100, end=150, score=70)
    second = _candidate(candidate_id="4" * 64, start=110, end=155, score=60)

    finals = resolve_candidates([second, first])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].candidate_id == first.candidate_id


def test_resolver_status_marks_distinct_accepted_clusters_as_paralog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_test_allele_ids(monkeypatch)
    first = _candidate(candidate_id="5" * 64, contig="contig1")
    second = _candidate(candidate_id="6" * 64, contig="contig2")

    finals = resolve_candidates([first, second])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].status.value == "paralog"
    assert finals[0].allele_id == ""
    # C4: note carries paralog marker (for alternatives visibility via ledger)
    assert "paralog" in (finals[0].note or "")


def test_resolver_integration_groups_independent_loci(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_test_allele_ids(monkeypatch)
    loc1 = _candidate(candidate_id="7" * 64, locus="LOC1", score=80)
    loc2 = replace(_candidate(candidate_id="8" * 64, locus="LOC2", score=70), raw_pident="98.000")

    finals = resolve_candidates([loc2, loc1])

    assert len(finals) == EXPECTED_TWO
    assert [str(final.locus) for final in finals] == ["LOC1", "LOC2"]
    assert all(final.allele_id.startswith("known_") for final in finals)


def test_resolver_result_is_independent_of_candidate_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _allow_test_allele_ids(monkeypatch)
    calls = [
        _candidate(candidate_id="c" * 64, locus="LOC1", score=70),
        _candidate(candidate_id="d" * 64, locus="LOC2", score=60),
    ]

    observed: list[list[FinalCall]] = []
    for permutation in itertools.permutations(calls):
        finals = resolve_candidates(list(permutation))
        observed.append(finals)  # resolve sorts internally for determinism

    # complete serialized FinalCall equality (dataclass ==) per C4 AC; not projection
    assert all(o == observed[0] for o in observed)

    # clustered (transitive merge) case under perm for full AC coverage
    cl_calls = [
        _candidate(candidate_id="x1" + "0" * 62, locus="LOC3", start=100, end=200, score=50),
        _candidate(candidate_id="x2" + "0" * 62, locus="LOC3", start=110, end=210, score=60),
    ]
    cl_obs: list[list[FinalCall]] = []
    for p in itertools.permutations(cl_calls):
        f = resolve_candidates(list(p))
        cl_obs.append(f)
    assert all(o == cl_obs[0] for o in cl_obs)
    assert len(cl_obs[0]) == EXPECTED_ONE


def test_resolver_clustering_transitive_same_contig(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C4 AC verification for clustering (transitive same-contig).

    3-chain with IoU>=0.5 on same contig yields 1 known FinalCall.
    (Cross-contig independence covered by separate paralog test + by_contig logic.)
    """
    _allow_test_allele_ids(monkeypatch)
    # transitive chain on contig1: should merge to single cluster -> 1 known call
    # use sufficient overlap for IoU >=0.5 (see _iou impl)
    high = 99
    a = _candidate(candidate_id="t1" + "0" * 62, contig="contig1", start=100, end=200, score=50)
    # highest score -> chosen (rank inside cluster)
    b = _candidate(candidate_id="t2" + "0" * 62, contig="contig1", start=110, end=210, score=high)
    c = _candidate(candidate_id="t3" + "0" * 62, contig="contig1", start=120, end=220, score=50)

    finals = resolve_candidates([c, b, a])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].status.value == "known"
    assert finals[0].contig == "contig1"
    assert finals[0].allele_id.startswith("known_")
    assert finals[0].alignment_score == high  # rank inside merged cluster exercised


def test_resolver_same_contig_low_iou_yields_paralog(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C4: same-contig IoU<0.5 must not merge (two clusters -> PARALOG)."""
    _allow_test_allele_ids(monkeypatch)
    a = _candidate(candidate_id="l1" + "0" * 62, contig="contig1", start=100, end=120, score=50)
    # low IoU same contig
    b = _candidate(candidate_id="l2" + "0" * 62, contig="contig1", start=200, end=220, score=50)
    finals = resolve_candidates([a, b])
    assert len(finals) == EXPECTED_ONE
    assert finals[0].status.value == "paralog"
    assert "paralog" in (finals[0].note or "")

    # direct _iou boundary for AC
    iou_thresh = 0.5
    assert _iou((100, 120), (200, 220)) < iou_thresh
    assert _iou((100, 200), (100, 200)) == 1.0


def test_resolver_rejected_qc_passing_candidate_is_not_cluster_eligible() -> None:
    """Rejected candidates with passing QC cannot receive an allele or typed status."""
    rejected = _candidate(
        candidate_id="r" * 64,
        qc=_passing_qc(),
        acceptance=Acceptance.REJECTED,
        failure_reason=FailureReason.LOW_IDENTITY,
    )

    finals = resolve_candidates([rejected])

    assert len(finals) == EXPECTED_ONE
    assert finals[0].status == FinalStatus.LOW_IDENTITY
    assert finals[0].allele_id == ""


def test_resolver_groups_by_schema_and_input_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same locus under different input/schema identities must produce separate calls."""
    _allow_test_allele_ids(monkeypatch)
    first = _candidate(candidate_id="g" * 64, input_sha256="input-a")
    second = _candidate(
        candidate_id="h" * 64,
        input_sha256="input-b",
        schema_fingerprint="schema-b",
    )

    finals = resolve_candidates([second, first])

    assert len(finals) == EXPECTED_TWO
    assert [(f.schema.schema_fingerprint, f.genome.input_sha256, f.locus) for f in finals] == [
        ("schema", "input-a", "LOC1"),
        ("schema-b", "input-b", "LOC1"),
    ]


def test_resolver_fails_closed_when_exact_allele_lookup_misses() -> None:
    """Accepted evidence without exact lookup must not become a typed known call."""
    c = _candidate(candidate_id="k" * 64)  # defaults to passing qc + ACCEPTED
    finals = resolve_candidates([c])  # deliberately no monkeypatch / no loaded store
    assert len(finals) == EXPECTED_ONE
    assert finals[0].status == FinalStatus.MISSING
    assert finals[0].allele_id == ""
    assert "allele_lookup_miss" in finals[0].note
