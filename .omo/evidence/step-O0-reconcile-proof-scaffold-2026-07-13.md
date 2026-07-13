# Wave O0 — reconcile + proof scaffold (evidence)

Date: 2026-07-13
Wave: O0 (O0a reconcile + O0b proof scaffold)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## O0a — Plan reconciliation

- C1 already [x] in `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md` (line 104).
- C5 already [x] with evidence pointer comment (line 136-137): ledger event `C5-closed`, code `cgmlst/alleles.py`, tests `test_novel_fasta_overlay.py`, `test_merge_novel_overlays.py`, `test_results_remap_conflicts.py`, `test_alleles_guard_v2.py`.
- `.omo/boulder.json` already registers `ultimate-cgmlst-continuation-optimized` as `active_work_id` with status `active`.
- All other C2-C4, C6-C12, F1-F4 checkboxes remain [ ] (partial ≠ done).

Verdict: O0a complete — no action needed, state already reconciled.

## O0b — Proof scaffold

Already committed as `83c89dc test(proof): add visible O0 scaffold gates`.

Created:
- `tests/e2e/__init__.py` + `tests/e2e/test_e2e_scaffold.py`:
  `@pytest.mark.e2e @pytest.mark.tool_required` test with explicit skip reason
  naming the missing surface (real LexicMap/BLASTN/Parasail public-CLI pipeline).
- `tests/benchmark/__init__.py` + `tests/benchmark/test_benchmark_scaffold.py`:
  `@pytest.mark.benchmark` test with explicit skip reason (benchmark runner,
  pinned fixture, optional external truth not implemented yet).

Verified collection:
- `pytest --collect-only -q -m e2e` -> 1 test collected (168 deselected)
- `pytest --collect-only -q -m benchmark` -> 1 test collected (168 deselected)
- `pytest --collect-only -q -m tool_required` -> 1 test collected (168 deselected)

Verdict: O0b complete — C11/C12 gates are now visible and cannot silently stay empty.

## Next

Wave O1 — Resolver centralization (C4): make `resolve_candidates` the sole decision
after all engines, remove `_`-prefix indirection, delete legacy pass2/pass3/BLASTN
decision + result-mutation fallbacks.
