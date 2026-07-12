from __future__ import annotations

import gzip
from pathlib import Path
from typing import TextIO


UNRESOLVED_STATUSES = frozenset({"low_identity", "invalid", "genome_not_found"})


def collect_blastn_pairs(
    results_path: Path,
    untyped_path: Path,
    genome_ids: set[str],
    ref_loci: set[str],
    scope: str,
) -> set[tuple[str, str]]:
    if scope == "all":
        return {(genome, locus) for genome in genome_ids for locus in ref_loci}
    pairs: set[tuple[str, str]] = set()
    if untyped_path.is_file():
        with _open_text(untyped_path) as handle:
            next(handle, None)
            for line in handle:
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) >= 2 and parts[0] in genome_ids and parts[1] in ref_loci:
                    pairs.add((parts[0], parts[1]))
    if results_path.is_file():
        with _open_text(results_path) as handle:
            header = next(handle, "").rstrip("\r\n").split("\t")
            try:
                genome_idx = header.index("genome")
                locus_idx = header.index("locus")
                status_idx = header.index("status")
            except ValueError:
                return pairs
            for line in handle:
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) <= max(genome_idx, locus_idx, status_idx):
                    continue
                genome = parts[genome_idx]
                locus = parts[locus_idx]
                if genome in genome_ids and locus in ref_loci and parts[status_idx] in UNRESOLVED_STATUSES:
                    pairs.add((genome, locus))
    return pairs


def _open_text(path: Path) -> TextIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("r", encoding="utf-8", newline="")
