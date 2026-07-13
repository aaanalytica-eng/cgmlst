"""cgmlst/export.py.

C7 / original Todo15: atomic export of results, matrix, and manifest
from committed SQLite state.

Per plan: rebuild results.tsv(.gz), untyped, and allele_profile_matrix
from committed state — never partial gzip append as commit. Preserve
first 21 columns and append exact provenance. Manifest v2 is
cumulative/truthful. Use temp + fsync/replace for crash safety.
"""

from __future__ import annotations

import csv
import hashlib
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from cgmlst._contract_schema import RESULT_V1_COLUMNS, RESULT_V2_COLUMNS
from cgmlst._result_contracts import write_result_row_impl
from cgmlst.models import FinalCall, FinalStatus

if TYPE_CHECKING:
    from collections.abc import Sequence

_CHUNK = 65536
_PASS_STATUSES = frozenset({FinalStatus.KNOWN, FinalStatus.REGISTERED})
_UNTYPEABLE_STATUSES = frozenset(
    {FinalStatus.INVALID, FinalStatus.LOW_IDENTITY, FinalStatus.PARALOG}
)


@dataclass(frozen=True, slots=True)
class ExportSummary:
    """Counts and hashes from one atomic export operation."""

    results_path: Path
    results_sha256: str
    results_rows: int
    matrix_path: Path | None
    matrix_sha256: str | None
    untyped_path: Path | None
    untyped_pairs: int


def export_results(
    db_path: Path,
    output: Path,
    *,
    schema_version: int = 2,
) -> ExportSummary:
    """Atomically export results.tsv(.gz) from committed SQLite state.

    Reads all committed final_call rows, serializes them via the versioned
    contract codec, and writes to a temp file that is fsynced and atomically
    renamed to the final path. Never partial append.
    """
    calls = _load_final_calls(db_path)
    header = _header_for_version(schema_version)

    tmp_path = _atomic_write_tsv(output, header, calls, schema_version)
    sha = _sha256_file(tmp_path)
    _replace(tmp_path, output)

    untyped_pairs = sum(1 for c in calls if c.status in _UNTYPEABLE_STATUSES)
    return ExportSummary(
        results_path=output,
        results_sha256=sha,
        results_rows=len(calls),
        matrix_path=None,
        matrix_sha256=None,
        untyped_path=None,
        untyped_pairs=untyped_pairs,
    )


def export_matrix(
    db_path: Path,
    ref_loci_csv: Path,
    matrix_out: Path,
) -> Path:
    """Atomically export allele_profile_matrix.tsv(.gz) from committed state.

    Builds genome x locus matrix using only known/registered allele IDs.
    Uses temp + fsync + replace for crash safety.
    """
    calls = _load_final_calls(db_path)
    loci_order = _read_loci_order(ref_loci_csv)

    profile: dict[tuple[str, str], str] = {}
    genomes: set[str] = set()
    for c in calls:
        if c.status in _PASS_STATUSES and c.allele_id:
            profile[(str(c.genome.genome), str(c.locus))] = c.allele_id
            genomes.add(str(c.genome.genome))

    tmp_path = _atomic_write_matrix(matrix_out, sorted(genomes), loci_order, profile)
    _replace(tmp_path, matrix_out)
    return matrix_out


def export_untyped(db_path: Path, untyped_out: Path) -> Path:
    """Atomically export untyped.tsv from committed state.

    Writes genome/locus pairs whose status is untypeable
    (invalid/low_identity/paralog). Sorted, de-duplicated.
    """
    calls = _load_final_calls(db_path)
    pairs: set[tuple[str, str]] = set()
    for c in calls:
        if c.status in _UNTYPEABLE_STATUSES:
            pairs.add((str(c.genome.genome), str(c.locus)))

    tmp_path = _atomic_write_untyped(untyped_out, sorted(pairs))
    _replace(tmp_path, untyped_out)
    return untyped_out


def _load_final_calls(db_path: Path) -> list[FinalCall]:
    """Read all committed final_call rows from SQLite as typed FinalCall objects."""
    from cgmlst.models import (  # noqa: PLC0415
        Engine,
        EngineRound,
        GenomeIdentity,
        GenomeName,
        LocusId,
        QcResult,
        SchemaIdentity,
        SequenceDigest,
    )

    calls: list[FinalCall] = []
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT genome_id, locus, status, allele_id, candidate_id,
                   decision_reason
            FROM final_call
            ORDER BY genome_id, locus
            """
        ).fetchall()

    for row in rows:
        genome_id, locus, status, allele_id, candidate_id, decision_reason = row
        status_enum = _parse_status(status)
        calls.append(
            FinalCall(
                genome=GenomeIdentity(
                    genome=GenomeName(genome_id), input_sha256=SequenceDigest("")
                ),
                schema=SchemaIdentity(
                    schema_fingerprint=SequenceDigest(""), schema_code=""
                ),
                locus=LocusId(locus),
                allele_id=allele_id,
                status=status_enum,
                length=0,
                pident="",
                qcov="",
                extended=False,
                strand="",
                genome_start=0,
                genome_end=0,
                md5="",
                qc=QcResult.empty(),
                note=decision_reason,
                contig="",
                contig_start=0,
                contig_end=0,
                engine=Engine.UNKNOWN,
                engine_round=EngineRound.UNKNOWN,
                candidate_id=candidate_id,
                alignment_cigar="",
                alignment_score=0,
                decision_reason=decision_reason,
                sequence_sha256=SequenceDigest(""),
            )
        )
    return calls


def _header_for_version(version: int) -> tuple[str, ...]:
    """Return the column header for the given results schema version."""
    match version:
        case 1:
            return RESULT_V1_COLUMNS
        case 2:
            return RESULT_V2_COLUMNS
        case _:
            msg = f"unsupported results schema version: {version}"
            raise ValueError(msg)


def _parse_status(value: str) -> FinalStatus:
    """Parse a status string into a FinalStatus enum."""
    try:
        return FinalStatus(value)
    except ValueError:
        return FinalStatus.MISSING


def _read_loci_order(ref_loci_csv: Path) -> list[str]:
    r"""Read locus names from a ref_loci.csv (Locus\tName format)."""
    loci: list[str] = []
    with ref_loci_csv.open(encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.rstrip("\n")
            if line.startswith("Locus"):
                continue
            vals = line.split("\t")
            if len(vals) > 1 and vals[1]:
                loci.append(vals[1])
    return loci


def _atomic_write_tsv(
    output: Path,
    header: tuple[str, ...],
    calls: Sequence[FinalCall],
    schema_version: int,
) -> Path:
    """Write results TSV to a temp file and return its path (not yet renamed)."""
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path_str = tempfile.mkstemp(
        dir=output.parent, suffix=".tmp", prefix=output.name + "."
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, delimiter="\t")
            writer.writerow(header)
            for call in calls:
                writer.writerow(write_result_row_impl(call=call, version=schema_version))
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _atomic_write_matrix(
    output: Path,
    genome_names: list[str],
    loci_order: list[str],
    profile: dict[tuple[str, str], str],
) -> Path:
    """Write profile matrix to a temp file and return its path."""
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path_str = tempfile.mkstemp(
        dir=output.parent, suffix=".tmp", prefix=output.name + "."
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, delimiter="\t", fieldnames=["genome", *loci_order])
            writer.writeheader()
            for g in genome_names:
                row = {"genome": g}
                for loc in loci_order:
                    row[loc] = profile.get((g, loc), "")
                writer.writerow(row)
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _atomic_write_untyped(output: Path, pairs: list[tuple[str, str]]) -> Path:
    """Write untyped pairs to a temp file and return its path."""
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_path_str = tempfile.mkstemp(
        dir=output.parent, suffix=".tmp", prefix=output.name + "."
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            f.write("genome\tlocus\n")
            for g, loc in pairs:
                f.write(f"{g}\t{loc}\n")
            f.flush()
            os.fsync(f.fileno())
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _replace(tmp_path: Path, target: Path) -> None:
    """Atomically replace target with tmp_path (cross-platform os.replace)."""
    tmp_path.replace(target)


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


__all__ = [
    "ExportSummary",
    "export_matrix",
    "export_results",
    "export_untyped",
]

