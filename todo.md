# C2 candidate-ledger continuation

- [completed] Inspect candidate-ledger wiring and identify minimal C2 correction — verified target C2 commit `e06a8be` was merged into `main` at `32f3613`.
- [completed] Patch Pass 2 candidate emission to preserve every multi-allele round call without pair-key collapse — implemented in `cgmlst/engines/multi_allele.py` and covered by dedicated tests.
- [completed] Run focused C2 multi-allele candidate regression suite — `23 passed in 1.42s`; receipt `.omo/evidence/manual-qa-c2-ledger/focused-regression-2026-07-13.txt`.
- [completed] Run formatting and relevant C2 validation; synchronize `viktor/ce8ea349` with `main` — Ruff format/check and basedpyright succeeded with 0 diagnostics.
