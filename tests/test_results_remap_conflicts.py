from __future__ import annotations

import csv
import tempfile
from pathlib import Path

from novel_overlay_merge import MergeConfig
from novel_results_remap import write_combined_results


FIELDNAMES = [
    "genome",
    "locus",
    "allele_id",
    "status",
    "length",
    "pident",
    "qcov",
]


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def test_combined_results_keeps_better_duplicate_row() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        remapped = root / "colab1.results.global.tsv"
        combined = root / "results.tsv"
        conflicts = root / "results_conflicts.tsv"
        _write_rows(
            remapped,
            [
                {
                    "genome": "g1",
                    "locus": "L1",
                    "allele_id": "",
                    "status": "invalid",
                    "length": "986",
                    "pident": "99.0",
                    "qcov": "99.0",
                },
                {
                    "genome": "g1",
                    "locus": "L1",
                    "allele_id": "2",
                    "status": "known",
                    "length": "",
                    "pident": "76.0",
                    "qcov": "96.0",
                },
            ],
        )
        config = MergeConfig(
            alleles_dir=root / "cgmlst_prep_dbs_alleles",
            overlays=(),
            out_overlay=root / "novel_overlay_global",
            mapping_out=root / "novel_global_mapping.tsv",
            registry_out=root / "novel_global_registry.tsv",
            results=(remapped,),
            combined_results=combined,
            conflicts_out=conflicts,
        )

        combined_rows, conflict_count = write_combined_results(config, [remapped])

        rows = _read_rows(combined)
        conflict_rows = _read_rows(conflicts)
        assert combined_rows == 1
        assert conflict_count == 1
        assert len(rows) == 1
        assert rows[0]["status"] == "known"
        assert rows[0]["allele_id"] == "2"
        assert len(conflict_rows) == 2
        assert conflict_rows[0]["conflict_source"] == "kept"


if __name__ == "__main__":
    test_combined_results_keeps_better_duplicate_row()
