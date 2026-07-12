from __future__ import annotations

import csv
from pathlib import Path

from blastn_fallback import (
    BlastnHit,
    BlastnOptions,
    load_reference_sequences,
    parse_blastn_tabular,
)
from blastn_pairs import collect_blastn_pairs
from cgmlst.engines.blastn import (
    candidate_calls_from_blastn_hits,
    prepare_blastn_candidate_calls,
)
from cgmlst.models import Engine, EngineRound
from cgmlst_run import RESULTS_HEADER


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


def test_collect_blastn_pairs_uses_untyped_and_unresolved_result_rows(tmp_path: Path) -> None:
    results = tmp_path / "results.tsv"
    with results.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(RESULTS_HEADER)
        writer.writerow(
            [
                "g1",
                "LOC1",
                "",
                "low_identity",
                "",
                "82",
                "100",
                "",
                "+",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )
        writer.writerow(
            [
                "g1",
                "LOC2",
                "7",
                "known",
                "",
                "100",
                "100",
                "",
                "+",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
                "",
            ]
        )
    untyped = tmp_path / "untyped.txt"
    untyped.write_text("genome\tlocus\ng1\tLOC3\ng2\tLOC1\n", encoding="utf-8")

    pairs = collect_blastn_pairs(
        results,
        untyped,
        genome_ids={"g1"},
        ref_loci={"LOC1", "LOC2", "LOC3"},
        scope="unresolved",
    )

    assert pairs == {("g1", "LOC1"), ("g1", "LOC3")}


def test_parse_blastn_tabular_normalizes_minus_strand(tmp_path: Path) -> None:
    blastn_out = tmp_path / "blastn.tsv"
    blastn_out.write_text(
        "LOC1\tcontig1\t99.5\t100\t0\t0\t1\t100\t500\t401\t1e-50\t250\t100\t1000\n",
        encoding="utf-8",
    )

    hits = parse_blastn_tabular(blastn_out, "g1", _options())

    assert len(hits) == 1
    hit = hits[0]
    assert hit.strand == "-"
    assert hit.sstart == 401
    assert hit.send == 500
    assert hit.qcov == 100.0
    assert hit.to_hit_row()["sstr"] == "-"

    # 11.1 substep: basic wire of converter from parsed output; verifies CandidateCall emission
    # (all hits reach; plus/minus from parse preserved; engine/round correct; no acceptance done here)
    hits_by_pair = {("g1", "LOC1"): hits}
    calls = candidate_calls_from_blastn_hits(hits_by_pair)
    assert len(calls) == 1
    c = calls[0]
    assert c.engine == Engine.BLASTN
    assert c.engine_round == EngineRound.BLASTN
    assert c.locus == "LOC1"
    assert c.alignment.strand == "-"
    assert c.alignment.contig_start == 401
    assert c.alignment.contig_end == 500
    assert c.acceptance.name == "ACCEPTED"  # producer placeholder; real decider later
    assert c.decision_reason == "blastn_hit"


def test_load_reference_sequences_keeps_requested_loci(tmp_path: Path) -> None:
    fasta = tmp_path / "ref.fasta"
    fasta.write_text(">LOC1 something\nATGC\n>LOC2\nGGGG\n", encoding="utf-8")

    refs = load_reference_sequences(fasta, {"LOC2"})

    assert refs == {"LOC2": "GGGG"}


def test_candidate_calls_from_blastn_hits_emits_all_for_multi_hit(tmp_path: Path) -> None:
    """Multi-hit case to assert 'emit all' (len==N) as recommended in review for Todo 11.

    Exercises candidate_calls_from_blastn_hits imported from cgmlst.engines.blastn
    (typed package per migration).
    """
    # two hits for same (genome,locus) pair; parse keeps both (post 70/70)
    blastn_out = tmp_path / "blastn.tsv"
    blastn_out.write_text(
        "LOC1\tcontig1\t99.5\t100\t0\t0\t1\t100\t500\t401\t1e-50\t250\t100\t1000\n"
        "LOC1\tcontig1\t98.0\t100\t0\t0\t1\t100\t600\t501\t1e-40\t200\t100\t1000\n",
        encoding="utf-8",
    )

    hits = parse_blastn_tabular(blastn_out, "g1", _options())
    assert len(hits) == 2

    hits_by_pair = {("g1", "LOC1"): hits}
    calls = candidate_calls_from_blastn_hits(hits_by_pair)
    assert len(calls) == 2  # emit-all, no truncation inside adapter
    assert calls[0].engine == Engine.BLASTN
    assert calls[1].engine == Engine.BLASTN
    assert calls[0].locus == "LOC1"
    assert calls[0].alignment.contig_start != calls[1].alignment.contig_start
    # enhanced per review: more fields asserted for emit-all (decision, acceptance placeholder)
    assert calls[0].decision_reason == "blastn_hit"
    assert calls[0].acceptance.name == "ACCEPTED"

    # C3: test command in prepare (recorded in decision_reason)
    calls_with_cmd = candidate_calls_from_blastn_hits(hits_by_pair, command="blastn-v1")
    assert "cmd=blastn-v1" in calls_with_cmd[0].decision_reason

    # 11.4: exercise the prepare bridge (new typed consumption helper) + len
    prepared = prepare_blastn_candidate_calls(hits_by_pair)
    assert len(prepared) == 2
    assert prepared[0].engine == Engine.BLASTN

    # C3 AC: prepare with explicit command records it in decision_reason (version/cmd captured in stage)
    prepared_cmd = prepare_blastn_candidate_calls(hits_by_pair, command="/path/blastn (version: 2.15)")
    assert len(prepared_cmd) == 2
    assert "cmd=/path/blastn (version: 2.15)" in prepared_cmd[0].decision_reason


def test_two_blastn_regions_yield_paralog_via_resolver():
    """AC: two passing regions -> PARALOG; all reach ledger; stage no first choice (via calls)."""
    from dataclasses import replace

    from cgmlst.models import Acceptance
    from cgmlst.resolver import resolve_candidates, FinalStatus

    # two distant hits (same contig=genome, low IoU) both passing collect
    h1 = BlastnHit("g1", "LOC1", 99.0, 100.0, 300.0, "1e-60", 100, 100, 1, 100, 100, 200, "+")
    h2 = BlastnHit("g1", "LOC1", 99.0, 100.0, 300.0, "1e-60", 100, 100, 1, 100, 400, 500, "+")
    hits_by_pair = {("g1", "LOC1"): [h1, h2]}
    calls = candidate_calls_from_blastn_hits(hits_by_pair, command="blastn --version X")
    assert len(calls) == 2
    for c in calls:
        assert c.engine == Engine.BLASTN
        assert c.engine_round == EngineRound.BLASTN
        assert "cmd=blastn --version X" in c.decision_reason
        assert c.alignment.contig == "g1"
        assert c.alignment.strand == "+"

    # force ACCEPTED + overall qc true (simulates passing regions for cluster eligibility)
    calls = [
        replace(c, acceptance=Acceptance.ACCEPTED, qc=replace(c.qc, overall=True)) for c in calls
    ]

    finals = resolve_candidates(calls)
    assert len(finals) == 1
    assert finals[0].status is FinalStatus.PARALOG
    assert finals[0].allele_id == ""
