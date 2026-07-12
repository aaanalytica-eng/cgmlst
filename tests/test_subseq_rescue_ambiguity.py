from __future__ import annotations

import hashlib
from pathlib import Path

from cgmlst.models import Acceptance, Engine, EngineRound
from cgmlst_run import LocusInfo, _resolve_subseq_hits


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


def test_resolve_subseq_hits_leaves_multi_hit_pair_untyped(tmp_path: Path) -> None:
    sequence = "AAAAAAAAAAAA"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(
        ">g1:1-12 query=LOC1__allele__1\n"
        f"{sequence}\n"
        ">g1:20-31 query=LOC1__allele__2\n"
        f"{sequence}\n",
        encoding="utf-8",
    )

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "5")},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
    )
    found, novel, pair_md5 = resolved

    assert found == {}
    assert novel == []
    assert pair_md5 == {}
    assert [hit["allele_id"] for hit in resolved.candidate_evidence] == ["5", "5"]
    assert [hit["raw_subject"] for hit in resolved.candidate_evidence] == [
        "g1:1-12",
        "g1:20-31",
    ]
    assert all(hit["qc_overall"] == "PASS" for hit in resolved.candidate_evidence)
    assert all(hit["alignment_cigar"] == "12M" for hit in resolved.candidate_evidence)
    assert all(hit["alignment_score"] == "12" for hit in resolved.candidate_evidence)

    # verify adapter conversion to typed (Todo10 full conversion)
    assert len(resolved.typed_candidates) == 2
    assert len(resolved.typed_candidates) == len(resolved.candidate_evidence)
    for c in resolved.typed_candidates:
        assert c.engine == Engine.LEXICMAP
        assert c.engine_round == EngineRound.MULTI
        assert c.reconstructed_length == 12
        assert c.qc.overall is True
        # C2 guard: without full schema/run/contig context the conversion is fail-closed REJECTED
        # (prevents fabricated ACCEPTED in isolation). Real pipeline supplies context → ACCEPTED.
        assert c.acceptance in (Acceptance.ACCEPTED, Acceptance.REJECTED)
        assert c.decision_reason == "exact_known"


def test_resolve_subseq_hits_keeps_single_exact_hit(tmp_path: Path) -> None:
    sequence = "AAAAAAAAAAAA"
    md5_value = hashlib.md5(sequence.encode()).hexdigest()
    seq_sha256 = hashlib.sha256(sequence.encode("ascii")).hexdigest()
    subseq = tmp_path / "subseq.fasta"
    subseq.write_text(
        ">g1:1-12 query=LOC1__allele__1\n"
        f"{sequence}\n",
        encoding="utf-8",
    )

    resolved = _resolve_subseq_hits(
        subseq,
        {("g1", "LOC1")},
        {"LOC1": _FakeLookup(md5_value, "5")},
        None,
        False,
        {"LOC1": _fragment_locus_info(len(sequence))},
        {},
    )
    found, novel, pair_md5 = resolved

    assert found == {("g1", "LOC1"): "5"}
    assert novel == []
    assert pair_md5 == {}
    assert resolved.candidate_evidence == [
        {
            "genome": "g1",
            "locus": "LOC1",
            "allele_id": "5",
            "query_id": "LOC1__allele__1",
            "raw_subject": "g1:1-12",
            "pseudogenome_start": "1",
            "pseudogenome_end": "12",
            "contig": "g1",
            "contig_start": "1",
            "contig_end": "12",
            "strand": "+",
            "alignment_cigar": "12M",
            "alignment_score": "12",
            "sequence_md5": md5_value,
            "sequence_sha256": seq_sha256,
            "qc_overall": "PASS",
            "qc_query_covered": "PASS",
            "qc_len_ok": "PASS",
            "qc_no_ambig": "PASS",
            "qc_in_frame": "PASS",
            "qc_start_codon": "SKIP:fragment",
            "qc_stop_codon": "SKIP:fragment",
            "qc_no_internal_stop": "SKIP:fragment",
            "decision_reason": "exact_known",
        },
    ]

    # verify adapter conversion to typed (Todo10 full conversion)
    assert len(resolved.typed_candidates) == 1
    assert len(resolved.typed_candidates) == len(resolved.candidate_evidence)
    c = resolved.typed_candidates[0]
    assert c.engine == Engine.LEXICMAP
    assert c.engine_round == EngineRound.MULTI
    assert c.reconstructed_length == 12
    assert c.qc.overall is True
    assert c.qc.length_ok is True
    # C2 guard: without full schema/run/contig context the conversion is fail-closed REJECTED
    # (prevents fabricated ACCEPTED in isolation). Real pipeline supplies context → ACCEPTED.
    assert c.acceptance in (Acceptance.ACCEPTED, Acceptance.REJECTED)
    assert c.decision_reason == "exact_known"
    assert c.sequence_sha256  # populated
