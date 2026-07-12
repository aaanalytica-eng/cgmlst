from __future__ import annotations

import gzip
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from cgmlst_run import RESULTS_HEADER


EXPECTED_RESULTS_V1_HEADER = [
    "genome",
    "locus",
    "allele_id",
    "status",
    "length",
    "pident",
    "qcov",
    "extended",
    "strand",
    "genome_start",
    "genome_end",
    "md5",
    "qc_overall",
    "qc_query_covered",
    "qc_len_ok",
    "qc_no_ambig",
    "qc_in_frame",
    "qc_start_codon",
    "qc_stop_codon",
    "qc_no_internal_stop",
    "note",
]

FIXTURES = Path(__file__).parent / "fixtures" / "contract_baseline"
DOCS = ROOT / "docs"


class LegacyHeaderCompatibilityError(Exception):
    def __init__(self, path: Path, detail: str) -> None:
        self.path = path
        self.detail = detail
        super().__init__(str(self))

    def __str__(self) -> str:
        return f"{self.path}: {self.detail}"


@dataclass(frozen=True, slots=True)
class ArchiveMemberInventory:
    members: tuple[str, ...]

    @property
    def results_members(self) -> tuple[str, ...]:
        return tuple(member for member in self.members if member.endswith("results.tsv.gz"))

    @property
    def overlay_members(self) -> tuple[str, ...]:
        return tuple(member for member in self.members if "/novel_overlay/" in member)


def _read_legacy_results_header(path: Path) -> list[str]:
    try:
        if path.name.endswith(".gz"):
            with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
                first_line = handle.readline()
        else:
            first_line = path.read_text(encoding="utf-8").splitlines()[0]
    except FileNotFoundError as exc:
        raise LegacyHeaderCompatibilityError(path, "legacy results header fixture is missing") from exc
    except IndexError as exc:
        raise LegacyHeaderCompatibilityError(path, "legacy results header fixture is empty") from exc

    header = first_line.rstrip("\n").split("\t")
    if header != EXPECTED_RESULTS_V1_HEADER:
        raise LegacyHeaderCompatibilityError(
            path,
            f"expected {len(EXPECTED_RESULTS_V1_HEADER)} v1 columns, got {len(header)}",
        )
    return header


def _read_archive_member_inventory(path: Path) -> ArchiveMemberInventory:
    members = tuple(
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    )
    return ArchiveMemberInventory(members=members)


def test_results_schema_v1_header_is_frozen_in_docs_and_fixture() -> None:
    # Given: the checked-in v1 contract inventory and current runtime constant.
    fixture_header = _read_legacy_results_header(FIXTURES / "results_header_v1.tsv")
    schema_doc = (DOCS / "RESULTS_SCHEMA_V1.md").read_text(encoding="utf-8")
    cli_help = (DOCS / "cgmlst_run_help_current.txt").read_text(encoding="utf-8")

    # When: the baseline contract is compared across runtime, fixture and docs.
    documented_header = "\t".join(EXPECTED_RESULTS_V1_HEADER)

    # Then: all three surfaces preserve the exact 21-column v1 order.
    assert RESULTS_HEADER == EXPECTED_RESULTS_V1_HEADER
    assert fixture_header == EXPECTED_RESULTS_V1_HEADER
    assert documented_header in schema_doc
    assert "usage: cgmlst_run.py" in cli_help
    assert "--register-novel" in cli_help


def test_legacy_plain_and_gzip_headers_parse_when_valid(tmp_path: Path) -> None:
    # Given: a legacy plain TSV header fixture and a gzip copy of that header.
    plain_header = FIXTURES / "results_header_v1.tsv"
    gzip_header = tmp_path / "results_header_v1.tsv.gz"
    with gzip.open(gzip_header, "wt", encoding="utf-8", newline="") as handle:
        handle.write(plain_header.read_text(encoding="utf-8"))

    # When: both compatibility surfaces are parsed.
    plain_columns = _read_legacy_results_header(plain_header)
    gzip_columns = _read_legacy_results_header(gzip_header)

    # Then: both yield the same exact v1 header.
    assert plain_columns == EXPECTED_RESULTS_V1_HEADER
    assert gzip_columns == EXPECTED_RESULTS_V1_HEADER


def test_malformed_legacy_header_raises_typed_compatibility_error(tmp_path: Path) -> None:
    # Given: a legacy results file missing required v1 columns.
    malformed = tmp_path / "malformed_results.tsv"
    malformed.write_text("genome\tlocus\tallele_id\n", encoding="utf-8")

    # When / Then: the test helper reports a typed compatibility failure.
    with pytest.raises(LegacyHeaderCompatibilityError, match="expected 21 v1 columns"):
        _read_legacy_results_header(malformed)


def test_empty_legacy_header_raises_typed_compatibility_error(tmp_path: Path) -> None:
    # Given: a legacy results header fixture with no rows.
    empty = tmp_path / "empty_results.tsv"
    empty.write_text("", encoding="utf-8")

    # When / Then: the test helper reports the empty fixture path explicitly.
    with pytest.raises(LegacyHeaderCompatibilityError, match="legacy results header fixture is empty"):
        _read_legacy_results_header(empty)


def test_missing_legacy_header_raises_typed_compatibility_error(tmp_path: Path) -> None:
    # Given: a legacy results header fixture path that does not exist.
    missing = tmp_path / "missing_results.tsv"

    # When / Then: the test helper reports the missing fixture path explicitly.
    with pytest.raises(LegacyHeaderCompatibilityError, match="legacy results header fixture is missing"):
        _read_legacy_results_header(missing)


def test_v1_archive_member_inventory_discovers_current_fixture_surfaces() -> None:
    # Given: a captured member list for a current v1-style run archive.
    inventory = _read_archive_member_inventory(FIXTURES / "v1_archive_members.txt")

    # When: required legacy archive surfaces are discovered from member names.
    results_members = inventory.results_members
    overlay_members = inventory.overlay_members

    # Then: discovery sees the current v1 results and novel overlay layout.
    assert results_members == ("colab_ecost131/results.tsv.gz",)
    assert "colab_ecost131/novel_overlay/b0030.fasta" in overlay_members
    assert "colab_ecost131/novel_overlay/b0030.meta.json" in overlay_members
    assert len(inventory.members) == 454
