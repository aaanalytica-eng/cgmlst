"""Multi-allele LexicMap reference planning."""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TextIO

from cgmlst._contract_schema import CANDIDATE_LEDGER_V1_COLUMNS
from cgmlst.engines.lexicmap_ledger import candidate_to_ledger_row

if TYPE_CHECKING:
    from pathlib import Path

    from cgmlst.models import CandidateCall

MultiAlleleReferenceMode = Literal["all", "representatives", "representatives-then-full"]
KMER_SIZE = 7
REFERENCE_LENGTH_TOLERANCE_BP = 9


@dataclass(frozen=True, slots=True)
class MultiAlleleReferenceOptions:
    """Controls representative and exhaustive multi-allele reference rounds."""

    mode: MultiAlleleReferenceMode = "all"
    reps_per_length: int = 2
    exhaustive_chunk_size: int = 500


@dataclass(frozen=True, slots=True)
class AlleleRecord:
    """One known allele sequence from a locus FASTA."""

    locus: str
    allele_index: int
    sequence: str


@dataclass(frozen=True, slots=True)
class MultiAlleleReferenceRound:
    """One reference FASTA search round."""

    label: str
    mode: Literal["representatives", "all"]
    records: tuple[AlleleRecord, ...]


@dataclass(frozen=True, slots=True)
class MultiAlleleCandidateLedgerTarget:
    """Destination for an immutable multi-allele candidate ledger."""

    directory: Path
    stem: str


@dataclass(frozen=True, slots=True)
class MultiAlleleCandidateLedger:
    """Written immutable multi-allele candidate ledger metadata."""

    path: Path
    sha256: str
    candidate_count: int


def plan_multi_allele_rounds(
    alleles_dir: Path,
    loci: tuple[str, ...],
    options: MultiAlleleReferenceOptions,
) -> tuple[MultiAlleleReferenceRound, ...]:
    """Plan deterministic representative and exhaustive fallback rounds."""
    representatives: list[AlleleRecord] = []
    exhaustive: list[AlleleRecord] = []
    for locus in loci:
        records = _load_locus_records(alleles_dir, locus)
        match options.mode:
            case "all":
                exhaustive.extend(records)
            case "representatives":
                representatives.extend(_representatives(records, options.reps_per_length))
            case "representatives-then-full":
                selected = _representatives(records, options.reps_per_length)
                representatives.extend(selected)
                selected_keys = {(record.locus, record.allele_index) for record in selected}
                exhaustive.extend(
                    record for record in records if _record_key(record) not in selected_keys
                )

    rounds: list[MultiAlleleReferenceRound] = []
    if representatives:
        rounds.append(
            MultiAlleleReferenceRound(
                label="representatives",
                mode="representatives",
                records=tuple(representatives),
            ),
        )
    rounds.extend(_exhaustive_rounds(exhaustive, options.exhaustive_chunk_size))
    return tuple(rounds)


def allele_query_id(record: AlleleRecord) -> str:
    """Build the stable multi-allele query id for one allele record."""
    return f"{record.locus}__allele__{record.allele_index}"


def write_reference_fasta(handle: TextIO, records: tuple[AlleleRecord, ...]) -> int:
    """Write records in LexicMap query FASTA format."""
    for record in records:
        _ = handle.write(f">{allele_query_id(record)}\n{record.sequence}\n")
    return len(records)


def combine_multi_allele_candidate_rounds(
    rounds: tuple[tuple[CandidateCall, ...], ...],
) -> tuple[CandidateCall, ...]:
    """Combine representative and exhaustive chunk candidates without pair-key collapse."""
    candidates: list[CandidateCall] = []
    seen_candidate_ids: set[str] = set()
    for round_candidates in rounds:
        for candidate in round_candidates:
            candidate_id = str(candidate.candidate_id)
            if candidate_id in seen_candidate_ids:
                continue
            seen_candidate_ids.add(candidate_id)
            candidates.append(candidate)
    # Preserve every distinct physical hit; collapse only the same
    # content-addressed call re-emitted by overlapping search rounds.
    return tuple(candidates)


def write_multi_allele_candidate_ledger(
    candidates: tuple[CandidateCall, ...],
    target: MultiAlleleCandidateLedgerTarget,
) -> MultiAlleleCandidateLedger:
    """Persist candidates to a content-addressed immutable gzip TSV ledger."""
    target.directory.mkdir(parents=True, exist_ok=True)
    payload = _candidate_ledger_payload(candidates)
    compressed = gzip.compress(payload, mtime=0)
    digest = hashlib.sha256(compressed).hexdigest()
    path = target.directory / f"{target.stem}.{digest[:16]}.tsv.gz"
    try:
        with path.open("xb") as handle:
            _ = handle.write(compressed)
    except FileExistsError:
        pass
    return MultiAlleleCandidateLedger(path=path, sha256=digest, candidate_count=len(candidates))


def _load_locus_records(alleles_dir: Path, locus: str) -> tuple[AlleleRecord, ...]:
    fasta_path = _locus_fasta_path(alleles_dir, locus)
    if fasta_path is None:
        return ()
    return tuple(
        AlleleRecord(locus=locus, allele_index=index, sequence=sequence)
        for index, sequence in _iter_fasta_sequences(fasta_path)
    )


def _locus_fasta_path(alleles_dir: Path, locus: str) -> Path | None:
    fasta_path = alleles_dir / f"{locus}.fasta"
    if fasta_path.exists():
        return fasta_path
    fallback_path = alleles_dir / f"{locus}_cds.fasta"
    if fallback_path.exists():
        return fallback_path
    return None


def _iter_fasta_sequences(fasta_path: Path) -> tuple[tuple[int, str], ...]:
    records: list[tuple[int, str]] = []
    sequence_parts: list[str] = []
    with fasta_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            if text.startswith(">"):
                if sequence_parts:
                    records.append((len(records) + 1, "".join(sequence_parts).upper()))
                    sequence_parts = []
            else:
                sequence_parts.append(text)
    if sequence_parts:
        records.append((len(records) + 1, "".join(sequence_parts).upper()))
    return tuple(records)


def _representatives(
    records: tuple[AlleleRecord, ...],
    reps_per_length: int,
) -> tuple[AlleleRecord, ...]:
    if not records:
        return ()
    ref = records[0]
    valid = tuple(
        record
        for record in records
        if abs(len(record.sequence) - len(ref.sequence)) <= REFERENCE_LENGTH_TOLERANCE_BP
    )
    selected: dict[tuple[str, int], AlleleRecord] = {_record_key(ref): ref}
    by_length: dict[int, list[AlleleRecord]] = {}
    for record in valid:
        by_length.setdefault(len(record.sequence), []).append(record)
    for length in sorted(by_length):
        group = tuple(sorted(by_length[length], key=lambda record: record.allele_index))
        already = tuple(record for record in group if _record_key(record) in selected)
        for record in _farthest_first(group, max(0, reps_per_length - len(already)), already):
            selected[_record_key(record)] = record
    rest = sorted(
        (record for key, record in selected.items() if key != _record_key(ref)),
        key=lambda record: (len(record.sequence), record.allele_index),
    )
    return (ref, *rest)


def _farthest_first(
    records: tuple[AlleleRecord, ...],
    limit: int,
    seeds: tuple[AlleleRecord, ...],
) -> tuple[AlleleRecord, ...]:
    remaining = [record for record in records if record not in seeds]
    selected = list(seeds)
    picked: list[AlleleRecord] = []
    while remaining and len(picked) < limit:
        next_record = max(
            remaining,
            key=lambda record: (_nearest_distance(record, tuple(selected)), -record.allele_index),
        )
        picked.append(next_record)
        selected.append(next_record)
        remaining.remove(next_record)
    return tuple(picked)


def _nearest_distance(record: AlleleRecord, selected: tuple[AlleleRecord, ...]) -> float:
    if not selected:
        return 1.0
    return min(_kmer_distance(record.sequence, item.sequence) for item in selected)


def _kmer_distance(left: str, right: str) -> float:
    left_kmers = _kmers(left)
    right_kmers = _kmers(right)
    union_size = len(left_kmers | right_kmers)
    if union_size == 0:
        return 0.0
    return 1.0 - (len(left_kmers & right_kmers) / union_size)


def _kmers(sequence: str) -> frozenset[str]:
    if len(sequence) <= KMER_SIZE:
        return frozenset((sequence,))
    return frozenset(
        sequence[index : index + KMER_SIZE] for index in range(len(sequence) - KMER_SIZE + 1)
    )


def _exhaustive_rounds(
    records: list[AlleleRecord],
    chunk_size: int,
) -> tuple[MultiAlleleReferenceRound, ...]:
    if chunk_size <= 0:
        return ()
    ordered = tuple(sorted(records, key=lambda record: (record.locus, record.allele_index)))
    rounds: list[MultiAlleleReferenceRound] = []
    for offset in range(0, len(ordered), chunk_size):
        chunk = ordered[offset : offset + chunk_size]
        rounds.append(
            MultiAlleleReferenceRound(
                label=f"full_{(offset // chunk_size) + 1:03d}",
                mode="all",
                records=chunk,
            ),
        )
    return tuple(rounds)


def _record_key(record: AlleleRecord) -> tuple[str, int]:
    return record.locus, record.allele_index


def _candidate_ledger_payload(candidates: tuple[CandidateCall, ...]) -> bytes:
    text = io.StringIO()
    writer = csv.writer(text, delimiter=chr(9), lineterminator=chr(10))
    writer.writerow(CANDIDATE_LEDGER_V1_COLUMNS)
    writer.writerows(candidate_to_ledger_row(candidate) for candidate in candidates)
    return text.getvalue().encode("utf-8")
