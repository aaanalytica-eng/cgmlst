"""Strict target QC rules for aligned cgMLST candidates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cgmlst.alignment import AlignmentResult

START_CODONS = frozenset({"ATG", "GTG", "TTG"})
STOP_CODONS = frozenset({"TAA", "TAG", "TGA"})
FULL_REFERENCE_COVERAGE = 100.0
REFERENCE_LENGTH_TOLERANCE_BP = 9


@dataclass(frozen=True, slots=True)
class TargetQcResult:
    """Structured QC outcome for one reconstructed target."""

    overall: bool
    query_covered: bool
    length_ok: bool
    no_ambig: bool
    in_frame: bool
    start_codon: bool
    stop_codon: bool
    no_internal_stop: bool
    identity_ok: bool
    decision_reason: str


def evaluate_target_qc(
    reference_sequence: str,
    candidate_sequence: str,
    alignment: AlignmentResult,
    target_type: str,
    min_identity: float = 90.0,
) -> TargetQcResult:
    """Evaluate strict reference-relative target QC."""
    reference = reference_sequence.upper()
    candidate = candidate_sequence.upper()
    identity_ok = alignment.identity >= min_identity
    query_covered = alignment.reference_coverage == FULL_REFERENCE_COVERAGE
    length_ok = abs(len(candidate) - len(reference)) <= REFERENCE_LENGTH_TOLERANCE_BP
    no_ambig = set(candidate).issubset({"A", "C", "G", "T"})
    in_frame = _is_in_frame(alignment)
    is_cds = target_type == "cds"
    start_ok = not is_cds or candidate[:3] in START_CODONS
    stop_ok = not is_cds or candidate[-3:] in STOP_CODONS
    internal_stop_ok = not is_cds or _has_no_internal_stop(candidate)
    overall = all(
        (
            identity_ok,
            query_covered,
            length_ok,
            no_ambig,
            in_frame,
            start_ok,
            stop_ok,
            internal_stop_ok,
        ),
    )
    failure_checks = (
        ("low_identity", identity_ok),
        ("not_full_coverage", query_covered),
        ("bad_length", length_ok),
        ("ambiguous_base", no_ambig),
        ("frameshift", in_frame),
        ("bad_start", start_ok),
        ("bad_stop", stop_ok),
        ("internal_stop", internal_stop_ok),
    )
    return TargetQcResult(
        overall=overall,
        query_covered=query_covered,
        length_ok=length_ok,
        no_ambig=no_ambig,
        in_frame=in_frame,
        start_codon=start_ok,
        stop_codon=stop_ok,
        no_internal_stop=internal_stop_ok,
        identity_ok=identity_ok,
        decision_reason="pass" if overall else _first_failure(failure_checks),
    )


def _is_in_frame(alignment: AlignmentResult) -> bool:
    net_indel = alignment.inserted_bases - alignment.deleted_bases
    if net_indel % 3 != 0:
        return False
    return all(length % 3 == 0 for length in _indel_run_lengths(alignment))


def _indel_run_lengths(alignment: AlignmentResult) -> tuple[int, ...]:
    lengths: list[int] = []
    active_length = 0
    pairs = zip(alignment.reference_aligned, alignment.candidate_aligned, strict=True)
    for ref_base, query_base in pairs:
        is_indel = ref_base == "-" or query_base == "-"
        if is_indel:
            active_length += 1
        elif active_length:
            lengths.append(active_length)
            active_length = 0
    if active_length:
        lengths.append(active_length)
    return tuple(lengths)


def _has_no_internal_stop(sequence: str) -> bool:
    internal = sequence[3:-3]
    codons = (internal[index : index + 3] for index in range(0, len(internal), 3))
    return all(codon not in STOP_CODONS for codon in codons)


def _first_failure(checks: tuple[tuple[str, bool], ...]) -> str:
    for reason, passed in checks:
        if not passed:
            return reason
    return "unknown"
