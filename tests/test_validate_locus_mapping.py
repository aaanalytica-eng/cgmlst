from __future__ import annotations

import csv
import tempfile
from pathlib import Path

from validate_locus_mapping import main


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def test_validate_locus_mapping_reports_html_and_missing_genomes() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        genomes = root / "genomes"
        alleles = root / "alleles"
        out_dir = root / "audit"
        _write(genomes / "g1.fna", ">contig1\nAAATGCGTAAACCC\n")
        _write(genomes / "g2.fna", ">contig1\nTTTTTTTT\n")
        _write(alleles / "LOC1.fasta", ">1\nATGCGT\n")
        _write(
            root / "results.tsv",
            "\t".join([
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
                "note",
            ])
            + "\n"
            + "\t".join([
                "g1",
                "LOC1",
                "1",
                "known",
                "6",
                "100",
                "100",
                "False",
                "+",
                "3",
                "8",
                "",
                "PASS",
                "",
            ])
            + "\n",
        )

        main([
            "--results",
            str(root / "results.tsv"),
            "--genomes-dir",
            str(genomes),
            "--alleles-dir",
            str(alleles),
            "--out-dir",
            str(out_dir),
            "--pattern",
            "*.fna",
        ])

        rows = _read_tsv(out_dir / "mapping_audit.tsv")
        missing = _read_tsv(out_dir / "missing_genomes.tsv")
        html_text = (out_dir / "report.html").read_text(encoding="utf-8")
        assert rows[0]["audit_status"] == "PASS_EXACT"
        assert rows[0]["mapped_start"] == "3"
        assert rows[0]["mapped_end"] == "8"
        assert missing[0]["genome"] == "g2"
        assert "cgMLST locus mapping audit" in html_text


if __name__ == "__main__":
    test_validate_locus_mapping_reports_html_and_missing_genomes()
