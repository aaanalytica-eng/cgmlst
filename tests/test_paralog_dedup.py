from __future__ import annotations

from cgmlst_run import _filter_paralogs


def test_filter_paralogs_keeps_rescued_known_row_over_invalid_duplicate() -> None:
    invalid = {
        "genome": "g1",
        "locus": "L1",
        "allele_id": "",
        "status": "invalid",
        "pident": "99.0",
        "qcov": "99.0",
        "genome_start": "10",
        "genome_end": "100",
    }
    known = {
        "genome": "g1",
        "locus": "L1",
        "allele_id": "2",
        "status": "known",
        "pident": "76.0",
        "qcov": "96.0",
        "genome_start": "",
        "genome_end": "",
    }

    rows, stats = _filter_paralogs([invalid, known])

    assert len(rows) == 1
    assert rows[0]["status"] == "known"
    assert rows[0]["allele_id"] == "2"
    assert stats["collapsed_dups"] == 1


def test_filter_paralogs_collapses_invalid_low_identity_duplicate() -> None:
    invalid = {
        "genome": "g2",
        "locus": "L2",
        "allele_id": "",
        "status": "invalid",
        "pident": "99.5",
        "qcov": "90.0",
        "genome_start": "20",
        "genome_end": "120",
    }
    low_identity = {
        "genome": "g2",
        "locus": "L2",
        "allele_id": "",
        "status": "low_identity",
        "pident": "77.0",
        "qcov": "95.0",
        "genome_start": "",
        "genome_end": "",
    }

    rows, stats = _filter_paralogs([invalid, low_identity])

    assert len(rows) == 1
    assert rows[0]["status"] == "invalid"
    assert stats["collapsed_dups"] == 1


if __name__ == "__main__":
    test_filter_paralogs_keeps_rescued_known_row_over_invalid_duplicate()
    test_filter_paralogs_collapses_invalid_low_identity_duplicate()
