from __future__ import annotations

from cgmlst_run import LocusInfo, STOP_CODONS, START_CODONS, _type_one_hit, md5_seq, qc_extracted


class FakeLookup:
    def __init__(self, md5_value: str, allele_id: str) -> None:
        self.md5_value = md5_value
        self.allele_id = allele_id

    def get(self, key: str, default: str = "") -> str:
        return self.allele_id if key == self.md5_value else default


def test_length_qc_uses_reference_length_not_known_allele_lengths() -> None:
    seq = "ATG" * 50

    qc = qc_extracted(
        seq,
        qlen=100,
        qstart=1,
        qend=100,
        locus_starts=START_CODONS,
        locus_stops=STOP_CODONS,
        is_full_cds=False,
        valid_lengths=set(range(141, 160)),
    )

    assert qc["qc_len_ok"] == "FAIL:diff=50bp"
    assert qc["qc_overall"] == "FAIL"


def test_known_md5_hit_is_not_called_when_reference_length_qc_fails() -> None:
    seq = "ATG" * 50
    locus_info = LocusInfo(
        starts=START_CODONS,
        stops=STOP_CODONS,
        is_full_cds=False,
        allele_lengths={100, len(seq)},
        valid_lengths=set(range(141, 160)),
        ref_length=100,
    )
    row = {
        "sgenome": "genome1",
        "query": "LOCUS1",
        "pident": "99.0",
        "qcovHSP": "100.0",
        "qlen": "100",
        "alenHSP": "100",
        "qstart": "1",
        "qend": "100",
        "sstart": "1",
        "send": str(len(seq)),
        "sstr": "+",
    }

    result_row, novel_candidate = _type_one_hit(
        row=row,
        gseq=seq,
        locus_info_entry=locus_info,
        lmdb_lookup=FakeLookup(md5_seq(seq), "42"),
        overlay_dir=None,
        min_identity=90.0,
        alleles_dir=None,
    )

    assert novel_candidate is None
    assert result_row[2] == ""
    assert result_row[3] == "invalid"
    assert result_row[14] == "FAIL:diff=50bp"


if __name__ == "__main__":
    test_length_qc_uses_reference_length_not_known_allele_lengths()
    test_known_md5_hit_is_not_called_when_reference_length_qc_fails()
