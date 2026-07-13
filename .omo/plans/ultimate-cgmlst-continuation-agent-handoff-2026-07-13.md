# ultimate-cgmlst — Detailed Agent Handoff Plan (2026-07-13)

> **Purpose of this file.** A single, execution-ready, step-by-step plan for the
> implementing agent that continues `dimbage/cgmlst_chatgpt`. It is grounded in the
> **actual verified state of the code today** (not the original assumed ordering),
> and it inherits *every* requirement and guardrail from the two normative plans
> verbatim. Read this top to bottom before touching code.

## 0. Normative sources — DO NOT weaken
- **Requirements source of truth:** `.omo/plans/ultimate-cgmlst-reliability.md` (original Todos 1-20, F1-F4).
- **Continuation requirements + guardrails:** `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md` (C1-C12, F1-F4).
- **Re-sequencing rationale (why this order):** `.omo/plans/ultimate-cgmlst-continuation-optimized.md` (waves O0-O4).
- This handoff **re-orders execution only**. It never authorizes scope reduction,
  fabricated allele IDs, ignored resolver output, synthetic `PASS`/`SKIP`, weakened
  tests, or mixed-schema merges. If a step here ever appears to conflict with a
  `Must have`/`Must NOT have` in the two normative plans, the normative plan wins —
  stop and record the conflict in evidence.

## 1. Verified current state (branch `main`, HEAD `ff05f5c`, 2026-07-13)
Reproduced live, not trusted from ledger:
- **Fast suite:** `160 passed, 2 deselected` (e2e/benchmark scaffolds).
  Command: `UV_PROJECT_ENVIRONMENT=.venv_local .venv_local/bin/python -m pytest -q -m "not e2e and not benchmark and not tool_required"`.
- **Static:** `ruff check cgmlst` → *All checks passed*.
- **Branch reality:** `origin/main` is **ahead of** `origin/viktor/ce8ea349` by 6 commits;
  the only file on `viktor/ce8ea349` not already on `main` is one `.omo/run-continuation/*.json`.
  Treat `main` as the authoritative working state.

| Todo | Spec box | Verified state today | Signal |
| --- | --- | --- | --- |
| C1 | [x] | **DONE** — recovery baseline + characterization + guard tests | `tests/test_contract_baseline.py`, `test_alleles_guard_v2.py` |
| C2 | [ ] | **ADVANCED/STABILIZED, not closed** — multi-allele candidate ledger preserves every round (fix `e06a8be`, merged `32f3613`); focused regression `23 passed`. Residuals: legacy lookup/registration in pass2/pass3 compat path, original-contig mapping incomplete, stage-level tests partly simulated | `cgmlst/engines/multi_allele.py`, `tests/test_c2_multi_allele_candidates_v2.py`, ledger `slice-complete-not-C2-complete` |
| C3 | [ ] | **ADVANCED, not closed** — `cgmlst/engines/blastn.py` (541 lines, SeqSphere params + `-subject`); resolver drives updates for adapter-emitted pairs at `cgmlst_run.py:2501`, but **legacy fallback retained** for transition/edge pairs (`:2550-2556`) | `tests/test_blastn_stage_resolver_ignore_v2.py` |
| C4 | [ ] | **CORE BUILT, UNWIRED** — `resolver.py` (310 lines) has `resolve_candidates`, `_rank_candidates`, IoU clustering, PARALOG, status map, C5-backed exact lookup. Imported as `_resolve_candidates` and called **only** in the BLASTN stage; not the sole decision after pass1/pass2/pass3. `resolver.py:200` TODO "when wiring in cgmlst_run / pipeline" | `cgmlst_run.py:113-115` |
| C5 | [x] | **DONE** — `alleles.py` canonical/overlay lookup, portable registration, no-MD5 FASTA resolve, local-ID collision→conflict, disk budget, no new `data.mdb` | `tests/test_novel_fasta_overlay.py`, `test_merge_novel_overlays.py`, `test_results_remap_conflicts.py` |
| C6 | [ ] | **SKELETON ONLY** — `cgmlst/pipeline.py` (92 lines): `STAGES` list + `Pipeline.run()` raises `NotImplementedError` | `cgmlst/pipeline.py` |
| C7 | [ ] | **NOT STARTED** — `cgmlst/export.py` absent | file missing |
| C8 | [ ] | **NOT STARTED** — `cgmlst/validation.py` absent (only root `validate_locus_mapping.py`) | file missing |
| C9 | [ ] | **NOT STARTED (v1 only)** — `archive_merge.py`/`colab_job_archive.py` exist; no v2 `manifest_version`/`member_hash` | grep found none |
| C10 | [ ] | **PARTIAL INFRA** — colab CLI/config/runtime/wait modules + tests exist; single-config-source, notebook parity, watcher hash policy unverified | `test_colab_cli_*`, `test_colab_resume_options.py` |
| C11 | [ ] | **SCAFFOLD ONLY** — `tests/e2e/test_e2e_scaffold.py` skips with explicit reason | collect shows 1 skipped |
| C12 | [ ] | **SCAFFOLD ONLY** — `tests/benchmark/test_benchmark_scaffold.py` skips with explicit reason | collect shows 1 skipped |
| F1-F4 | [ ] | **NOT STARTED** — final audit wave | — |

**Critical-path insight (unchanged from optimized plan):** the blocker is no longer
"finish producers then resolver". C5 is done, the C4 resolver core is built. The real
blocker is that the resolver is **not yet the sole production decision-maker**, which
is exactly why C2/C3 still carry legacy fallbacks. So: **centralize the resolver (O1)
first, then drop C2/C3 legacy fallbacks, then build the pipeline/export/validation
trio, then archive/colab interop, then fill the proof layer.**

## 2. How the agent must work (process contract — read every time)
1. **Recovery-first, trust nothing.** Before each step, read the mapped normative
   requirement, the relevant call sites, and the latest evidence/ledger entries.
   Re-run the baseline gates yourself; do not trust green from the ledger.
2. **Strict TDD, one Todo = implementation + tests (never separated).**
   Characterization green → new assertion RED (show the failure) → minimal GREEN →
   real-surface artifact → full regression. Doc/plan edits are exempt (justify in evidence).
3. **Gates after every production touch** (see §5). Never advance on a red gate.
4. **Never rewrite `cgmlst_run.py` in one change.** Move logic behind adapters/modules
   incrementally; `cgmlst_run.py` trends toward parse/translate/delegate.
5. **Evidence + independent confirm before flipping any checkbox.** Each closed Todo
   gets `.omo/evidence/task-CXX-*.txt` (commands, exit codes, RED→GREEN proof,
   real-surface artifact, cleanup receipt) **and** an independent reviewer `confirmed`
   verdict. Partial ≠ done. A gate-review REJECT overrides an optimistic ledger.
6. **Honesty over green.** No placeholder, fabricated allele ID, ignored resolver
   output, `QcResult.empty()` on a profile-bound candidate, or synthetic `PASS/SKIP`.
   If a reviewer/tool is unavailable, the gate is *blocked*, not passed — say so.
7. **Ledger discipline.** Append one `substep-completed` (and `step-summary` at wave
   ends) to `.omo/start-work/ledger.jsonl` with honest caveats and residuals.
8. **Git delivery (see §6).** One atomic commit per confirmed step, referencing the
   C-todo. Preserve unrelated files, user outputs, canonical schema. No reset/revert.

## 3. Execution order (do strictly in sequence unless noted)

### WAVE O1 — Resolver centralization (critical path; unblocks C2 & C3 closure)
**Goal:** make `resolve_candidates` the *sole* scientific decision after **all** engines.

- **O1.1 (finish C4).** Remove the `_`-prefix indirection in `cgmlst_run.py:113-115`.
  Collect the full `CandidateCall` list from pass1 + multi-allele (pass2/pass3) + BLASTN
  per `(schema_fingerprint, input_sha256, locus)`, then call `resolve_candidates` once as
  the only decision maker. Delete the legacy pass2/pass3/BLASTN decision + result-mutation
  fallbacks (`cgmlst_run.py:2550-2556` and the analogous pass2/pass3 sites). Resolve the
  `resolver.py:200` wiring TODO.
  - **Acceptance:** complete serialized `FinalCall` equality across candidate/worker/chunk
    permutations; one IoU cluster → one call; two accepted clusters → one PARALOG with
    alternatives; rejected candidate → no ID; reverse-complement lookup → same allele;
    exact ranking order enforced; no eligible candidate yields an "explicit" placeholder status.
  - **QA:** happy — overlapping pass1/multi/BLAST evidence resolves once; failure — two exact
    copies stay PARALOG even if one scores higher. **Property test compares full values, not counts.**
  - **Evidence:** `.omo/evidence/task-C4-ultimate-cgmlst-continuation-agent-spec.txt`.

- **O1.2 (close C2).** With centralized resolution live, flip the multi-allele adapter to
  **pure candidate emission** (no independent decision/mutation). Close the residuals:
  real original-contig interval mapping for every representative/exhaustive hit, real
  `sequence_sha256` (full lowercase, MD5 compat only), and remove the remaining legacy
  lookup/registration decisions from the pass2/pass3 compat path. Confirm the bridge
  fail-closed on malformed `sequence_sha256` stays.
  - **Acceptance:** 750-allele locus calls allele 749; rare allele present only in the final
    exhaustive chunk resolves; two exact copies persist as two ledger rows → later PARALOG;
    accepted rescue carries real coordinates, strand, CIGAR/score, SHA-256, full QC; no
    synthetic rows / coordinate clearing / direct allele decision remain.
  - **Evidence:** `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec.txt`.

- **O1.3 (close C3).** Remove the BLASTN "first-usable"/legacy fallback now that the resolver
  owns the decision. Keep root re-exports, `-subject`, and exact SeqSphere params.
  - **Acceptance:** command uses word-size 11, reward 1, penalty -1, gap-open 5, gap-extend 2,
    `-subject`; plus/minus coordinates reconstruct; all top regions reach the ledger; two
    passing regions → PARALOG + empty allele ID; stage neither picks first hit nor mutates
    results; missing BLAST follows preflight policy.
  - **Evidence:** `.omo/evidence/task-C3-ultimate-cgmlst-continuation-agent-spec.txt`.

> **Gate to leave O1:** C2, C3, C4 checkboxes flipped in *both* normative plans, each with
> evidence + independent `confirmed`. No legacy decision path remains on the v2 route.

### WAVE O2 — Transactional pipeline + IO trio (largest remaining chunk)
- **O2.1 (C6).** Grow `cgmlst/pipeline.py` from skeleton to the **sole orchestrator**
  (discovery → preflight → staging → search → reconstruction/QC → resolution → novel
  registration → validation → commit → checkpoint → export). Make `cgmlst_run.py`
  parse/translate/delegate. Resume only committed **SQLite** checkpoints; watchdog stops
  only between safe units. Preserve stage-specific legacy invocations via adapters (no
  duplicate scientific decisions).
  - **Acceptance:** standard/high/ultimate effective config tested; semantic-parameter mismatch
    rejects resume with an actionable message and no mutation; interruption loses only the
    in-progress batch; committed batch never reprocesses; no TSV/log/file-size resume inference.
  - **Evidence:** `task-C6-*.txt`.
- **O2.2 (C7).** Create `cgmlst/export.py`; atomic (temp + fsync + `os.replace`) rebuild of
  results/untyped/matrix from committed state. Preserve the first 21 legacy columns + append
  exact provenance; include every committed genome/schema locus; export candidate audit/FASTA
  from immutable ledgers; **cumulative truthful manifest v2**.
  - **Acceptance:** ≤1 final row per genome/locus; explicit non-typed statuses retained; matrix
    has every genome and only typed IDs; no accepted row lacks evidence; manifest counts/hashes
    match state/exports; repeat export content-identical after timestamp normalization; a crash
    before `replace` leaves old canonical files intact.
  - **Evidence:** `task-C7-*.txt`.
- **O2.3 (C8).** Create `cgmlst/validation.py`; unify selective/final validation. Validate the
  literal sequence against coordinates/strand/hashes and the assigned allele — **exact first,
  Parasail only on mismatch**. Modes off/sample/all (deterministic sample), ultimate dependency
  policy, exit codes: mismatch **2**, missing required ultimate tool **3** (before processing),
  schema mismatch **4**, archive conflict **5**. Validation failure **blocks publication**.
  - **Evidence:** `task-C8-*.txt`.

### WAVE O3 — Interoperability (after stable state/export/archive contracts)
- **O3.1 (C9).** v2 archive manifest + member hashes + completion status; retain v1
  discovery/migration; reject mixed schemas/corrupt/incomplete; resolve legacy novel IDs
  through each overlay; merge via the same exporter with preserved conflicts + deterministic
  numbering.
  - **Acceptance:** v1-only, v2-only, mixed-same-schema merges pass; any archive order yields
    identical canonical extracted results/matrix/normalized manifest/global IDs (raw ZIP bytes
    may differ); fingerprint mismatch/corrupt member/incomplete archive fails **5**; unresolved
    legacy ID → conflict, never enters the matrix. **Evidence:** `task-C9-*.txt`.
- **O3.2 (C10).** Single config source for schema/thresholds/validation/download-chunks/
  batch/checkpoint/watch intervals; notebook↔CLI command parity; watcher snapshots only stable
  committed files and verifies hashes; upload only required scripts/binaries/input (heavy indexes
  stay local). **Evidence:** `task-C10-*.txt`.

### WAVE O4 — Proof (replace the scaffolds from tests/e2e & tests/benchmark)
- **O4.1 (C11).** Real-tool E2E: actual LexicMap/BLASTN/Parasail via public CLI → state →
  export → archive → merge; discover binaries through the project resolver, record absolute
  path/version. Crash injection at each **named** boundary: after ledger write, before commit,
  after commit, during checkpoint copy, after results export, before matrix export. Mocks cannot
  satisfy the primary E2E. Under `--run-tools`, a missing required binary = failure; otherwise
  skip must name the exact binary. **Evidence:** `task-C11-*.txt`.
- **O4.2 (C12).** Benchmark runner: new-vs-legacy concordance + optional external SeqSphere truth
  (`reference_unavailable` when absent); record runtime/RSS/disk/candidate counts/versions;
  synthetic accuracy 100%; ≤20% fixed-fixture regression; peak RSS ≤2 GB; search TSV read once.
  **Never fabricate external concordance.** **Evidence:** `task-C12-*.txt`.

### WAVE F — Final audit (parallel, after all Todos; all lanes must APPROVE)
- **F1** plan-compliance (map every Must have/NOT to code+tests+evidence; Todos flipped only on confirmed evidence).
- **F2** code-quality (typed boundaries, scientific ownership, error handling, path/archive safety; no fabricated ID / swallowed error / ignored resolver / hidden tests / oversized new module).
- **F3** real agent-driven manual QA (local CLI with tools; interrupt/resume; validate; build v2 archive; merge v1 fixture; inspect results/matrix/conflicts/manifest/hashes).
- **F4** scope fidelity (canonical schema unchanged; no minimap2/MMseqs2/GPU/server DB/network-at-typing; no mixed-schema merge; no TSV/log/size resume; no unrelated rewrite).

## 4. Dependency matrix (execution view)
| Step | Maps to | Depends on | Blocks |
| --- | --- | --- | --- |
| O1.1 | C4 | C2/C3 engines (built), C5 (done) | O1.2, O1.3, O2, O3, O4 |
| O1.2 | C2 close | O1.1 | O2, O4 |
| O1.3 | C3 close | O1.1 | O2, O4 |
| O2.1 | C6 | O1.*, C5 | O2.2, O2.3, O3, O4 |
| O2.2 | C7 | O2.1 | O3, O4 |
| O2.3 | C8 | O1.1, O2.1, O2.2 | O3, O4 |
| O3.1 | C9 | O1.2/O1.3, O2.* | O4 |
| O3.2 | C10 | O2-O3.1 | O4 |
| O4.1 | C11 | O2-O3 | O4.2, F |
| O4.2 | C12 | O4.1 | F |

## 5. Verification commands (agent-executed, zero human intervention)
- **Fast regression (baseline 160 pass today):**
  `UV_PROJECT_ENVIRONMENT=.venv_local .venv_local/bin/python -m pytest -q -m "not e2e and not benchmark and not tool_required"`
- **Static:** `.venv_local/bin/ruff check cgmlst` (clean today) and `uv run basedpyright cgmlst`.
- **Legacy compile after each touch:** `python -m py_compile cgmlst_run.py blastn_fallback.py` + touched root scripts.
- **Proof gates (visible even when skipped):** `... pytest -q -m e2e` and `-m benchmark` (each 1 skipped scaffold today — replace, do not delete, when the surface lands).
- **Per closed step:** write `.omo/evidence/task-CXX-*.txt` with commands, exit codes, RED→GREEN, real-surface artifact, cleanup receipt, and an independent `confirmed` verdict **before** flipping any checkbox.

## 6. Git / branch delivery (READ — differs from the stale spec note)
- The old continuation spec said "no `.git`; do not claim commits." **That is stale** — this is a git repo.
- **Working branch is `main`.** The project owner's standing instruction for
  `dimbage/cgmlst_chatgpt` is: work only on `main`, never create/use `viktor/...` branches.
  `main` is currently ahead of `viktor/ce8ea349`, so it is also the most complete state.
  Start each session with `git checkout main` + pull, commit and push only to `main`.
- One atomic commit per confirmed step, message referencing the C-todo
  (e.g. `feat(resolver): centralize FinalCall decision (C4/O1)`).
- Never combine unverified neighboring steps. Preserve unrelated files, user outputs, canonical
  schema. No reset/checkout/revert of user history.

## 7. Definition of done (inherited from both plans)
- Original Todos 10-20 + F1-F4 checked only after confirmed evidence.
- No placeholder / fabricated allele ID / ignored resolver output / direct engine result
  mutation remains on the v2 production path (O1 removes the last of these).
- Exactly one explicit `FinalCall` per `(schema, genome, locus)`, each typed call traceable to
  candidate/coordinates/sequence/CIGAR/QC/lookup.
- Candidate/archive/worker/batch/chunk order does not alter scientific output.
- Interrupted runs resume only committed checkpoints and match uninterrupted exports.
- V1 remains readable; v2 archives validate hashes/fingerprints and merge deterministically.
- Notebook, Colab CLI and local CLI share one truthful CPU-only config contract.
- Fast/static/contract/real-tool/crash/scientific/benchmark gates all pass; no required gate
  skipped for a missing reviewer/tool.

## 8. Immediate next action for the agent
Execute **O1.1 (C4 resolver centralization)** first — it removes the dual-decision-path hazard
that currently blocks C2 and C3 closure. Do not start C6/C7/C8 or touch archives/colab until
O1.1→O1.3 are closed with evidence and independent confirmation.
