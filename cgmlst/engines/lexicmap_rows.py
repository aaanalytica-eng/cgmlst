"""Typed LexicMap TSV row parsing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from cgmlst.models import BatchId, CandidateId, RunId

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class RawLexicMapRow:
    """One raw search TSV row preserving its original cells."""

    index: int
    values: dict[str, str]
    cells: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ParsedLexicMapRow:
    """Typed subset of a LexicMap HSP row needed by candidate production."""

    index: int
    query: str
    genome: str
    raw_subject: str
    sstart: int
    send: int
    strand: str
    pident: str
    qcov: str
    bitscore: str
    cells: tuple[str, ...]


def read_lexicmap_rows(search_tsv: Path) -> tuple[RawLexicMapRow, ...]:
    """Read a LexicMap TSV exactly once and preserve every data row."""
    with search_tsv.open("r", encoding="utf-8", newline="") as handle:
        header_line = handle.readline()
        if not header_line:
            return ()
        header = tuple(header_line.rstrip("\n\r").split("\t"))
        rows: list[RawLexicMapRow] = []
        for index, line in enumerate(handle, start=1):
            cells = tuple(line.rstrip("\n\r").split("\t"))
            values = {
                name: cells[column]
                for column, name in enumerate(header)
                if column < len(cells)
            }
            rows.append(RawLexicMapRow(index=index, values=values, cells=cells))
        return tuple(rows)


def parse_lexicmap_row(row: RawLexicMapRow) -> ParsedLexicMapRow | str:
    """Parse one LexicMap row or return a machine-readable parse_error reason."""
    missing = _first_missing(row, ("query", "sgenome", "sstart", "send"))
    if missing:
        return f"parse_error:{missing}"
    start = _parse_int(row.values["sstart"])
    if start is None:
        return "parse_error:sstart"
    end = _parse_int(row.values["send"])
    if end is None:
        return "parse_error:send"
    return ParsedLexicMapRow(
        index=row.index,
        query=row.values["query"],
        genome=row.values["sgenome"],
        raw_subject=row.values.get("sseqid", row.values["sgenome"]),
        sstart=start,
        send=end,
        strand=row.values.get("sstr", ""),
        pident=row.values.get("pident", ""),
        qcov=row.values.get("qcovHSP", ""),
        bitscore=row.values.get("bitscore", ""),
        cells=row.cells,
    )


def _first_missing(row: RawLexicMapRow, fields: tuple[str, ...]) -> str:
    for field in fields:
        if not row.values.get(field):
            return field
    return ""


def _parse_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def alignment_score(bitscore: str) -> int:
    """Convert optional LexicMap bitscore text to an integer score."""
    try:
        return round(float(bitscore))
    except ValueError:
        return 0


def candidate_id(run_id: RunId, batch_id: BatchId, row: ParsedLexicMapRow) -> CandidateId:
    """Build a deterministic candidate id from batch identity and raw cells."""
    text = "\t".join((run_id, batch_id, str(row.index), row.query, row.genome, *row.cells))
    return CandidateId(hashlib.sha256(text.encode("utf-8")).hexdigest())
