from __future__ import annotations

from pathlib import Path

import pytest

from pass1_reference import (
    Pass1ReferenceBuildError,
    Pass1ReferenceBuildRequest,
    build_pass1_reference_from_alleles,
)


def test_builds_pass1_in_ref_loci_order_from_first_alleles(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    alleles_dir = tmp_path / "alleles"
    output = tmp_path / "pass1.fasta"
    alleles_dir.mkdir()
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
        "\tLOC_B\t2\t6\t\tLOC_B.fasta\n"
        "\tLOC_A\t1\t6\t\tLOC_A.fasta\n",
        encoding="utf-8",
    )
    (alleles_dir / "LOC_A.fasta").write_text(
        ">1\nATGAAA\n>2\nATGCCC\n",
        encoding="utf-8",
    )
    (alleles_dir / "LOC_B.fasta").write_text(
        ">1\nTTTAAA\n>2\nTTTCCC\n",
        encoding="utf-8",
    )

    result = build_pass1_reference_from_alleles(
        Pass1ReferenceBuildRequest(ref_loci, alleles_dir, output, "Other_schema")
    )

    assert result.locus_count == 2
    assert result.path == output
    assert result.first_allele_count == 2
    assert result.rule_allele_count == 0
    assert result.literal_override_count == 0
    assert output.read_text(encoding="utf-8") == ">LOC_B\nTTTAAA\n>LOC_A\nATGAAA\n"


def test_rejects_missing_allele_file(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
        "\tMISSING\t1\t6\t\tMISSING.fasta\n",
        encoding="utf-8",
    )

    with pytest.raises(Pass1ReferenceBuildError, match="MISSING.fasta"):
        build_pass1_reference_from_alleles(
            Pass1ReferenceBuildRequest(
                ref_loci,
                tmp_path / "alleles",
                tmp_path / "pass1.fasta",
                "Other_schema",
            )
        )


def test_reads_ref_loci_with_allele_filename_in_trailing_column(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    alleles_dir = tmp_path / "alleles"
    output = tmp_path / "pass1.fasta"
    alleles_dir.mkdir()
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\t\n"
        "\tLOC_B\t\t1\t6\t\tLOC_B.fasta\t\n"
        "\tLOC_A\t\t2\t6\t\tLOC_A.fasta\t\n",
        encoding="utf-8",
    )
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATGAAA\n", encoding="utf-8")
    (alleles_dir / "LOC_B.fasta").write_text(">1\nTTTAAA\n", encoding="utf-8")

    result = build_pass1_reference_from_alleles(
        Pass1ReferenceBuildRequest(ref_loci, alleles_dir, output, "Other_schema")
    )

    assert result.locus_count == 2
    assert output.read_text(encoding="utf-8") == ">LOC_B\nTTTAAA\n>LOC_A\nATGAAA\n"


def test_ignores_annotation_text_in_alleles_column(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    alleles_dir = tmp_path / "alleles"
    output = tmp_path / "pass1.fasta"
    alleles_dir.mkdir()
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\t\n"
        "\tLOC_A\t\t2\t6\tannotation text\tLOC_A.fasta\t\n",
        encoding="utf-8",
    )
    (alleles_dir / "LOC_A.fasta").write_text(">1\nATGAAA\n", encoding="utf-8")

    build_pass1_reference_from_alleles(
        Pass1ReferenceBuildRequest(ref_loci, alleles_dir, output, "Other_schema")
    )

    assert output.read_text(encoding="utf-8") == ">LOC_A\nATGAAA\n"


def test_uses_ecoli_allele_and_literal_rules(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    alleles_dir = tmp_path / "alleles"
    output = tmp_path / "pass1.fasta"
    alleles_dir.mkdir()
    ref_loci.write_text(
        "Locus\tGene\tStart\tLength\tProduct\tAlleles\n"
        "\tEAKF1_RS07940\t1\t6\t\tEAKF1_RS07940.fasta\n"
        "\tNCTC12130_00627\t2\t6\t\tNCTC12130_00627.fasta\n",
        encoding="utf-8",
    )
    (alleles_dir / "EAKF1_RS07940.fasta").write_text(
        ">1\nATGAAA\n>3\nATGCCC\n",
        encoding="utf-8",
    )
    (alleles_dir / "NCTC12130_00627.fasta").write_text(
        ">1\nATGTTT\n",
        encoding="utf-8",
    )

    result = build_pass1_reference_from_alleles(
        Pass1ReferenceBuildRequest(ref_loci, alleles_dir, output, "Ecoli")
    )

    text = output.read_text(encoding="utf-8")
    assert result.first_allele_count == 0
    assert result.rule_allele_count == 1
    assert result.literal_override_count == 1
    assert ">EAKF1_RS07940\nATGCCC\n" in text
    assert ">NCTC12130_00627\nATGGCTGTTATTCAAGAA" in text
