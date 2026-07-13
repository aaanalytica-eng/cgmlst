# cgMLST pipeline review assessment — verified 2026-07-13

## Executive verdict

The external review is technically strong and correctly identifies the main scientific risks, but it describes an older snapshot and is not a complete delivery plan by itself.

On branch `viktor/ce8ea349` at `edfd4cc`, much of the proposed architecture already exists under `cgmlst/`: schema policy, candidate contracts, LexicMap/BLASTN/multi-allele producers, alignment-aware QC, resolver, allele store, contig mapping, and SQLite state. The project is therefore not at the “design the modules” stage. It is at the more dangerous **built-but-not-enforced** stage: the modular implementation and its tests coexist with a 6,864-line production orchestrator that still owns important scientific decisions.

The review is about **85% complete as an architectural vision**, but only about **65–70% complete as an execution and proof plan**. Its missing layer is not another search engine; it is formal enforcement and evidence: one production decision path, transactional publication, truthful manifests, deterministic merges, crash/property tests, real-tool E2E, and external concordance benchmarks.

## Verified current state

Baseline reproduced on the requested branch:

- `cgmlst_run.py`: 6,864 lines.
- Fast suite: **160 passed, 2 deselected**.
- `cgmlst/` package exists and contains `schema.py`, `models.py`, `qc.py`, `resolver.py`, `alleles.py`, `contigs.py`, `state.py`, `pipeline.py`, and three engine adapters.
- `resolve_candidates()` is called from only the BLASTN stage in `cgmlst_run.py`; pass2/pass3 are not centrally resolved.
- `Pipeline.run()` still raises `NotImplementedError`.
- `cgmlst/export.py` and `cgmlst/validation.py` do not exist.
- Real-tool E2E and benchmark surfaces are scaffolds rather than scientific evidence.
- Legacy `stage_manifest()` remains best-effort: caller-supplied schema text, no input/result set equality gate, and write errors are downgraded to warnings.
- Legacy novel overlays still use one LMDB per locus with `map_size=50_000_000`.
- Worker code still opens and filters the shared `search.tsv` independently.

This means the project has good components, but green unit tests do not yet prove that the production CLI obeys their invariants.

## Assessment of each review finding

| Finding | Assessment now | Required disposition |
| --- | --- | --- |
| Unified `CandidateCall` with coordinates/evidence | Correct and already modeled | Make the immutable candidate ledger the only input to the resolver for pass1/pass2/pass3/BLASTN; prohibit direct result mutation |
| Lost pass2/pass3 multi-hits | Original silent-overwrite diagnosis is partly stale, but information loss/dual ownership remains | Preserve all physical regions through final resolution; emit explicit `PARALOG`, never “last wins” or generic untyped |
| Artificial contig joins | Correct scientific risk | Reject intervals crossing a contig boundary; prefer original-contig coordinates throughout |
| Alignment-based frameshift QC | Core exists in `cgmlst/qc.py`, but is not universally authoritative | Route every accepted candidate through common reconstruction/QC and retain CIGAR/evidence |
| “Full” mode allele caps | Correct if exhaustive rescue still truncates the allele universe | Chunk every allele deterministically for unresolved loci; test a rare allele beyond historical caps |
| Rescue calls lose coordinates | Correct contract violation | No accepted typed call without contig/start/end/strand/sequence hash/CIGAR/QC/engine/round |
| Non-transactional resume | Correct; SQLite state exists but is unwired | Commit whole batches atomically and export only committed state |
| Manifest is not proof | Correct and more severe than phrased: current manifest can misdescribe data | Freeze publication on mismatch; derive schema identity from prepared resources; make validation report mandatory for claimed validation |
| Per-locus novel LMDB disk use | Correct, confirmed in legacy path | Replace with shared SQLite/LMDB keyed by `(locus, sequence_hash)`, or portable FASTA plus compact shared index; no new 50 MB reservation per locus |
| Monolith hampers development | Correct, but module split is already underway | Finish ownership transfer instead of creating duplicate modules |
| Every worker rereads `search.tsv` | Correct performance issue, not a scientific blocker | Partition once by genome/chunk or materialize a compact indexed table after correctness gates |
| Do not add minimap2/MMseqs2 yet | Fully agree | Keep explicit scope guard until benchmark identifies a measured sensitivity gap |

## Missing pieces in the external vision

1. **Production-path enforcement.** It proposes the right modules but does not define a hard gate proving that legacy decisions have been removed.
2. **Publication semantics.** “Committed”, “exported”, “validated”, and “archived” must be distinct state transitions. A failed or absent validation report cannot be represented as validated.
3. **Order invariance.** Candidate, worker, chunk, batch, and archive order must not change final profiles or novel IDs.
4. **Schema identity at merge time.** Archive merge must reject differing schema fingerprints before combining rows, not merely report a schema label afterward.
5. **Crash injection.** Transactional claims need interruption tests at ledger write, pre-commit, post-commit, checkpoint, results export, and matrix export boundaries.
6. **Real-tool proof.** Mock/unit coverage cannot establish LexicMap/BLASTN/Parasail coordinate and reconstruction behavior.
7. **Benchmark contract.** SeqSphere comparison needs frozen fixtures, tool/schema versions, explicit denominator/status mapping, runtime/RSS/disk metrics, and `reference_unavailable` rather than fabricated concordance.
8. **Migration/compatibility.** Existing overlays, archives, result columns, and resume data require explicit versioning and migration or fail-closed rejection.

## Correct execution order

### Gate P0 — stop producing misleading publications

Before broad refactoring, add a narrow fail-closed publication guard:

- derive `schema_code`, schema name, and fingerprint from prepared schema resources (`resource_manifest.json` / `schema_policy.json`), never free text alone;
- compare locus identities across `ref_loci.csv`, allele FASTA resources, canonical lookup store, schema policy, and pass1 reference;
- require exact equality between the committed genome set and exported results/matrix genome sets;
- only claim `final_validation=sample|all` when a matching successful validation report exists and is hashed in the manifest;
- propagate manifest/validation errors instead of warning and continuing.

This is a containment gate, not a substitute for C7/C8.

### Gate O1 — centralize scientific resolution

1. Preserve all pass1/pass2/pass3/BLASTN candidates in one immutable contract.
2. Maintain original-contig coordinates and reject boundary-crossing intervals.
3. Run common reconstruction and alignment-based QC.
4. Resolve exactly once per `(schema_fingerprint, genome, locus)`.
5. Delete legacy “first usable”, pair overwrite, direct registration, and result mutation fallbacks.

This remains the principal critical path.

### Parallel storage track — remove pathological novel-overlay allocation

Migrate legacy per-locus LMDB overlays to the portable allele-store design without changing allele semantics. Acceptance must include:

- key uniqueness by locus plus sequence digest;
- deterministic/idempotent IDs;
- compatibility or explicit migration for existing overlays;
- concurrent writer safety;
- bounded disk growth measured on a many-locus fixture;
- no newly created per-locus `data.mdb` files.

### Gate O2 — transactional state, export, and validation

Wire the SQLite state machine as the sole resume authority; atomically commit batches; rebuild TSV/matrix/audit/manifest only from committed state; make validation fail-closed before publication.

### Gate O3 — archives and Colab

Version manifests, hash members, reject incomplete/corrupt/mixed-fingerprint archives, and merge deterministically through the same exporter. Ensure notebook/CLI/watch modes use the same configuration and committed-state semantics.

### Gate O4 — scientific proof and performance

- One real-tool E2E first, then crash matrix.
- Property tests for order invariance and multi-hit preservation.
- Frozen multi-species SeqSphere benchmark: *E. coli*, *S. aureus*, *A. baumannii*, and *B. anthracis*.
- Only after correctness: partition/index `search.tsv`, cache `LocusInfo` and representative FASTA, profile memory/disk/runtime.
- Reconsider minimap2/MMseqs2 only if benchmark evidence shows unresolved sensitivity gaps attributable to search rather than reconstruction/QC/resolution.

## Definition of project readiness

The project can be called a scientifically defensible “ultimate cgMLST caller” only when all of the following hold:

- exactly one authoritative `FinalCall` per genome/locus;
- every typed call is independently reconstructable from immutable evidence;
- two independent accepted regions become `PARALOG`, never a known allele;
- no interval can cross an artificial contig boundary;
- interrupted and uninterrupted runs produce identical committed state and normalized exports;
- manifests are derived, internally consistent, hashed, and fail-closed;
- mixed schemas cannot merge;
- real binaries pass E2E and crash tests;
- external concordance is measured on frozen, versioned fixtures;
- performance targets include peak RSS and disk, not runtime alone.

## Bottom line

The review points in the right direction and its concrete bug findings are valuable. However, the highest-leverage work is no longer “split the file into modules”: those modules mostly exist. The project must now **transfer authority** from `cgmlst_run.py` to the candidate-ledger → common QC → resolver → transactional state → validated export path, and prove that transfer with real tools and failure tests.
