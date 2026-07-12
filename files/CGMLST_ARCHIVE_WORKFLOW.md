# Инструкция: параллельный cgMLST в Colab и объединение архивов

Эта инструкция описывает полный рабочий процесс:

1. Запустить cgMLST на нескольких Colab-аккаунтах.
2. На каждом аккаунте сохранить результаты в отдельный архив.
3. Сложить все архивы в одну папку.
4. Запустить объединение новых аллелей.
5. Получить финальные `results.tsv.gz` и `allele_profile_matrix.tsv.gz` с единой глобальной нумерацией novel-аллелей.

## Общая идея

Каждый Colab-аккаунт работает независимо и создаёт свой архив:

```text
colab1_cgmlst_run.zip
colab2_cgmlst_run.zip
colab3_cgmlst_run.zip
colab4_cgmlst_run.zip
```

Внутри каждого архива лежат нужные для финального объединения файлы:

```text
results.tsv.gz
novel_overlay/
novel_alleles.tsv
run_manifest.json
download.log
cgmlst_run.log
archive_watch.log
```

`allele_profile_matrix.local.tsv.gz` и `untyped_full.txt.gz` в облегчённый архив больше не кладутся: они не нужны для финального merge и могут быстро съесть Google Drive.

После этого все архивы складываются в одну папку, например:

```text
/content/drive/MyDrive/cgmlst_runs/archives/
```

Скрипт `merge_novel_overlays.py` распаковывает архивы, объединяет novel-аллели по ключу:

```text
locus + md5(sequence)
```

и создаёт финальные файлы:

```text
results.tsv.gz
allele_profile_matrix.tsv.gz
novel_overlay_global/
novel_global_mapping.tsv
novel_global_registry.tsv
```

## Какие файлы нужны в Colab

В `/content` должны лежать:

```text
cgmlst_run.py
prepare_cgmlst.py
lexicmap
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
cgmlst.ipynb
```

Для запуска анализа нужны:

```text
cgmlst_run.py
prepare_cgmlst.py
lexicmap
```

Для финального объединения архивов нужны:

```text
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
```

Также в Colab нужно загрузить:

```text
/content/bakrep_export.tsv
```

## Шаг 1. Открыть ноутбук

Открой `cgmlst.ipynb` в Colab.

В первой code-ячейке найди строку:

```python
RUN_ID = "colab1"
```

На каждом аккаунте укажи своё значение:

```python
RUN_ID = "colab1"
RUN_ID = "colab2"
RUN_ID = "colab3"
RUN_ID = "colab4"
```

Это важно: по `RUN_ID` называются папки, результаты и архивы.

## Шаг 2. Смонтировать Google Drive

Первая ячейка монтирует Google Drive и создаёт рабочие папки:

```text
/content/drive/MyDrive/cgmlst_runs/
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/
/content/drive/MyDrive/cgmlst_runs/archives/
/content/drive/MyDrive/cgmlst_runs/global/
/content/cgmlst_work/<RUN_ID>/
```

Например для `RUN_ID = "colab1"` рабочая папка будет:

```text
/content/drive/MyDrive/cgmlst_runs/colab1/
```

Тяжёлые временные файлы батчей, локальная матрица и `untyped_full` теперь пишутся не в Google Drive, а в локальную папку Colab:

```text
/content/cgmlst_work/<RUN_ID>/
```

## Шаг 3. Установить зависимости

Запусти ячейку установки:

```python
!pip -q install git+https://github.com/ag-computational-bio/bakrep-cli.git
!pip -q install lxml lmdb biopython parasail beautifulsoup4 tqdm requests urllib3
```

## Шаг 4. Проверить наличие файлов

Запусти ячейку проверки файлов.

Она должна вывести:

```text
missing: none
```

Если она выводит список missing-файлов, загрузи недостающие файлы в `/content`.

## Шаг 5. Загрузить геномы через BakRep

Перед запуском этой части убедись, что файл существует:

```text
/content/bakrep_export.tsv
```

Затем запусти ячейку `Download genomes in background`.

Она запускает загрузку геномов в фоне и пишет лог сюда:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/download.log
```

Проверить статус можно ячейкой:

```python
!tail -n 80 "{RUN_DIR}/download.log"
!find "{GENOMES_DIR}" -type f | wc -l
```

Когда загрузка закончилась, в логе будет сообщение вроде:

```text
BakRep done
```

## Шаг 6. Подготовить cgMLST-ресурсы

Запусти:

```python
!python /content/prepare_cgmlst.py --schema "Staphylococcus aureus"
```

После подготовки должны появиться:

```text
/content/cgmlst_prep_dbs_alleles/
/content/cgmlst_prep_temp/
/content/ref_loci.csv
```

Важно: для финального объединения лучше использовать одну и ту же canonical-схему на всех запусках. Самый надёжный вариант:

1. Подготовить `cgmlst_prep_dbs_alleles` и `ref_loci.csv` один раз.
2. Использовать эти же ресурсы для всех архивов при финальном merge.

## Шаг 7. Запустить cgMLST

Перед запуском cgMLST запусти ячейку:

```text
Hourly Drive auto-archive
```

Она запускает фоновый автоархиватор. Раз в час он проверяет размер:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/results.tsv.gz
```

Если размеры не меняются во время проверки стабильности, он обновляет архив прямо в Google Drive:

```text
/content/drive/MyDrive/cgmlst_runs/archives/<RUN_ID>_cgmlst_run.zip
```

Лог автоархиватора пишется сюда:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/archive_watch.log
```

Запусти ячейку `Run cgMLST`.

Она запускает `cgmlst_run.py` с такими ключевыми параметрами:

```text
--register-novel
--novel-overlay-dir
--novel-registry
--no-novel-lmdb
```

Именно эти параметры нужны, чтобы новые аллели сохранялись в `novel_overlay`.
`--no-novel-lmdb` экономит место на Google Drive: новые аллели остаются в FASTA/meta/registry,
а финальное объединение архивов всё равно стандартизирует их по FASTA-последовательностям.

Команда сохраняет результаты в:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/results.tsv.gz
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/novel_overlay/
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/novel_alleles.tsv
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/cgmlst_run.log
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>/run_manifest.json
```

А эти файлы остаются локально в Colab и не занимают Drive:

```text
/content/cgmlst_work/<RUN_ID>/allele_profile_matrix.local.tsv.gz
/content/cgmlst_work/<RUN_ID>/untyped_full.txt.gz
/content/cgmlst_work/<RUN_ID>/batch_tmp/
/content/cgmlst_work/<RUN_ID>/genomes_merged/
/content/cgmlst_work/<RUN_ID>/DBS_merged/
```

Так как используется `--watch`, ячейка сама не завершится. Когда BakRep уже всё скачал и новых файлов больше нет, останови ячейку вручную.

## Шаг 8. Проверить результат текущего запуска

Запусти ячейку проверки:

```python
!ls -lh "{RUN_DIR}"
!echo novel_overlay_files && find "{RUN_DIR}/novel_overlay" -maxdepth 1 -type f | wc -l
!zcat "{RUN_DIR}/results.tsv.gz" | head -5
!head -5 "{RUN_DIR}/novel_alleles.tsv" || true
```

Если `novel_alleles.tsv` отсутствует, возможно, в этом запуске не было новых зарегистрированных аллелей. Это не всегда ошибка.

## Шаг 9. Создать или обновить архив текущего запуска

Обычно архив создаётся автоматически раз в час фоновым автоархиватором.

Если хочешь вручную сделать финальный архив после остановки `--watch`, запусти ячейку:

```text
Export current run archive
```

Она сначала проверит, что `results.tsv.gz` не меняет размер, а затем создаст или обновит облегчённый архив:

```text
/content/drive/MyDrive/cgmlst_runs/archives/<RUN_ID>_cgmlst_run.zip
```

Например:

```text
/content/drive/MyDrive/cgmlst_runs/archives/colab1_cgmlst_run.zip
```

Архив сохраняется сразу в Google Drive. Локальное скачивание через браузер больше не требуется.

## Шаг 10. Повторить на всех Colab-аккаунтах

Повтори шаги 1-9 на всех аккаунтах.

В итоге у тебя должны быть архивы:

```text
colab1_cgmlst_run.zip
colab2_cgmlst_run.zip
colab3_cgmlst_run.zip
colab4_cgmlst_run.zip
```

Можно использовать не 4, а любое количество архивов.

## Шаг 11. Проверить, что архивы лежат в одной папке

Все архивы должны лежать в:

```text
/content/drive/MyDrive/cgmlst_runs/archives/
```

Если разные Colab-аккаунты используют разные Google Drive, скопируй готовые zip-архивы в эту одну папку перед merge.

Там должно быть, например:

```text
/content/drive/MyDrive/cgmlst_runs/archives/colab1_cgmlst_run.zip
/content/drive/MyDrive/cgmlst_runs/archives/colab2_cgmlst_run.zip
/content/drive/MyDrive/cgmlst_runs/archives/colab3_cgmlst_run.zip
/content/drive/MyDrive/cgmlst_runs/archives/colab4_cgmlst_run.zip
```

## Шаг 12. Запустить объединение архивов

На машине или Colab, где лежат все архивы, должны быть доступны:

```text
/content/cgmlst_prep_dbs_alleles/
/content/ref_loci.csv
/content/merge_novel_overlays.py
/content/archive_merge.py
/content/novel_overlay_merge.py
/content/novel_results_remap.py
```

Запусти ячейку `Merge archives`.

Она выполняет команду такого вида:

```bash
python /content/merge_novel_overlays.py \
  --alleles-dir /content/cgmlst_prep_dbs_alleles \
  --archives-dir /content/drive/MyDrive/cgmlst_runs/archives \
  --work-dir /content/drive/MyDrive/cgmlst_runs/global/archive_merge_work_YYYYMMDD_HHMMSS \
  --out-dir /content/drive/MyDrive/cgmlst_runs/global \
  --ref-loci /content/ref_loci.csv
```

Что делает merge:

1. Находит все `.zip`-архивы в `archives`.
2. Распаковывает их в рабочую папку `archive_merge_work_*`.
3. Находит внутри каждого архива:

```text
results.tsv.gz
novel_overlay/
```

4. Собирает все novel-аллели.
5. Объединяет одинаковые novel-аллели по:

```text
locus + md5(sequence)
```

6. Назначает глобальные allele IDs.
7. Переписывает локальные `results.tsv.gz` на глобальную нумерацию.
8. Создаёт финальные `results.tsv.gz` и `allele_profile_matrix.tsv.gz`.

## Шаг 13. Финальные файлы

После merge в папке:

```text
/content/drive/MyDrive/cgmlst_runs/global/
```

будут:

```text
results.tsv.gz
allele_profile_matrix.tsv.gz
novel_overlay_global/
novel_global_mapping.tsv
novel_global_registry.tsv
remapped_results/
results_conflicts.tsv
```

Главные файлы для дальнейшей работы:

```text
results.tsv.gz
allele_profile_matrix.tsv.gz
```

Именно они являются финальными.

Не используй как финальные:

```text
allele_profile_matrix.local.tsv.gz
```

из отдельных Colab-аккаунтов, потому что там локальная нумерация novel-аллелей.

## Что такое `novel_global_mapping.tsv`

Файл:

```text
novel_global_mapping.tsv
```

показывает, какие novel-аллели были объединены и какой глобальный номер получили.

Колонки:

```text
locus
md5
global_allele_id
length
source_count
source_overlays
```

Если `source_count > 1`, значит один и тот же novel-аллель был найден в нескольких архивах и успешно получил один общий ID.

## Что такое `novel_global_registry.tsv`

Файл:

```text
novel_global_registry.tsv
```

это общий реестр новых аллелей после объединения.

Он нужен как человекочитаемая таблица итоговой novel-базы.

## Что такое `novel_overlay_global/`

Папка:

```text
novel_overlay_global/
```

это глобальная novel-база.

Её можно использовать в будущих запусках как уже стандартизированный overlay.

## Что такое `results_conflicts.tsv`

Файл:

```text
results_conflicts.tsv
```

появляется, если один и тот же:

```text
genome + locus
```

встретился в разных архивах с разными строками результата.

Это может означать:

1. Один и тот же геном случайно попал в несколько запусков.
2. Один запуск был сделан с другими параметрами.
3. Один архив содержит более старую или неполную версию результата.

Если файл пустой или отсутствует, конфликтов не найдено.

## Как работает стандартизация novel-аллелей

Локальные запуски могут дать разные номера одному и тому же novel-аллелю:

```text
colab1: LOC1 allele_id 1530
colab2: LOC1 allele_id 1534
```

Но если последовательность одинаковая, её `md5` одинаковый.

После merge обе строки будут переписаны на один глобальный номер:

```text
global: LOC1 allele_id 1530
```

То есть локальные `allele_id` из отдельных запусков не считаются финальными.

Финальный идентификатор строится централизованно после объединения архивов.

## Минимальный чек-лист

На каждом Colab-аккаунте:

```text
[ ] выставить уникальный RUN_ID
[ ] загрузить cgmlst scripts в /content
[ ] загрузить bakrep_export.tsv
[ ] установить зависимости
[ ] скачать геномы
[ ] подготовить cgMLST-ресурсы
[ ] запустить cgmlst_run.py с --register-novel и --no-novel-lmdb
[ ] остановить --watch после завершения
[ ] создать *_cgmlst_run.zip
[ ] запустить автоархиватор или вручную сохранить архив в Drive
```

На финальной машине или Colab:

```text
[ ] сложить все *_cgmlst_run.zip в cgmlst_runs/archives
[ ] убедиться, что есть cgmlst_prep_dbs_alleles и ref_loci.csv
[ ] запустить merge archives
[ ] проверить results.tsv.gz
[ ] проверить allele_profile_matrix.tsv.gz
[ ] посмотреть results_conflicts.tsv, если он есть
```

## Самая важная команда финального merge

```bash
python /content/merge_novel_overlays.py \
  --alleles-dir /content/cgmlst_prep_dbs_alleles \
  --archives-dir /content/drive/MyDrive/cgmlst_runs/archives \
  --work-dir /content/drive/MyDrive/cgmlst_runs/global/archive_merge_work_001 \
  --out-dir /content/drive/MyDrive/cgmlst_runs/global \
  --ref-loci /content/ref_loci.csv
```

Если запускаешь merge повторно, используй новый `--work-dir`, например:

```text
archive_merge_work_002
archive_merge_work_003
```

`work-dir` должен быть пустым.
