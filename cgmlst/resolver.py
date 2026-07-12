"""Centralized candidate resolution and exact allele calling.

Per plan Todo 12: apply QC eligibility, physical clustering (IoU >=0.5 same contig),
deterministic ranking (known@100 > registered > score > pident > qcov > engine prio > id),
multi-cluster → PARALOG, status assignment.
Preserve every candidate's evidence via note/audit path.
No engine-specific override after resolver.

Follows patterns from cgmlst/models.py (CandidateCall/FinalCall), engines (adapters),
contracts.

Exact lookup currently placeholder (C5/Todo13 alleles store).
Partial AC verification (transitive/cross) in tests; full Todo12/C4
(complete serialized FinalCall ==, all statuses, both-orients) open per evidence.
"""

from __future__ import annotations

from collections import defaultdict

from cgmlst import alleles  # for lookup (Todo13)
from cgmlst.models import Acceptance, CandidateCall, FailureReason, FinalCall, FinalStatus

# Engine priority for ranking (higher better) per plan
_ENGINE_PRIORITY: dict[str, int] = {
    "lexicmap": 3,
    "lexicmap_pass1": 3,
    "multi": 2,
    "lexicmap_multi": 2,
    "blastn": 1,
    "blast": 1,
}

__all__ = ["resolve_candidates"]


def _rank_key(c: CandidateCall) -> tuple[int, int, int, float, float, int, str]:
    """Ranking key per Todo12 / C4 plan (within cluster only).

    Prefer (per plan): exact known allele at 100% > exact registered at 100% >
    higher alignment_score > pident > qcov > engine priority
    (lexicmap_pass1 > multi > blastn) > lexical candidate_id.
    IMPORTANT: do NOT infer 'exact' purely from decision_reason string or
    Acceptance alone for final status (real exact determined by
    sequence_sha256 lookup in both orientations via alleles store in C5).
    """
    # Within-cluster rank only. "exact" signal kept minimal; final status + allele decided
    # by QC + lookup (not string match on decision_reason). See C4 ACs.
    is_known_like = 0 if (c.acceptance == Acceptance.ACCEPTED and c.qc.overall) else 1
    try:
        pident = float(c.raw_pident or 0)
    except (ValueError, TypeError):
        pident = 0.0
    try:
        qcov = float(c.raw_qcov or 0)
    except (ValueError, TypeError):
        qcov = 0.0
    eng_prio = _ENGINE_PRIORITY.get(c.engine.value.lower(), 0)
    score = c.alignment.alignment_score
    cid = c.candidate_id
    # is_exact slot kept as 0 for good qc+accepted cases for now (real lookup later)
    return (is_known_like, 0 if is_known_like == 0 else 1, -score, -pident, -qcov, -eng_prio, cid)


def _rank_candidates(calls: list[CandidateCall]) -> list[CandidateCall]:
    """Deterministic ranking per Todo12 (within cluster later)."""
    if not calls:
        return []
    return sorted(calls, key=_rank_key)


def _make_final_from_best(best: CandidateCall, *, is_paralog: bool = False) -> FinalCall:
    """Construct one FinalCall without fabricating allele IDs.

    A candidate is final ``known`` only after an exact allele-store lookup returns a
    non-empty ID. Accepted/QC-passing candidates whose sequence is not in the
    canonical or overlay store stay explicitly untyped until novel registration is
    wired in Todo13/C5. This keeps the resolver fail-closed instead of emitting a
    typed row with an empty allele id.
    """
    allele = ""
    note = best.decision_reason or ""
    if is_paralog:
        status = FinalStatus.PARALOG
        note = (note + ";" if note else "") + "paralog"
    elif best.acceptance == Acceptance.ACCEPTED and best.qc.overall:
        allele = _lookup_exact_allele_id(best)
        if allele:
            status = FinalStatus.KNOWN
        else:
            status = FinalStatus.MISSING
            note = (note + ";" if note else "") + "allele_lookup_miss"
    else:
        status = _status_for_rejected_candidate(best)

    return FinalCall(
        genome=best.genome,
        schema=best.schema,
        locus=best.locus,
        allele_id=allele,
        status=status,
        length=best.reconstructed_length,
        pident=best.raw_pident or "",
        qcov=best.raw_qcov or "",
        extended=False,
        strand=best.alignment.strand,
        genome_start=best.alignment.contig_start,
        genome_end=best.alignment.contig_end,
        md5=best.sequence_md5,
        qc=best.qc,
        note=note,
        contig=best.alignment.contig,
        contig_start=best.alignment.contig_start,
        contig_end=best.alignment.contig_end,
        engine=best.engine,
        engine_round=best.engine_round,
        candidate_id=best.candidate_id,
        alignment_cigar=best.alignment.alignment_cigar,
        alignment_score=best.alignment.alignment_score,
        decision_reason=best.decision_reason,
        sequence_sha256=best.sequence_sha256,
    )


def resolve_candidates(  # noqa: C901 (complexity from explicit no-eligible + cluster/paralog paths per plan)
    calls: list[CandidateCall],
) -> list[FinalCall]:
    """Resolve list of CandidateCall to list of FinalCall (real impl start).

    Applies QC eligibility, physical clustering (IoU), deterministic ranking,
    paralog detection, basic status/allele mapping.
    Exact lookup is placeholder (sequence match + overlay will come with Todo 13).
    Preserves decision reasons via note.

    Groups by (genome, locus) first (like legacy _filter_paralogs) so paralog
    detection is per-locus.
    """
    if not calls:
        return []

    # Group by the scientific identity from the plan. Include genome name as a
    # compatibility guard for duplicate content under different input labels.
    groups: dict[tuple[str, str, str, str], list[CandidateCall]] = defaultdict(list)
    for c in calls:
        key = (
            c.schema.schema_fingerprint,
            c.genome.input_sha256,
            c.genome.genome,
            c.locus,
        )
        groups[key].append(c)

    finals: list[FinalCall] = []
    for group_calls in groups.values():
        eligible = [c for c in group_calls if _is_qc_eligible(c)]
        # (removed redundant any() prep)

        clusters = _cluster_candidates_by_iou(eligible)

        if not clusters:
            # no eligible for this (genome,locus): emit explicit MISSING/INVALID per plan
            # (exactly one FinalCall per group)
            # deterministic rep (min cid) independent of input order within group
            # (ensures full FinalCall == across perms for no-eligible cases per C4 AC)
            rep = min(group_calls, key=lambda c: c.candidate_id)
            finals.append(_make_final_from_best(rep))
        elif len(clusters) > 1:
            # Multiple distinct physical clusters for the locus → PARALOG
            # Pick one representative (best across clusters for now)
            all_bests: list[CandidateCall] = []
            for cluster in clusters:
                if cluster:
                    ranked = _rank_candidates(cluster)
                    all_bests.append(ranked[0])
            if all_bests:
                rep = _rank_candidates(all_bests)[0]
                finals.append(_make_final_from_best(rep, is_paralog=True))
        else:
            for cluster in clusters:
                if not cluster:
                    continue
                ranked = _rank_candidates(cluster)
                best = ranked[0]
                finals.append(_make_final_from_best(best))

    # Ensure deterministic output order independent of input order (for permutation tests + plan AC)
    # Use direct NewTypes (consistent with group key) for better determinism/tiebreak.
    finals.sort(
        key=lambda f: (
            f.schema.schema_fingerprint,
            f.genome.input_sha256,
            f.genome.genome,
            f.locus,
        )
    )
    # AC verification (transitive same-contig clustering, cross-contig paralog) in test_resolver_v2
    return finals


# TODO: when wiring in cgmlst_run / pipeline, import here and call after all
# engines produce CandidateCall lists (LM/subseq/blastn). Preserve v1.
# Stubs for QC eligibility / physical clustering(IoU) / ranking / exact lookup / paralog
# will be internal (referencing plan ACs and legacy _cluster_by_iou etc).


def _iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    """Intersection-over-union of two inclusive intervals (ported from legacy).

    Examples (for test verification): _iou((100,200),(100,200))==1.0; >=0.5 merge; <0.5 no-merge.
    """
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1)
    union = (a[1] - a[0] + 1) + (b[1] - b[0] + 1) - inter
    if union <= 0:
        return 0.0
    return inter / union


def _cluster_one_contig(
    calls_on_contig: list[CandidateCall], iou_threshold: float
) -> list[list[CandidateCall]]:
    """Union-find clustering for calls already known to be on the same contig."""
    n = len(calls_on_contig)
    if n <= 1:
        return [list(calls_on_contig)] if n == 1 else []

    parent = list(range(n))

    def find(x: int) -> int:
        # close over parent (no mutable default)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i in range(n):
        for j in range(i + 1, n):
            ca = calls_on_contig[i]
            cb = calls_on_contig[j]
            ia = (ca.alignment.contig_start, ca.alignment.contig_end)
            ib = (cb.alignment.contig_start, cb.alignment.contig_end)
            if _iou(ia, ib) >= iou_threshold:
                union(i, j)

    buckets: dict[int, list[CandidateCall]] = {}
    for i in range(n):
        root = find(i)
        buckets.setdefault(root, []).append(calls_on_contig[i])
    return list(buckets.values())


def _cluster_candidates_by_iou(
    calls: list[CandidateCall], *, iou_threshold: float = 0.5
) -> list[list[CandidateCall]]:
    """Physical clustering (IoU >=0.5, same contig, transitive) per Todo12 plan.

    Port of legacy _cluster_by_iou / _iou using CandidateCall.alignment.
    Groups only within same contig; different contigs never cluster.
    Targeted by AC verification test for transitive same-contig + cross-contig
    independence (see test_resolver_v2.py). Full Todo12/C4 ACs (exact both-orients
    lookup C5, complete serialized FinalCall equality, all statuses, alternatives)
    remain open per evidence/task-12 and plans.
    """
    if not calls:
        return []

    # Group by contig first (different contigs are independent per plan)
    # Same-contig but IoU < 0.5 yields >1 cluster -> PARALOG (plan AC)
    # (removed <=0 bypass that would mix contigs)
    by_contig: dict[str, list[CandidateCall]] = {}
    for c in calls:
        contig = c.alignment.contig or ""
        by_contig.setdefault(contig, []).append(c)

    result: list[list[CandidateCall]] = []
    for contig_list in by_contig.values():
        result.extend(_cluster_one_contig(contig_list, iou_threshold))

    return result


def _is_qc_eligible(call: CandidateCall) -> bool:
    """Return whether a candidate may participate in accepted physical clusters."""
    return call.acceptance == Acceptance.ACCEPTED and call.qc.overall


def _lookup_exact_allele_id(call: CandidateCall) -> str:
    """Resolve exact canonical/overlay allele ID or return empty on lookup miss."""
    try:
        return alleles.get_global_allele_id(call.locus, call.sequence_sha256)
    except alleles.PlaceholderAlleleIdError:
        return ""


def _status_for_rejected_candidate(call: CandidateCall) -> FinalStatus:
    """Map rejected/failed candidate evidence to explicit final status."""
    if call.acceptance == Acceptance.AMBIGUOUS or call.failure_reason == FailureReason.AMBIGUOUS:
        return FinalStatus.AMBIGUOUS
    if call.failure_reason == FailureReason.LOW_IDENTITY:
        return FinalStatus.LOW_IDENTITY
    if call.failure_reason == FailureReason.NO_HIT:
        return FinalStatus.MISSING
    return FinalStatus.INVALID


# (old stub _rank removed; real _rank_candidates with full key is defined above)
