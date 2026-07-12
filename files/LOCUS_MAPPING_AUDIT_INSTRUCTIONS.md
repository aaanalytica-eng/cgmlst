# Инструкция: визуальный mapping-аудит cgMLST локусов

Эта инструкция описывает локальный контроль результатов cgMLST после построения:

```text
local_merge/global/results.tsv.gz
local_merge/global/allele_profile_matrix.tsv.gz
local_merge/global/novel_overlay_global/
```

Главный скрипт:

```text
validate_locus_mapping.py
```

Он берет геномы из папки `genomes`, берет allele calls из `results.tsv.gz`, находит последовательности аллелей в базе cgMLST/novel overlay и проверяет, где эти аллели реально маппируются в FASTA генома.

## Что проверяет скрипт

Для каждого выбранного генома и каждого локуса из `results.tsv.gz` он пытается:

1. Взять `allele_id` для конкретного `genome + locus`.
2. Найти последовательность этого аллеля:
   - в `cgmlst_prep_dbs_alleles/<locus>.fasta`;
   - если там нет, в `local_merge/global/novel_overlay_global/<locus>.fasta`.
3. Найти эту последовательность в FASTA генома на обеих цепях:
   - `+`;
   - reverse-complement `-`.
4. Записать:
   - найденные координаты;
   - strand;
   - число exact-hit совпадений;
   - статус проверки;
   - возможные overlap между локусами.
5. Создать HTML-отчет для визуального просмотра.

## Важный смысл проверки

`allele_profile_matrix.tsv.gz` показывает только итоговый профиль:

```text
genome -> locus -> allele_id
```

Для mapping-аудита нужен именно:

```text
results.tsv.gz
```

Потому что в нем есть:

```text
genome
locus
allele_id
status
pident
qcov
strand
genome_start
genome_end
md5
qc_overall
note
```

Скрипт `validate_locus_mapping.py` использует `results.tsv.gz` как главный источник allele calls.

## Что нужно подготовить

Работай из папки проекта:

```powershell
cd C:\Users\dmist\cgmlst_chatgpt
```

Нужны файлы и папки:

```text
validate_locus_mapping.py
local_merge/global/results.tsv.gz
local_merge/global/novel_overlay_global/
cgmlst_prep_dbs_alleles/
genomes/
```

Папку `genomes` создай сам и положи туда несколько FASTA/FASTA.GZ геномов, которые хочешь проверить:

```text
genomes/
  SAMD00249070.bakta.fna.gz
  SAMD00291348.bakta.fna.gz
  ...
```

Имена геномов должны совпадать с колонкой `genome` в `results.tsv.gz` после удаления расширения:

```text
SAMD00249070.bakta.fna.gz -> SAMD00249070.bakta
```

Если какого-то генома из папки `genomes` нет в `results.tsv.gz`, это не авария. Он попадет в:

```text
missing_genomes.tsv
```

## Базовый запуск

Если геномы лежат в:

```text
.\genomes
```

и имеют расширение `.gz`, запускай:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit `
  --pattern "*.gz" `
  -r
```

Если геномы не сжатыые, например `.fna`, запускай:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit `
  --pattern "*.fna" `
  -r
```

Если у тебя разные расширения, можно запускать несколько раз в разные `--out-dir`, либо временно положить нужные файлы одного типа в отдельную папку.

## Проверить только один геном

Например:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit_SAMD00249070 `
  --genome-id SAMD00249070.bakta `
  --pattern "*.gz" `
  -r
```

Можно указать несколько геномов:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit_selected `
  --genome-id SAMD00249070.bakta `
  --genome-id SAMD00291348.bakta `
  --pattern "*.gz" `
  -r
```

## Ограничить число геномов

Для быстрой проверки первых 5 геномов:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit_test5 `
  --pattern "*.gz" `
  -r `
  --max-genomes 5
```

## Что появится на выходе

В папке:

```text
local_merge/mapping_audit/
```

будут файлы:

```text
report.html
mapping_audit.tsv
overlaps.tsv
missing_genomes.tsv
locus_mapping.bed
locus_mapping.gff3
```

## Главный файл для просмотра

Открой:

```text
local_merge\mapping_audit\report.html
```

В HTML будут:

1. Сводные счетчики.
2. Число проверенных геномов.
3. Число проверенных строк.
4. Число overlap.
5. Число геномов, отсутствующих в `results.tsv.gz`.
6. Таблица локусов с цветовой разметкой.

## Как читать audit_status

В `mapping_audit.tsv` и `report.html` есть колонка:

```text
audit_status
```

Возможные значения:

```text
PASS_EXACT
MULTIHIT_EXACT
FAIL_NO_EXACT_MAPPING
FAIL_ALLELE_NOT_FOUND
SKIP_NO_ALLELE
```

### PASS_EXACT

Аллель найден в геноме ровно один раз как exact match.

Это лучший вариант:

```text
allele sequence == fragment in genome
identity = 100%
coverage = 100%
```

### MULTIHIT_EXACT

Аллель найден в геноме больше одного раза как exact match.

Это не всегда ошибка, но повод посмотреть внимательнее:

```text
возможная дупликация
повтор
паралог
короткий/неспецифичный локус
```

### FAIL_NO_EXACT_MAPPING

В `results.tsv.gz` указан `allele_id`, но последовательность этого аллеля не нашлась exact match в FASTA генома.

Возможные причины:

```text
геномный FASTA не тот
имя генома совпало, но файл другой версии
локус был найден через расширение/коррекцию, а exact allele sequence отсутствует
ошибка в результатах
проблема со strand/координатами
```

Такие строки нужно смотреть вручную.

### FAIL_ALLELE_NOT_FOUND

`allele_id` есть в `results.tsv.gz`, но скрипт не смог найти саму последовательность аллеля:

```text
нет нужного locus.fasta в cgmlst_prep_dbs_alleles
нет нужного allele_id в FASTA
для novel-аллеля не передан --novel-overlay
novel_overlay_global отсутствует или неполный
```

### SKIP_NO_ALLELE

Строка в `results.tsv.gz` не содержит уверенного allele call.

Например статус:

```text
invalid
low_identity
genome_not_found
paralog
```

Такие строки не маппируются как allele sequence, потому что у них нет надежного `allele_id`.

## Как читать overlaps.tsv

Файл:

```text
overlaps.tsv
```

содержит пары локусов, чьи exact-mapping интервалы перекрываются в одном геноме/contig.

Колонки:

```text
genome
contig
left_locus
left_start
left_end
right_locus
right_start
right_end
overlap_bp
```

Если overlap много, это может указывать на:

```text
дублирующиеся локусы
паралоги
короткие повторяющиеся последовательности
ошибку сборки
ошибку annotation/mapping
```

## Как читать missing_genomes.tsv

Файл:

```text
missing_genomes.tsv
```

показывает геномы, которые есть в папке `genomes`, но отсутствуют в `results.tsv.gz`.

Это может быть нормально, если:

```text
ты положил в genomes лишние файлы
этот геном еще не был обработан cgmlst_run.py
RUN_ID/архив не тот
имя файла не совпадает с genome ID в results.tsv.gz
```

## BED и GFF3

Скрипт создает:

```text
locus_mapping.bed
locus_mapping.gff3
```

Эти файлы можно открыть в genome browser, например IGV/Artemis/JBrowse, чтобы визуально посмотреть расположение локусов.

## Важный нюанс про координаты

Координаты в `results.tsv.gz` могут относиться к промежуточному merged/pseudogenome представлению.

Поэтому `validate_locus_mapping.py` не доверяет только старым координатам. Он делает независимый exact-search последовательности аллеля в FASTA генома.

Это значит:

```text
главная проверка = найден ли allele sequence в genome FASTA
```

А координаты из `results.tsv.gz` сохраняются рядом как справочная информация:

```text
reported_start
reported_end
reported_strand
```

## Быстрая проверка после запуска

После запуска посмотри:

```powershell
Get-ChildItem .\local_merge\mapping_audit
```

Открыть первые строки TSV:

```powershell
Get-Content .\local_merge\mapping_audit\mapping_audit.tsv -TotalCount 5
Get-Content .\local_merge\mapping_audit\missing_genomes.tsv -TotalCount 20
Get-Content .\local_merge\mapping_audit\overlaps.tsv -TotalCount 20
```

Открыть HTML:

```powershell
start .\local_merge\mapping_audit\report.html
```

## Рекомендуемый порядок

1. Сначала проверь 1-2 генома:

```powershell
python validate_locus_mapping.py `
  --results .\local_merge\global\results.tsv.gz `
  --genomes-dir .\genomes `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --novel-overlay .\local_merge\global\novel_overlay_global `
  --out-dir .\local_merge\mapping_audit_test `
  --max-genomes 2 `
  --pattern "*.gz" `
  -r
```

2. Открой `report.html`.
3. Если все выглядит нормально, запускай на большем числе геномов.
4. Для подозрительных геномов запускай отдельный `--genome-id`.

## Что считать хорошим результатом

Хороший результат:

```text
много PASS_EXACT
мало или нет MULTIHIT_EXACT
мало или нет FAIL_NO_EXACT_MAPPING
missing_genomes.tsv пустой или содержит только ожидаемые лишние геномы
overlaps.tsv пустой или содержит объяснимые случаи
```

Если много `FAIL_NO_EXACT_MAPPING`, сначала проверь:

```text
те ли геномы лежат в genomes
совпадают ли имена файлов с results.tsv.gz
передан ли правильный --novel-overlay
используется ли правильный results.tsv.gz
```

