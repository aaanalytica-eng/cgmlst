"""Public versioned TSV contracts for typed cgMLST inputs and exports."""

from __future__ import annotations

from typing import TYPE_CHECKING

from cgmlst._candidate_contracts import parse_candidate_ledger_rows_impl
from cgmlst._contract_schema import (
    CANDIDATE_LEDGER_V1_COLUMNS,
    RESULT_V1_COLUMNS,
    RESULT_V2_COLUMNS,
    ContractParseError,
)
from cgmlst._result_contracts import parse_result_row_impl, write_result_row_impl

if TYPE_CHECKING:
    from cgmlst.models import CandidateCall, FinalCall

__all__ = (
    "CANDIDATE_LEDGER_V1_COLUMNS",
    "RESULT_V1_COLUMNS",
    "RESULT_V2_COLUMNS",
    "ContractParseError",
    "parse_candidate_ledger_rows",
    "parse_result_row",
    "write_result_row",
)


def write_result_row(call: FinalCall, version: int) -> tuple[str, ...]:
    """Serialize a final call to a versioned result TSV row."""
    return write_result_row_impl(call=call, version=version)


def parse_result_row(header: tuple[str, ...], row: tuple[str, ...]) -> FinalCall:
    """Parse one v1 or v2 result TSV row into a typed final call."""
    return parse_result_row_impl(header=header, row=row)


def parse_candidate_ledger_rows(
    header: tuple[str, ...],
    rows: tuple[tuple[str, ...], ...],
) -> tuple[CandidateCall, ...]:
    """Parse candidate ledger v1 rows and reject duplicate candidate IDs."""
    return parse_candidate_ledger_rows_impl(header=header, rows=rows)
