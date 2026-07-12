"""Boundary-safe contig staging for cgMLST pseudogenomes."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, NewType

GenomeId = NewType("GenomeId", str)
ContigId = NewType("ContigId", str)

BOUNDARY_WINDOW_BP = 10
SEED_MAX_GAP_BP = 100
MIN_SPACER_BP = 10_000

if TYPE_CHECKING:
    from pathlib import Path


class _NoAcceptedContigsError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ContigRecord:
    """Accepted source contig before pseudogenome staging."""

    contig_id: ContigId
    sequence: str


@dataclass(frozen=True, slots=True)
class StagedInterval:
    """Closed 1-based mapping from pseudogenome to source contig."""

    genome_id: GenomeId
    contig_id: ContigId
    pseudo_start: int
    pseudo_end: int
    contig_start: int
    contig_end: int


@dataclass(frozen=True, slots=True)
class StagedGenome:
    """Pseudogenome sequence plus all source-contig intervals."""

    genome_id: GenomeId
    pseudogenome: str
    input_sha256: str
    spacer_length: int
    intervals: tuple[StagedInterval, ...]


@dataclass(frozen=True, slots=True)
class MappedInterval:
    """Closed 1-based source interval mapped from one pseudogenome hit."""

    contig_id: ContigId
    contig_start: int
    contig_end: int
    sequence: str


@dataclass(frozen=True, slots=True)
class IntervalRejected:
    """Deterministic rejection result for unsafe pseudogenome intervals."""

    reason: str


def spacer_length_for(max_reference_length: int) -> int:
    """Calculate a spacer longer than any supported cross-contig seed."""
    return max(
        MIN_SPACER_BP,
        max_reference_length + (2 * BOUNDARY_WINDOW_BP) + SEED_MAX_GAP_BP,
    )


def stage_contigs(
    genome_id: GenomeId,
    contigs: tuple[ContigRecord, ...],
    min_contig: int,
    max_reference_length: int,
) -> StagedGenome:
    """Build a pseudogenome and reversible interval map from accepted contigs."""
    kept = tuple(record for record in contigs if len(record.sequence) >= min_contig)
    if not kept:
        raise _NoAcceptedContigsError

    spacer_length = spacer_length_for(max_reference_length)
    spacer = "N" * spacer_length
    parts: list[str] = []
    intervals: list[StagedInterval] = []
    pseudo_pos = 1

    for index, record in enumerate(kept):
        if index > 0:
            parts.append(spacer)
            pseudo_pos += spacer_length
        sequence = normalize_sequence(record.sequence)
        start = pseudo_pos
        end = start + len(sequence) - 1
        parts.append(sequence)
        intervals.append(
            StagedInterval(
                genome_id=genome_id,
                contig_id=record.contig_id,
                pseudo_start=start,
                pseudo_end=end,
                contig_start=1,
                contig_end=len(sequence),
            ),
        )
        pseudo_pos = end + 1

    pseudogenome = "".join(parts)
    return StagedGenome(
        genome_id=genome_id,
        pseudogenome=pseudogenome,
        input_sha256=hashlib.sha256(pseudogenome.encode("ascii")).hexdigest(),
        spacer_length=spacer_length,
        intervals=tuple(intervals),
    )


def normalize_sequence(sequence: str) -> str:
    """Normalize FASTA sequence text before staging."""
    return "".join(sequence.split()).upper()


def map_pseudogenome_interval(
    staged: StagedGenome,
    pseudo_start: int,
    pseudo_end: int,
) -> MappedInterval | IntervalRejected:
    """Map a 1-based closed pseudogenome interval to a single source contig."""
    if pseudo_start <= 0 or pseudo_end <= 0 or pseudo_start > pseudo_end:
        return IntervalRejected(reason="REJECTED_INVALID_INTERVAL")

    matches = tuple(
        interval
        for interval in staged.intervals
        if pseudo_start >= interval.pseudo_start and pseudo_end <= interval.pseudo_end
    )
    if len(matches) != 1:
        return IntervalRejected(reason="REJECTED_CONTIG_BOUNDARY")

    interval = matches[0]
    offset_start = pseudo_start - interval.pseudo_start
    offset_end = pseudo_end - interval.pseudo_start
    contig_start = interval.contig_start + offset_start
    contig_end = interval.contig_start + offset_end
    sequence = staged.pseudogenome[pseudo_start - 1 : pseudo_end]
    return MappedInterval(
        contig_id=interval.contig_id,
        contig_start=contig_start,
        contig_end=contig_end,
        sequence=sequence,
    )


def write_pseudogenome_fasta(staged: StagedGenome, out_path: Path) -> None:
    """Write one staged pseudogenome FASTA record."""
    with out_path.open("w", encoding="ascii", newline="") as handle:
        _ = handle.write(f">{staged.genome_id}\n")
        for index in range(0, len(staged.pseudogenome), 80):
            _ = handle.write(staged.pseudogenome[index : index + 80])
            _ = handle.write("\n")


def interval_rows(staged: StagedGenome) -> tuple[tuple[str, ...], ...]:
    """Return TSV-ready closed 1-based contig interval rows."""
    return tuple(
        (
            interval.genome_id,
            interval.contig_id,
            str(interval.pseudo_start),
            str(interval.pseudo_end),
            str(interval.contig_start),
            str(interval.contig_end),
            staged.input_sha256,
        )
        for interval in staged.intervals
    )
