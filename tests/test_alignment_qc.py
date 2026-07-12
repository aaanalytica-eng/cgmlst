from __future__ import annotations

from cgmlst.alignment import align_global
from cgmlst.qc import evaluate_target_qc


def test_exact_cds_target_passes_strict_qc() -> None:
    reference = "ATG" + "AAA" * 8 + "TAA"

    alignment = align_global(reference, reference)
    qc = evaluate_target_qc(reference, reference, alignment, target_type="cds")

    assert alignment.cigar == "30="
    assert alignment.identity == 100.0
    assert qc.overall is True


def test_reference_relative_length_tolerance_accepts_plus_9_and_rejects_plus_10() -> None:
    reference = "ATG" + "AAA" * 8 + "TAA"
    plus_9 = reference[:-3] + ("GCT" * 3) + reference[-3:]
    plus_10 = reference[:-3] + ("GCT" * 3) + "G" + reference[-3:]

    qc_plus_9 = evaluate_target_qc(reference, plus_9, align_global(reference, plus_9), "cds")
    qc_plus_10 = evaluate_target_qc(reference, plus_10, align_global(reference, plus_10), "cds")

    assert qc_plus_9.length_ok is True
    assert qc_plus_9.in_frame is True
    assert qc_plus_9.overall is True
    assert qc_plus_10.length_ok is False
    assert qc_plus_10.overall is False
    assert qc_plus_10.decision_reason == "bad_length"


def test_ambiguous_base_fails_even_when_alignment_is_full_length() -> None:
    reference = "ATG" + "AAA" * 8 + "TAA"
    candidate = reference[:10] + "N" + reference[11:]

    qc = evaluate_target_qc(reference, candidate, align_global(reference, candidate), "cds")

    assert qc.query_covered is True
    assert qc.no_ambig is False
    assert qc.overall is False
    assert qc.decision_reason == "ambiguous_base"


def test_compensated_single_base_indels_fail_frame_qc() -> None:
    reference = "ATGACCGTACGTTGCCAGTACGGAACCTAA"
    candidate = "ATGCACCGTACGTTGCCAGTAGGAACCTAA"

    alignment = align_global(reference, candidate)
    qc = evaluate_target_qc(reference, candidate, alignment, "cds")

    assert len(candidate) == len(reference)
    assert alignment.inserted_bases == 1
    assert alignment.deleted_bases == 1
    assert qc.length_ok is True
    assert qc.in_frame is False
    assert qc.decision_reason == "frameshift"


def test_fragment_skips_only_codon_checks() -> None:
    reference = "ACG" * 10
    candidate = reference

    qc = evaluate_target_qc(reference, candidate, align_global(reference, candidate), "fragment")

    assert qc.start_codon is True
    assert qc.stop_codon is True
    assert qc.no_internal_stop is True
    assert qc.overall is True


def test_low_identity_fails_before_other_passing_checks() -> None:
    reference = "ATG" + "AAA" * 8 + "TAA"
    candidate = "ATG" + "CCC" * 8 + "TAA"

    qc = evaluate_target_qc(reference, candidate, align_global(reference, candidate), "cds")

    assert qc.identity_ok is False
    assert qc.length_ok is True
    assert qc.decision_reason == "low_identity"
