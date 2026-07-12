from __future__ import annotations

from cgmlst_run import _missing_reference_pairs


def test_missing_reference_pairs_returns_pairs_absent_from_results() -> None:
    # Given: one genome has one locus already represented in results.
    genome_ids = {"GCA_023688125.1"}
    ref_loci = {"EAKF1_RS07940", "EAKF1_RS00010"}
    present_pairs = {("GCA_023688125.1", "EAKF1_RS00010")}

    # When: we derive true no-HSP candidates for pass2.
    pairs = _missing_reference_pairs(genome_ids, ref_loci, present_pairs)

    # Then: the absent locus is passed to rescue instead of disappearing.
    assert pairs == {("GCA_023688125.1", "EAKF1_RS07940")}
