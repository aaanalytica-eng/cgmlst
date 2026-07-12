from __future__ import annotations

from pathlib import Path

import pytest

from cgmlst.contigs import (
    ContigId,
    ContigRecord,
    GenomeId,
    IntervalRejected,
    MappedInterval,
    interval_rows,
    map_pseudogenome_interval,
    spacer_length_for,
    stage_contigs,
    write_pseudogenome_fasta,
)


def test_spacer_length_uses_schema_maximum_and_seed_gap() -> None:
    assert spacer_length_for(100) == 10_000
    assert spacer_length_for(20_000) == 20_120


def test_stage_contigs_maps_source_coordinates_exactly() -> None:
    staged = stage_contigs(
        genome_id=GenomeId("sample"),
        contigs=(
            ContigRecord(contig_id=ContigId("c1"), sequence="aaaatgcccc"),
            ContigRecord(contig_id=ContigId("c2"), sequence="gggtttaaaa"),
        ),
        min_contig=1,
        max_reference_length=100,
    )

    mapped = map_pseudogenome_interval(staged, 2, 6)

    assert isinstance(mapped, MappedInterval)
    assert mapped.contig_id == ContigId("c1")
    assert mapped.contig_start == 2
    assert mapped.contig_end == 6
    assert mapped.sequence == "AAATG"
    assert "N" * staged.spacer_length in staged.pseudogenome


def test_stage_contigs_rejects_spacer_and_cross_contig_intervals() -> None:
    staged = stage_contigs(
        genome_id=GenomeId("sample"),
        contigs=(
            ContigRecord(contig_id=ContigId("c1"), sequence="A" * 12),
            ContigRecord(contig_id=ContigId("c2"), sequence="C" * 12),
        ),
        min_contig=1,
        max_reference_length=100,
    )

    spacer_start = 13
    spacer_hit = map_pseudogenome_interval(staged, spacer_start, spacer_start + 1)
    cross_hit = map_pseudogenome_interval(staged, 10, staged.intervals[1].pseudo_start + 2)

    assert spacer_hit == IntervalRejected(reason="REJECTED_CONTIG_BOUNDARY")
    assert cross_hit == IntervalRejected(reason="REJECTED_CONTIG_BOUNDARY")


def test_stage_contigs_filters_short_contigs_and_rejects_duplicate_empty_input() -> None:
    staged = stage_contigs(
        genome_id=GenomeId("sample"),
        contigs=(
            ContigRecord(contig_id=ContigId("short"), sequence="AC"),
            ContigRecord(contig_id=ContigId("long"), sequence="ACGTACGT"),
        ),
        min_contig=4,
        max_reference_length=100,
    )

    assert tuple(interval.contig_id for interval in staged.intervals) == (ContigId("long"),)
    with pytest.raises(ValueError):
        stage_contigs(
            genome_id=GenomeId("empty"),
            contigs=(ContigRecord(contig_id=ContigId("short"), sequence="AC"),),
            min_contig=4,
            max_reference_length=100,
        )


def test_interval_rows_and_fasta_output_are_deterministic(tmp_path: Path) -> None:
    staged = stage_contigs(
        genome_id=GenomeId("sample"),
        contigs=(ContigRecord(contig_id=ContigId("c1"), sequence="ACGT"),),
        min_contig=1,
        max_reference_length=100,
    )
    out_path = tmp_path / "sample.fna"

    write_pseudogenome_fasta(staged, out_path)

    assert interval_rows(staged) == (
        ("sample", "c1", "1", "4", "1", "4", staged.input_sha256),
    )
    assert out_path.read_text(encoding="ascii") == ">sample\nACGT\n"
