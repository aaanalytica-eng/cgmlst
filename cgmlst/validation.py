"""cgmlst/validation.py.

C8 / original Todo16: final validation gate that blocks publication
when validation evidence does not confirm committed state.

Per plan: --final-validation all validates all accepted pathways and
blocks publish on mismatch. Modes: off, sample, all.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_CHUNK = 65536
_PASS_VERDICTS = frozenset({"PASS", "OK"})
_FAIL_VERDICTS = frozenset({"FAIL", "ERROR", "MISMATCH"})


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Result of validating a final validation report against results."""

    mode: str
    report_path: Path
    report_sha256: str
    total_rows: int
    pass_count: int
    fail_count: int
    error_count: int
    mismatches: tuple[tuple[str, str, str], ...]


class ValidationError(RuntimeError):
    """Raised when final validation blocks publication."""

    def __init__(self, reason: str, report: ValidationReport | None = None) -> None:
        """Store the blocking reason and optional report."""
        self.reason = reason
        self.report = report
        super().__init__(reason)


def validate_report(
    report_path: Path,
    *,
    mode: str = "all",
) -> ValidationReport:
    """Parse and summarize a final validation report.

    The report is a TSV with at least columns: genome, locus, verdict.
    Verdict values PASS/OK count as pass; FAIL/ERROR/MISMATCH count as failures.
    """
    if not report_path.is_file():
        msg = f"validation report not found: {report_path}"
        raise ValidationError(msg)

    sha = _sha256_file(report_path)
    rows: list[tuple[str, str, str]] = []
    pass_count = 0
    fail_count = 0
    error_count = 0

    with report_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            genome = row.get("genome", "")
            locus = row.get("locus", "")
            verdict = (row.get("verdict", "") or "").upper().strip()
            rows.append((genome, locus, verdict))
            if verdict in _PASS_VERDICTS:
                pass_count += 1
            elif verdict == "ERROR":
                error_count += 1
            elif verdict in _FAIL_VERDICTS:
                fail_count += 1
            elif verdict == "ERROR":
                error_count += 1

    mismatches = tuple(r for r in rows if r[2] in _FAIL_VERDICTS or r[2] == "ERROR")

    return ValidationReport(
        mode=mode,
        report_path=report_path,
        report_sha256=sha,
        total_rows=len(rows),
        pass_count=pass_count,
        fail_count=fail_count,
        error_count=error_count,
        mismatches=mismatches,
    )


def gate_publication(
    report: ValidationReport,
    *,
    expected_genomes: Sequence[str] | None = None,
) -> None:
    """Block publication if the validation report has any failures.

    Raises ValidationError if any FAIL/ERROR/MISMATCH verdicts are found,
    or if expected genomes are missing from the report.
    """
    if report.fail_count > 0 or report.error_count > 0:
        msg = (
            f"final validation blocked publication: "
            f"{report.fail_count} FAIL, {report.error_count} ERROR "
            f"out of {report.total_rows} rows"
        )
        raise ValidationError(msg, report)

    if expected_genomes is not None:
        passed_genomes = {
            r[0] for r in report.mismatches if r[2] in _PASS_VERDICTS
        }
        missing = set(expected_genomes) - passed_genomes
        if missing:
            msg = (
                f"final validation blocked publication: "
                f"{len(missing)} genomes missing from validation PASS: "
                f"{sorted(missing)[:5]}..."
            )
            raise ValidationError(msg, report)


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


__all__ = [
    "ValidationError",
    "ValidationReport",
    "gate_publication",
    "validate_report",
]
