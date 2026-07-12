# C2 Code Review - Fix Round

Verdict: PASS for C2 fix-round scope.

Reviewed gate rejection items:

1. Direct pass2/pass3 mutation: resolved for C2. `stage_pass2` and `stage_pass3` now stop after candidate ledger emission; legacy write-back blocks were removed, not left unreachable.
2. Synthetic accepted-row fallback QC: resolved. `SKIP:pass3` no longer appears in `cgmlst_run.py`; missing context/evidence yields rejected candidates or unchanged low_identity/untyped pairs.
3. Accepted CandidateCall evidence completeness: resolved for the C2 bridge. `candidate_call_from_subseq_evidence` requires non-placeholder schema fingerprint, input SHA, run ID, batch ID, coordinates, strand, CIGAR, score, sequence SHA, and passing QC before `Acceptance.ACCEPTED`.
4. Candidate ID derivation: resolved. The bridge hashes the exact NUL-delimited tuple `(schema_fingerprint, input_sha256, locus, engine, engine_round, query_id, contig, contig_start, contig_end, strand, sequence_sha256)`.
5. Engine-layer migration: partially resolved in C2-compatible scope. Subseq-to-CandidateCall conversion and pair-stat parsing are in `cgmlst.engines.lexicmap`; subprocess orchestration remains in `cgmlst_run.py` and is recorded as dependent on later C4/C6 orchestration.
6. Production/stage tests: resolved. Added/updated stage-level tests for no pass2 result append, no pass3 rewrite, fail-closed missing identity, exact candidate ID/input SHA, allele 749 through planned chunk/combine, and two exact hits through ledger/resolver.
7. Ruff ignore: resolved. `tests/test_subseq_rescue_ambiguity.py` now has scoped ignores only.
8. Review/manual artifacts: resolved. This file and `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-manual-qa.md` record the review and manual QA.

Programming/remove-ai-slops overfit coverage:

- Tests assert production stage observables and parsed ledger rows, not only helper call counts.
- The full `ALL` Ruff ignore was removed from the touched subseq test.
- No synthetic accepted row fallback remains in production text search.
- Oversized legacy modules remain (`cgmlst_run.py`, `cgmlst/engines/lexicmap.py`, `cgmlst/engines/blastn.py`); splitting them is deferred because it would cross C2 into C3/C4/C6 ownership.

Verification summary:

- Focused pytest: `26 passed in 1.14s`.
- Full pytest: `142 passed in 4.26s`.
- Ruff: `uv run --frozen ruff check cgmlst tests` -> `All checks passed!`.
- Basedpyright: `uv run --frozen basedpyright cgmlst` -> `0 errors, 0 warnings, 0 notes`.