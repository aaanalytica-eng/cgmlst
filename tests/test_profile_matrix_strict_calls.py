from __future__ import annotations

import csv
import gzip
from pathlib import Path

from cgmlst_run import RESULTS_HEADER, stage_profile_matrix


def test_profile_matrix_uses_only_assigned_final_allele_ids(tmp_path: Path) -> None:
    ref_loci = tmp_path / "ref_loci.csv"
    ref_loci.write_text("Locus\tName\n1\tLOC1\n2\tLOC2\n3\tLOC3\n", encoding="utf-8")
    results = tmp_path / "results.tsv.gz"
    rows = [
        ["g1", "LOC1", "7", "known"],
        ["g1", "LOC2", "8", "registered"],
        ["g1", "LOC3", "", "novel_candidate"],
        ["g2", "LOC1", "9", "invalid"],
    ]
    with gzip.open(results, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(RESULTS_HEADER)
        for genome, locus, allele_id, status in rows:
            writer.writerow([genome, locus, allele_id, status, "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""])

    matrix = tmp_path / "matrix.tsv.gz"
    stage_profile_matrix(results, ref_loci, matrix)

    with gzip.open(matrix, "rt", encoding="utf-8", newline="") as handle:
        out_rows = list(csv.DictReader(handle, delimiter="\t"))

    assert out_rows == [{"genome": "g1", "LOC1": "7", "LOC2": "8", "LOC3": ""}]
