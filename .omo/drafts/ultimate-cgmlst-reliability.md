---
slug: ultimate-cgmlst-reliability
status: plan-written
intent: clear
pending-action: user chooses execution or dual high-accuracy review
approach: Preserve the current CLI/export/archive contract while replacing the internal call path with typed candidate evidence, contig-boundary-safe extraction, strict alignment-based QC, deterministic final resolution, and transactional SQLite state.
---

# Draft: ultimate-cgmlst-reliability

## Components (topology ledger)
<!-- Lock the SHAPE before depth. One row per top-level component that can succeed or fail independently. -->
<!-- id | outcome (one line) | status: active|deferred | evidence path -->
1 | Schema identity and policy are explicit, hashed, and validated before analysis | active | prepare_cgmlst.py:603-640; cgmlst_run.py:2756-2818
2 | Every search/rescue engine emits lossless typed candidate evidence with contig coordinates | active | cgmlst_run.py:385-531; 745-1348; 1812-1941
3 | Boundary reconstruction and QC implement one strict SeqSphere-like contract | active | cgmlst_run.py:3248-3884
4 | Multi-hit resolution, paralog rejection, and allele assignment are centralized and deterministic | active | cgmlst_run.py:2407-2645
5 | Resume, batch commit, and final exports are transactional and crash-safe | active | cgmlst_run.py:4525-4559; 5150-5362
6 | Novel allele storage and multi-machine archive merge remain deterministic without per-locus 50 MB LMDB files | active | cgmlst_run.py:2960-3170; novel_overlay_merge.py:1-220
7 | Performance, observability, compatibility migration, and scientific benchmark prove the new path | active | tests/*.py; files/ULTIMATE_CGMLST_IMPLEMENTATION_SPEC.md:785-912

## Open assumptions (announced defaults)
<!-- Record any default you adopt instead of asking, so the user can veto it at the gate. -->
<!-- assumption | adopted default | rationale | reversible? -->
Internal durable store | SQLite from Python stdlib, WAL locally, atomic batch transactions | no new runtime dependency; suitable for keyed state and crash recovery | yes
Export compatibility | retain results.tsv.gz and allele_profile_matrix.tsv.gz; append new provenance columns only after legacy columns | existing merge scripts and downstream readers continue to work | yes
Archive compatibility | merge accepts archive format v1 and v2; v2 adds schema/state metadata but still contains FASTA/registry/results | old completed Colab archives must remain usable | yes
Strict mode | ultimate preset uses candidate identity 70%, acceptance identity 90%, full target coverage, translation table 11 unless schema policy overrides | separates sensitivity from acceptance and matches public bacterial SeqSphere defaults | yes
Catalog exceptions | automatic catalog-relaxed QC is disabled in strict/ultimate; exceptions must be explicit in schema policy | observed catalog defects must not silently weaken QC for novel alleles | yes
Additional engines | minimap2 and MMseqs2 are deferred; extension interfaces are added, but no caller is implemented until benchmark evidence requires it | correctness/provenance gaps are higher priority than another finder | yes
Contig handling | retain a LexicMap-compatible pseudogenome internally, add a dynamic safe N spacer and an exact contig interval map, and reject every candidate crossing a boundary | avoids relying on undocumented multi-record grouping while eliminating artificial cross-contig calls | yes
Test strategy | TDD for every behavior change; synthetic real-tool E2E plus optional full-schema benchmark | scientific behavior needs regression evidence before refactoring | no

## Findings (cited - path:lines)
- cgmlst_run.py owns the whole pipeline in 5362 lines; main is 583 lines and stage_pass3 is 338 lines (AST audit, 2026-07-10).
- stage_merge uses a 10-N spacer while pass2/pass3 permit seed-max-gap=100, so a candidate may bridge an artificial join (cgmlst_run.py:580-641, 862-872, 1209-1214).
- pass2/pass3 subseq resolution stores one value per (genome,locus) and discards multiplicity/coordinates before paralog filtering (cgmlst_run.py:385-531, 939-987, 1280-1332).
- the so-called full rescue is capped by max_alleles_per_locus=200/500 (cgmlst_run.py:682-743, 4650-4680).
- qc_in_frame checks sequence length modulo three rather than alignment-derived insertion/deletion balance (cgmlst_run.py:3594-3669).
- workers re-read the complete LexicMap TSV once per genome chunk and aggregate all result rows in memory (cgmlst_run.py:4093-4345).
- processed-genome inference reads any first-column occurrence from results/untyped; append of results, untyped, matrix, and manifest is not one transaction (cgmlst_run.py:4525-4559, 5215-5362).
- current final-validation/minimap2 CLI fields are recorded but not executed through their advertised surface (cgmlst_run.py:4866-4878, 5140-5143, 5322-5326).
- current E. coli merged artifact contains 1188 typed pass3 calls without coordinates; its manifest says Staphylococcus aureus, lists 86 inputs for 486 result genomes, and advertises sample final validation without an output report.
- current global novel overlay contains 223 LMDB data files totaling 11.15 GB because each reserves 50 MB (cgmlst_run.py:2960-3043; novel_overlay_merge.py:178-183).
- current test suite result is 54 passed, 1 failed; no real end-to-end cgmlst_run test covers merge through final matrix with LexicMap, Parasail, BLASTN, interruption, and resume.

## Decisions (with rationale)
- Introduce immutable typed domain records for candidates, QC, final calls, schema fingerprints, and batch state; raw dict/list rows remain only at file boundaries.
- Search engines discover candidates only. One resolver owns hit clustering, unique-hit/paralog/ambiguous decisions, QC acceptance, exact allele lookup, and novel registration.
- Candidate evidence is append-only. Final calls and exports are reproducible projections, never the source of resume truth.
- SQLite is the authoritative run state. A batch becomes processed only in the same transaction that commits all genomes, candidates, final calls, and novel-sequence references.
- FASTA plus registry remain the portable source of truth for novel sequences. A single optional SQLite hash index replaces per-locus novel LMDB; legacy LMDB remains readable during migration.
- Refactor by extraction behind compatibility adapters; do not rewrite all 5362 lines in one step.

## Scope IN
- cgmlst_run.py decomposition and compatibility facade.
- prepare_cgmlst.py schema policy/fingerprint generation and preflight doctor.
- LexicMap pass1/pass2/pass3 and BLASTN candidate normalization.
- contig interval mapping, boundary reconstruction, QC, paralog resolution, exact allele calling, novel overlay storage.
- transactional resume, export, manifest, archive v1/v2 merge compatibility.
- notebook/Colab launcher wiring, documentation, unit/integration/E2E/benchmark coverage.

## Scope OUT (Must NOT have)
- No minimap2 or MMseqs2 calling implementation in this plan.
- No GPU requirement and no change to the NCBI/BakRep download subsystem beyond config propagation needed by the run contract.
- No mutation of canonical cgmlst.org FASTA/LMDB files.
- No removal or silent reinterpretation of legacy result/archive fields.
- No claim of SeqSphere equivalence without benchmark evidence; report concordance and documented deviations.

## Open questions
None. The user explicitly requested the detailed implementation specification after reviewing the audit and accepted the proposed direction. All remaining choices are reversible implementation details fixed above.

## Approval gate
status: approved-by-user-request-2026-07-10
<!-- When exploration is exhausted and unknowns are answered, set status: awaiting-approval. -->
<!-- That durable record is the loop guard: on a later turn read it and resume at the gate instead of re-running exploration. -->
