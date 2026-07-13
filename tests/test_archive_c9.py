"""C9 archive v2 module tests.

Verifies archive v2 format with manifest version, schema metadata,
and per-member SHA-256 hashes for integrity validation.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from cgmlst.archive import (
    ARCHIVE_VERSION,
    ArchiveError,
    read_archive_manifest,
    validate_archive,
    write_archive_v2,
)


def _make_run_dir(tmp_path: Path) -> Path:
    """Create a minimal run directory with results and novel overlay."""
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    (run_dir / "results.tsv.gz").write_bytes(b"genome\tlocus\tallele_id\n")
    overlay = run_dir / "novel_overlay"
    overlay.mkdir()
    (overlay / "LOC1.fasta").write_text(">1\nATG\n", encoding="utf-8")
    return run_dir


def test_write_archive_v2_embeds_manifest(tmp_path: Path) -> None:
    """write_archive_v2 creates a zip with archive_manifest.json."""
    run_dir = _make_run_dir(tmp_path)
    archive_path = tmp_path / "test.zip"

    write_archive_v2(
        archive_path,
        run_dir,
        schema_fingerprint="f" * 64,
        schema_code="test_schema",
        run_id="run1",
    )

    assert archive_path.is_file()
    with zipfile.ZipFile(archive_path) as zf:
        names = zf.namelist()
    assert any("archive_manifest.json" in n for n in names)


def test_read_archive_manifest_returns_v2_metadata(tmp_path: Path) -> None:
    """read_archive_manifest parses v2 metadata and member hashes."""
    run_dir = _make_run_dir(tmp_path)
    archive_path = tmp_path / "test.zip"

    write_archive_v2(
        archive_path,
        run_dir,
        schema_fingerprint="f" * 64,
        schema_code="Ecoli",
        run_id="run1",
    )

    manifest = read_archive_manifest(archive_path)

    assert manifest.archive_version == ARCHIVE_VERSION
    assert manifest.schema_fingerprint == "f" * 64
    assert manifest.schema_code == "Ecoli"
    assert manifest.created_utc
    assert len(manifest.members) >= 2  # results + novel overlay


def test_validate_archive_passes_intact(tmp_path: Path) -> None:
    """validate_archive returns manifest for an intact archive."""
    run_dir = _make_run_dir(tmp_path)
    archive_path = tmp_path / "test.zip"

    write_archive_v2(
        archive_path,
        run_dir,
        schema_fingerprint="f" * 64,
        schema_code="test",
        run_id="run1",
    )

    manifest = validate_archive(archive_path)
    assert manifest.archive_version == ARCHIVE_VERSION


def test_validate_archive_detects_corruption(tmp_path: Path) -> None:
    """validate_archive raises ArchiveError when a member hash mismatches."""
    run_dir = _make_run_dir(tmp_path)
    archive_path = tmp_path / "test.zip"

    write_archive_v2(
        archive_path,
        run_dir,
        schema_fingerprint="f" * 64,
        schema_code="test",
        run_id="run1",
    )

    # Corrupt: rewrite the archive with a modified member but keep old manifest
    corrupt_path = tmp_path / "corrupt.zip"
    with zipfile.ZipFile(archive_path) as zf_in, zipfile.ZipFile(
        corrupt_path, "w", compression=zipfile.ZIP_DEFLATED
    ) as zf_out:
        for item in zf_in.infolist():
            data = zf_in.read(item.filename)
            if "results.tsv.gz" in item.filename:
                data = b"CORRUPTED\n"
            zf_out.writestr(item, data)

    with pytest.raises(ArchiveError, match="hash mismatch"):
        validate_archive(corrupt_path)


def test_read_archive_rejects_missing_manifest(tmp_path: Path) -> None:
    """read_archive_manifest raises ArchiveError for archive without manifest."""
    archive_path = tmp_path / "no_manifest.zip"
    with zipfile.ZipFile(archive_path, "w") as zf:
        zf.writestr("results.tsv", "genome\tlocus\n")

    with pytest.raises(ArchiveError, match="not found"):
        read_archive_manifest(archive_path)
