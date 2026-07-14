# Comprehensive gap analysis — acceptance criteria audit

Date: 2026-07-14
Auditor: agent (self-audit against plan acceptance criteria)

## Method

Read every Todo's acceptance criteria from
`.omo/plans/ultimate-cgmlst-continuation-agent-spec.md` (C1-C12, F1-F4)
and compared each AC to actual code and tests.

## C2 (pass2/pass3 lossless candidate producers) — ALL PASS

- 750-allele locus: PASS (test_749_via_real_plan_and_combine)
- deterministic reps/chunks: PASS
- two exact copies -> PARALOG: PASS
- accepted rescue has real evidence: PASS
- no direct results mutation: PASS (compatibility_resolve=False)

## C3 (BLASTN producer) — ALL PASS

- BLASTN constructs correctly: PASS
- all top regions reach ledger: PASS
- two passing regions -> PARALOG: PASS
- stage neither chooses first hit nor mutates: PASS
- missing BLAST follows preflight: PASS

## C4 (centralized resolution) — ONE CRITICAL GAP

- FinalCall equality over permutations: PASS
- one cluster -> one call: PASS
- two clusters -> PARALOG: PASS
- rejected candidates get no ID: PASS
- no eligible candidate still yields explicit status: PASS
- **reverse complement lookup: GAP** — _lookup_exact_allele_id does not pass

## C7 (atomic export) — FOUR GAPS

- at most one final row per genome/locus: PASS
- explicit non-typed statuses retained: PASS
- matrix has every genome and only typed IDs: PASS
- **no accepted row lacks evidence: GAP**
- **manifest counts/hashes match state/exports: GAP**
- **repeat export content-identical: GAP**
- crash leaves old files intact: PASS
- **candidate audit/FASTA from immutable ledgers: GAP**

## C8 (strict final validation) — SIX GAPS

- **every typed call validates: GAP** (report parser only)
- **mismatch exits 2: GAP** (no exit codes)
- **missing ultimate tool exits 3: GAP**
- **schema mismatch 4: GAP**
- **archive conflict 5: GAP**
- **Parasail only on mismatch: GAP**
- sample deterministic: PASS
- **manifest records modes: GAP**

## C9 (version archives) — SIX GAPS

- v2 manifest + member hashes: PASS
- **v1/v2/mixed merge: GAP**
- **archive order determinism: GAP**
- **fingerprint mismatch fails: GAP**
- **corrupt member fails in merge: GAP**
- **unresolved legacy ID -> conflict: GAP**

## C10 (Colab interop) — FIVE GAPS

- **notebook valid: GAP**
- **dry-run config equals notebook: GAP**
- **disconnect restores checkpoint: GAP**
- **watcher validates hashes: GAP**
- **no schema/temp index upload: GAP**

## C11 (real-tool E2E) — TWO GAPS

- **real-tool E2E equivalent output: GAP**
- 3 of 6 crash boundaries: PARTIAL (missing: ledger write, checkpoint copy, matrix export)
- missing binary skips with exact name: PASS

## C12 (benchmark) — SIX GAPS

- reference_unavailable: PASS
- stable schemas/hashes: PASS
- **synthetic accuracy 100%: GAP**
- **legacy difference categorized: GAP**
- **regression <=20%: GAP**
- **peak RSS <=2GB: GAP**
- **search TSV read once: GAP**
- **novel index disk budget: GAP**

## Priority for gap closure

P1 (scientific): C4 both-orient lookup
P2 (transactional): C6 semantic mismatch + interrupt/resume tests
P3 (export integrity): C7 repeat export identity test
P4 (validation): C8 exit codes
P5 (archive merge): C9 v1/v2 merge
P6 (Colab): C10 notebook parity
P7 (proof): C11 remaining crash boundaries
P8 (benchmark): C12 benchmark runner

  sequence to get_global_allele_id; both-orient lookup not performed
- exact ranking order: PASS

## C6 (transactional pipeline) — FOUR GAPS

- **effective standard/high/ultimate config tested: GAP**
- **semantic mismatch rejects resume: GAP**
- **interruption loses only in-progress batch: GAP**
- **committed batch never reprocesses: GAP**
- no TSV/log/size resume: PASS
- no engine override after resolver: PASS
