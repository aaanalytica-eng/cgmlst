from __future__ import annotations

import csv
import gzip
from collections.abc import Mapping
from pathlib import Path
from typing import TextIO

from candidate_audit import CandidateAuditContext, audit_row_from_result


RC_MAP = str.maketrans("ACGTNacgtn", "TGCANtgcan")


def write_result_rows_candidate_fasta(
    results_path: Path,
    merged_dir: Path,
    fasta_path: Path,
    context: CandidateAuditContext,
    append: bool,
) -> int:
    genome_cache: dict[str, str] = {}
    written = 0
    fasta_path.parent.mkdir(parents=True, exist_ok=True)
    mode = "at" if append else "wt"
    with _open_text(results_path) as results_handle, _open_output_text(fasta_path, mode) as fasta_handle:
        reader = csv.DictReader(results_handle, delimiter="\t")
        for result_row in reader:
            genome = result_row.get("genome", "")
            if not genome:
                continue
            if genome not in genome_cache:
                genome_cache[genome] = _load_merged_sequence(merged_dir, genome)
            sequence = _sequence_from_result_row(result_row, genome_cache[genome])
            if not sequence:
                continue
            audit_row = audit_row_from_result(result_row, context)
            coords = f"{genome}:{audit_row.target_start}-{audit_row.target_end}:{audit_row.target_strand}"
            fasta_handle.write(
                f">{genome}|{audit_row.locus}|{context.engine}|rank=1|"
                f"status={audit_row.acceptance_status}|md5={audit_row.target_sequence_md5}|"
                f"coords={coords}\n"
            )
            for start in range(0, len(sequence), 60):
                fasta_handle.write(sequence[start:start + 60])
                fasta_handle.write("\n")
            written += 1
    return written


def _open_text(path: Path) -> TextIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("r", encoding="utf-8", newline="")


def _open_output_text(path: Path, mode: str) -> TextIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, mode, encoding="utf-8", newline="")
    return path.open(mode, encoding="utf-8", newline="")


def _load_merged_sequence(merged_dir: Path, genome: str) -> str:
    for suffix in (".fna", ".fna.gz"):
        candidate = merged_dir / f"{genome}{suffix}"
        if candidate.is_file():
            return _read_first_fasta_sequence(candidate)
    return ""


def _read_first_fasta_sequence(path: Path) -> str:
    parts: list[str] = []
    with _open_text(path) as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if parts:
                    break
                continue
            parts.append(line.upper())
    return "".join(parts)


def _sequence_from_result_row(result_row: Mapping[str, str], genome_sequence: str) -> str:
    if not genome_sequence:
        return ""
    try:
        start = int(result_row.get("genome_start", "") or "0")
        end = int(result_row.get("genome_end", "") or "0")
    except ValueError:
        return ""
    if start <= 0 or end <= 0:
        return ""
    left = min(start, end)
    right = max(start, end)
    if right > len(genome_sequence):
        return ""
    sequence = genome_sequence[left - 1:right].upper()
    if result_row.get("strand", "") == "-":
        return sequence.translate(RC_MAP)[::-1].upper()
    return sequence
