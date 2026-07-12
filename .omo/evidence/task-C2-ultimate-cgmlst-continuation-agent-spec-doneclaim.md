# DoneClaim - C2 Fix Round

Changed files:

- `cgmlst/engines/lexicmap.py`: strict multi-allele subseq CandidateCall bridge, required input identity, exact NUL-delimited candidate ID.
- `cgmlst_run.py`: pass2/pass3 now emit candidate ledgers and leave compatibility result rows unchanged for C2.
- `tests/test_c2_multi_allele_candidates_v2.py`: stage-level no-mutation/fail-closed/exact-ID/allele-749 coverage.
- `tests/test_subseq_rescue_ambiguity.py`: retained subseq ambiguity coverage under scoped Ruff config.
- `pyproject.toml`: replaced full Ruff ignore for `tests/test_subseq_rescue_ambiguity.py` with scoped ignores.
- `cgmlst/engines/blastn.py`, `cgmlst/pipeline.py`, `tests/test_lexicmap_timeout.py`: narrow static-gate fixes required for `basedpyright cgmlst` and full pytest.
- `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-code-review.md`: C2 code review artifact.
- `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-manual-qa.md`: manual ledger QA artifact.

Gate required fixes:

1. Pass2/pass3 direct mutation: resolved. Stages emit ledgers and return without legacy accepted-row write-back.
2. Synthetic accepted-row fallback QC: resolved. `SKIP:pass3` removed from production; missing evidence remains untyped/low_identity.
3. Accepted CandidateCall evidence fields: resolved in the C2 bridge; accepted requires schema fingerprint, input SHA, batch IDs, contig mapping/coords, strand, CIGAR, score, sequence SHA, QC.
4. Candidate ID tuple: resolved with exact NUL-delimited tuple hash.
5. Runtime planning/search/parsing in engine layer: partially deferred. Candidate conversion and pair stats are engine-layer; full subprocess orchestration awaits C4/C6 pipeline APIs.
6. Production/stage tests: resolved with focused tests and full-suite pass.
7. Ruff ignore: resolved with scoped ignores.
8. Review/manual artifacts: resolved at paths below.

Verification evidence:

- Focused scenario: C2/pass2/pass3/subseq/resolver invocation `python -m pytest -q -p no:cacheprovider ... tests/test_c2_multi_allele_candidates_v2.py tests/test_subseq_rescue_ambiguity.py tests/test_multi_allele_search_plan.py tests/test_multi_allele_reference_representatives.py tests/test_untyped_no_hsp_pairs.py tests/test_resolver_v2.py --tb=short`; observable `26 passed in 1.47s`; artifact: console capture in session.
- Full suite: invocation `python -m pytest -q -p no:cacheprovider --basetemp <fresh> --tb=short`; observable `142 passed in 4.26s`; artifact: console capture in session.
- Ruff: invocation `$env:UV_CACHE_DIR=...; uv run --frozen ruff check cgmlst tests`; observable `All checks passed!`; artifact: console capture in session.
- Basedpyright: invocation `$env:UV_CACHE_DIR=...; uv run --frozen basedpyright cgmlst`; observable `0 errors, 0 warnings, 0 notes`; artifact: console capture in session.
- Manual QA: invocation PowerShell `python -` ledger generation; binary observable gzip ledger with two accepted rows; artifact `.omo/evidence/task-C2-manual-pass2-candidates.369647196e336658.tsv.gz`.

Manual QA artifact: `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-manual-qa.md`
Code review artifact: `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-code-review.md`
Cleanup: no plan checkboxes were changed. Repository is not a Git repository in this workspace, so no commit/status evidence is available.
Residual risks: full state/resolver final-call replacement, complete original contig interval loading from staged genome state, and moving subprocess orchestration fully out of `cgmlst_run.py` remain dependent on C4/C6.