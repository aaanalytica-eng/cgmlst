# ultimate-cgmlst-continuation-agent-spec - Work Plan

## TL;DR (For humans)

**What you'll get:** Завершённый переход от смешанного legacy/typed конвейера к единому воспроизводимому cgMLST-процессу: все поисковые движки сохраняют кандидатов, один resolver принимает научное решение, новые аллели объединяются детерминированно, а результаты восстанавливаются из транзакционного состояния.

**Why this approach:** Сначала закрываются незавершённые границы поиска и устраняются опасные заглушки, затем стабилизируются resolver и хранилище аллелей, и только после этого меняются orchestration, экспорт, архивы и Colab. Такой порядок не позволяет временной логике стать источником ложных allele ID.

**What it will NOT do:** Не будет подменять научную корректность зелёными smoke-тестами, генерировать вымышленные allele ID, принимать хиты без реального QC или переписывать пользовательские данные и canonical schema. Minimap2 и MMseqs2 в этот объём не входят.

**Effort:** XL
**Risk:** High - меняются научный decision path, persistent state, форматы результатов и архивов при сохранении обратной совместимости.
**Decisions to sanity-check:** Исходный план остаётся нормативным; это ТЗ задаёт порядок продолжения. Legacy CLI и первые 21 столбец результатов сохраняются. Новые production-модули типизированы и тестируются отдельно от переходных адаптеров.

Your next move: передать этот файл агенту-исполнителю вместе с исходным планом и потребовать начать с C1, не перескакивая через блокирующие критерии. Full execution detail follows below.

---

> TL;DR (machine): XL/high-risk continuation from original Todos 10-20; remove unsafe placeholders, finish lossless engines and centralized resolution, then transactional pipeline/export/validation/archive/Colab/E2E/benchmark with artifact-backed gates.

## Scope
### Must have
- Нормативный источник требований: `.omo/plans/ultimate-cgmlst-reliability.md`. Настоящее ТЗ уточняет порядок продолжения и не ослабляет исходные критерии.
- Текущая формальная точка: исходные Todos 1-9 закрыты; 10-13 открыты; 14-20 и F1-F4 не выполнены.
- Сначала провести recovery-аудит и зафиксировать baseline текущего поведения. Не доверять ledger без чтения call sites и воспроизведения команд.
- Сохранить `cgmlst_run.py` как публичный CLI. Legacy-ветви разрешены только как compatibility adapters и не могут принимать независимые решения после общего resolver.
- Все LexicMap pass1/pass2/pass3 и BLASTN хиты нормализуются в `CandidateCall` до QC, allele lookup, paralog filtering и записи результатов.
- Все кандидаты, включая проигравшие, rejected, overlapping и paralog alternatives, сохраняются в immutable candidate ledger до state integration. Один `FinalCall` создаётся для каждого `(schema, genome, locus)`.
- Каждый accepted/known/registered вызов содержит реальные contig coordinates, strand, sequence hashes, CIGAR/score и полный QC. Пустые координаты и synthetic `PASS/SKIP` запрещены.
- Finder threshold и acceptance threshold разделены: поиск может начинаться с 70%, final acceptance использует минимум 90% identity, 100% reconstructed reference coverage, ref length +/-9 bp, ATGC-only и frame/codon policy исходного плана.
- Точное определение allele ID выполняется сравнением нормализованной последовательности с canonical/overlay stores в обеих ориентациях. Никаких ID только из префикса хеша.
- Novel identity: полный lowercase SHA-256 последовательности; MD5 только для совместимости. Global ID зависит от `(locus, sequence_sha256)` и canonical maximum, не от порядка архивов.
- SQLite state является resume truth. Results/untyped/matrix являются атомарными экспортами и не определяют уже завершённые геномы v2 pipeline.
- Preserve first 21 legacy result columns, v1 readers and existing public CLI while implementing exact v2 contracts from the original plan.
- Поддержать Windows/WSL/Linux/Colab и CPU-only workflow.
- Каждый пункт выполняется TDD: passing characterization, failing new assertion, минимальная реализация, focused/full/static/manual QA.
- Каждый закрытый пункт получает evidence, независимый `confirmed` verdict и `task-completed`; только затем меняются оба plan checkbox.

### Must NOT have (guardrails, anti-slop, scope boundaries)
- Не закрывать Todo по наличию файла, импорта, лога, smoke-call или общего зелёного pytest.
- Не оставлять `placeholder`, fabricated ID, ignored resolver output, fake acceptance или `QcResult.empty()` у кандидата, способного попасть в профиль.
- Не использовать текущий `global_<locus>_<hash-prefix>` lookup в production; до реальной реализации он обязан fail closed.
- Не позволять pass2/pass3/BLASTN напрямую выбирать allele и изменять results после подключения resolver.
- Не сохранять только первый/лучший finder hit до physical clustering. Candidate multiplicity обязательна.
- Не очищать coordinates/strand/hashes/alignment evidence и не создавать synthetic `PASS`, `SKIP:pass2`, `SKIP:pass3`.
- Не считать finder hit scientifically accepted до общего reconstruction/QC.
- Не добавлять Minimap2/MMseqs2, GPU, server DB или network dependency во время typing.
- Не менять canonical cgmlst.org data и не присваивать global novel IDs во время отдельных запусков.
- Не объединять разные schema fingerprints и не пропускать archive hash/conflict failures.
- Не использовать TSV, file size или log text как resume truth.
- Не переписывать весь `cgmlst_run.py` одним изменением.
- Не инициализировать Git и не обещать commits: текущая папка не является repository.
- Не изменять пользовательские genomes, archives, Drive outputs или unrelated files.
- Не ослаблять тесты и не проверять только количество результатов, когда требуется content equality.

## Verification strategy
> Zero human intervention - all verification is agent-executed. Final user approval is a handoff decision, not a QA step.
- Test decision: strict TDD with `pytest`.
- Fast regression Windows: `$env:PYTHONPATH='.'; python -m pytest -q -m "not e2e and not benchmark"`; WSL/Linux: `PYTHONPATH=. python -m pytest -q -m 'not e2e and not benchmark'`.
- Static: `uv run --frozen ruff check cgmlst` and `uv run --frozen basedpyright cgmlst`.
- Legacy compile after each touch: `python -m py_compile cgmlst_run.py blastn_fallback.py` plus touched root scripts.
- C1 must ensure new v2 tests are not hidden by current `tests/**/*.py = ["ALL"]`; changed tests receive explicit lint/reviewer inspection.
- Contract gate validates exact versions, headers, candidate ID derivation, fingerprint and manifest/member hashes.
- Real-tool gate runs actual LexicMap, BLASTN and Parasail in WSL/Linux. Under explicit `--run-tools`, a missing required binary is failure; otherwise skip names the exact missing binary/path.
- Crash gate terminates at each explicit transaction boundary and compares resumed vs uninterrupted normalized content.
- Scientific gate covers exact/reverse/novel/length/ambiguity/frame/edge/spacer/overlap/paralog/no-hit/low-identity cases.
- Determinism gate varies candidate order, worker count, chunk order, batch size and archive order.
- Archive determinism means canonical extracted results/matrix/normalized manifests and global mappings are equal; raw ZIP bytes need not match timestamp/compression metadata.
- Resource gate records wall time, peak RSS, disk, candidate counts and tool versions after correctness passes.
- Evidence: `.omo/evidence/task-CXX-ultimate-cgmlst-continuation-agent-spec.txt` with commands, exit codes, output, hashes, failing-first proof, manual QA artifact and cleanup.
- Executor DoneClaim requires independent `confirmed`; errored/inconclusive reviewer blocks completion.

## Execution strategy
### Parallel execution waves
- This continuation preserves scientific dependencies rather than forcing the generic 5-8 target.
- Recovery R: C1 only.
- Scientific S1: C2 and C3 may develop disjoint adapters, but C3 closure waits for C2 contract; C4 follows both.
- Scientific S2: C5 follows stable resolver API.
- Pipeline P: C6-C9 in dependency order; design may overlap, integration is serialized.
- Interoperability I: C10 after stable state/export/archive contracts.
- Proof V: C11 real-tool/crash E2E, then C12 benchmark.
- Final F: F1-F4 in parallel; all agent QA lanes approve before user handoff.

### Dependency matrix
| Todo | Depends on | Blocks | Can parallelize with |
| --- | --- | --- | --- |
| C1 | original Todos 1-9 | C2-C12 | - |
| C2 | C1 | C3,C4,C6,C10 | C3 adapter-only |
| C3 | C1,C2 contract | C4,C6,C7,C10 | C2 before integration |
| C4 | C2,C3 | C5-C10 | - |
| C5 | C4 API stable | C6,C8-C10 | - |
| C6 | original Todo8,C3-C5 | C7-C10 | - |
| C7 | C6 | C8-C12 | C8 design-only |
| C8 | C4,C6,C7 | C9-C12 | - |
| C9 | C5-C8 | C10-C12 | - |
| C10 | C2-C9 | C11,C12 | - |
| C11 | C6-C10 | C12,F1-F4 | - |
| C12 | C11 | F1-F4 | - |

## Todos
> Implementation + Test = ONE todo. Never separate.


- [x] C1. Reconcile current state and lock a trustworthy recovery baseline
  What to do / Must NOT do: Read the original plan, Boulder, full ledger and task 10-12 evidence. Inventory current code without Git assumptions. Create a machine-readable continuation status showing each original Todo as complete/partial/skeleton/not-started. Add characterization tests proving that the public CLI still uses legacy pass2/pass3/BLASTN decisions and that the new resolver result is currently ignored. Add a regression guard preventing the placeholder allele store from production use. Split the mixed resolver test into focused ranking, clustering, status and integration tests. Narrow test lint configuration so new v2 tests are not hidden by `tests/**/*.py = ["ALL"]`. Do not change scientific behavior yet.
  Parallelization: Recovery R | Blocked by: none | Blocks: C2-C12.
  References: `.omo/plans/ultimate-cgmlst-reliability.md:113-278`; `.omo/start-work/ledger.jsonl`; task 10-12 evidence; `cgmlst_run.py:1280-1395,1724-1835,2330-2429`; `cgmlst/resolver.py`; `cgmlst/alleles.py`; `tests/test_paralog_dedup.py`; `pyproject.toml:42-87`.
  Acceptance criteria: status matches plan and call sites; no fabricated global ID can reach a FinalCall; new tests are linted; full non-E2E suite remains green; original checkboxes remain unchanged.
  QA scenarios: happy - focused characterization proves resolver output is ignored by current BLASTN stage; failure - monkeypatch placeholder lookup and prove production guard fails closed. Evidence `.omo/evidence/task-C1-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | recovery baseline; workspace has no Git.

- [ ] C2. Finish original Todo 10: make pass2/pass3 exhaustive lossless candidate producers
  What to do / Must NOT do: Keep deterministic farthest-first representatives and exhaustive chunking already present, but move runtime planning/search/parsing into the LexicMap engine layer. Remove pair dictionaries that overwrite hits. Every representative/exhaustive hit becomes a CandidateCall with real contig mapping, sequence, hashes, alignment and QC evidence. Combine all chunks before resolution. Persist all candidates to an immutable per-batch ledger even before Todo14 state orchestration. Replace direct pass2/pass3 result mutation with candidate emission behind compatibility adapters. No synthetic rows, coordinate clearing or direct allele decision.
  Parallelization: Scientific S1 | Blocked by: C1 | Blocks: C3,C4,C6,C10 | Can parallelize with: C3 adapter internals only.
  References: original Todo10; `cgmlst/engines/multi_allele.py`; `cgmlst/engines/lexicmap.py`; contig/alignment/QC modules; `cgmlst_run.py:649-1835`; multi-allele, ambiguity and untyped tests.
  Acceptance criteria: 750-allele locus searches and calls allele 749; deterministic representatives/chunks; two exact copies remain two candidates and later yield PARALOG; accepted rescue has real coordinates, strand, CIGAR, score, SHA-256 and QC; no direct results mutation or synthetic PASS/SKIP remains.
  QA scenarios: happy - rare allele only in final exhaustive chunk resolves correctly; failure - exact copies on two contigs persist as two ledger rows and no allele ID. Use focused unit plus fake-LexicMap CLI surface. Evidence `.omo/evidence/task-C2-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo10.

- [ ] C3. Finish original Todo 11: make BLASTN a complete common-contract producer
  What to do / Must NOT do: Refactor execution/parsing into `cgmlst/engines/blastn.py` while retaining root re-exports and `-subject`. Preserve exact SeqSphere search parameters. Emit every relevant region, map to real contig, reconstruct sequence, run common boundary/QC and record command/version. Finder producer must not predeclare scientific acceptance. Remove first-three/first-usable decision and direct results update after resolver integration.
  Parallelization: Scientific S1 | Blocked by: C1 and C2 candidate contract | Blocks: C4,C6,C7,C10.
  References: original Todo11; `blastn_fallback.py`; `blastn_pairs.py`; `cgmlst/engines/blastn.py`; `cgmlst_run.py:2306-2429`; BLASTN/contig/alignment/QC tests.
  Acceptance criteria: command uses word-size 11, reward 1, penalty -1, gap-open 5, gap-extension 2 and `-subject`; plus/minus coordinates reconstruct correctly; all top regions reach ledger; two passing regions yield PARALOG; stage neither chooses first hit nor mutates results; missing BLAST follows preflight policy.
  QA scenarios: happy - real BLASTN uniquely rescues one locus with literal coordinate validation; failure - two separate exact regions create PARALOG and empty allele ID. Evidence `.omo/evidence/task-C3-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo11.

- [ ] C4. Finish original Todo 12: centralize deterministic resolution and exact calling
  What to do / Must NOT do: Replace partial resolver with one pure typed decision function grouped by `(schema_fingerprint,input_sha256,locus)`. Apply QC once, cluster accepted candidates transitively by same-contig IoU >=0.5, preserve rejected/losing alternatives, rank only within one cluster, and turn multiple accepted clusters into one PARALOG. Perform exact canonical/registered lookup in both orientations. Distinguish known, registered, novel, missing, invalid, low_identity, ambiguous and paralog. Never infer exactness from Acceptance or decision_reason; never fabricate ID.
  Parallelization: Scientific S1/S2 | Blocked by: C2,C3 | Blocks: C5-C10.
  References: original Todo12 and ranking scope; `cgmlst/models.py`; `cgmlst/resolver.py`; state/contracts; paralog and strict-matrix tests.
  Acceptance criteria: complete serialized FinalCall equality over all candidate permutations and worker/chunk orders; one cluster -> one call; two clusters -> one PARALOG with alternatives; rejected candidates get no ID; no eligible candidate still yields explicit status; reverse complement lookup matches same allele; exact ranking order is enforced.
  QA scenarios: happy - overlapping pass1/multi/BLAST evidence resolves once; failure - two exact copies remain PARALOG even if one has higher score. Property test compares complete values, not counts. Evidence `.omo/evidence/task-C4-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo12.

- [x] C5. Finish original Todo 13: implement portable deterministic novel allele storage
  <!-- Closed (evidence-backed): ledger event `C5-closed` ("C5 fully closed with collision test. All ACs covered"); code `cgmlst/alleles.py`; tests `tests/test_novel_fasta_overlay.py`, `tests/test_merge_novel_overlays.py`, `tests/test_results_remap_conflicts.py`, `tests/test_alleles_guard_v2.py`. See `.omo/evidence/plan-optimization-state-assessment-2026-07-12.txt`. -->
  ORIGINAL (unchecked) DEFINITION BELOW — kept for requirement traceability:
  What to do / Must NOT do: Replace `cgmlst/alleles.py` skeleton with canonical/overlay lookup and locked portable registration. Full SHA-256 is identity; MD5 remains compatibility. FASTA/registry are truth; optional one `novel_index.sqlite3`. Read legacy overlay FASTA/per-locus LMDB without writing new per-locus LMDB. Implement deterministic post-merge numbering and conflict handling. Remove/fail closed placeholder IDs before wiring.
  Parallelization: Scientific S2 | Blocked by: C4 stable API | Blocks: C6,C8-C10.
  References: original Todo13; `cgmlst/alleles.py`; novel registration section of `cgmlst_run.py`; overlay/remap/merge modules; novel/conflict tests.
  Acceptance criteria: exact canonical/overlay lookup both orientations; identical sequence across four archives gets identical global ID under every order; local-ID collision becomes excluded conflict; old no-MD5 rows resolve via FASTA; no new `data.mdb`; fixture disk budget below `max(10 MB,10*raw FASTA)`.
  QA scenarios: happy - merge four runs with shared/distinct novel sequences over archive permutations; failure - conflicting local ID produces report and empty matrix cell. Evidence `.omo/evidence/task-C5-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo13.

- [ ] C6. Finish original Todo 14: build transactional pipeline and compatibility CLI facade
  What to do / Must NOT do: Create `cgmlst/pipeline.py` as sole orchestrator for discovery, preflight, staging, search, reconstruction/QC, resolution, novel registration, validation, transaction commit, checkpoint and export. Make `cgmlst_run.py` parse/translate/delegate. Resume only committed SQLite checkpoints. Watchdog stops only between safe units. Preserve stage-specific legacy invocations through adapters, without duplicate scientific decisions.
  Parallelization: Pipeline P | Blocked by: original Todo8,C3-C5 | Blocks: C7-C10.
  References: original Todo14; state modules; `cgmlst_run.py:4579-5362`; runtime/resume/timeout tests.
  Acceptance criteria: effective standard/high/ultimate config tested; semantic mismatch rejects resume; interruption loses only in-progress batch; committed batch never reprocesses; no TSV/log/size resume inference; no engine override after resolver.
  QA scenarios: happy - interrupt after one committed and one in-progress batch, resume and compare state/calls; failure - change semantic parameter and verify actionable rejection with no mutation. Evidence `.omo/evidence/task-C6-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo14.


- [ ] C7. Finish original Todo 15: export canonical results, matrix, audits and manifest from state
  What to do / Must NOT do: Create `cgmlst/export.py`; atomically rebuild results, untyped and matrix from committed state. Preserve first 21 columns and append exact provenance. Include every committed genome/schema locus. Export candidate audit/FASTA from immutable ledgers. Manifest v2 is cumulative/truthful. Use temp + fsync/replace, never partial gzip append as commit.
  Parallelization: Pipeline P | Blocked by: C6 | Blocks: C8-C12 | Can parallelize with: C8 design only.
  References: original Todo15; candidate/result contracts; candidate audit/FASTA writers; result/matrix/manifest sections of `cgmlst_run.py`; strict matrix tests.
  Acceptance criteria: at most one final row per genome/locus; explicit non-typed statuses retained; matrix has every genome and only typed IDs; no accepted row lacks evidence; manifest counts/hashes match state/exports; repeat export content-identical after timestamp normalization; crash leaves old files intact.
  QA scenarios: happy - export same checkpoint twice and compare parsed content/hashes; failure - inject failure before replace and verify old canonical files remain. Evidence `.omo/evidence/task-C7-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo15.

- [ ] C8. Finish original Todo 16: strict final validation and dependency/error policy
  What to do / Must NOT do: Create `cgmlst/validation.py`; unify selective/final validation. Validate literal sequence against coordinates/strand/hashes and assigned allele; exact first, Parasail only on mismatch. Implement off/sample/all, deterministic sample, ultimate dependency policy and exit codes. Validation failure blocks publication.
  Parallelization: Pipeline P | Blocked by: C4,C6,C7 | Blocks: C9-C12.
  References: original Todo16; `validate_locus_mapping.py`; validation sections of `cgmlst_run.py`; `tool_resolver.py`; validation tests.
  Acceptance criteria: every pass1/pass2/pass3/BLASTN/novel typed call validates; mismatch exits 2 and preserves previous export; missing required ultimate tool exits 3 before processing; schema mismatch 4; archive conflict 5; sample deterministic; manifest truthfully records optional/incomplete modes.
  QA scenarios: happy - validate all synthetic calls at 100%; failure - alter coordinate and allele sequence, verify report plus blocked publish. Evidence `.omo/evidence/task-C8-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo16.

- [ ] C9. Finish original Todo 17: version archives and preserve deterministic merge
  What to do / Must NOT do: Implement v2 archive manifest, member hashes and completion status while retaining v1 discovery/migration. Reject mixed schemas, incomplete/corrupt archives. Resolve legacy novel IDs through each overlay. Build merged results/matrix via the same exporter. Preserve conflicts and deterministic numbering.
  Parallelization: Pipeline/Interoperability | Blocked by: C5-C8 | Blocks: C10-C12.
  References: original Todo17; archive/merge/remap modules; `colab_job_archive.py`; archive fixtures/tests.
  Acceptance criteria: v1-only, v2-only and mixed same-schema merges pass; every archive order yields identical canonical extracted results/matrix/normalized manifest/global IDs; raw ZIP bytes need not match metadata; fingerprint mismatch/corrupt member/incomplete archive fails 5; unresolved legacy ID becomes conflict and never enters matrix.
  QA scenarios: happy - merge one v1 and three v2 archives in multiple orders; failure - corrupt member and mix Ecoli/Saureus, both rejected before replace. Evidence `.omo/evidence/task-C9-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo17.

- [ ] C10. Finish original Todo 18: wire Colab CLI, notebook, watcher and documentation
  What to do / Must NOT do: Use one config source for schema, thresholds, validation, download chunks, batch/checkpoint/watch intervals. Upload only required scripts/binaries/input. Keep heavy indexes local; Drive gets committed checkpoints, merge-critical outputs, logs and validated archives. Notebook and CLI execute equivalent commands. Watcher snapshots only stable committed files and verifies hashes. Remove misleading descriptions.
  Parallelization: Interoperability I | Blocked by: C2-C9 | Blocks: C11,C12.
  References: original Todo18; Colab CLI/config/runtime/archive modules; `cgmlst.ipynb`; workflow/readme files.
  Acceptance criteria: notebook JSON/Python valid; standard/high/ultimate dry-run config equals notebook; disconnect restores newest committed checkpoint; Drive/download failure preserves prior state; watcher refuses changing files and validates hashes; no schema/temp index hourly upload.
  QA scenarios: happy - CPU-only dry-run plus small local-equivalent job; failure - simulate Drive copy interruption and verify prior checkpoint/archive. Evidence `.omo/evidence/task-C10-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo18.

- [ ] C11. Finish original Todo 19: real-tool E2E and crash-recovery matrix
  What to do / Must NOT do: Add marked E2E invoking actual LexicMap, BLASTN and Parasail through public CLI, state, export, archive and merge. Discover binaries through project resolver and record absolute path/version. Add crash injection only at named transaction boundaries. Mocks cannot satisfy primary E2E. Under `--run-tools`, missing required tool is failure; optional runs may skip with exact reason.
  Parallelization: Proof V | Blocked by: C6-C10 | Blocks: C12,F1-F4.
  References: original Todo19; tool resolver/binaries; synthetic fixtures; all new pipeline/export/archive modules.
  Acceptance criteria: uninterrupted and every resumed run produce equivalent state, FinalCalls, normalized exports and merged archive; real subprocess/tool versions observed; injections after ledger write, before commit, after commit, during checkpoint copy, after results export and before matrix export all tested.
  QA scenarios: happy - full synthetic CLI run with actual tools through merged matrix; failure - terminate/resume at each boundary and compare complete output, not only counts. Evidence `.omo/evidence/task-C11-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo19.

- [ ] C12. Finish original Todo 20: scientific concordance and performance gates
  What to do / Must NOT do: Implement benchmark runner/schemas. Compare new vs legacy and optional external SeqSphere truth; classify every deviation. Record stage runtime, peak RSS, disk, candidate counts and versions. Optimize only measured hot paths after accuracy. Never fabricate external concordance.
  Parallelization: Proof V | Blocked by: C11 | Blocks: F1-F4.
  References: original Todo20; implementation spec/deep research report; local merged outputs; benchmark fixture/accession contract.
  Acceptance criteria: synthetic expected accuracy 100%; every legacy difference categorized; absent external truth reports `reference_unavailable`; standard path <=20% fixed-fixture regression, peak RSS <=2 GB, search TSV read once, novel index within disk budget; outputs have stable schemas/hashes.
  QA scenarios: happy - pinned synthetic/one-genome benchmark emits calls, summary and deviations; failure - remove external truth and verify no false concordance claim. Evidence `.omo/evidence/task-C12-ultimate-cgmlst-continuation-agent-spec.txt`.
  Commit: N | corresponds to original Todo20.

## Final verification wave
> Runs in parallel after ALL todos. ALL agent QA lanes must APPROVE. The user approval after that is only acceptance of the handoff.
- [ ] F1. Plan compliance audit: map every Must have/Must NOT from both plans to code, tests and evidence; verify original Todos 10-20 were marked only after confirmed evidence.
- [ ] F2. Code quality review: inspect typed boundaries, scientific ownership, errors, path/archive safety and tests. Confirm no fabricated ID, swallowed error, ignored resolver output, hidden new tests or new oversized production module.
- [ ] F3. Real agent-driven manual QA: execute actual local CLI with tools; interrupt/resume; validate; create v2 archive; merge v1 fixture; inspect results, matrix, conflicts, manifest and hashes.
- [ ] F4. Scope fidelity: prove canonical schema unchanged; no minimap2/MMseqs2/GPU/server DB/network-at-typing; no mixed-schema merge; no TSV/log/size resume; no unrelated rewrite.

## Commit strategy
- Current workspace has no `.git`; do not initialize one and do not claim commits.
- For every Todo record changed-file inventory, relevant before/after SHA-256, exact commands and evidence.
- If the user later creates a repository, convert each confirmed Todo into one atomic commit matching the original plan. Never combine unverified neighboring Todos.
- Preserve unrelated files and user outputs. No reset/checkout/revert.

## Success criteria
- Original Todos 10-20 and F1-F4 are checked with task-completed events and independent confirmed verdicts.
- No placeholder, fabricated allele ID, ignored resolver output or direct engine result mutation remains on v2 production path.
- Every genome/locus has exactly one explicit FinalCall; every typed call traces to candidate, coordinates, sequence, CIGAR, QC and lookup evidence.
- Candidate/archive/worker/batch/chunk order does not alter scientific output.
- Interrupted runs resume only valid committed checkpoints and match uninterrupted exports.
- V1 remains readable; v2 archives validate hashes/fingerprints and merge deterministically.
- Notebook, Colab CLI and local CLI share one truthful CPU-only configuration contract.
- Fast, static, contract, real-tool, crash, scientific and benchmark gates pass; no required gate is skipped because a reviewer/tool is unavailable.
- Final handoff lists exact commands, artifacts, residual risks and unavailable external truth without claiming SeqSphere equivalence.



