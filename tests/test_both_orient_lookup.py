"""C4 both-orient allele lookup test.

Verifies AC: "reverse complement lookup matches same allele".
A candidate sequence in reverse-complement orientation must resolve
to the same canonical allele ID as the forward orientation.
"""

from __future__ import annotations

import hashlib

from cgmlst.alleles import (
    _CANONICAL,
    _CANONICAL_RC,
    _OVERLAY,
    _OVERLAY_RC,
    get_global_allele_id,
    load_canonical_fasta,
)
from cgmlst.models import LocusId, SequenceDigest


def test_both_orient_lookup_matches_same_allele(tmp_path) -> None:
    """RC of a canonical allele sequence resolves to the same allele ID."""
    # Reset all stores
    _CANONICAL.clear()
    _CANONICAL_RC.clear()
    _OVERLAY.clear()
    _OVERLAY_RC.clear()

    # Create a canonical FASTA with one allele
    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    seq = "ATGAAACCCGGGTTTAAACCCGGGTTTTAA"
    (alleles_dir / "TEST.fasta").write_text(f">TEST_1\n{seq}\n", encoding="utf-8")

    load_canonical_fasta(alleles_dir)

    # Forward orientation lookup
    fwd_sha = SequenceDigest(hashlib.sha256(seq.encode("ascii")).hexdigest())
    fwd_id = get_global_allele_id(LocusId("TEST"), fwd_sha)
    assert fwd_id == "1"

    # Reverse complement orientation lookup
    rc_seq = seq.translate(str.maketrans("ACGTNacgtn", "TGCANtgcan"))[::-1].upper()
    rc_sha = SequenceDigest(hashlib.sha256(rc_seq.encode("ascii")).hexdigest())
    rc_id = get_global_allele_id(LocusId("TEST"), rc_sha)
    assert rc_id == "1", f"RC lookup should match same allele, got {rc_id!r}"

    # Cleanup
    _CANONICAL.clear()
    _CANONICAL_RC.clear()
    _OVERLAY.clear()
    _OVERLAY_RC.clear()
