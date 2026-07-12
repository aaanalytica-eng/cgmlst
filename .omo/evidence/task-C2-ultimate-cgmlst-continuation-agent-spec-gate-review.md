# C2 Adversarial Gate Review - Post Fix Round

recommendation: REJECT

AdversarialVerify:
  verdict: needs-fix
  confidence: high

blockers:
  - violatedCriterion: C2-RF1 / C2-WHAT-NO-INDEPENDENT-DECISION
    observation: Pass2/pass3 no longer write accepted legacy result rows, but they still independently perform canonical/overlay/global allele lookup, classify evidence as `exact_known`/`novel_candidate`, collapse multiple hits through pair dictionaries, and pass2 can register novel alleles before candidate resolution.
    evidencePointer: `cgmlst_run.py:453-488,631-714,1250-1321,1429-1562,1611-1776`; C2 requires candidate emission with "no direct allele decision" at `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md:112-117`.
  - violatedCriterion: C2-RF3 / C2-AC-REAL-EVIDENCE-FAIL-CLOSED
    observation: The strict bridge checks only non-emptiness and `qc.overall`; it accepts malformed schema/input/sequence digests, arbitrary CIGAR, and contradictory QC. Conversely, the real pass2/pass3 path never supplies `input_sha256`, so normal stage candidates are rejected rather than becoming valid accepted rescue candidates.
    evidencePointer: `cgmlst/engines/lexicmap.py:280-335`; `cgmlst_run.py:717-756,1323-1328,1784-1789,5627-5686,6418`; adversarial repro accepted `schema_fingerprint="fp"`, `input_sha256="x"`, `alignment_cigar="junk"`, `sequence_sha256="not-a-sha256"`, `qc_overall=true` while all component QC values were false.
  - violatedCriterion: C2-AC-REAL-CONTIG / TODO10-AC-COORDINATES
    observation: Pass2/pass3 evidence still labels the merged genome/pseudogenome ID as the contig and reuses pseudogenome coordinates; it does not map to an original contig interval as required.
    evidencePointer: `cgmlst_run.py:717-756` (`contig=genome`, identical pseudo/contig coordinates) and fast pass3 `cgmlst_run.py:1530-1561,1574-1605`; compare the real mapping already available for pass1 in `cgmlst/engines/lexicmap.py:113-180`.
  - violatedCriterion: C2-RF5 / C2-AC-STAGE-TESTS
    observation: Required stage-level allele-749, missing-evidence, and duplicate-preservation coverage is absent or overfit. The 749 test discards the plan result and fabricates evidence; the duplicate test forces acceptance with `dataclasses.replace`; the accepted-evidence test does not assert acceptance and actually receives a rejected candidate; the subseq test contains the tautology `acceptance in (ACCEPTED, REJECTED)`.
    evidencePointer: `tests/test_c2_multi_allele_candidates_v2.py:128-160,164-220,224-253,256-293,296-388,428-479`; `tests/test_subseq_rescue_ambiguity.py:67-78,135-147`.
  - violatedCriterion: C2-WHAT-ENGINE-LAYER
    observation: Runtime planning, LexicMap subprocess execution, subseq parsing orchestration, lookup, and registration remain in `cgmlst_run.py`; only the evidence bridge and pair-stat parser moved to the engine module. The done claim explicitly calls this partially deferred.
    evidencePointer: `cgmlst_run.py:1155-1260,1266-1321,1638-1766`; `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-doneclaim.md` item 5; C2 intended change at `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md:112-115`.
  - violatedCriterion: C2-RF7 / MEANINGFUL-REVIEW-EVIDENCE
    observation: The review artifacts exist but certify unsupported claims and do not perform the required overfit classes. The code review says stage behavior and accepted evidence are resolved, while the manual QA directly constructs helper inputs rather than reproducing pass2/pass3, and neither catches the malformed-evidence acceptance or production missing-input rejection.
    evidencePointer: `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-code-review.md`; `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-manual-qa.md`; `.omo/evidence/task-C2-manual-pass2-candidates.369647196e336658.tsv.gz`.

originalIntent:
  - Finish C2 / original Todo 10 by making pass2/pass3 exhaustive, lossless CandidateCall producers.
  - Preserve all representative and exhaustive hits through all chunks and an immutable per-batch ledger.
  - Make allele 749 in a 750-allele locus searchable/callable and preserve independent exact copies for later PARALOG resolution.
  - Emit accepted rescue evidence only with genuine schema/input/batch/contig/alignment/hash/QC provenance.
  - Prevent pass2/pass3 from directly mutating accepted legacy rows, synthesizing accepted rows, or independently deciding allele/status.

desiredOutcome:
  - Running the real pass2/pass3 stage yields lossless, accepted CandidateCall rows with original-contig coordinates and deterministic identity, while scientific allele/status decisions remain exclusively downstream.
  - Missing or malformed evidence yields rejected candidates without novel registration, accepted-row fabrication, or legacy scientific write-back.

userOutcomeReview:
  verdict: REJECT
  summary: The fix round removed root-level legacy result write-back and `SKIP:pass3`, narrowed Ruff ignores, and implemented the requested NUL-delimited candidate-id expression. However, the shipped stage still performs scientific lookup/registration decisions, emits pseudogenome-as-contig evidence, cannot produce accepted candidates through its normal call path because input SHA is never supplied, and can accept malformed evidence when the helper is called directly. Green tests do not exercise these failures.

criteriaReview:
  - id: C2-RF1
    result: FAIL
    evidence: No accepted-row mutation remains at the end of `stage_pass2`/`stage_pass3`, but independent allele/status-like decisions and pass2 novel registration remain at `cgmlst_run.py:631-714,1292-1321,1520-1562`.
  - id: C2-RF2
    result: PASS_WITH_NOTE
    evidence: `SKIP:pass3` is absent from root `cgmlst_run.py`. A stale `files/cgmlst_run.py` copy still contains it, but this review did not establish that copy as the C2 runtime target.
  - id: C2-RF3
    result: FAIL
    evidence: Adversarial malformed evidence is accepted; production stage evidence has no input SHA and uses pseudogenome identifiers/coordinates as contig evidence.
  - id: C2-RF4
    result: PASS_STRUCTURALLY
    evidence: `cgmlst/engines/lexicmap.py:336-350` hashes the exact 11-field tuple joined by NUL. The stage supplies invalid/missing semantic values, covered separately by C2-RF3.
  - id: C2-RF5
    result: FAIL
    evidence: No real stage test proves allele 749 is searched and emitted accepted, every missing evidence class fails closed, or two real exact stage hits remain accepted candidates. Existing tests use fabricated evidence and forced acceptance.
  - id: C2-RF6
    result: PASS
    evidence: `pyproject.toml:116` scopes ignores for `tests/test_subseq_rescue_ambiguity.py`; the former `["ALL"]` is gone.
  - id: C2-RF7
    result: FAIL
    evidence: Artifacts exist, but their PASS reasoning is contradicted by direct production inspection and adversarial reproduction.

removeAiSlopsDirectPass:
  result: FAIL_FOR_FALSE_CONFIDENCE
  findings:
    - Tautological test: `tests/test_subseq_rescue_ambiguity.py:77,146` accepts either possible enum outcome.
    - Implementation-mirroring/forced-result test: `tests/test_c2_multi_allele_candidates_v2.py:185-200` overwrites production acceptance to ACCEPTED.
    - Simulated/deletion-only coverage: `tests/test_c2_multi_allele_candidates_v2.py:428-479` fabricates allele-749 evidence after discarding the real plan; `:386` only verifies removal of a string.
    - Misnamed/false-confidence test: `tests/test_c2_multi_allele_candidates_v2.py:224-253` claims accepted evidence but never asserts acceptance; its helper omits identity and returns REJECTED.
    - Scope drift/side effect: pass2 novel registration remains even though C2 stages should be candidate producers.
    - Oversized modules: `cgmlst/engines/lexicmap.py` is 382 pure LOC and the C2 test is 406 pure LOC. This is a programming/remove-ai-slops maintenance NOTE, not an independent blocker beyond the false-confidence test criterion above.

programmingDirectPass:
  result: FAIL_ON_TYPED_BOUNDARY_AND_TEST_TRUTHFULNESS
  findings:
    - `SequenceDigest` is a `NewType` over `str`, and the bridge performs truthiness checks rather than parsing SHA-256/schema/batch/CIGAR/QC into validated values.
    - The production boundary permits contradictory `QcResult` state (`overall=True` with all component checks false).
    - Tests mock the decisive acceptance state instead of creating valid production context and observable stage output.
    - Full static gates are green, but they cannot prove semantic validity of unvalidated strings.

checkedArtifactPaths:
  - `.omo/plans/ultimate-cgmlst-continuation-agent-spec.md`
  - `.omo/plans/ultimate-cgmlst-reliability.md`
  - `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-gate-review.md` (prior rejection, replaced by this review)
  - `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-doneclaim.md`
  - `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-code-review.md`
  - `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec-manual-qa.md`
  - `.omo/evidence/task-C2-manual-pass2-candidates.369647196e336658.tsv.gz`
  - `cgmlst_run.py`
  - `cgmlst/engines/multi_allele.py`
  - `cgmlst/engines/lexicmap.py`
  - `cgmlst/models.py`
  - `tests/test_c2_multi_allele_candidates_v2.py`
  - `tests/test_subseq_rescue_ambiguity.py`
  - `tests/test_multi_allele_search_plan.py`
  - `pyproject.toml`

repro:
  - command: `python -m pytest -q -p no:cacheprovider --basetemp=%TEMP%/cgmlst_gate_c2_focused tests/test_c2_multi_allele_candidates_v2.py tests/test_subseq_rescue_ambiguity.py tests/test_multi_allele_search_plan.py tests/test_multi_allele_reference_representatives.py tests/test_untyped_no_hsp_pairs.py tests/test_resolver_v2.py --tb=short`
    result: PASS, 26 passed in 1.01s.
  - command: `python -m pytest -q -p no:cacheprovider --basetemp=%TEMP%/cgmlst_gate_c2_full --tb=short`
    result: PASS, 142 passed in 3.54s.
  - command: `uv run --frozen ruff check cgmlst tests`
    result: PASS, All checks passed.
  - command: `uv run --frozen basedpyright cgmlst`
    result: PASS, 0 errors, 0 warnings, 0 notes.
  - command: `python -m py_compile cgmlst_run.py cgmlst/engines/multi_allele.py cgmlst/engines/lexicmap.py`
    result: PASS.
  - command: adversarial direct bridge invocation with non-empty malformed identity/hash/CIGAR and contradictory QC.
    result: FAIL criterion; returned `acceptance=accepted`, `failure_reason=none`.
  - command: production-like bridge invocation with the same schema/batch shape created by `run_pipeline_batch`, no explicit/evidence input SHA.
    result: FAIL outcome; returned `acceptance=rejected`, empty `input_sha256`, `failure_reason=invalid_coordinates`.
  - command: `Get-FileHash -Algorithm SHA256 .omo/evidence/task-C2-manual-pass2-candidates.369647196e336658.tsv.gz` plus gzip TSV parse.
    result: artifact hash matches `369647196e336658c6484fa637fe46143b433eb272984d031580bfded12ef6ab`; two hand-constructed accepted rows parse.

exactEvidenceGaps:
  - No Git repository exists, as the continuation plan states; therefore no branch diff, merge-base changed-file proof, or before/after Git history can be reproduced.
  - `omo ulw-loop status --json` reports `ULW_LOOP_PLAN_MISSING`; this report uses the required fallback `.omo/evidence/<goal>-gate-review.md` path.
  - No notepad path was provided in the done claim or evidence set.
  - No production-stage artifact shows an accepted pass2/pass3 CandidateCall generated from real staged-genome identity and original-contig mapping.
  - No stage-level test drives the actual final exhaustive LexicMap chunk containing allele 749 through parsing and ledger emission.
  - No stage-level test proves duplicate independent exact hits survive without forced acceptance.
  - No parameterized fail-closed test covers malformed/missing schema fingerprint, input SHA, run/batch IDs, contig, coordinates, strand, CIGAR, score, sequence SHA, and contradictory QC.

required_fixes:
  - Make pass2/pass3 pure lossless producers: remove canonical/global lookup, pair-level scientific resolution, and novel registration from the stages; preserve all raw candidates for the downstream resolver.
  - Use staged-genome identity to supply the real input SHA and map pseudogenome intervals to original contig/coordinates before acceptance; pass the real schema fingerprint rather than a time-based run ID.
  - Parse and validate all accepted-evidence fields, including digest format/content, batch identity, strand/CIGAR/score, and internally consistent QC; reject malformed or contradictory evidence.
  - Add real stage tests that execute final-chunk allele 749, duplicate independent hits, and each missing/malformed evidence class without replacing acceptance or fabricating post-plan evidence.
  - Replace tautological and implementation-mirroring assertions with observable ledger/resolver assertions produced by the real stage path.
  - Re-run manual QA through `stage_pass2`/`stage_pass3`, not directly through `candidate_call_from_subseq_evidence`, and update the code-review artifact with explicit excessive/useless, deletion-only, tautological, implementation-mirroring, and unnecessary-extraction coverage.

confidence: high
