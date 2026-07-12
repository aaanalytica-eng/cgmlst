from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import prepare_cgmlst
import pytest


def test_find_schema_accepts_pass1_style_schema_name() -> None:
    schema = {
        "name": "Escherichia colicgMLST",
        "code": "Ecoli",
        "url": "https://www.cgmlst.org/ncs/schema/Ecoli/",
    }

    result = prepare_cgmlst._find_schema("Escherichia_coli", [schema])

    assert result == schema


def test_cmd_pass1_refreshes_ref_loci_before_building_reference(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATGAAA\n", encoding="utf-8")
    calls: list[tuple[str, Path]] = []

    def refresh(schema_name: str, output_path: Path) -> dict[str, str]:
        calls.append((schema_name, output_path))
        output_path.write_text(
            "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
            "\tLOC_A\t1\t6\t\tLOC_A.fasta\n",
            encoding="utf-8",
        )
        return {"schema_code": "Ecoli"}

    monkeypatch.setattr(prepare_cgmlst, "refresh_ref_loci_csv", refresh, raising=False)
    args = Namespace(
        db_dir=alleles_dir,
        temp_dir=tmp_path / "temp",
        resource_set="01",
        schema="Ecoli",
        pass1_schema="Other_schema",
        use_existing_ref_loci=False,
    )

    prepare_cgmlst.cmd_pass1(args)

    assert calls == [("Ecoli", tmp_path / "ref_loci.csv")]
    output = tmp_path / "temp" / "01" / "pass1_reference" / "Other_schema_ref_downloaded_pass1.fasta"
    assert output.read_text(encoding="utf-8") == ">LOC_A\nATGAAA\n"


def test_build_databases_skips_ready_lmdb_by_default(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    fasta = alleles_dir / "LOC_A.fasta"
    fasta.write_text(">1\nATGAAA\n", encoding="utf-8")
    lmdb_dir = alleles_dir / "LOC_A.lmdb"
    lmdb_dir.mkdir()
    (lmdb_dir / "data.mdb").write_bytes(b"ready")

    pending = prepare_cgmlst.fastas_requiring_lmdb([fasta], alleles_dir, force=False)

    assert pending == []


def test_build_databases_force_rebuilds_ready_lmdb(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    fasta = alleles_dir / "LOC_A.fasta"
    fasta.write_text(">1\nATGAAA\n", encoding="utf-8")
    lmdb_dir = alleles_dir / "LOC_A.lmdb"
    lmdb_dir.mkdir()
    (lmdb_dir / "data.mdb").write_bytes(b"ready")

    pending = prepare_cgmlst.fastas_requiring_lmdb([fasta], alleles_dir, force=True)

    assert pending == [fasta]


def test_download_schema_reuses_complete_local_fastas(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATGAAA\n", encoding="utf-8")
    schema = {
        "name": "Escherichia colicgMLST",
        "code": "Ecoli",
        "url": "https://www.cgmlst.org/ncs/schema/Ecoli/",
    }

    def write_ref_loci(schema_info: dict[str, str], output_path: Path) -> bool:
        output_path.write_text(
            "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
            "\tLOC_A\t1\t6\t\tLOC_A.fasta\n",
            encoding="utf-8",
        )
        return True

    def fail_if_alleles_are_downloaded(*args: object, **kwargs: object) -> object:
        raise AssertionError("allele ZIP download should be skipped")

    monkeypatch.setattr(prepare_cgmlst, "_fetch_schema_table", lambda: [schema])
    monkeypatch.setattr(prepare_cgmlst, "_download_ref_loci_csv", write_ref_loci)
    monkeypatch.setattr(prepare_cgmlst.requests, "get", fail_if_alleles_are_downloaded)

    result = prepare_cgmlst.download_schema("Ecoli", alleles_dir, force=False)

    assert result is not None
    assert result["dbs_dir"] == str(alleles_dir)
