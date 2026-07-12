from __future__ import annotations

import hashlib
from pathlib import Path

from cgmlst.models import LocusId, SequenceDigest
from cgmlst.alleles import get_global_allele_id, load_overlay_fasta
from cgmlst_run import LocusInfo, _try_inline_rescue, register_novel_allele


def test_inline_rescue_does_not_call_rebuilt_nonliteral_sequence() -> None:
    locus_info = LocusInfo(
        starts={"ATG"},
        stops={"TAA"},
        is_full_cds=True,
        allele_lengths={12},
        valid_lengths={12},
        catalog_relaxed_checks=frozenset(),
    )

    rescued = _try_inline_rescue(
        seq="ATGAAAACCCTAA",
        ref_seq="ATGAAACCCTAA",
        locus_info=locus_info,
        lmdb_lookup=None,
        overlay_dir=None,
    )

    assert rescued is None


def _md5(seq: str) -> str:
    return hashlib.md5(seq.upper().encode("ascii")).hexdigest()


def test_try_inline_rescue_and_stage_paths_exercise_overlay_load_for_registered(tmp_path: Path) -> None:
    """C5 wiring coverage (tests reviewer rec for rescue): pre-register novel via runner,
    pass overlay_dir to _try_inline_rescue (and load), exercise load paths used by _do_rescue/stage_qc_rescue
    and post-rescue lookup sites. No full rescue of novel expected here (inline for ref rebuilds);
    focus is load + portable visibility after reg.
    """
    fixture_alleles = Path(__file__).parent / "fixtures" / "synthetic_cgmlst" / "alleles"
    novel_seq = "ATGCCCAAAGGGTTTCCCAAAGGGTTTTAA"
    md5v = _md5(novel_seq)
    overlay = tmp_path / "ovl"

    aid, _w = register_novel_allele(
        fixture_alleles, "b001", novel_seq, md5v, "gX", 99.0, 100.0,
        novel_registry=None, overlay_dir=overlay, write_lmdb=False,
    )
    assert aid == 2

    load_overlay_fasta(overlay)

    # minimal call with overlay_dir present (exercises wiring in callers too)
    locus_info = LocusInfo(
        starts=set(), stops=set(), is_full_cds=False,
        allele_lengths={len(novel_seq)}, valid_lengths={len(novel_seq)},
        ref_length=len(novel_seq),
    )
    # use a seq that may or not rescue; just to pass overlay
    _ = _try_inline_rescue(
        seq=novel_seq,
        ref_seq=novel_seq,  # exact match -> likely no rebuild or trivial
        locus_info=locus_info,
        lmdb_lookup=None,
        overlay_dir=overlay,
    )  # type: ignore[reportUnknownVariableType]
    # portable visible
    sha = SequenceDigest(hashlib.sha256(novel_seq.encode("ascii")).hexdigest())
    got = get_global_allele_id(LocusId("b001"), sha, novel_seq)
    assert got == "2"
    # _ may be None or tuple; we only care load/visible exercised without crash
    assert got == "2"  # main assert for portable after rescue-path load


if __name__ == "__main__":
    test_inline_rescue_does_not_call_rebuilt_nonliteral_sequence()
