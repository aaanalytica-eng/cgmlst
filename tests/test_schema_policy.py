from __future__ import annotations

import json
from pathlib import Path

import pytest

import prepare_cgmlst
from cgmlst.schema import (
    SchemaPolicyError,
    build_schema_policy,
    schema_doctor,
    write_schema_policy,
)


def _write_schema_files(root: Path) -> tuple[Path, Path, Path]:
    alleles_dir = root / "alleles"
    pass1_dir = root / "manifest" / "pass1_reference"
    alleles_dir.mkdir()
    pass1_dir.mkdir(parents=True)
    ref_loci = root / "ref_loci.csv"
    pass1 = pass1_dir / "Ecoli_ref_downloaded_pass1.fasta"
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
        "\tLOC_A\t1\t9\t\tLOC_A.fasta\n"
        "\tLOC_B\t10\t9\t\tLOC_B.fasta\n",
        encoding="utf-8",
    )
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATGAAATAA\n", encoding="utf-8")
    (alleles_dir / "LOC_B.fasta").write_text(">1\nACGTACGTA\n", encoding="utf-8")
    pass1.write_text(">LOC_A\nATGAAATAA\n>LOC_B\nACGTACGTA\n", encoding="utf-8")
    return ref_loci, pass1, alleles_dir


def test_schema_policy_fingerprint_is_deterministic_and_doctor_checks_order(tmp_path: Path) -> None:
    ref_loci, pass1, alleles_dir = _write_schema_files(tmp_path)

    policy = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)
    same_policy = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)

    assert policy.fingerprint == same_policy.fingerprint
    assert policy.translation_table == 11
    assert tuple(locus.locus for locus in policy.loci) == ("LOC_A", "LOC_B")
    assert tuple(locus.reference_length for locus in policy.loci) == (9, 9)
    assert tuple(locus.target_type for locus in policy.loci) == ("cds", "fragment")
    schema_doctor(policy, ref_loci, pass1)


def test_schema_policy_fingerprint_changes_when_allele_source_changes(tmp_path: Path) -> None:
    ref_loci, pass1, alleles_dir = _write_schema_files(tmp_path)
    original = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)
    (alleles_dir / "LOC_B.fasta").write_text(">1\nACGTACGTT\n", encoding="utf-8")

    changed = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)

    assert changed.fingerprint != original.fingerprint


def test_schema_doctor_rejects_pass1_locus_mismatch(tmp_path: Path) -> None:
    ref_loci, pass1, alleles_dir = _write_schema_files(tmp_path)
    policy = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)
    pass1.write_text(">LOC_A\nATGAAATAA\n>LOC_X\nACGTACGTA\n", encoding="utf-8")

    with pytest.raises(SchemaPolicyError, match="pass1 loci do not match"):
        schema_doctor(policy, ref_loci, pass1)


def test_write_schema_policy_and_prepare_manifest_include_fingerprint(tmp_path: Path) -> None:
    ref_loci, pass1, alleles_dir = _write_schema_files(tmp_path)
    policy = build_schema_policy("Ecoli", "Escherichia colicgMLST", ref_loci, pass1, alleles_dir)
    policy_path = tmp_path / "schema_policy.json"

    write_schema_policy(policy, policy_path)
    prepare_cgmlst.write_manifest(
        manifest_dir=tmp_path / "manifest",
        resource_set="01",
        schema_info={"schema_name": "Escherichia colicgMLST", "schema_code": "Ecoli"},
        locus_file=str(ref_loci),
        alleles_dir=alleles_dir,
    )

    written_policy = json.loads(policy_path.read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / "manifest" / "resource_manifest.json").read_text())

    assert written_policy["schema_fingerprint"] == policy.fingerprint
    assert manifest["manifest_version"] == 2
    assert manifest["schema_fingerprint"] == policy.fingerprint
    assert Path(manifest["schema_policy_json"]).name == "schema_policy.json"
