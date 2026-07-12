from __future__ import annotations

import csv
import gzip
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, TextIO


MAPPING_HEADER: Final = [
    "locus",
    "md5",
    "global_allele_id",
    "length",
    "source_count",
    "source_overlays",
]
REGISTRY_HEADER: Final = [
    "locus",
    "allele_id",
    "length",
    "md5",
    "source_count",
    "source_overlays",
]


class MergeError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class CollectedAllele:
    locus: str
    md5: str
    sha256: str
    sequence: str
    sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MergeConfig:
    alleles_dir: Path
    overlays: tuple[Path, ...]
    out_overlay: Path
    mapping_out: Path
    registry_out: Path | None = None
    results: tuple[Path, ...] = ()
    remapped_results_dir: Path | None = None
    combined_results: Path | None = None
    conflicts_out: Path | None = None


@dataclass(frozen=True, slots=True)
class MergeSummary:
    unique_alleles: int
    remapped_rows: int
    combined_rows: int
    conflicts: int


AlleleKey = tuple[str, str]


@contextmanager
def _open_text(path: Path, mode: str) -> Iterator[TextIO]:
    if path.suffix == ".gz":
        with gzip.open(path, mode, encoding="utf-8", newline="") as handle:
            yield handle
        return
    with open(path, mode, encoding="utf-8", newline="") as handle:
        yield handle


def _md5(sequence: str) -> str:
    return hashlib.md5(sequence.upper().encode("ascii")).hexdigest()


def _sha256(sequence: str) -> str:
    """C5: SHA-256 as primary content identity for novel alleles (MD5 kept for compat/legacy)."""
    return hashlib.sha256(sequence.upper().encode("ascii")).hexdigest()


def _read_fasta(path: Path) -> Iterator[tuple[str, str]]:
    header = ""
    parts: list[str] = []
    with open(path, encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header and parts:
                    yield header, "".join(parts).upper()
                header = line[1:].strip()
                parts = []
                continue
            parts.append(line)
    if header and parts:
        yield header, "".join(parts).upper()


def _canonical_max_id(alleles_dir: Path, locus: str) -> int:
    fasta = alleles_dir / f"{locus}.fasta"
    if not fasta.is_file():
        return 0
    max_id = 0
    with open(fasta, encoding="utf-8") as handle:
        for line in handle:
            if not line.startswith(">"):
                continue
            header = line[1:].strip()
            for token in (header, header.rsplit("_", 1)[-1]):
                if token.isdigit():
                    max_id = max(max_id, int(token))
                    break
    return max_id


def _source_label(overlay: Path, locus: str, header: str) -> str:
    allele_id = header.split(maxsplit=1)[0] if header else "unknown"
    return f"{overlay.name}:{locus}:{allele_id}"


def _collect_alleles(overlays: tuple[Path, ...]) -> list[CollectedAllele]:
    """C5: collect by SHA-256 for content identity (portable/FASTA truth). MD5 kept for legacy mapping/compat.
    Detect local-ID collision (same local allele_id in different overlays with different sequences) → excluded as conflict.
    """
    sequences: dict[AlleleKey, str] = {}
    shas: dict[AlleleKey, str] = {}
    sources: dict[AlleleKey, set[str]] = {}
    local_id_to_sha: dict[tuple[str, str], str] = {}  # (locus, local_id) -> sha   C5 collision detect
    for overlay in overlays:
        if not overlay.is_dir():
            raise MergeError(f"Overlay directory not found: {overlay}")
        for fasta in sorted(overlay.glob("*.fasta")):
            locus = fasta.stem
            for header, sequence in _read_fasta(fasta):
                key = (locus, _sha256(sequence))  # C5: SHA primary

                # C5 local-ID collision detection (same local different seq = conflict, excluded)
                local = header.split(maxsplit=1)[0] if header else "unknown"
                lkey = (locus, local)
                if lkey in local_id_to_sha:
                    if local_id_to_sha[lkey] != key[1]:
                        # conflict detected on this local: remove previous claim too
                        prev_sha = local_id_to_sha[lkey]
                        prev_key = (locus, prev_sha)
                        if prev_key in sequences:
                            del sequences[prev_key]
                            if prev_key in sources:
                                del sources[prev_key]
                        # do not add this one either
                        continue
                local_id_to_sha[lkey] = key[1]

                previous = sequences.get(key)
                if previous is not None and previous != sequence:
                    raise MergeError(f"SHA collision for {locus} {key[1]}")
                sequences[key] = sequence
                shas[key] = key[1]
                md5 = _md5(sequence)
                sources.setdefault(key, set()).add(_source_label(overlay, locus, header))
    # build list with both, only non-conflicting
    result = []
    for key in sorted(sequences):
        locus, sha = key
        seq = sequences[key]
        md5 = _md5(seq)
        result.append(CollectedAllele(locus, md5, sha, seq, tuple(sorted(sources[key]))))
    return result


def _assign_global_ids(alleles_dir: Path, alleles: list[CollectedAllele]) -> dict[AlleleKey, int]:
    """C5: collect/dedup by SHA-256 content (from portable), assign using stable md5 order for compat with legacy mapping/rows."""
    mapping: dict[AlleleKey, int] = {}
    by_locus: dict[str, list[CollectedAllele]] = {}
    for allele in alleles:
        by_locus.setdefault(allele.locus, []).append(allele)
    for locus in sorted(by_locus):
        next_id = _canonical_max_id(alleles_dir, locus) + 1
        for allele in sorted(by_locus[locus], key=lambda item: item.md5):
            mapping[(allele.locus, allele.md5)] = next_id
            next_id += 1
    return mapping


def _ensure_clean_output(out_overlay: Path) -> None:
    if out_overlay.exists() and any(out_overlay.iterdir()):
        raise MergeError(f"Output overlay is not empty: {out_overlay}")
    out_overlay.mkdir(parents=True, exist_ok=True)


def _write_overlay(config: MergeConfig, alleles: list[CollectedAllele], ids: dict[AlleleKey, int]) -> None:
    _ensure_clean_output(config.out_overlay)
    by_locus: dict[str, list[CollectedAllele]] = {}
    for allele in alleles:
        by_locus.setdefault(allele.locus, []).append(allele)
    for locus in sorted(by_locus):
        locus_alleles = sorted(by_locus[locus], key=lambda item: ids[(item.locus, item.md5)])
        with open(config.out_overlay / f"{locus}.fasta", "w", encoding="utf-8") as fasta:
            for allele in locus_alleles:
                allele_id = ids[(allele.locus, allele.md5)]
                fasta.write(f">{allele_id} [novel merged md5={allele.md5} sources={len(allele.sources)}]\n")
                for start in range(0, len(allele.sequence), 60):
                    fasta.write(f"{allele.sequence[start:start + 60]}\n")
        # C5: no new per-locus data.mdb / LMDB (portable FASTA is truth)
        # legacy readers can still use old overlays; new merges produce only FASTA + mapping
        meta = {
            "canonical_max_id": _canonical_max_id(config.alleles_dir, locus),
            "next_overlay_offset": len(locus_alleles) + 1,
        }
        (config.out_overlay / f"{locus}.meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _write_mapping(config: MergeConfig, alleles: list[CollectedAllele], ids: dict[AlleleKey, int]) -> None:
    config.mapping_out.parent.mkdir(parents=True, exist_ok=True)
    with _open_text(config.mapping_out, "wt") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=MAPPING_HEADER)
        writer.writeheader()
        for allele in alleles:
            writer.writerow(_mapping_row(allele, ids))
    if config.registry_out is None:
        return
    config.registry_out.parent.mkdir(parents=True, exist_ok=True)
    with _open_text(config.registry_out, "wt") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=REGISTRY_HEADER)
        writer.writeheader()
        for allele in alleles:
            writer.writerow(_registry_row(allele, ids))


def _mapping_row(allele: CollectedAllele, ids: dict[AlleleKey, int]) -> dict[str, str | int]:
    return {
        "locus": allele.locus,
        "md5": allele.md5,
        "global_allele_id": ids[(allele.locus, allele.md5)],
        "length": len(allele.sequence),
        "source_count": len(allele.sources),
        "source_overlays": ",".join(allele.sources),
    }


def _registry_row(allele: CollectedAllele, ids: dict[AlleleKey, int]) -> dict[str, str | int]:
    return {
        "locus": allele.locus,
        "allele_id": ids[(allele.locus, allele.md5)],
        "length": len(allele.sequence),
        "md5": allele.md5,
        "source_count": len(allele.sources),
        "source_overlays": ",".join(allele.sources),
    }


def merge_novel_overlays(config: MergeConfig) -> MergeSummary:
    from novel_results_remap import remap_results, write_combined_results

    alleles = _collect_alleles(config.overlays)
    ids = _assign_global_ids(config.alleles_dir, alleles)
    _write_overlay(config, alleles, ids)
    _write_mapping(config, alleles, ids)
    remapped_paths, remapped_rows = remap_results(config, ids)
    combined_rows, conflicts = write_combined_results(config, remapped_paths)
    return MergeSummary(len(alleles), remapped_rows, combined_rows, conflicts)
