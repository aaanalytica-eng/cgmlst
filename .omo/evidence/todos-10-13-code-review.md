# Аудит качества: Todos 10-13

Дата: 2026-07-10  
Workspace: `C:\Users\dmist\cgmlst_chatgpt`  
Цель: read-only технический аудит прогресса Todos 10-13 по текущему коду.  

## Skill Perspective Check

Выполнено: загружены и применены `omo:programming`, `references/python/README.md`, `references/code-smells.md`, `omo:remove-ai-slops`.

Нарушения перспектив:
- `remove-ai-slops`: есть smoke/placeholder tests, которые закрепляют временные заглушки (`tests/test_blastn_fallback.py:85`, `tests/test_blastn_fallback.py:124`, `tests/test_paralog_dedup.py:152-298`), и production placeholders с фиктивными return values (`cgmlst/alleles.py:36-48`).
- `programming`: `tests/test_paralog_dedup.py:152-298` является mega-test с множеством When/Then и private implementation imports; это даёт ложную уверенность и хрупко зеркалит реализацию. Новые production файлы по pure LOC не превышают 250; `tests/test_paralog_dedup.py` = 224 pure LOC, уже warning band.

## Проверки

- `git status --short` в `C:\Users\dmist\cgmlst_chatgpt` -> `fatal: not a git repository`; full diff недоступен.
- `PYTHONPATH=.; PYTHONDONTWRITEBYTECODE=1; python -m pytest -q -p no:cacheprovider tests/test_multi_allele_search_plan.py tests/test_multi_allele_reference_representatives.py tests/test_subseq_rescue_ambiguity.py tests/test_blastn_fallback.py tests/test_paralog_dedup.py` -> `13 passed in 1.02s`.
- `uv run --frozen ruff check --no-cache cgmlst/engines/multi_allele.py cgmlst/engines/blastn.py cgmlst/resolver.py cgmlst/alleles.py tests/test_multi_allele_search_plan.py tests/test_multi_allele_reference_representatives.py tests/test_subseq_rescue_ambiguity.py tests/test_blastn_fallback.py tests/test_paralog_dedup.py` -> `All checks passed!`.
- `uv run --frozen basedpyright cgmlst` -> `0 errors, 0 warnings, 0 notes`.
- `PYTHONPATH=.; PYTHONDONTWRITEBYTECODE=1; python -m pytest -q -p no:cacheprovider` -> `101 passed in 2.29s`.
- `PYTHONPATH=.; PYTHONDONTWRITEBYTECODE=1; python -c "... get_global_allele_id ... NovelAlleleStore.register ..."` -> `global_LOCX_abcdef12` and `placeholder_local_id`.

## Findings By Severity

### CRITICAL

1. Todo 13 returns fabricated allele IDs, and Todo 12 consumes them as real exact calls.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst\alleles.py:36-40` returns `"placeholder_local_id"` without writing FASTA/index. `C:\Users\dmist\cgmlst_chatgpt\cgmlst\alleles.py:45-48` returns `global_<locus>_<sha>` for any input without lookup. `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:71-74` marks any QC-passing accepted candidate as `FinalStatus.KNOWN` and uses that fake lookup. This can produce fictitious known allele IDs as soon as resolver output is consumed.

### HIGH

1. Todo 11/12 production integration is smoke-only: resolver output is discarded.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:2342-2346` prepares BLASTN `CandidateCall`s and calls `_resolve_candidates(...)`, but assigns the result to `_`. The legacy path then continues through `_type_one_hit`, `updates`, and direct TSV rewrite at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:2363-2429`. This is explicitly not production integration.

2. Todo 10 still writes pass2/pass3 decisions directly to legacy `results.tsv` instead of resolver/state.  
   Pass2 appends `known`/`registered` rows directly at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1327-1385`. Pass3 mutates existing rows directly at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1766-1822`. Both bypass `cgmlst.resolver.resolve_candidates`.

3. Todo 10 still has synthetic fallback PASS/coordinate-clearing paths.  
   Pass2 fallback writes manufactured QC `PASS` at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1342-1350` and `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1375-1384`. Pass3 fallback clears length/strand/coords and writes `PASS`/`SKIP:pass3` at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1781-1794` and `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1810-1822`. This violates the Todo 10 guardrail “never write synthetic PASS/SKIP rows or clear coordinates”.

4. BLASTN adapter emits placeholder accepted candidates, not QC-normalized candidates.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\blastn.py:84-92` uses `QcResult.empty()` and still sets `Acceptance.ACCEPTED`. `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\blastn.py:107-108` leaves sequence MD5/SHA empty. `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\blastn.py:159-167` itself documents missing contig/QC/command-version/full resolver work.

5. Resolver is incomplete for Todo 12 acceptance.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:36-56` treats any `Acceptance.ACCEPTED` as “exact/known” for ranking, without exact sequence or orientation lookup. `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:131-155` emits no `FinalCall` for groups where all candidates fail QC, so it does not provide explicit invalid/missing final status. Registered vs canonical known is not distinguished.

### MEDIUM

1. Todo 10 has a real planner, but not a full LexicMap adapter migration.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\multi_allele.py:43-76` plans representative and exhaustive rounds, and `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1191-1211` / `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1648-1668` use that plan to write FASTA rounds. But search execution, subseq extraction, lookup, registration, and write-back remain in `cgmlst_run.py`, not `cgmlst/engines/lexicmap.py`.

2. Candidate multiplicity is preserved only inside helper evidence, then collapsed for legacy output.  
   `_resolve_subseq_hits` records multiple evidence rows at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:716-738` and `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:755-777`, and creates typed candidates at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:636-639`. But stage write-back consumes `_single_subseq_evidence_by_pair` at `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1310` and `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1753-1755`, so losing candidates are not emitted to the planned ledger/resolver.

3. Test coverage is mostly helper-level, not production workflow-level.  
   `tests/test_multi_allele_search_plan.py:21-45` proves allele 749 is included in planned chunks. `tests/test_subseq_rescue_ambiguity.py:32-78` proves multi-hit helper behavior. There is no focused stage-level test proving pass2/pass3 produce resolver candidates without direct TSV acceptance, nor a real-tool BLASTN/lexicmap E2E for Todos 10-12.

4. `tests/test_paralog_dedup.py:152-298` is one large implementation-mirroring test.  
   It imports private `_cluster_candidates_by_iou`, `_is_qc_eligible`, `_rank_candidates` at `tests/test_paralog_dedup.py:91`, asserts internal filter/rank behavior, and uses synthetic mocks with hard-coded placeholder values. This is brittle and does not prove exact lookup, state/export integration, or worker-count independence.

### LOW

1. `cgmlst_run.py` imports resolver with a TODO comment that is still true.  
   `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:99` says resolver should be wired after engines produce full candidate lists. Current code has not reached that state.

2. Full diff could not be audited because this folder is not a git repository.  
   This limits changed-vs-baseline review; the report is based on current files, plan/evidence, grep/codegraph, and executed tests.

## Todo Completion Assessment

### Todo 10: WATCH / not complete

Genuinely implemented:
- Deterministic multi-allele planner with representatives plus exhaustive chunks: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\multi_allele.py:43-76`.
- Farthest-first k-mer representative selection by valid ref-relative length: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\multi_allele.py:130-189`.
- Chunking sorted by locus and allele index: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\multi_allele.py:201-218`.
- pass2/pass3 call the planner and run multiple LexicMap rounds: `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1191-1249`, `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:1648-1695`.
- `_resolve_subseq_hits` now emits `typed_candidates`: `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:636-639`.

Skeleton/no-op/incomplete:
- Not moved to the LexicMap adapter; orchestration remains in `cgmlst_run.py`.
- Direct results write-back remains.
- Synthetic PASS/coordinate-clearing fallback remains.
- No state/ledger resolver integration; typed candidates are not consumed by production resolver.

Blockers:
- Remove legacy direct acceptance/write-back for pass2/pass3 or route through resolver/state.
- Eliminate synthetic PASS/coordinate-clearing branches.
- Add stage/integration tests for pass2/pass3, not just planner/helper tests.

### Todo 11: BLOCK / not complete

Genuinely implemented:
- BLASTN command defaults match SeqSphere-like requested params in CLI: `C:\Users\dmist\cgmlst_chatgpt\cgmlst_run.py:5349-5368`.
- `_blastn_command` passes word/reward/penalty/gap args: `C:\Users\dmist\cgmlst_chatgpt\blastn_fallback.py:201-220`.
- Minus strand normalization: `C:\Users\dmist\cgmlst_chatgpt\blastn_fallback.py:178-197`.
- Adapter emits all parsed hits as `CandidateCall`: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\engines\blastn.py:123-156`.

Skeleton/no-op/incomplete:
- Adapter uses empty QC/sequence hashes and placeholder accepted status.
- Stage still selects and writes legacy updates itself; resolver result is ignored.
- Command/version is not recorded.
- Common contig mapping and boundary/QC feed are not implemented.

Blockers:
- BLASTN adapter must stop fabricating accepted candidates before QC.
- Stage must not update `results.tsv` directly after adapter conversion.
- Persist/log exact command and BLASTN version.
- Add stage-level tests proving all top regions reach resolver and BLAST adapter never updates results.

### Todo 12: BLOCK / not complete

Genuinely implemented:
- `resolve_candidates` groups by `(genome,locus)`: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:124-155`.
- Same-contig transitive IoU clustering exists: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:173-233`.
- Basic ranking and paralog final creation exist: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:36-63`, `C:\Users\dmist\cgmlst_chatgpt\cgmlst\resolver.py:137-148`.

Skeleton/no-op/incomplete:
- Exact canonical/overlay lookup is fake via Todo 13 placeholder.
- No registered-vs-known distinction.
- No explicit final rows for no eligible/rejected groups.
- Production paths do not consume resolver output except discarded BLASTN smoke.

Blockers:
- Implement real exact sequence lookup both orientations before returning allele IDs.
- Resolver must emit correct final status for rejected/no-hit/no-eligible groups.
- Wire all engines through resolver for real decisions; remove engine-specific overrides.
- Replace implementation-mirroring private tests with behavior/property tests.

### Todo 13: BLOCK / skeleton/no-op

Genuinely implemented:
- File exists and exports `NovelAlleleStore`, `get_global_allele_id`: `C:\Users\dmist\cgmlst_chatgpt\cgmlst\alleles.py:18-48`.

Skeleton/no-op/incomplete:
- No FASTA write, lock, SQLite index, legacy LMDB/FASTA read, deterministic merge, disk budget, conflict reporting, or migration.
- `register` returns a placeholder string; `get_global_allele_id` fabricates global IDs.
- No direct Todo 13 behavioral tests. Existing `tests/test_novel_fasta_overlay.py:13-61` covers legacy `cgmlst_run.register_novel_allele`, not `cgmlst/alleles.py`.

Blockers:
- Replace placeholder returns with real store/index behavior or no-result semantics.
- Add tests for same sequence across runs/archive order, old-ID FASTA fallback, conflicts, no `data.mdb`, and disk budget.

## Итог

codeQualityStatus: BLOCK  
recommendation: REQUEST_CHANGES  
blockers: fake allele IDs, discarded resolver output, direct legacy write-back, placeholder BLASTN acceptance/QC, insufficient production-path tests.
