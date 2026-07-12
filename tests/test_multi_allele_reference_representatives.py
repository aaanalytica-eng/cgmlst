from __future__ import annotations

import io
from pathlib import Path

from cgmlst_run import MultiAlleleReferenceOptions, build_multi_allele_reference


def _sequence(length: int, suffix: str) -> str:
    return ("A" * (length - len(suffix))) + suffix


def test_representative_reference_keeps_ref_and_two_per_valid_length(tmp_path: Path) -> None:
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC1.fasta").write_text(
        "\n".join(
            [
                ">1",
                _sequence(100, "AC"),
                ">2",
                _sequence(100, "GT"),
                ">3",
                _sequence(100, "CC"),
                ">4",
                _sequence(109, "AA"),
                ">5",
                _sequence(109, "TT"),
                ">6",
                _sequence(109, "GG"),
                ">7",
                _sequence(91, "CA"),
                ">8",
                _sequence(110, "AG"),
            ],
        )
        + "\n",
        encoding="utf-8",
    )

    output = io.StringIO()
    count = build_multi_allele_reference(
        output,
        alleles_dir,
        ["LOC1"],
        MultiAlleleReferenceOptions(
            mode="representatives",
            max_alleles_per_locus=20,
            reps_per_length=2,
        ),
    )

    records = [line for line in output.getvalue().splitlines() if line]
    headers = records[0::2]
    seqs = records[1::2]

    assert count == 5
    assert headers[0] == ">LOC1__allele__1"
    assert all(abs(len(seq) - 100) <= 9 for seq in seqs)
    assert len([seq for seq in seqs if len(seq) == 100]) == 2
    assert len([seq for seq in seqs if len(seq) == 109]) == 2
    assert len([seq for seq in seqs if len(seq) == 91]) == 1
