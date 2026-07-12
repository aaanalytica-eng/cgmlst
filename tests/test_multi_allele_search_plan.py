from __future__ import annotations

from pathlib import Path

from cgmlst_run import (
    MultiAlleleReferenceOptions as LegacyMultiAlleleReferenceOptions,
)
from cgmlst_run import _planned_multi_allele_reference_rounds
from cgmlst.engines.multi_allele import MultiAlleleReferenceOptions, plan_multi_allele_rounds


def _write_many_alleles(path: Path, count: int) -> None:
    lines: list[str] = []
    for index in range(1, count + 1):
        suffix = f"{index:06d}"
        sequence = ("A" * 94) + suffix
        lines.extend((f">{index}", sequence))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_exhaustive_round_chunks_include_rare_high_index_allele(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    _write_many_alleles(alleles_dir / "LOC1.fasta", 750)

    rounds = plan_multi_allele_rounds(
        alleles_dir,
        ("LOC1",),
        MultiAlleleReferenceOptions(
            mode="representatives-then-full",
            reps_per_length=2,
            exhaustive_chunk_size=200,
        ),
    )

    full_records = [
        record
        for round_plan in rounds
        if round_plan.mode == "all"
        for record in round_plan.records
    ]

    assert rounds[0].mode == "representatives"
    assert any(record.allele_index == 749 for record in full_records)
    assert all(len(round_plan.records) <= 200 for round_plan in rounds if round_plan.mode == "all")


def test_representative_round_is_deterministic_by_valid_length(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC1.fasta").write_text(
        ">1\nAAAAAAAAAA\n"
        ">2\nAAAAAAAACC\n"
        ">3\nCCCCCCCCCC\n"
        ">4\nAAAAAAAAAAAAA\n"
        ">5\nCCCCCCCCCCCCC\n"
        ">6\nAAAAAAAAAAAAAAAAAAAA\n",
        encoding="utf-8",
    )

    first = plan_multi_allele_rounds(
        alleles_dir,
        ("LOC1",),
        MultiAlleleReferenceOptions(mode="representatives", reps_per_length=2),
    )
    second = plan_multi_allele_rounds(
        alleles_dir,
        ("LOC1",),
        MultiAlleleReferenceOptions(mode="representatives", reps_per_length=2),
    )

    assert first == second
    assert tuple(record.allele_index for record in first[0].records) == (1, 3, 4, 5)


def test_legacy_runtime_round_planner_chunks_full_fallback(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    _write_many_alleles(alleles_dir / "LOC1.fasta", 750)

    rounds = _planned_multi_allele_reference_rounds(
        alleles_dir,
        ["LOC1"],
        "all",
        LegacyMultiAlleleReferenceOptions(
            mode="all",
            max_alleles_per_locus=200,
            reps_per_length=2,
        ),
    )

    assert [len(round_plan.records) for round_plan in rounds] == [200, 200, 200, 150]
    assert any(record.allele_index == 749 for round_plan in rounds for record in round_plan.records)
