# Подготовка геномов для cgMLST

Этот проект теперь имеет отдельный подготовительный скрипт:

```bash
python download_genomes.py
```

Его задача: скачать геномы из NCBI Datasets или BakRep, подготовить FASTA/FASTA.gz и сложить их в одну папку `genomes` / `GENOMES_DIR`. После этого основной анализ запускается обычным `cgmlst_run.py`.

Важно: `cgmlst_run.py` не занимается скачиванием. Это правильно, потому что NCBI Datasets CLI может меняться, а ядро cgMLST-анализа должно оставаться стабильным.

## Что делает download_genomes.py

1. Определяет источник данных: NCBI или BakRep.
2. При необходимости скачивает NCBI CLI `datasets` и `dataformat` под текущую систему.
3. При необходимости устанавливает `bakrep-cli` через `pip`.
4. Скачивает геномы.
5. Находит FASTA-файлы.
6. Кладет их в папку `--out-dir`.
7. По умолчанию сохраняет их как `.fna.gz`, чтобы экономить место.
8. Если NCBI package содержит `assembly_data_report.jsonl`, через `dataformat` создает `assembly_data_report.tsv`.
9. Создает лог и manifest:

```text
genome_download_work/download_genomes.log
genome_download_work/download_manifest.tsv
genome_download_work/assembly_data_report.tsv
```

## Сценарий 1. NCBI: список accession в файле

Создай файл, например:

```text
accessions.txt
```

Внутри:

```text
GCF_000013425.1
GCF_000009645.1
GCA_000012345.1
```

Запуск:

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file accessions.txt \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Если файл не является чистым списком, а представляет собой TSV metadata с колонкой `Assembly` или другими полями, где встречаются `GCA_...` / `GCF_...`, скрипт тоже сможет извлечь accession автоматически:

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file accessions_or_metadata.tsv \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Если в TSV нет `GCA_...` / `GCF_...`, но есть BioSample accession в колонке `Sample ID` (`SAMN...`, `SAMEA...`, `SAMD...`), используйте режим BioSample. Это более точный маркер для конкретного изолята, чем BioProject:

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file st131/st131_ncbi_biosamples.txt \
  --ncbi-accession-kind biosample \
  --ncbi-chunk-size 200 \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

В этом режиме скрипт сначала преобразует BioSample в `GCA_...` / `GCF_...` через NCBI Assembly, сохраняет таблицу соответствий:

```text
genome_download_work/biosample_to_assembly.tsv
genome_download_work/biosamples.used.txt
genome_download_work/accessions.used.txt
```

Для больших списков BioSample лучше оставлять `--ncbi-chunk-size 200`. Тогда скрипт работает порциями: примерно 200 BioSample преобразуются в assembly accession, скачиваются через `datasets`, распаковываются, и FASTA сразу попадают в `--out-dir`. Если Colab оборвется, уже скачанные геномы останутся в `GENOMES_DIR`, а лог/manifest покажут, на каком куске остановилась загрузка.

Если в TSV нет BioSample, но есть BioProject accession (`PRJNA...`, `PRJEB...`, `PRJDB...`), можно включить режим BioProject. Это менее точный вариант: BioProject может содержать лишние изоляты.

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file st131/st131_profile_metadata_merged.tsv \
  --ncbi-accession-kind bioproject \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Для ST131-файлов из папки `st131` профиль объединяется с metadata по ключу:

- `profile_st131.tsv`: колонка `#Strain`, после удаления суффиксов `.result.fasta`, `.scaffold.fasta`, `.fasta` и похожих;
- `eco_st131_assembly.txt`: колонка `Assembly barcode`;
- для NCBI `datasets/dataformat` лучше использовать `Sample ID` / BioSample; `Assembly barcode` является EnteroBase ID, а `Bio Project ID` слишком широкий.

Для безопасного теста на первых N accession:

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file accessions_or_metadata.tsv \
  --ncbi-max-accessions 2 \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Для больших списков, например 1000+ геномов, скрипт автоматически использует dehydrated-режим NCBI. Можно включить его явно:

```bash
python download_genomes.py \
  --source ncbi \
  --accessions-file accessions.txt \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools \
  --ncbi-dehydrated always
```

## Сценарий 2. NCBI: несколько accession вручную

Если геномов мало, можно не создавать файл:

```bash
python download_genomes.py \
  --source ncbi \
  --accession GCF_000013425.1 \
  --accession GCF_000009645.1 \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Также можно передать список через запятую:

```bash
python download_genomes.py \
  --source ncbi \
  --accession GCF_000013425.1,GCF_000009645.1 \
  --out-dir genomes
```

## Сценарий 3. NCBI BioProject

```bash
python download_genomes.py \
  --source ncbi \
  --ncbi-bioproject PRJXXXXXXX \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

## Сценарий 4. NCBI taxon

Пример:

```bash
python download_genomes.py \
  --source ncbi \
  --ncbi-taxon "Escherichia coli" \
  --out-dir genomes \
  --work-dir genome_download_work \
  --tools-dir tools
```

Осторожно: taxon-запрос может скачать очень много сборок. Для больших задач лучше использовать заранее подготовленный список accession.

## Сценарий 5. BakRep TSV

Если есть `bakrep_export.tsv`:

```bash
python download_genomes.py \
  --source bakrep \
  --bakrep-tsv bakrep_export.tsv \
  --out-dir genomes \
  --work-dir genome_download_work
```

По умолчанию используется фильтр:

```text
tool:bakta,filetype:fna
```

Если нужен другой фильтр:

```bash
python download_genomes.py \
  --source bakrep \
  --bakrep-tsv bakrep_export.tsv \
  --bakrep-match "tool:bakta,filetype:fna" \
  --out-dir genomes
```

## Сценарий 6. EnteroBase export, например eco_entero.txt

Файл `eco_entero.txt` похож на export из EnteroBase. В нем есть колонка:

```text
Assembly barcode
```

Именно по ней можно получать assembly FASTA через EnteroBase API. Для реального скачивания нужен API token EnteroBase.

Сначала можно проверить файл без скачивания:

```bash
python download_genomes.py \
  --source enterobase \
  --enterobase-file eco_entero.txt \
  --enterobase-database ecoli \
  --enterobase-max-records 2 \
  --out-dir genomes \
  --work-dir genome_download_work \
  --dry-run
```

Реальное скачивание:

```bash
python download_genomes.py \
  --source enterobase \
  --enterobase-file eco_entero.txt \
  --enterobase-database ecoli \
  --enterobase-token YOUR_ENTEROBASE_API_TOKEN \
  --out-dir genomes \
  --work-dir genome_download_work
```

Можно не передавать token в командной строке, а задать переменную окружения:

Linux / Colab:

```bash
export ENTEROBASE_API_TOKEN="YOUR_ENTEROBASE_API_TOKEN"
```

Windows PowerShell:

```powershell
$env:ENTEROBASE_API_TOKEN = "YOUR_ENTEROBASE_API_TOKEN"
```

После этого:

```bash
python download_genomes.py \
  --source enterobase \
  --enterobase-file eco_entero.txt \
  --enterobase-database ecoli \
  --out-dir genomes \
  --work-dir genome_download_work
```

Важно: EnteroBase API требует авторизацию. Без token скрипт сможет только разобрать файл в режиме `--dry-run`, но не скачать FASTA.

## Проверка перед запуском анализа

Посмотреть, сколько геномов скачано:

Linux / Colab:

```bash
find genomes -type f | wc -l
```

Windows PowerShell:

```powershell
(Get-ChildItem genomes -Recurse -File).Count
```

Посмотреть manifest:

```bash
head genome_download_work/download_manifest.tsv
```

## Запуск cgMLST после скачивания

После подготовки папки `genomes` запускается обычный анализ:

```bash
python cgmlst_run.py \
  --genomes-dir genomes \
  --output results.tsv.gz \
  --matrix-out allele_profile_matrix.tsv.gz \
  --untyped untyped_full.txt.gz \
  --novel-overlay-dir novel_overlay \
  --novel-registry novel_alleles.tsv \
  --register-novel \
  --batch-size 200 \
  -r \
  --pattern "*.gz"
```

В Colab вместо `genomes` обычно будет:

```text
/content/st131_genomes
```

А результаты лучше сохранять на Google Drive, как уже сделано в `cgmlst.ipynb`.

## Как это лучше использовать в Colab

1. Загрузи в Colab:

```text
download_genomes.py
cgmlst_run.py
prepare_cgmlst.py
tool_resolver.py
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
candidate_sequences.py
candidate_audit.py
blastn_fallback.py
blastn_pairs.py
ref_loci.csv
cgmlst.ipynb
```

2. Запусти подготовку геномов, например NCBI:

```bash
python /content/download_genomes.py \
  --source ncbi \
  --accessions-file /content/accessions.txt \
  --ncbi-chunk-size 200 \
  --out-dir /content/st131_genomes \
  --work-dir /content/genome_download_work \
  --tools-dir /content/tools \
  --log-file /content/drive/MyDrive/cgmlst_runs/colab1/download_genomes.log \
  --manifest-out /content/drive/MyDrive/cgmlst_runs/colab1/download_manifest.tsv
```

На других аккаунтах/запусках замени `colab1` на свой `RUN_ID`, например `colab2`, `colab3` и так далее.

3. Потом запускай основную ячейку `cgmlst_run.py`.

## Что сохранять для последующего анализа

Для самого cgMLST-объединения архивов критически важны не сырые скачанные геномы, а результаты анализа:

```text
results.tsv.gz
novel_alleles.tsv
novel_overlay/
run_manifest.json
cgmlst_run.log
download_genomes.log
download_manifest.tsv
```

Сырые геномы можно не сохранять на Google Drive, если их можно повторно скачать по accession/BakRep TSV. Это сильно экономит место.

## Полезные опции

Не скачивать инструменты автоматически:

```bash
--install-tools never
```

Принудительно переустановить/перекачать инструменты:

```bash
--install-tools always
```

Не gzip-сжимать FASTA:

```bash
--no-gzip-output
```

Проверить команды без скачивания:

```bash
--dry-run
```

Перезаписать существующие файлы:

```bash
--force
```
