# Ultimate cgMLST Locus Detection: Implementation Specification

Цель этого документа - дать агенту полное и достаточное ТЗ для реализации
"ultimate"-версии проекта по полноте и чувствительности поиска cgMLST-локусов,
не ломая строгость финального allele profile.

Ключевая идея: разделить пайплайн на два независимых контура.

1. Строгий профиль типирования.
   В `allele_profile_matrix.tsv.gz` попадают только валидные `known` и
   `registered` allele_id, прошедшие SeqSphere-like QC.

2. Максимальный диагностический поиск.
   В отдельный audit ledger попадают все кандидаты: принятые, rejected,
   ambiguous, paralog-like, partial, low-identity, failed-QC, missing.

Такой дизайн позволяет увеличить чувствительность поиска без превращения
сомнительных локусов в ложные allele_id.

## Текущий проект

Основные файлы:

- `cgmlst_run.py` - основной пайплайн.
- `prepare_cgmlst.py` - подготовка схемы, allele FASTA, LMDB.
- `validate_locus_mapping.py` - точное картирование вызванных allele_id обратно
  на геном, HTML/TSV/BED/GFF audit.
- `merge_novel_overlays.py`, `novel_overlay_merge.py`,
  `novel_results_remap.py` - объединение novel alleles с разных машин.
- `ref_loci.csv` - список локусов схемы.
- `cgmlst_prep_dbs_alleles/` - canonical allele FASTA/LMDB.
- `cgmlst_prep_temp/01/pass1_reference/...pass1.fasta` - ref-seq FASTA.

Текущие стадии `cgmlst_run.py`:

- `merge` - объединение contig FASTA в псевдогеном с N-spacer.
- `index` - LexicMap index.
- `search` - pass1 LexicMap по ref-seq.
- `type` - allele calling, QC, paralog filter, inline rescue.
- `pass2` - multi-allele search для no-HSP пар.
- `pass3` - rescue для `low_identity`.
- `qc_rescue` - parasail/NW rescue для некоторых QC-fail.
- `paralog_filter` - фильтрация неоднозначных локусов.
- `validate` - выборочная проверка mapping.
- `profile` - финальная матрица аллельных профилей.

Уже реализовано важное поведение:

- Длина target проверяется относительно ref-seq: `ref_length +/- 9 bp`.
- `novel_candidate` не попадает в финальную матрицу без глобального allele_id.
- Pass2/pass3 могут использовать `representatives-then-full`.
- Финальный профиль берет только `known` и `registered`.
- Mapping-audit способен подтвердить 100% exact placement вызванных allele_id.

## Нельзя ломать

Эти инварианты обязательны:

1. Не ослаблять QC финального профиля ради "большего числа локусов".
2. Не записывать rejected/ambiguous/partial candidates как allele_id.
3. Не изменять canonical allele FASTA/LMDB из `cgmlst_prep_dbs_alleles/`.
4. Novel alleles писать только в overlay.
5. Все новые кандидаты должны иметь traceability:
   engine, координаты, strand, extracted sequence/md5, QC verdict, reason.
6. Если несколько независимых top-hits для одного locus/genome не разрешаются
   однозначно, финальный статус должен быть missing/paralog/ambiguous, а не
   произвольный лучший hit.
7. Старое поведение должно быть доступно через флаги.

## Целевая архитектура

Поток поиска:

```text
Stage A: LexicMap ref-seq pass
  -> Stage B: exact boundary reconstruction
  -> Stage C: strict QC + allele md5 lookup
  -> Stage D: LexicMap allele representatives/full rescue
  -> Stage E: BLASTN fallback for unresolved candidates
  -> Stage F: optional minimap2 region finder
  -> Stage G: exact boundary reconstruction for all fallback hits
  -> Stage H: SeqSphere-like QC and allele/novel decision
  -> Stage I: final matrix + full candidate audit ledger
```

Финальное принятие allele_id должно происходить только после:

1. locus/genome имеет ровно один допустимый top target или был однозначно
   разрешен правилами optional allele search;
2. границы target восстановлены независимо от coarse HSP;
3. target sequence проходит QC;
4. последовательность точно совпала с canonical/overlay allele md5
   или зарегистрирована как novel allele;
5. mapping validation подтверждает, что вызванная allele sequence 100%
   присутствует в геноме.

## Новые режимы CLI

Добавить в `cgmlst_run.py`:

```text
--sensitivity-mode {standard,high,ultimate}
```

Рекомендуемая семантика:

- `standard` - текущее быстрое поведение.
- `high` - текущий режим плюс полная запись candidate audit для rejected hits.
- `ultimate` - high плюс BLASTN fallback для unresolved/QC-fail/no-HSP,
  optional minimap2 region finder, расширенный final validation.

Добавить:

```text
--candidate-audit-out PATH
--candidate-fasta-out PATH
--candidate-window-bp INT
--blastn-fallback {off,on,auto}
--blastn-bin PATH
--blastn-word-size INT
--blastn-reward INT
--blastn-penalty INT
--blastn-gapopen INT
--blastn-gapextend INT
--blastn-max-target-seqs INT
--minimap2-fallback {off,on,auto}
--minimap2-bin PATH
--minimap2-preset {asm5,asm10,asm20}
--final-validation {off,sample,all}
--final-validation-report PATH
```

Defaults:

```text
--sensitivity-mode standard
--candidate-audit-out output.parent / "candidate_audit.tsv.gz"
--candidate-fasta-out output.parent / "candidate_sequences.fasta.gz"
--candidate-window-bp 300
--blastn-fallback auto
--blastn-word-size 11
--blastn-reward 1
--blastn-penalty -1
--blastn-gapopen 5
--blastn-gapextend 2
--blastn-max-target-seqs 20
--minimap2-fallback off
--minimap2-preset asm10
--final-validation sample
```

For `--sensitivity-mode ultimate`:

```text
--blastn-fallback auto
--final-validation all
```

`minimap2` должен оставаться optional. Его не включать по умолчанию, пока не
будет доказана польза на реальных нерешенных локусах.

## Candidate audit ledger

Создать новый writer, например:

```python
class CandidateAuditWriter:
    def write_candidate(...)
```

Файл: `candidate_audit.tsv.gz`.

Обязательные колонки:

```text
run_id
batch_id
genome
locus
engine
engine_round
query_id
query_kind
candidate_rank
candidate_group
raw_pident
raw_qcov
raw_bitscore
raw_evalue
raw_qlen
raw_alen
raw_qstart
raw_qend
raw_sstart
raw_send
raw_strand
contig
window_start
window_end
target_start
target_end
target_strand
target_length
target_sequence_md5
target_sequence_source
canonical_allele_id
overlay_allele_id
assigned_allele_id
call_status
acceptance_status
reject_reason
qc_overall
qc_query_covered
qc_len_ok
qc_no_ambig
qc_in_frame
qc_start_codon
qc_stop_codon
qc_no_internal_stop
paralog_hit_count
overlap_group_id
notes
```

`acceptance_status`:

```text
ACCEPTED_KNOWN
ACCEPTED_REGISTERED
REJECTED_QC
REJECTED_MULTIHIT
REJECTED_LOW_IDENTITY
REJECTED_LOW_COVERAGE
REJECTED_BOUNDARY
REJECTED_NO_EXACT_ALLELE
REJECTED_PARALOG
REJECTED_AMBIGUOUS
SKIPPED_NO_HIT
```

`engine`:

```text
lexicmap_ref
lexicmap_allele_representatives
lexicmap_allele_full
blastn_ref
blastn_allele
minimap2_region
parasail_boundary
manual_validation
```

Важно: audit ledger должен писаться даже для rejected hits. Это главный
инструмент ответа на вопрос: "почему локус пустой?".

## Candidate FASTA

Создать `candidate_sequences.fasta.gz` только в `high/ultimate`.

Header format:

```text
>{genome}|{locus}|{engine}|rank={rank}|status={acceptance_status}|md5={md5}|coords={contig}:{start}-{end}:{strand}
SEQUENCE
```

Писать:

- все accepted targets;
- все rejected QC targets;
- ambiguous candidates, если их немного;
- для multi-hit/paralog можно ограничить top N, но audit TSV должен содержать
  все candidates.

## Boundary reconstruction

Не доверять coarse HSP как финальной target sequence.

Добавить единую функцию, например:

```python
def reconstruct_target_from_hit(
    genome_sequence_or_contig: str,
    hit: CandidateHit,
    locus_info: LocusInfo,
    ref_seq: str,
    window_bp: int,
) -> ReconstructedTarget
```

Алгоритм:

1. Взять genomic window вокруг HSP: `candidate_window_bp` с обеих сторон.
2. Учитывать strand.
3. Сделать semi-global/global alignment ref-seq к window через parasail.
4. Определить точные границы target в genome coordinates.
5. Извлечь target sequence в ориентации allele FASTA.
6. Проверить:
   - rebuild/cigar не изменяет исходную genomic substring некорректно;
   - target length относительно ref-seq +/- 9 bp;
   - N/ambiguity;
   - frame;
   - start/stop/internal stop for full CDS.
7. Вернуть QC dict и reconstructed sequence.

Если parasail недоступен:

- не принимать risky fallback hits;
- писать `REJECTED_BOUNDARY` с note `parasail_unavailable`;
- либо использовать edlib, если он добавлен как зависимость.

## BLASTN fallback

BLASTN fallback включать только для нерешенных пар:

- no-HSP после LexicMap pass1/pass2;
- `low_identity`;
- `invalid`, если reason потенциально связан с boundary error;
- loci missing from final profile.

Не запускать BLASTN по всем genome/locus, если это не отдельный explicit mode:

```text
--blastn-scope {unresolved,all}
```

Default должен быть `unresolved`.

BLASTN ref-seq mode:

```text
blastn
  -query ref_subset.fasta
  -subject genome_or_merged_contigs.fasta
  -word_size 11
  -reward 1
  -penalty -1
  -gapopen 5
  -gapextend 2
  -outfmt "6 qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qlen slen"
```

Thresholds for candidate collection:

```text
pident >= 70 for audit collection
qcov >= 70 for audit collection
```

Thresholds for top-matching candidate:

```text
pident >= 90
qcov/query coverage close to 100 after boundary reconstruction
```

Важно: raw BLAST threshold ниже финального threshold только для того, чтобы
не потерять кандидата. Финальное принятие делает QC + exact allele/novel logic.

BLASTN allele mode:

- Использовать только для unresolved.
- Сначала representatives per length.
- Затем full allele FASTA только для оставшихся unresolved.
- Не использовать allele mode для финального присвоения ID напрямую; только
  как region finder. ID присваивать по md5 extracted target.

## Optional minimap2 fallback

`minimap2` использовать только как region finder:

- candidate collection for unresolved loci;
- large divergence / assembly rearrangement suspects;
- debugging/audit.

Не использовать minimap2 как allele caller.

Presets:

```text
asm5  - close assemblies
asm10 - default for bacterial strain-level divergence
asm20 - only if high divergence expected
```

Output PAF must be converted into `CandidateHit`.

Acceptance flow тот же:

```text
minimap2 region -> boundary reconstruction -> QC -> md5 allele lookup
```

## Unified candidate model

Добавить typed structure в `cgmlst_run.py` или вынести в новый файл
`candidate_audit.py`.

Рекомендуется вынести в отдельный файл, потому что `cgmlst_run.py` уже большой.

```python
@dataclass(frozen=True, slots=True)
class CandidateHit:
    genome: str
    locus: str
    engine: str
    query_id: str
    contig: str
    qstart: int
    qend: int
    qlen: int
    sstart: int
    send: int
    strand: str
    pident: float
    qcov: float
    bitscore: float
    evalue: str
    rank: int
```

```python
@dataclass(frozen=True, slots=True)
class ReconstructedTarget:
    candidate: CandidateHit
    sequence: str
    md5_forward: str
    md5_reverse: str
    start: int
    end: int
    strand: str
    qc: dict[str, str]
    note: str
```

```python
@dataclass(frozen=True, slots=True)
class CandidateDecision:
    target: ReconstructedTarget
    acceptance_status: str
    assigned_allele_id: str
    reject_reason: str
```

## Правила выбора hit

Для каждого `(genome, locus)`:

1. Собрать candidates из всех engines.
2. Нормализовать coordinates и strand.
3. Сгруппировать физически перекрывающиеся hits.
4. Если есть несколько независимых genomic regions, прошедших top threshold:
   - финально не выбирать ни один;
   - записать `REJECTED_PARALOG` или `REJECTED_AMBIGUOUS`;
   - в `results.tsv` статус должен быть `paralog` или `invalid`, не `known`.
5. Если ровно один region:
   - reconstruct target;
   - QC;
   - exact md5 lookup;
   - register novel if enabled and QC PASS.
6. Если несколько candidates overlap в одном region:
   - выбрать candidate с лучшей boundary reconstruction/QC;
   - при равенстве выбрать highest bitscore/pident/qcov;
   - записать все альтернативы в audit.

Нельзя выбирать "лучший hit" среди независимых regions только потому, что у него
лучший score. Это риск паралогов.

## QC policy

Final accepted target:

- `qc_overall == PASS`.
- `qc_len_ok == PASS`.
- No ambiguous bases.
- Frame OK.
- Для full CDS:
  - start codon OK;
  - stop codon OK;
  - no internal stop.
- Для fragment loci:
  - codon QC can be `SKIP:fragment`, как сейчас.

Length:

```text
abs(len(target_sequence) - ref_length) <= 9
```

Не использовать "любая известная длина аллеля" как валидатор длины финального
target. Это уже было исправлено и должно остаться.

## Novel allele registration

Если `--register-novel`:

1. Novel target должен пройти QC.
2. Novel target не должен совпасть с canonical/overlay md5.
3. Sequence orientation должна совпадать с allele FASTA orientation.
4. Записать:
   - overlay FASTA;
   - overlay LMDB, если `--novel-lmdb`;
   - meta JSON;
   - novel registry TSV;
   - candidate audit row.
5. При объединении с разных машин глобальные IDs назначает только merge stage.

Если `--no-novel-lmdb`:

- не писать LMDB;
- но FASTA, meta, registry и audit обязательны.

## Final validation

Для `--final-validation all`:

1. После финального `results.tsv.gz` пройти по всем `known/registered` rows.
2. Достать allele sequence из canonical или overlay.
3. Найти exact sequence в исходном genome FASTA:
   - forward;
   - reverse complement.
4. Если exact hit count == 1: `PASS_EXACT`.
5. Если exact hit count == 0: `FAIL_NO_EXACT_MAPPING`.
6. Если exact hit count > 1: `MULTIHIT_EXACT`.
7. Записать validation report.
8. Если `FAIL_NO_EXACT_MAPPING` или `MULTIHIT_EXACT` > 0:
   - по умолчанию warning;
   - опционально `--strict-final-validation` может завершать pipeline ошибкой.

Эта логика уже частично есть в `validate_locus_mapping.py`. Нужно либо:

- переиспользовать его код как library-функции;
- либо оставить CLI, но вызывать его из `cgmlst_run.py` при `--final-validation all`.

Лучше вынести reusable часть из `validate_locus_mapping.py` в отдельный модуль,
например `locus_mapping_audit.py`, а CLI оставить тонкой оболочкой.

## Новые выходные файлы

Для `high/ultimate`:

```text
results.tsv.gz
allele_profile_matrix.tsv.gz
candidate_audit.tsv.gz
candidate_sequences.fasta.gz
unresolved_loci.tsv
final_validation_report.tsv
mapping_audit/report.html
mapping_audit/locus_mapping.bed
mapping_audit/locus_mapping.gff3
run_manifest.json
```

`unresolved_loci.tsv`:

```text
genome
locus
final_status
best_engine
best_pident
best_qcov
best_reject_reason
candidate_count
top_candidate_md5
notes
```

## Manifest additions

Добавить в `run_manifest.json`:

```json
{
  "sensitivity_mode": "ultimate",
  "engines": {
    "lexicmap": {
      "path": "...",
      "version": "..."
    },
    "blastn": {
      "enabled": true,
      "path": "...",
      "version": "...",
      "params": {
        "word_size": 11,
        "reward": 1,
        "penalty": -1,
        "gapopen": 5,
        "gapextend": 2
      }
    },
    "minimap2": {
      "enabled": false,
      "path": "",
      "version": "",
      "preset": "asm10"
    }
  },
  "candidate_audit": {
    "path": "...",
    "rows": 0
  },
  "final_validation": {
    "mode": "all",
    "pass_exact": 0,
    "fail_no_exact_mapping": 0,
    "multihit_exact": 0
  }
}
```

## Implementation plan

### Phase 1 - Refactor reusable audit primitives

Goal: make current mapping audit reusable without changing behavior.

Tasks:

1. Create `locus_mapping_audit.py`.
2. Move pure functions/classes from `validate_locus_mapping.py`:
   - FASTA parsing;
   - allele loading;
   - exact mapping;
   - overlap detection;
   - TSV/BED/GFF/HTML report writing if reasonable.
3. Keep `validate_locus_mapping.py` as CLI wrapper.
4. Add tests proving output stays identical for a small fixture.

Acceptance:

- Existing `validate_locus_mapping.py` CLI still works.
- Existing tests pass.
- No behavior change in mapping audit.

### Phase 2 - Add candidate audit writer

Goal: start recording all accepted/rejected decisions from current engines.

Tasks:

1. Create `candidate_audit.py`.
2. Add dataclasses:
   - `CandidateHit`;
   - `ReconstructedTarget`;
   - `CandidateDecision`;
   - `CandidateAuditWriter`.
3. Add TSV writer with stable header.
4. Integrate minimally into current `stage_type`, `pass2`, `pass3`,
   `qc_rescue` so accepted and rejected candidates are written.

Acceptance:

- `--candidate-audit-out` produces valid TSV.GZ.
- Existing final `results.tsv.gz` unchanged in `standard`.
- `high` writes audit without changing calls.

### Phase 3 - Centralize boundary reconstruction

Goal: one implementation for extracting exact target sequence.

Tasks:

1. Identify duplicated extraction/rescue code in `cgmlst_run.py`.
2. Introduce `reconstruct_target_from_hit`.
3. Use it in:
   - pass1 type;
   - pass2;
   - pass3 full path;
   - BLAST fallback later.
4. Ensure sequence orientation is allele FASTA orientation.
5. Add tests:
   - plus strand;
   - minus strand;
   - hit near edge;
   - insertion/deletion around boundary;
   - N-containing candidate;
   - length ref +/- 9 pass/fail.

Acceptance:

- Existing one-genome run gives same or explainably stricter results.
- Exact mapping of accepted calls remains PASS.

### Phase 4 - BLASTN fallback

Goal: independent fallback engine for unresolved loci.

Tasks:

1. Add dependency detection:
   - explicit `--blastn-bin`;
   - else search PATH.
2. Add `run_blastn`.
3. Add ref-seq subset FASTA writer for unresolved loci.
4. Add BLAST outfmt parser to `CandidateHit`.
5. Run BLASTN only on unresolved genome/locus pairs.
6. Feed BLAST candidates into boundary reconstruction and existing QC.
7. Write all BLAST candidates to audit.
8. Do not alter accepted logic unless candidate passes full QC/md5/novel rules.

Acceptance:

- If `blastn` missing and `--blastn-fallback auto`, warn and continue.
- If `blastn` missing and `--blastn-fallback on`, fail with clear error.
- Candidate audit shows BLAST rows for unresolved pairs.
- Final matrix only changes when BLAST candidate passes strict rules.

### Phase 5 - Allele-mode BLAST fallback

Goal: find loci missed by ref-seq due allele divergence.

Tasks:

1. Reuse `MultiAlleleReferenceOptions`.
2. Build representative allele query FASTA for unresolved loci.
3. Run BLASTN allele representatives.
4. For still unresolved, optionally run full allele FASTA.
5. Convert hits to `CandidateHit`.
6. Use boundary reconstruction against ref-seq/locus info, not query allele
   sequence as final target.

Acceptance:

- No direct allele_id assignment from BLAST query ID.
- All final IDs come from md5 lookup or novel registration.

### Phase 6 - Optional minimap2 region finder

Goal: optional experimental engine for hard cases.

Tasks:

1. Add dependency detection.
2. Add PAF parser.
3. Convert PAF rows to `CandidateHit`.
4. Use only for unresolved pairs.
5. Gate behind `--minimap2-fallback on`.

Acceptance:

- Disabled by default.
- Missing minimap2 does not affect standard/high modes.
- Audit clearly marks `engine=minimap2_region`.

### Phase 7 - Final validation all

Goal: prove accepted allele_id sequences map back exactly.

Tasks:

1. Integrate mapping audit as final validation.
2. Add `--final-validation all`.
3. Write report and summary into manifest.
4. Add strict option:
   `--strict-final-validation`.

Acceptance:

- On the known one-genome test, accepted calls are `PASS_EXACT`.
- Any `FAIL_NO_EXACT_MAPPING` is visible in final summary.

### Phase 8 - Documentation and notebook update

Goal: make the new modes usable in Colab/local.

Tasks:

1. Update README/instruction file.
2. Update `cgmlst.ipynb` command examples.
3. Add a cell or documented command for ultimate mode.
4. Add warnings about runtime and disk usage.
5. Mention Windows LexicMap issue:
   local Windows requires `lexicmap.exe`, not Linux ELF `lexicmap`.

Acceptance:

- User can run standard mode as before.
- User can run ultimate mode with one extra flag.
- Outputs are documented.

## Testing strategy

Add tests in layers.

Unit tests:

- Candidate audit writer writes stable header.
- BLAST parser handles:
  - plus strand;
  - minus strand;
  - malformed row skip;
  - qcov calculation.
- Boundary reconstruction handles:
  - exact full hit;
  - hit with edge extension;
  - reverse complement;
  - length +/- 9.
- Hit grouping handles:
  - overlapping same-region candidates;
  - distinct paralog candidates.

Integration tests:

- Small artificial genome with 3 loci:
  - exact known allele;
  - divergent allele found only by fallback;
  - paralog duplicated locus.
- Assert:
  - exact known accepted;
  - fallback accepted only after QC;
  - paralog rejected;
  - candidate audit has all rows.

Regression tests:

- Current one-genome sample:
  - final typed count should not drop unless stricter bug fix explains it;
  - all accepted calls should pass exact mapping;
  - matrix empty loci should be explainable.

Performance tests:

- Ultimate mode on 1 genome.
- Ultimate mode on small batch, e.g. 5-10 genomes.
- Measure:
  - runtime;
  - candidate audit size;
  - temp FASTA size.

## One-genome validation benchmark

Use existing test genome:

```text
genomes/SAMEA1032289.bakta.fna
```

Current observed baseline:

```text
Schema loci: 1861
Result loci: 1859
Typed loci: 1833
Invalid: 26
Missing from results: SACOL0219, SACOL2693
Matrix empty loci: 28
Accepted mapping audit: 1833 PASS_EXACT
Audit FAIL/MULTIHIT among accepted: 0
Overlaps: 109 total, only 1 bp or 4 bp
```

Ultimate implementation should improve explainability first. It may or may not
increase typed loci. If it increases typed loci, every additional call must pass
strict QC and exact mapping validation.

## Performance and disk expectations

Ultimate mode will be slower.

Expected cost drivers:

- BLASTN fallback for unresolved loci.
- Candidate FASTA output.
- Final validation all.
- Full allele fallback for hard cases.

Mitigations:

- Run fallback only for unresolved pairs.
- Use representative allele query first.
- Compress audit and candidate FASTA with gzip.
- Add `--candidate-audit-level {accepted,rejected,all}` if files become too big.
- Keep default `standard` fast.

## Error handling

Dependency policy:

- LexicMap is required for standard pipeline.
- BLASTN is optional unless `--blastn-fallback on`.
- minimap2 is optional unless `--minimap2-fallback on`.
- parasail is required for ultimate acceptance of fallback candidates.

If dependency missing:

```text
auto -> warn and skip that engine
on   -> fail clearly
off  -> do nothing
```

Never silently skip an explicitly requested engine.

## External tool notes

Official references useful for implementation:

- LexicMap documentation: `https://bioinf.shenwei.me/LexicMap/`
- LexicMap releases: `https://github.com/shenwei356/LexicMap/releases`
- NCBI BLAST+ manual: `https://www.ncbi.nlm.nih.gov/books/NBK279690/`
- BLASTN options table:
  `https://www.ncbi.nlm.nih.gov/books/NBK279684/table/appendices.T.blastn_application_options/`
- minimap2 manual/cookbook: `https://github.com/lh3/minimap2`
- MMseqs2: `https://github.com/soedinglab/mmseqs2`

Implementation should prefer official documentation for exact CLI syntax.

## Definition of done

Ultimate implementation is done only when:

1. `standard` mode still works and produces the same final profile on a known
   fixture unless a documented bug fix changes it.
2. `high` mode writes candidate audit without changing final calls.
3. `ultimate` mode runs on one real genome end-to-end.
4. All accepted `known/registered` calls pass exact mapping validation or are
   explicitly reported.
5. Every empty locus in the matrix has an explanation in `unresolved_loci.tsv`.
6. Candidate audit includes rejected candidates with reasons.
7. BLASTN fallback is used only for unresolved pairs by default.
8. No rejected/ambiguous/paralog candidate appears as a valid allele_id.
9. Novel alleles remain overlay-only and mergeable across machines.
10. README/notebook instructions explain how to run standard/high/ultimate modes.

## Suggested final user command

Standard current run:

```bash
python cgmlst_run.py \
  --genomes-dir genomes \
  --output results.tsv.gz \
  --matrix-out allele_profile_matrix.tsv.gz \
  --register-novel \
  --batch-size 200 \
  -r \
  --pattern "*.gz"
```

Ultimate diagnostic run:

```bash
python cgmlst_run.py \
  --genomes-dir genomes \
  --output results.tsv.gz \
  --matrix-out allele_profile_matrix.tsv.gz \
  --register-novel \
  --sensitivity-mode ultimate \
  --candidate-audit-out candidate_audit.tsv.gz \
  --candidate-fasta-out candidate_sequences.fasta.gz \
  --blastn-fallback auto \
  --final-validation all \
  --batch-size 200 \
  -r \
  --pattern "*.gz"
```

Local Windows note:

Use a real Windows LexicMap executable (`lexicmap.exe`). A Linux ELF file named
`lexicmap` will fail under Windows Python with `WinError 193`.
