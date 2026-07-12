# Локальная сборка финальной allele profile matrix из архивов

Эта инструкция для ситуации, когда архивы `*_cgmlst_run.zip` уже скачаны с Colab или другой машины, и нужно локально получить финальные:

```text
results.tsv.gz
allele_profile_matrix.tsv.gz
```

Главная идея: отдельные Colab-запуски могли независимо нумеровать новые аллели. Поэтому нельзя просто склеить локальные `allele_profile_matrix.local.tsv.gz`. Нужно запустить `merge_novel_overlays.py`: он объединит novel-аллели по `locus + md5(sequence)`, назначит единую глобальную нумерацию и пересоберет финальные таблицы.

## 1. Открой PowerShell в папке проекта

```powershell
cd C:\Users\dmist\cgmlst_chatgpt
```

Проверь, что ты действительно в нужной папке:

```powershell
Get-Location
```

Ожидаемо:

```text
C:\Users\dmist\cgmlst_chatgpt
```

## 2. Активируй виртуальную среду

```powershell
.\.venv\Scripts\Activate.ps1
```

После активации в начале строки обычно появляется:

```text
(.venv)
```

Если PowerShell запрещает запуск скриптов, один раз в этой же сессии можно выполнить:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## 3. Проверь обязательные файлы проекта

В локальной папке проекта должны быть:

```text
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
cgmlst_prep_dbs_alleles\
ref_loci.csv
```

Проверка:

```powershell
Test-Path .\merge_novel_overlays.py
Test-Path .\archive_merge.py
Test-Path .\novel_overlay_merge.py
Test-Path .\novel_results_remap.py
Test-Path .\cgmlst_prep_dbs_alleles
Test-Path .\ref_loci.csv
```

Все строки должны вернуть:

```text
True
```

Важно: `cgmlst_prep_dbs_alleles` и `ref_loci.csv` должны соответствовать той же схеме, на которой делался анализ. Например, если анализ был для `Ecoli`, то и локальные `cgmlst_prep_dbs_alleles`/`ref_loci.csv` должны быть от `Ecoli`.

## 4. Подготовь папку с архивами

Создай папку:

```powershell
New-Item -ItemType Directory -Force .\local_merge\archives
```

Сложи туда все архивы запусков:

```text
C:\Users\dmist\cgmlst_chatgpt\local_merge\archives\
```

Пример:

```text
local_merge\archives\colab1_cgmlst_run.zip
local_merge\archives\colab2_cgmlst_run.zip
local_merge\archives\colab3_cgmlst_run.zip
local_merge\archives\colab4_cgmlst_run.zip
```

Можно использовать и один архив. Скрипт всё равно пересоберет финальные `results.tsv.gz` и `allele_profile_matrix.tsv.gz`.

Проверь, что архивы видны:

```powershell
Get-ChildItem .\local_merge\archives -Filter *.zip
```

Если список пустой, значит архивы лежат не там.

## 5. Запусти локальное объединение архивов

Основная команда:

```powershell
python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

Что делает команда:

1. Берет все `.zip` из `local_merge\archives`.
2. Распаковывает их в `local_merge\archive_merge_work`.
3. Ищет внутри архивов `results.tsv.gz` и `novel_overlay`.
4. Объединяет одинаковые novel-аллели между разными запусками.
5. Переписывает локальные allele ID на глобальные.
6. Собирает общий `results.tsv.gz`.
7. Собирает финальную `allele_profile_matrix.tsv.gz`.

Нормальный успешный конец выглядит примерно так:

```text
Merged 2012 unique novel alleles; remapped 2316 result rows; combined rows=1730450; conflicts=0.
```

Самое важное:

```text
conflicts=0
```

Если `conflicts=0`, значит явных конфликтов при объединении не найдено.

## 6. Где будут финальные файлы

После успешного запуска смотри папку:

```text
C:\Users\dmist\cgmlst_chatgpt\local_merge\global
```

Главные файлы:

```text
local_merge\global\results.tsv.gz
local_merge\global\allele_profile_matrix.tsv.gz
```

Дополнительные полезные файлы:

```text
local_merge\global\novel_overlay_global\
local_merge\global\novel_global_mapping.tsv
local_merge\global\novel_global_registry.tsv
local_merge\global\remapped_results\
local_merge\global\results_conflicts.tsv
```

`results.tsv.gz` - финальная таблица всех найденных локусов/аллелей.

`allele_profile_matrix.tsv.gz` - финальная матрица профилей: геномы по строкам, локусы по колонкам.

`novel_global_mapping.tsv` - соответствие локальных novel ID из архивов глобальным novel ID.

`results_conflicts.tsv` - файл конфликтов. Если всё хорошо, он пустой или содержит только заголовок.

## 7. Быстрая проверка результата

Проверь, что финальные файлы созданы:

```powershell
Test-Path .\local_merge\global\results.tsv.gz
Test-Path .\local_merge\global\allele_profile_matrix.tsv.gz
Test-Path .\local_merge\global\results_conflicts.tsv
```

Проверь размеры:

```powershell
Get-Item .\local_merge\global\results.tsv.gz
Get-Item .\local_merge\global\allele_profile_matrix.tsv.gz
Get-Item .\local_merge\global\results_conflicts.tsv
```

Посмотри первые строки матрицы:

```powershell
python -c "import gzip; p=r'.\local_merge\global\allele_profile_matrix.tsv.gz'; f=gzip.open(p,'rt',encoding='utf-8'); [print(next(f).rstrip()) for _ in range(5)]"
```

Посмотри первые строки результатов:

```powershell
python -c "import gzip; p=r'.\local_merge\global\results.tsv.gz'; f=gzip.open(p,'rt',encoding='utf-8'); [print(next(f).rstrip()) for _ in range(5)]"
```

Проверь конфликты:

```powershell
Get-Content .\local_merge\global\results_conflicts.tsv -TotalCount 20
```

Если там только заголовок или файл пустой по данным, это нормально. Если там есть строки конфликтов, их нужно отдельно смотреть.

## 8. Если запускаешь merge повторно

Лучше не использовать старый `work-dir`, потому что там могут остаться распакованные данные от прошлого запуска.

Вариант 1. Удалить старую рабочую папку:

```powershell
Remove-Item .\local_merge\archive_merge_work -Recurse -Force
```

Потом снова запустить основную команду.

Вариант 2. Использовать новый `work-dir`:

```powershell
python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work_002 `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

Я обычно предпочитаю вариант 2, потому что старые рабочие данные остаются для проверки.

## 9. Если архив только один

Команда та же самая:

```powershell
python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

С одним архивом глобальная унификация между разными машинами почти не нужна, но скрипт всё равно полезен: он пересобирает финальные `results.tsv.gz` и `allele_profile_matrix.tsv.gz` из архивных данных.

## 10. Частые проблемы

### `No archives found`

Проверь:

```powershell
Get-ChildItem .\local_merge\archives -Filter *.zip
```

Архивы должны лежать именно в `local_merge\archives`.

### `ref_loci.csv` не найден

Проверь:

```powershell
Test-Path .\ref_loci.csv
```

Если файла нет, нужно перенести его из подготовки схемы или заново выполнить подготовку схемы.

### `cgmlst_prep_dbs_alleles` не найден

Проверь:

```powershell
Test-Path .\cgmlst_prep_dbs_alleles
```

Если папки нет, локально нет каталога известных аллелей. Его нужно перенести или заново подготовить через `prepare_cgmlst.py`.

### `conflicts` больше 0

Это значит, что при объединении есть строки, которые нельзя однозначно совместить. Сначала открой:

```powershell
Get-Content .\local_merge\global\results_conflicts.tsv -TotalCount 50
```

Если конфликтов много, не используй финальную матрицу вслепую. Нужно отдельно разобрать, какие геномы/локусы конфликтуют.

### Не хватает места

Самые тяжелые места:

```text
local_merge\archives\
local_merge\archive_merge_work\
local_merge\global\
```

После успешной проверки финальных файлов можно удалить старые рабочие папки `archive_merge_work_*`, но архивы лучше оставить как исходные данные.

## 11. Минимальный чеклист

```text
[ ] cd C:\Users\dmist\cgmlst_chatgpt
[ ] активировать .venv
[ ] проверить cgmlst_prep_dbs_alleles
[ ] проверить ref_loci.csv
[ ] положить архивы в local_merge\archives
[ ] запустить merge_novel_overlays.py
[ ] убедиться, что conflicts=0
[ ] проверить local_merge\global\results.tsv.gz
[ ] проверить local_merge\global\allele_profile_matrix.tsv.gz
```

## 12. Самая короткая рабочая команда

```powershell
cd C:\Users\dmist\cgmlst_chatgpt
.\.venv\Scripts\Activate.ps1

python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

