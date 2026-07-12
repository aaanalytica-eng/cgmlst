# ultimate-cgmlst-continuation-optimized - Work Plan (state-driven re-sequencing)

## TL;DR (For humans)

**What this file is:** An optimized continuation plan for `dimbage/cgmlst_chatgpt` (branch `viktor/ce8ea349`) that re-sequences the remaining work in `ultimate-cgmlst-continuation-agent-spec.md` **based on the actual state of the code today**, not on the original assumed ordering. The two source plans stay normative for *requirements*; this file only re-orders *what to do next* and records honest status.

**Why re-sequence:** The original order was C2 → C3 → C4 → C5. Reality diverged. C5 (novel allele storage) is already **closed**, C4's resolver core (ranking, IoU clustering, paralog, C5-backed exact lookup) is **built**, and C2/C3 are **advanced but still carry legacy fallbacks** precisely because the resolver is not yet the *sole* production decision-maker. So the critical path is no longer "finish producers, then resolver" — it is **"centralize the resolver as sole decision-maker, then flip C2/C3 adapters to drop their legacy fallbacks, then build the pipeline/export/validation trio, then stand up the proof layer that today has ZERO tests."**

**Biggest unmitigated risk found:** The proof layer is empty. `pytest --collect-only -m e2e|benchmark|tool_required` returns **no tests**. The end-of-plan gates (C11/C12) would be discovered empty at the very end. This plan pulls a *proof-scaffold* forward so the harness + markers exist early and gates cannot silently stay empty.

**Effort:** L remaining (was XL). **Risk:** High (scientific decision path + persistent state still in flux).
**Decisions to sanity-check:** (1) The re-ordering below. (2) Marking C1 and C5 as done in the source plan checkboxes (evidence-backed). (3) Registering this file as the active continuation plan in `.omo/boulder.json`.

Your next move: execute waves in the order below, closing the resolver-centralization gate (O1) before touching anything else, because it removes the dual-decision-path hazard that currently blocks C2/C3 closure.

---

> TL;DR (machine): Remaining = O1 resolver-centralization + C2/C3 fallback removal, O2 pipeline/export/validation trio (C6-C8), O3 archive/colab interop (C9-C10), O4 proof layer (C11-C12) — with a proof-scaffold pulled forward. C1,C5 done; C4 core built (unwired); C2,C3 advanced (legacy fallbacks remain); C6 skeleton; C7,C8 not started; no e2e/benchmark/tool tests exist.

## Normative sources (unchanged, do NOT weaken)
- Requirements source of truth: `.omo/plans/ultimate-cgmlst-reliability.md` (original Todos 1-20, F1-F4).
- Continuation requirements + guardrails: `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md` (C1-C12, F1-F4).
- This file inherits **every** `Must have` and `Must NOT have` guardrail from the continuation spec verbatim. Re-ordering never authorizes scope reduction, fabricated allele IDs, ignored resolver output, synthetic PASS/SKIP, weakened tests, or mixed-schema merges.

## Verified current state (branch `viktor/ce8ea349`, HEAD `1e38430`)
Evidence: `.omo/evidence/plan-optimization-state-assessment-2026-07-12.txt`. Baseline: **152 fast tests pass**, `ruff check cgmlst` clean.

| Todo | Original checkbox | Actual verified state | Evidence signal |
| --- | --- | --- | --- |
| C1 | [x] | **DONE** — recovery baseline, characterization + guard tests present | plan [x]; `tests/test_contract_baseline.py`, `test_alleles_guard_v2.py` |
| C2 | [ ] | **ADVANCED, not closed** — engines refactored (`engines/multi_allele.py`, `lexicmap.py`, `lexicmap_ledger.py`); candidate emission behind adapters; open gate-review blocker on bridge validation of `sequence_sha256` | ledger `slice-complete-not-C2-complete`; `test_c2_multi_allele_candidates_v2.py` |
| C3 | [ ] | **ADVANCED, not closed** — `engines/blastn.py` (541 lines) with SeqSphere params + `-subject`; `cgmlst_run.py` C3 adapter prefers resolver-driven update **but retains legacy fallback for transition** | `cgmlst_run.py:2531-2537`; `test_blastn_stage_resolver_ignore_v2.py` |
| C4 | [ ] | **CORE BUILT, UNWIRED** — `resolver.py` has `_rank_candidates`, `_iou`/`_cluster_candidates_by_iou`, PARALOG, status mapping, and `_lookup_exact_allele_id` now calls the C5 `alleles` store. NOT yet the sole production decision (import in `cgmlst_run.py` still `_`-prefixed / not called end-to-end) | `resolver.py:200` TODO "when wiring in cgmlst_run / pipeline"; `cgmlst_run.py:104-106` |
| C5 | [ ] | **DONE** — `alleles.py` canonical/overlay lookup, portable registration, no-MD5 FASTA resolve, local-ID collision→conflict, disk budget, no new `data.mdb` | ledger `C5 fully closed`; `test_novel_fasta_overlay.py`, `test_merge_novel_overlays.py`, `test_results_remap_conflicts.py` |
| C6 | [ ] | **SKELETON ONLY** — `pipeline.py` is a 92-line skeleton (STAGES list + docstring), no orchestration/commit/resume | `pipeline.py:1-92` |
| C7 | [ ] | **NOT STARTED** — `cgmlst/export.py` absent | file missing |
| C8 | [ ] | **NOT STARTED** — `cgmlst/validation.py` absent (only root `validate_locus_mapping.py`) | file missing |
| C9 | [ ] | **NOT STARTED (v1 only)** — `archive_merge.py`/`colab_job_archive.py` exist; no v2 manifest version / member hashes | grep found no `manifest_version`/`member_hash` |
| C10 | [ ] | **PARTIAL INFRA** — colab CLI/config/runtime/wait modules + tests exist; not verified against the single-config-source contract, notebook parity, or watcher hash policy | `test_colab_cli_*`, `test_colab_resume_options.py` |
| C11 | [ ] | **NOT STARTED** — `pytest -m e2e` and `-m tool_required` collect **0 tests** | collect-only output |
| C12 | [ ] | **NOT STARTED** — `pytest -m benchmark` collects **0 tests** | collect-only output |
| F1-F4 | [ ] | **NOT STARTED** — final audit wave | — |

**Checkbox reconciliation action:** In the source `ultimate-cgmlst-continuation-agent-spec.md`, C1 is already [x]; C5 is evidence-backed complete and should be flipped to [x] with a pointer to the C5 evidence + ledger `C5-closed`. All other checkboxes remain [ ] (partial ≠ done under the guardrails).

## Optimized execution waves
The original wave graph (R/S1/S2/P/I/V/F) is preserved as the requirement skeleton. The optimized *execution* order below reflects what is already built:

- **Wave O0 — Reconcile + proof-scaffold (do first, low risk):**
  - O0a. Flip C5→[x] in the source plan with evidence pointer; register this optimized plan as active in `.omo/boulder.json`.
  - O0b. Create the empty-but-real proof harness: add `tests/e2e/` and `tests/benchmark/` packages with at least one `@pytest.mark.e2e` and one `@pytest.mark.benchmark` test that is `xfail`/`skip` with an explicit reason naming the missing surface. This makes C11/C12 gates *visible* immediately and prevents an empty-gate surprise at the end. No scientific claim is asserted by a skipped test.
- **Wave O1 — Resolver centralization (critical path, unblocks C2/C3 closure):**
  - O1 (= finish **C4**). Make `resolve_candidates` the *sole* decision after all engines. Remove the `_`-prefix indirection in `cgmlst_run.py`, call the resolver on the combined candidate ledger, and delete the legacy pass2/pass3/BLASTN decision + result-mutation fallbacks. Property test: FinalCall equality across candidate/worker/chunk permutations; two exact copies → one PARALOG; reverse-complement lookup → same allele; rejected candidate → no ID.
  - O1b (= close **C2**). With centralized resolution live, flip the multi-allele adapter to pure candidate emission, close the outstanding `sequence_sha256` bridge-validation gate-review blocker (fail-closed on malformed hash). AC: 750-allele locus calls allele 749; rare allele only in final exhaustive chunk resolves; two exact copies persist as two ledger rows.
  - O1c (= close **C3**). Remove the BLASTN "first-usable"/legacy fallback now that the resolver owns the decision. AC: two passing regions → PARALOG + empty allele ID; word-size 11/reward 1/penalty -1/gap 5/2 + `-subject`; plus/minus coordinates reconstruct.
- **Wave O2 — Transactional pipeline + IO trio (largest remaining chunk):**
  - O2a (= **C6**). Grow `pipeline.py` from skeleton to the sole orchestrator; SQLite committed-checkpoint resume; watchdog stops only between safe units; `cgmlst_run.py` becomes parse/translate/delegate. AC: interrupt after one committed + one in-progress batch, resume, compare state/calls; semantic-mismatch resume rejects.
  - O2b (= **C7**). Create `cgmlst/export.py`; atomic temp+fsync+replace rebuild of results/untyped/matrix from committed state; preserve first 21 columns; cumulative truthful manifest v2; content-identical repeat export.
  - O2c (= **C8**). Create `cgmlst/validation.py`; literal-sequence validation vs coordinates/strand/hashes/assigned allele; exact first, Parasail only on mismatch; off/sample/all modes; exit codes 2/3/4/5; failure blocks publication.
- **Wave O3 — Interoperability (after stable state/export/archive contracts):**
  - O3a (= **C9**). v2 archive manifest + member hashes + completion status; retain v1 discovery/migration; reject mixed schemas/corrupt/incomplete; deterministic merge via the same exporter.
  - O3b (= **C10**). Single config source for schema/thresholds/validation/chunks/intervals; notebook↔CLI command parity; watcher snapshots only stable committed files and verifies hashes.
- **Wave O4 — Proof (fill the scaffold from O0b):**
  - O4a (= **C11**). Real-tool E2E (actual LexicMap/BLASTN/Parasail via public CLI→state→export→archive→merge) + crash-injection at every named transaction boundary. Under `--run-tools`, missing required binary = failure; otherwise skip names the exact binary.
  - O4b (= **C12**). Benchmark runner: new-vs-legacy concordance + optional external truth (`reference_unavailable` when absent); record runtime/RSS/disk/candidate counts/versions; ≤20% fixed-fixture regression, peak RSS ≤2 GB.
- **Wave F — Final audit (unchanged):** F1 plan-compliance, F2 code-quality, F3 real manual QA, F4 scope fidelity. All agent QA lanes approve before user handoff.

## Updated dependency matrix (execution view)
| Wave step | Maps to | Depends on | Blocks |
| --- | --- | --- | --- |
| O0a/O0b | reconcile + scaffold | C1 | visibility for O4 |
| O1 | C4 | C2/C3 engines built (done), C5 (done) | O1b, O1c, O2, O3, O4 |
| O1b | C2 close | O1 | O2, O4 |
| O1c | C3 close | O1 | O2, O4 |
| O2a | C6 | O1(+O1b/O1c), C5 | O2b, O2c, O3, O4 |
| O2b | C7 | O2a | O3, O4 |
| O2c | C8 | O1, O2a, O2b | O3, O4 |
| O3a | C9 | O1b/O1c, O2a-c | O4 |
| O3b | C10 | O2-O3a | O4 |
| O4a | C11 | O2-O3 | O4b, F |
| O4b | C12 | O4a | F |

## Verification strategy (inherited, with concrete commands)
> Zero human intervention — all verification agent-executed.
- Fast regression: `UV_PROJECT_ENVIRONMENT=.venv_local uv run python -m pytest -q -m "not e2e and not benchmark and not tool_required"` (baseline today: 152 passed).
- Static: `uv run ruff check cgmlst` (clean today) and `uv run basedpyright cgmlst`.
- Legacy compile after each touch: `python -m py_compile cgmlst_run.py blastn_fallback.py` + touched root scripts.
- Strict TDD every production change: characterization green → new assertion RED → minimal GREEN → real-surface artifact → full regression. Documentation/plan edits are exempt (justify in evidence).
- Every closed step: `.omo/evidence/task-CXX-*.txt` with commands, exit codes, RED→GREEN proof, real-surface artifact, cleanup receipt, and an independent `confirmed` verdict before flipping any checkbox in the source plan.

## Commit strategy (CORRECTED — repo now exists)
> The original continuation spec said "no `.git`; do not claim commits." **That is now stale.** This branch (`viktor/ce8ea349`) IS a git repository; delivery is by committing/pushing here.
- One atomic commit per confirmed step, message referencing the mapped C-todo (e.g. `feat(resolver): centralize FinalCall decision (C4/O1)`).
- Never combine unverified neighboring steps. Preserve unrelated files, user outputs, canonical schema. No reset/checkout/revert of user history.

## Success criteria (inherited from both plans)
- Original Todos 10-20 + F1-F4 checked only after confirmed evidence.
- No placeholder / fabricated allele ID / ignored resolver output / direct engine result mutation remains on the v2 production path (O1 removes the last of these).
- Exactly one explicit `FinalCall` per `(schema, genome, locus)`, each typed call traceable to candidate/coordinates/sequence/CIGAR/QC/lookup.
- Candidate/archive/worker/batch/chunk order does not alter scientific output.
- Interrupted runs resume only committed checkpoints and match uninterrupted exports.
- V1 remains readable; v2 archives validate hashes/fingerprints and merge deterministically.
- Notebook, Colab CLI and local CLI share one truthful CPU-only config contract.
- Fast/static/contract/real-tool/crash/scientific/benchmark gates all pass; no required gate skipped for missing reviewer/tool.
