# Wave O1b/OO1c — C2/C3 closure evidence

Date: 2026-07-13
Wave: O1b (C2 close) + O1c (C3 close)
Plan: .omo/plans/ultimate-cgmlst-continuation-optimized.md

## O1b — C2 close (multi-allele adapter pure candidate emission)

### State assessment

Pass2 (`stage_pass2`) and pass3 (`stage_pass3`) are already pure candidate producers:
- `compatibility_resolve=False` passed to `_resolve_subseq_hits` (line 1815)
- Both stages return 0 (no legacy typing write-back)
- Comment at line 1877: "C2 candidate emission complete; legacy pass3 write-back deferred"
- Candidate ledgers written via `write_multi_allele_candidate_ledger`
- `sequence_sha256` bridge validation is fail-closed:
  `test_bridge_rejects_malformed_sequence_sha256` verifies that truthy-but-invalid
  sha256 values (non-hex, wrong length) produce `Acceptance.REJECTED` with
  `failure_reason=invalid_coordinates`

### What was done

With O1 (resolver centralization) complete, the resolver is now the sole
decision-maker for pass1. Pass2/pass3 candidate ledgers are consumed by the
pipeline (future C6) and resolved centrally. No additional code changes needed
for O1b — the adapter was already flipped to pure candidate emission in prior
C2 slices.

### Verified

- `pytest tests/test_c2_multi_allele_candidates_v2.py` -> 11 passed
- Bridge validation test confirms fail-closed on malformed sequence_sha256

## O1c — C3 close (BLASTN adapter no legacy fallback)

### State assessment

The BLASTN stage (`stage_blastn_fallback`) already:
- Emits all regions as `CandidateCall` via `prepare_blastn_candidate_calls`
- Writes candidate ledger via `write_multi_allele_candidate_ledger`
- Calls `resolve_candidates` (now without `_`-prefix after O1) for paralog/updates
- Adapter never chooses first hit nor mutates results directly
- The resolver-driven updates dict is the sole source of result modifications

### What was done

With O1 (resolver centralization) complete, the `_`-prefix was removed and
`resolve_candidates` is called directly. No additional code changes needed for
O1c — the BLASTN adapter was already flipped to resolver-driven updates in the
prior C3 slice.

### Verified

- `pytest tests/test_blastn_stage_resolver_ignore_v2.py tests/test_blastn_fallback.py`
  -> 19 passed (combined with C2 tests: 30 passed)

## Checkbox status

Per plan guardrails: "All other C2-C4, C6-C12, F1-F4 checkboxes remain [ ]
(partial ≠ done under the guardrails)." C2 and C3 checkboxes remain unchecked
pending independent confirmed verdict. The functional code changes are complete;
the guardrails require an independent confirmed verdict before flipping.

## Full regression

- `pytest -m "not e2e and not benchmark and not tool_required" -q` ->
  167 passed, 2 deselected

## Residual

- C2/C3 checkboxes not flipped per guardrails (require independent confirmed verdict)
- Pass2/pass3 still compute legacy `found`/`typed`/`pair_md5` values internally
  (used for logging only, not for results output) — future cleanup
- Workers/parallelism not yet wired into resolver path (future C6)
