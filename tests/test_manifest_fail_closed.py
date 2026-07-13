from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cgmlst_run import CgmlstError, stage_manifest


def _run_manifest(
    tmp_path: Path,
    *,
    schema: str = "Ecoli",
    final_validation: str = "off",
    report_path: Path | None = None,
    resource_manifest: dict[str, str] | None = None,
    malformed_resource_manifest: str | None = None,
    missing_resource_manifest: bool = False,
) -> Path:
    prepared_dir = tmp_path / "prepared" / "01"
    pass1_dir = prepared_dir / "pass1_reference"
    pass1_dir.mkdir(parents=True)
    ref_fasta = pass1_dir / "pass1.fasta"
    ref_fasta.write_text(">LOC_A\nATG\n", encoding="utf-8")

    if (
        not missing_resource_manifest
        and resource_manifest is None
        and malformed_resource_manifest is None
    ):
        resource_manifest = {
            "schema_code": "Ecoli",
            "schema_name": "Escherichia coli cgMLST",
            "schema_fingerprint": "f" * 64,
        }

    if resource_manifest is not None or malformed_resource_manifest is not None:
        resource_manifest_path = prepared_dir / "resource_manifest.json"
        resource_manifest_path.write_text(
            malformed_resource_manifest
            if malformed_resource_manifest is not None
            else json.dumps(resource_manifest),
            encoding="utf-8",
        )

    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATG\n", encoding="utf-8")
    genome = tmp_path / "genome.fasta"
    genome.write_text(">contig\nATG\n", encoding="utf-8")
    results = tmp_path / "results.tsv"
    results.write_text("genome\tlocus\tstatus\n", encoding="utf-8")
    manifest_out = tmp_path / "run_manifest.json"
    run_params = {"final_validation": final_validation}
    if report_path is not None:
        run_params["final_validation_report"] = str(report_path)

    stage_manifest(
        results=results,
        genome_files=[genome],
        alleles_dir=alleles_dir,
        ref_fasta=ref_fasta,
        output_paths={"results": results},
        manifest_out=manifest_out,
        schema=schema,
        run_params=run_params,
    )
    return manifest_out


def test_stage_manifest_rejects_final_validation_without_report(tmp_path: Path) -> None:
    manifest_out = tmp_path / "run_manifest.json"

    with pytest.raises(CgmlstError, match="final validation report"):
        _run_manifest(
            tmp_path,
            final_validation="all",
            report_path=tmp_path / "missing-validation.tsv",
        )

    assert not manifest_out.exists()


def test_stage_manifest_rejects_missing_resource_manifest(tmp_path: Path) -> None:
    """Reject publication when the prepared resource manifest is absent."""
    manifest_out = tmp_path / "run_manifest.json"

    with pytest.raises(CgmlstError, match="resource manifest"):
        _run_manifest(tmp_path, missing_resource_manifest=True)

    assert not manifest_out.exists()  # noqa: S101


def test_stage_manifest_rejects_conflicting_resource_schema(tmp_path: Path) -> None:
    resource = {
        "schema_code": "Ecoli",
        "schema_name": "Escherichia coli cgMLST",
        "schema_fingerprint": "f" * 64,
    }

    with pytest.raises(CgmlstError, match="schema identity conflict"):
        _run_manifest(tmp_path, schema="Saureus", resource_manifest=resource)


def test_stage_manifest_includes_discovered_schema_identity(tmp_path: Path) -> None:
    resource = {
        "schema_code": "Ecoli",
        "schema_name": "Escherichia coli cgMLST",
        "schema_fingerprint": "f" * 64,
    }

    manifest_out = _run_manifest(tmp_path, resource_manifest=resource)
    manifest = json.loads(manifest_out.read_text(encoding="utf-8"))

    assert manifest["schema_identity"]["schema_code"] == "Ecoli"
    assert manifest["schema_identity"]["schema_name"] == "Escherichia coli cgMLST"
    assert manifest["schema_identity"]["schema_fingerprint"] == "f" * 64
    assert Path(manifest["schema_identity"]["resource_manifest"]).name == "resource_manifest.json"


def test_stage_manifest_hashes_validation_report(tmp_path: Path) -> None:
    report = tmp_path / "validation.tsv"
    report.write_text("genome\tstatus\ng1\tPASS\n", encoding="utf-8")

    manifest_out = _run_manifest(tmp_path, final_validation="sample", report_path=report)
    manifest = json.loads(manifest_out.read_text(encoding="utf-8"))
    report_meta = manifest["validation"]["report"]

    assert manifest["validation"]["mode"] == "sample"
    assert report_meta["size_bytes"] == report.stat().st_size
    assert report_meta["sha256"] == hashlib.sha256(report.read_bytes()).hexdigest()


def test_stage_manifest_rejects_malformed_resource_manifest(tmp_path: Path) -> None:
    with pytest.raises(CgmlstError, match="resource manifest"):
        _run_manifest(tmp_path, malformed_resource_manifest="{not-json")
