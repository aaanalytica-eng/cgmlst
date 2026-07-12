from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from cgmlst import alleles as alleles_mod
from cgmlst.alleles import (
    NovelAlleleStore,
    PlaceholderAlleleIdError,
    get_global_allele_id,
    load_canonical_fasta,
    load_overlay_fasta,
    register_novel_allele,
)
from cgmlst.models import LocusId, SequenceDigest

# pyright: reportPrivateUsage=false
# Intentionally access module-private _CANONICAL/_OVERLAY/_reverse_complement in tests
# for C5 both-orients + register/collision verification (test-only, see _reset/_inject).  # noqa: E501


def test_global_placeholder_lookup_fails_closed_for_unknown_sequence() -> None:
    with pytest.raises(PlaceholderAlleleIdError, match="global allele lookup"):
        _ = get_global_allele_id(LocusId("LOC1"), SequenceDigest("a" * 64))  # type: ignore[reportUnusedCallResult]


def test_global_placeholder_lookup_fails_closed_for_malformed_input() -> None:
    with pytest.raises(PlaceholderAlleleIdError, match="global allele lookup"):
        _ = get_global_allele_id(LocusId(""), SequenceDigest(""))  # type: ignore[reportUnusedCallResult]


def test_register_novel_basic_and_idempotent(tmp_path: Path) -> None:
    """C5: basic register to overlay FASTA + in-mem update + idempotent."""
    _reset_known()
    store = NovelAlleleStore(str(tmp_path))
    seq = "ATGCCCTAA"
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())
    # first
    aid1, warn1 = store.register(LocusId("LOC1"), sha, seq)
    assert aid1 == "1"
    assert warn1 == ""
    # idempotent
    aid2, warn2 = store.register(LocusId("LOC1"), sha, seq)
    assert aid2 == "1"
    assert warn2 == ""
    # get works
    got = get_global_allele_id(LocusId("LOC1"), sha)
    assert got == "1"
    # fasta written
    fasta = tmp_path / "LOC1.fasta"
    assert fasta.exists()
    assert seq.upper() in fasta.read_text(encoding="utf-8")
    _reset_known()


# C5 narrow start (Todo13): real lookup (both orients) vs guard.
# Use module _CANONICAL for verifiable match without fab. (test-only private access)
def _inject_known(locus: str, seq: str, allele_id: str) -> None:
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())  # type: ignore[arg-type,reportAny]
    alleles_mod._CANONICAL[(locus, str(sha))] = allele_id  # type: ignore[reportPrivateUsage]  # noqa: SLF001


def _reset_known() -> None:
    alleles_mod._CANONICAL.clear()  # type: ignore[reportPrivateUsage]  # noqa: SLF001
    alleles_mod._OVERLAY.clear()  # type: ignore[reportPrivateUsage]  # noqa: SLF001


def test_get_global_allele_id_exact_match_canonical() -> None:
    _reset_known()
    # direct positive (C5 AC: exact canonical lookup)
    seq = "ATGAAATAA"
    _inject_known("LOC1", seq, "1")
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())  # type: ignore[arg-type,reportAny]
    got = get_global_allele_id(LocusId("LOC1"), sha)
    assert got == "1"
    _reset_known()


def test_get_global_allele_id_both_orients_same_id() -> None:
    _reset_known()
    # both orients (C5 AC + Todo12): seq and rc(seq) resolve to identical global ID
    seq = "ATGCCCTAA"
    rc_seq = alleles_mod._reverse_complement(seq)  # type: ignore[reportPrivateUsage]  # noqa: SLF001
    _inject_known("LOC2", seq, "42")
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())  # type: ignore[arg-type,reportAny]
    rc_sha = SequenceDigest(hashlib.sha256(rc_seq.encode("ascii")).hexdigest())  # type: ignore[arg-type,reportAny]
    id1 = get_global_allele_id(LocusId("LOC2"), sha, sequence=seq)
    id2 = get_global_allele_id(LocusId("LOC2"), rc_sha, sequence=rc_seq)
    assert id1 == id2 == "42"
    # also via provided seq even if sha is the 'other' orient
    id3 = get_global_allele_id(LocusId("LOC2"), rc_sha, sequence=seq)  # type: ignore[reportAny]
    assert id3 == "42"
    _reset_known()


def test_get_global_allele_id_unknown_still_raises_guard() -> None:
    _reset_known()
    # unknown continues to raise (fail-closed, C5 guard)
    with pytest.raises(PlaceholderAlleleIdError, match="global allele lookup"):
        _ = get_global_allele_id(LocusId("LOCX"), SequenceDigest("f" * 64), sequence="ATGC")


# C5 next narrow (register + load fixture + collision test)
def test_load_canonical_fasta_from_synthetic_fixture_and_get() -> None:
    _reset_known()
    fixture_dir = Path("tests/fixtures/synthetic_cgmlst/alleles")
    load_canonical_fasta(fixture_dir)
    # known from b001.fasta >b001_1
    seq = "ATGAAACCCGGGTTTAAACCCGGGTTTTAA"
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())
    aid = get_global_allele_id(LocusId("b001"), sha)
    assert aid == "1"  # header derived from synthetic fixture
    _reset_known()


def test_register_novel_allele_basic_and_idempotent(tmp_path: Path) -> None:
    od = tmp_path / "ov"
    seq = "ATGCATGCATGC"
    aid1, w1 = register_novel_allele("NOVL", seq, base_dir=str(od))
    assert aid1
    assert w1 == ""
    # idempotent
    aid2, _w2 = register_novel_allele("NOVL", seq, base_dir=str(od))
    assert aid2 == aid1
    # fasta written
    fa = od / "NOVL.fasta"
    assert fa.is_file()
    assert aid1 in fa.read_text()


def test_local_id_collision_excluded_and_empty(tmp_path: Path) -> None:
    """C5 AC: local-ID collision = excluded conflict + (leads to) empty (no ID for matrix cell)."""
    od = tmp_path / "ov2"
    store = NovelAlleleStore(str(od))
    coll_l = LocusId("COLL")
    s1 = "SEQAAA"
    s2 = "SEQBBB"  # different
    # first register
    aid1, _ = store.register(
        coll_l, SequenceDigest("a" * 64), s1
    )  # will assign e.g. 1 (or from max)
    # force pre-existing local id collision (same aid by two diff seqs) as from merge of conflicting
    conflicting_sha = "c" * 64
    from cgmlst.alleles import _OVERLAY as _ov  # noqa: I001,PLC0415,N811  # type: ignore[reportPrivateUsage]
    _ov[(str(coll_l), conflicting_sha)] = aid1  # type: ignore[reportPrivateUsage]
    # now "aid1" is claimed by real s1 + conflicting_sha ; register of s2 must exclude
    aid2, msg = store.register(coll_l, SequenceDigest("b" * 64), s2)
    assert aid2 == ""
    assert "collision" in msg.lower() or "excluded" in msg.lower()
    # get for conflicting sha will raise (excluded -> empty in resolver)
    with pytest.raises(PlaceholderAlleleIdError):
        _ = get_global_allele_id(coll_l, SequenceDigest("b" * 64))  # type: ignore[reportUnusedCallResult]
    _reset_known()


def test_load_canonical_fasta_and_register_next_id() -> None:
    """C5: load from synthetic fixture FASTA populates canonical; register assigns after max."""
    _reset_known()
    # fixture has b001 etc with ids "1"
    fixture_alleles = Path(__file__).parent / "fixtures" / "synthetic_cgmlst" / "alleles"
    load_canonical_fasta(fixture_alleles)
    # known from fixture should be queryable via get (use known sha from b001)
    b001_seq = "ATGAAACCCGGGTTTAAACCCGGGTTTTAA"
    b001_sha = SequenceDigest(hashlib.sha256(b001_seq.encode("ascii")).hexdigest())
    got = get_global_allele_id(LocusId("b001"), b001_sha)
    assert got == "1"  # from header parse
    # now register novel for b001 -> should get "2" (next after 1)
    novel_seq = "ATGCCCAAAGGGTTTCCCAAAGGGTTTTAA"
    aid, warn = register_novel_allele(
        "b001", novel_seq, base_dir=str(Path(__file__).parent / "tmp_novel_test")
    )
    assert aid == "2"
    assert warn == ""
    # verify get for novel
    novel_sha = SequenceDigest(hashlib.sha256(novel_seq.encode("ascii")).hexdigest())
    got2 = get_global_allele_id(LocusId("b001"), novel_sha)
    assert got2 == "2"
    _reset_known()


def test_register_local_id_collision_excluded(tmp_path: Path) -> None:
    """C5 AC: local-ID collision (same local different seq) = excluded conflict + report (empty for matrix)."""  # noqa: E501
    _reset_known()
    # load fixture into canonical for store (demonstrates load on init for next-id calc)
    fixture = Path(__file__).parent / "fixtures" / "synthetic_cgmlst" / "alleles"
    store = NovelAlleleStore(str(tmp_path), alleles_dir=fixture)
    # b001 canonical has "1"; register novel for b001 gets next "2" (after max from fixture load)
    novel_seq = "ATGCNEWSEQFORCOLLTEST"
    aid_novel, w_n = store.register(LocusId("b001"), SequenceDigest("x"*64), novel_seq)
    assert aid_novel == "2", "next id after fixture canonical max"
    assert w_n == ""
    # now force pre-existing local id collision (dup aid on "2" for diff seq) simulates merge of conflicting  # noqa: E501
    coll_l = LocusId("b001")
    coll_sha = "c" * 64
    alleles_mod._OVERLAY[(str(coll_l), coll_sha)] = aid_novel  # type: ignore[reportPrivateUsage]  # noqa: SLF001
    coll_seq = "ATGCOTHERSEQDIFF"
    aid2, msg = store.register(coll_l, SequenceDigest("y" * 64), coll_seq)
    assert aid2 == ""  # excluded conflict
    assert "local-ID collision" in (msg or "").lower() or "excluded" in (msg or "").lower()
    # leads to empty allele_id / matrix cell (get would raise -> resolver pre-C5 catches to empty)
    with pytest.raises(PlaceholderAlleleIdError):
        _ = get_global_allele_id(coll_l, SequenceDigest("y" * 64))  # type: ignore[reportUnusedCallResult]
    _reset_known()


def test_load_overlay_fasta_makes_registered_novel_visible_after_reset(tmp_path: Path) -> None:
    """C5: overlay FASTA is truth; after clear, load_overlay_fasta (or store init) makes prior novel visible to get."""  # noqa: E501
    _reset_known()
    od = tmp_path / "ov_load_test"
    seq = "ATGCCTAGCTAGCTAGCTAG"
    # register creates the overlay fasta + populates _OVERLAY
    aid, warn = register_novel_allele("LOADT", seq, base_dir=str(od))
    assert aid
    assert warn == ""
    sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())

    # simulate fresh process / state loss
    _reset_known()
    # explicit load (public API)
    load_overlay_fasta(od)
    got = get_global_allele_id(LocusId("LOADT"), sha)
    assert got == aid

    # also via new store init (which now auto-loads overlay from base_dir)
    _reset_known()
    _ = NovelAlleleStore(str(od))  # type: ignore[reportUnusedCallResult]  # side-effect: loads existing overlay fastas
    got2 = get_global_allele_id(LocusId("LOADT"), sha)
    assert got2 == aid
    _reset_known()


def test_same_novel_sequence_gets_consistent_id_from_same_canonical_max_across_independent_runs(tmp_path: Path) -> None:  # noqa: E501
    """C5 AC (Todo13): identical novel seq gets same ID from same canonical across runs.

    Order-indep when priors match. Simulates archives sharing novel; same next ID after max.
    """
    _reset_known()
    fixture = Path(__file__).parent / "fixtures" / "synthetic_cgmlst" / "alleles"
    novel_seq = "ATGCDETERMINISTICNOVELSEQTESTCASE"
    real_sha = SequenceDigest(hashlib.sha256(novel_seq.encode("ascii")).hexdigest())

    # "Archive/run 1" starts fresh with canonical
    store1 = NovelAlleleStore(str(tmp_path / "run1"), alleles_dir=fixture)
    aid1, w1 = store1.register(LocusId("b001"), real_sha, novel_seq)
    assert w1 == ""
    assert aid1 == "2", "first new novel after fixture '1' must be 2"

    # "Archive/run 2" independent (fresh state, same canonical)
    _reset_known()
    store2 = NovelAlleleStore(str(tmp_path / "run2"), alleles_dir=fixture)
    aid2, w2 = store2.register(LocusId("b001"), real_sha, novel_seq)
    assert w2 == ""
    assert aid2 == aid1 == "2", "same novel seq must get identical ID from same canonical max"

    # After load from one, get still resolves
    _reset_known()
    load_overlay_fasta(tmp_path / "run1")
    got = get_global_allele_id(LocusId("b001"), real_sha)
    assert got == "2"
    _reset_known()
