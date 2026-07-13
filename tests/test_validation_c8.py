"""C8 validation module tests.

Verifies final validation gate that blocks publication when
validation evidence does not confirm committed state.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from cgmlst.validation import (
    ValidationError,
    ValidationReport,
    gate_publication,
    validate_report,
)


def _write_report(path: Path, rows: list[list[str]]) -> None:
    """Write a validation report TSV."""
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t")
        writer.writerow(["genome", "locus", "verdict"])
        for row in rows:
            writer.writerow(row)


def test_validate_report_all_pass(tmp_path: Path) -> None:
    """A report with all PASS verdicts produces zero failures."""
    report_path = tmp_path / "validation.tsv"
    _write_report(report_path, [
        ["g1", "LOC1", "PASS"],
        ["g1", "LOC2", "PASS"],
        ["g2", "LOC1", "OK"],
    ])

    report = validate_report(report_path, mode="all")

    assert report.total_rows == 3
    assert report.pass_count == 3
    assert report.fail_count == 0
    assert report.error_count == 0
    assert len(report.mismatches) == 0
    assert report.report_sha256


def test_validate_report_with_failures(tmp_path: Path) -> None:
    """A report with FAIL verdicts counts them correctly."""
    report_path = tmp_path / "validation.tsv"
    _write_report(report_path, [
        ["g1", "LOC1", "PASS"],
        ["g1", "LOC2", "FAIL"],
        ["g2", "LOC1", "ERROR"],
    ])

    report = validate_report(report_path, mode="sample")

    assert report.pass_count == 1
    assert report.fail_count == 1
    assert report.error_count == 1
    assert len(report.mismatches) == 2


def test_gate_publication_blocks_on_fail(tmp_path: Path) -> None:
    """gate_publication raises ValidationError when FAIL verdicts exist."""
    report_path = tmp_path / "validation.tsv"
    _write_report(report_path, [
        ["g1", "LOC1", "PASS"],
        ["g1", "LOC2", "FAIL"],
    ])

    report = validate_report(report_path)
    with pytest.raises(ValidationError, match="blocked publication"):
        gate_publication(report)


def test_gate_publication_passes_all_ok(tmp_path: Path) -> None:
    """gate_publication does not raise when all verdicts are PASS."""
    report_path = tmp_path / "validation.tsv"
    _write_report(report_path, [
        ["g1", "LOC1", "PASS"],
        ["g2", "LOC1", "OK"],
    ])

    report = validate_report(report_path)
    gate_publication(report)  # should not raise


def test_validate_report_missing_file(tmp_path: Path) -> None:
    """validate_report raises ValidationError for missing report."""
    with pytest.raises(ValidationError, match="not found"):
        validate_report(tmp_path / "missing.tsv")
