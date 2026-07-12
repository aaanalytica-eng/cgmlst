# cgMLST Pipeline — Подробное описание проекта

> Единое, самодостаточное описание пайплайна cgMLST-типирования геномов
> *Staphylococcus aureus* на базе **LexicMap** (BLAST-free). Документ охватывает
> идею, архитектуру, установку, использование и пошаговый разбор того, что
> происходит «под капотом» при запуске скрипта.

---

## Оглавление

1. [Идея и решаемая задача](#1-идея-и-решаемая-задача)
2. [Что такое cgMLST — краткая биологическая справка](#2-что-такое-cgmlst--краткая-биологическая-справка)
3. [Почему LexicMap, а не BLAST](#3-почему-lexicmap-а-не-blast)
4. [Высокоуровневая блок-схема пайплайна](#4-высокоуровневая-блок-схема-пайплайна)
5. [Структура проекта](#5-структура-проекта)
6. [Системные требования](#6-системные-требования)
7. [Установка](#7-установка)
8. [Подготовка базы данных (prepare_cgmlst.py)](#8-подготовка-базы-данных-prepare_cgmlstpy)
9. [Использование cgmlst_run.py — все команды и флаги](#9-использование-cgmlst_runpy--все-команды-и-флаги)
10. [Пошаговый разбор подкапотной работы](#10-пошаговый-разбор-подкапотной-работы)
11. [Избирательная валидация аллелей (stage validate)](#11-избирательная-валидация-аллелей-stage-validate)
12. [Новые аллели и overlay-слой](#12-новые-аллели-и-overlay-слой)
13. [Выходные артефакты](#13-выходные-артефакты)
14. [Типичные сценарии запуска](#14-типичные-сценарии-запуска)
15. [Дизайн-решения и их обоснование](#15-дизайн-решения-и-их-обоснование)
16. [Вспомогательные инструменты](#16-вспомогательные-инструменты)
17. [Производительность и метрики](#17-производительность-и-метрики)

---

## 1. Идея и решаемая задача

### Постановка задачи

Имеется набор собранных (assembled) бактериальных геномов в формате FASTA.
Нужно для **каждого генома** определить, **какой аллель** каждого из ~1861
консервативных локусов (генов) в нём присутствует. Результат — **аллельный
профиль**: таблица «геном × локус → номер аллеля», по которой далее считают
генетическое расстояние между штаммами, строят филогению, проводят эпидемическую
кластеризацию (вспышки, source tracing).

### Что делает cgMLST-аллель

Для конкретного локуса аллель — это нуклеотидная последовательность CDS
(coding sequence), удовлетворяющая ряду биологических ограничений:

| Свойство | Условие |
|---|---|
| Длина | кратна 3 (in-frame, без сдвига рамки) |
| Старт-кодон | ATG / GTG / TTG (бактериальные старты) |
| Стоп-кодон | TAA / TAG / TGA на конце |
| Внутренние стопы | отсутствуют (иначе frameshift / псевдоген) |
| Алфавит | только A, T, G, C (без N и ambiguity) |
| Длина vs база | в пределах ±9 п.о. от какого-либо известного аллеля |

Разные аллели одного локуса — это естественная вариабельность гена в популяции
(синонимичные и несинонимичные замены, инделы, короткие повторы).

### Подход проекта

1. **Поиск** локусов в геноме выполняет **LexicMap** (а не BLAST) — это даёт
   радикальное ускорение (поиск 1861×48 за ~15 секунд против часов BLAST).
2. **Идентификация** аллеля — по md5-хешу последовательности через LMDB-базу
   `md5(seq) → allele_id` (O(1)-lookup).
3. **Восстановление** последовательности — напрямую из генома по координатам
   хита (без промежуточного FASTA-файла).
4. **Точность выравнивания и расширение краев** добираются **parasail** (точное глобальное NW выравнивание против референсного аллеля) на стадиях edge extension (достраивание оборванных краев), rescue-стадиях и при валидации.
5. **Новые аллели** не мутируют каноническую схему cgmlst.org — они пишутся в
   отдельный overlay-слой (idempotent, безопасен для повторных прогонов).

---

## 2. Что такое cgMLST — краткая биологическая справка

**cgMLST** (core genome Multi-Locus Sequence Typing) — схема типирования, в
которой «коровные» (core) гены — это набор консервативных локусов,
присутствующих у подавляющего большинства штаммов вида. Для *S. aureus*
каноническая схема **cgmlst.org** содержит **1861 локус** (SACOL0001…
SACOL1861 и т.п.). Для каждого локуса существует база из тысяч аллелей,
прономенклатуренных целыми числами: `allele 1` — референс, `allele 2`,
`allele 3`, …

Вход пайплайна — сборки геномов (например, из NCBI Assembly). Выход — номер
аллеля на каждом локусе. Два генома с одинаковым набором аллелей генетически
близки; чем больше различающихся локусов — тем дальше родство.

---

## 3. Почему LexicMap, а не BLAST

| Аспект | BLAST | LexicMap |
|---|---|---|
| Скорость 1861×48 | часы | **~15 секунд** |
| Экстракция последовательности | ручной код по координатам | `lexicmap utils subseq` |
| Ориентация выдачи | зависит от цепи | всегда в ориентации запроса |
| Память | высокая | memory-mapped индекс |
| Поиск | BLASTN | seed-based с настраиваемыми k-мерами |

LexicMap — annotation/genome-search-движок (Shen et al.). Он индексирует
геномы в memory-mapped структуру и ищет по seed-and-extend эвристике. Его
слабое место — **gap placement** (расстановка гэпов может порождать артефактные
frameshift'ы). Поэтому в пайплайне LexicMap отвечает за **поиск/координаты**,
а точное выравнивание (когда нужна рамка считывания) делает **parasail** на
rescue-стадии. Это даёт «лучшее из двух миров»: скорость LexicMap + точность
полного динамического программирования там, где оно критично.

---

## 4. Высокоуровневая блок-схема пайплайна

```
            ┌─────────────────────────────────────────────┐
            │          genomes/*.fna  (сборки FASTA)      │
            └───────────────────────┬─────────────────────┘
                                    ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage 1: merge   фильтр контигов < 200 п.о.                 │
   │            слияние в псевдогеном, спейсер 10×N               │
   └──────────────────────────────┬───────────────────────────────┘
                                  ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage 2: index  lexicmap index → DBS_merged/                │
   │                  (memory-mapped индекс псевдогеномов)        │
   └──────────────────────────────┬───────────────────────────────┘
                                  ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage 3: search lexicmap search (-a, identity≥80%)          │
   │            Pass1-референс (1861 локус × allele 1) vs индекс  │
   └──────────────────────────────┬───────────────────────────────┘
                                  ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage 4: type   извлечение по координатам                   │
   │   ├─ edge extension (±9 п.о.) для оборванных концов          │
   │   ├─ QC (8 проверок)                                         │
   │   ├─ md5 → LMDB (каноническая + overlay)                     │
   │   ├─ known / novel_candidate / registered                    │
   │   └─ results.tsv + untyped_full.txt                          │
   └──────────────┬───────────────────────────────┬──────────────-┘
                  ▼                                ▼
   ┌──────────────────────────┐      ┌──────────────────────────┐
   │  Stage 5: pass2          │      │  Stage 6: pass3          │
   │  multi-allele (≤200/лок) │      │  multi-allele (≤500/лок) │
   │  для пар БЕЗ HSP         │      │  для low_identity пар    │
   │  чувствительные парам-ры │      │  чувствительные парам-ры │
   └────────────┬─────────────┘      └─────────────┬────────────┘
                └──────────┬───────────────────────┘
                           ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage 7: qc_rescue  parasail NW + SW                        │
   │            перевыравнивание для frameshift-восстановления    │
   └──────────────────────────────┬───────────────────────────────┘
                                  ▼
   ┌──────────────────────────────────────────────────────────────┐
   │  Stage validate (ОПЦИОНАЛЬНО: --validate / --stage validate) │
   │  избирательная валидация аллелей (parasail, read-only)       │
   └──────────────────────────────┬───────────────────────────────┘
                                  ▼
   ┌──────────────────────────┐   ┌──────────────────────────────┐
   │  Utility: profile        │   │  Utility: manifest           │
   │  матрица геномы × локусы │   │  run_manifest.json (sha256,  │
   │  → allele_profile_matrix │   │  тайминги, параметры)        │
   └──────────────────────────┘   └──────────────────────────────┘
```

**Примечание.** Стадия `subseq` (`lexicmap utils subseq`) в `all`-прогоне **не
выполняется** — `stage_type` извлекает последовательности напрямую из генома по
координатам (быстрее, без промежуточного FASTA). `subseq` можно запустить
отдельно (`--stage subseq`), если нужен standalone extracted FASTA для инспекции.

---

## 5. Структура проекта

```
cgmlst_u/
├── cgmlst_run.py                 # Главный пайплайн (~3 370 строк, 10 стадий)
├── prepare_cgmlst.py             # Подготовка БД: скачивание схемы + LMDB
├── subset_schema.py              # Эксперимент валидации novel-детекции
├── lexicmap.exe                  # LexicMap бинарник
├── requirements.txt              # Python-зависимости
│
├── ideology.md                   # Архитектура и идеология (краткий обзор)
├── INSTRUCTIONS.md               # Краткая инструкция по использованию
├── TECHNICAL_REPORT.md           # Технический отчёт
├── STEP_BY_STEP_GUIDE.md         # Пошаговое руководство
├── description.md                # ← ЭТОТ ФАЙЛ (подробное описание)
│
├── genomes/                      # Вход: сборки S. aureus (*.fna/.fasta/.fa/.fsa[.gz])
├── genomes_merged/               # Stage 1: слитые псевдогеномы
├── DBS_merged/                   # Stage 2: LexicMap индекс
├── cgmlst_prep_dbs_alleles/      # Аллельная база: 1861× {.fasta + .lmdb}
│   ├── SACOL0001.fasta
│   ├── SACOL0001.lmdb/           # {md5(seq) → allele_id}
│   ├── SACOL0002.fasta
│   ├── ...
│   └── ref_loci.csv              # схема локусов (в корне проекта)
├── cgmlst_prep_temp/             # Pass1-референс + временные файлы
│   └── 01/pass1_reference/
│       └── Staphylococcus_aureus_ref_downloaded_pass1.fasta
├── novel_overlay/                # Overlay-слой новых аллелей
│   ├── SACOLxxxx.fasta           # appended novel seqs
│   ├── SACOLxxxx.lmdb/           # {md5 → overlay_id}
│   └── SACOLxxxx.meta.json       # {canonical_max_id, next_overlay_offset}
│
├── res_merged.tsv                # Stage 3: сырой LexicMap search (Pass1)
├── results.tsv                   # Stage 4+: финальная таблица типирования
├── untyped_full.txt              # пары (genome, locus) без назначения
├── novel_alleles.tsv             # реестр зарегистрированных новых аллелей
├── allele_profile_matrix.tsv     # матрица профилей (genomes × loci)
├── validation_report.tsv         # Stage validate: отчёт валидации
└── run_manifest.json             # структурированный манифест прогона
```

---

## 6. Системные требования

| Компонент | Требование |
|---|---|
| ОС | Windows 10+, Linux, macOS |
| Python | ≥ 3.10 |
| Место на диске | ~5 GB (аллельная база ~94 MB + LexicMap-индекс ~3 GB) |
| Интернет | только для первичного скачивания схемы (`prepare_cgmlst`) |
| `lexicmap` | бинарник в корне проекта или в PATH |
| `makeblastdb` | только если в `prepare_cgmlst` нужны BLAST DB (опционально, можно `--skip-blast`) |

### Python-зависимости (`requirements.txt`)

```text
biopython>=1.81     # FASTA I/O, SeqIO
lmdb>=1.4           # md5 → allele_id key-value
requests>=2.28      # скачивание схемы (prepare_cgmlst)
urllib3>=1.26       # HTTP/TLS
tqdm>=4.64          # прогресс-бары
beautifulsoup4>=4.11 # парсинг cgmlst.org
lxml>=4.9           # backend для bs4
parasail>=1.3       # точное выравнивание (qc_rescue + validate)
```

---

## 7. Установка

```bash
# 1. Перейти в каталог проекта
cd cgmlst_u

# 2. Виртуальное окружение
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/macOS

# 3. Зависимости
pip install -r requirements.txt
# либо вручную:
pip install biopython lmdb requests beautifulsoup4 lxml tqdm urllib3 parasail

# 4. Проверить LexicMap
.\lexicmap.exe version
```

`lexicmap.exe` должен лежать в корне проекта (по умолчанию пайплайн ищет его
там через `SCRIPT_DIR / "lexicmap.exe"`). На Linux/macOS переименуйте/сделайте
символическую ссылку `lexicmap` или положите в PATH.

---

## 8. Подготовка базы данных (prepare_cgmlst.py)

Перед первым типированием один раз для вида готовится аллельная база.
`prepare_cgmlst.py` скачивает с **cgmlst.org** схему (ref_loci.csv + FASTA
аллелей) и для каждого локуса строит LMDB `md5(seq) → allele_id`. Дополнительно
качается глобальный **Pass1-референс** (allele 1 всех локусов) с GitHub.

### Командная строка (subcommands)

```bash
# Подкоманды (модульные шаги)
python prepare_cgmlst.py schema   --schema Staphylococcus_aureus   # только FASTA
python prepare_cgmlst.py build-lmdb --db-dir ./cgmlst_prep_dbs_alleles  # LMDB из FASTA
python prepare_cgmlst.py build-blast --db-dir ./cgmlst_prep_dbs_alleles # BLAST DB (опц.)
python prepare_cgmlst.py pass1 --schema Staphylococcus_aureus          # Pass1-референс

# Плоский интерфейс — всё сразу (поведение по умолчанию)
python prepare_cgmlst.py --schema "Staphylococcus aureus"
```

### Через главный скрипт (обёртка)

```bash
python cgmlst_run.py --prepare-cgmlst \
    --schema "Staphylococcus aureus" \
    --skip-blast --skip-pass1-blast
```

`--prepare-cgmlst` — **standalone**-шаг: скачивает схему + строит LMDB и
**выходит** (`sys.exit(0)`), не падая в типирование. Это предотвращает случайный
запуск полного анализа сразу после подготовки.

### Результат подготовки

- `cgmlst_prep_dbs_alleles/SACOLxxxx.fasta` — аллели локуса (заголовки `>1`, `>2`, …)
- `cgmlst_prep_dbs_alleles/SACOLxxxx.lmdb/` — LMDB `md5(seq) → allele_id`
- `ref_loci.csv` — таблица локусов (Locus, Gene, Start, Length, Product, Alleles)
- `cgmlst_prep_temp/01/pass1_reference/Staphylococcus_aureus_..._pass1.fasta` — Pass1-референс

---

## 9. Использование cgmlst_run.py — все команды и флаги

### 9.1. Полный прогон (рекомендуемый запуск)

```bash
python cgmlst_run.py --genomes-dir ./genomes --register-novel
```

Запускает все стадии `merge → index → search → type → pass2 → pass3 →
qc_rescue → profile → manifest`. С `--register-novel` новые аллели пишутся в
overlay и регистрируются в `novel_alleles.tsv`.

### 9.2. Выбор стадии (`--stage`)

```text
--stage {all, merge, index, search, subseq, type, pass2, pass3,
         qc_rescue, validate, profile, manifest}
```

| Стадия | Что делает | Часть `all`? |
|---|---|---|
| `merge` | слияние контигов в псевдогеном | ✅ |
| `index` | `lexicmap index` | ✅ |
| `search` | `lexicmap search` (Pass1 референс vs индекс) | ✅ |
| `subseq` | `lexicmap utils subseq` (отдельный extracted FASTA) | ❌ опционально |
| `type` | типирование: извлечение + QC + LMDB-lookup | ✅ |
| `pass2` | multi-allele rescue для no-HSP пар | ✅ |
| `pass3` | multi-allele rescue для low_identity пар | ✅ |
| `qc_rescue` | parasail NW+SW для frameshift-восстановления | ✅ |
| `validate` | избирательная валидация аллелей (parasail, read-only) | ❌ opt-in |
| `profile` | матрица профилей | ✅ |
| `manifest` | `run_manifest.json` | ✅ |

### 9.3. Полный список флагов

**Пути (значения по умолчанию):**

| Флаг | По умолчанию | Назначение |
|---|---|---|
| `--genomes-dir` | `./genomes` | входные сборки FASTA |
| `--merged-dir` | `./genomes_merged` | слитые псевдогеномы |
| `--index-dir` | `./DBS_merged` | LexicMap-индекс |
| `--ref-fasta` | `cgmlst_prep_temp/01/pass1_reference/Staphylococcus_aureus_..._pass1.fasta` | Pass1-референс |
| `--alleles-dir` | `./cgmlst_prep_dbs_alleles` | FASTA + LMDB аллелей |
| `--search-out` | `./res_merged.tsv` | сырой search-вывод |
| `--subseq-out` | `./extracted.fasta` | standalone subseq-вывод |
| `--output` | `./results.tsv` | финальная таблица типирования |
| `--untyped` | `./untyped_full.txt` | нетипированные пары |
| `--ref-loci` | `./ref_loci.csv` | схема локусов |
| `--matrix-out` | `./allele_profile_matrix.tsv` | матрица профилей |
| `--manifest-out` | `./run_manifest.json` | манифест прогона |

**Параметры:**

| Флаг | По умолч. | Назначение |
|---|---|---|
| `--min-contig` | 200 | мин. длина контига (более короткие отбрасываются) |
| `--min-identity` | 90.0 | мин. percent identity для принятия хита |
| `--min-genome-typing` | 70.0 | порог % типирования генома → WARNING (не фейлит прогон); `0` отключает |
| `--workers` | 1 | воркеры для параллельного `type` (1 = serial) |
| `--chunk-size` | 50 | геномов на воркер-чанк (меньше = ниже пик RAM) |
| `--force` | off | перезаписывать существующие merged-файлы |

**Новые аллели:**

| Флаг | По умолч. | Назначение |
|---|---|---|
| `--register-novel` | off | регистрировать новые QC-PASS аллели в overlay |
| `--novel-trust-catalog-qc` | **on** | принимать novel-аллели, чей дефект QC терпит и каталог (без двойных стандартов) |
| `--no-novel-trust-catalog-qc` | — | строгий QC для всех novel (любой FAIL → invalid) |
| `--novel-registry` | `./novel_alleles.tsv` | TSV-реестр новых аллелей |
| `--novel-overlay-dir` | `./novel_overlay` | директория overlay (FASTA + LMDB + meta) |
| `--novel-warn-identity` | 70 | WARNING если novel identity к allele 1 < порога |

**Валидация (parasail, read-only):**

| Флаг | По умолч. | Назначение |
|---|---|---|
| `--validate` | off | запустить `stage_validate` между qc_rescue и profile |
| `--validate-n` | 200 | число строк выборки (0 = весь пул кандидатов) |
| `--validate-seed` | 42 | seed RNG (детерминированный сэмпл) |
| `--validate-identity` | 95.0 | мин. identity % для PASS |
| `--validate-coverage` | 90.0 | мин. coverage % каталог-аллеля |
| `--validate-window` | 5000 | полу-окно (п.о.) вокруг координат до эскалации на full-genome |
| `--validate-report` | `./validation_report.tsv` | отчёт |

**Подготовка БД:**

| Флаг | Назначение |
|---|---|
| `--prepare-cgmlst` | запустить `prepare_cgmlst.py` (затем exit) |
| `--schema` | имя схемы (по умолч. `Staphylococcus aureus`) |
| `--skip-blast` | `--skip-blast` → prepare_cgmlst |
| `--skip-pass1-blast` | `--skip-pass1-blast` → prepare_cgmlst |

### 9.4. Примеры (из `--help`)

```bash
# Полный пайплайн
python cgmlst_run.py --genomes-dir ./genomes --ref-fasta pass1.fasta

# Отдельная стадия
python cgmlst_run.py --stage merge --genomes-dir ./genomes
python cgmlst_run.py --stage index
python cgmlst_run.py --stage search
python cgmlst_run.py --stage subseq
python cgmlst_run.py --stage type
python cgmlst_run.py --stage pass2
python cgmlst_run.py --stage pass3
python cgmlst_run.py --stage qc_rescue
python cgmlst_run.py --stage profile

# Подготовка БД
python cgmlst_run.py --prepare-cgmlst --schema "Staphylococcus aureus" \
    --skip-blast --skip-pass1-blast
```

---

## 10. Пошаговый разбор подкапотной работы

Ниже — что именно происходит в каждой стадии, в порядке выполнения при
`--stage all`. Координаты в `results.tsv` — **1-индексные включающие**
(как у lexicmap/BLAST).

### Stage 1 — `merge` (слияние контигов)

**Цель:** превратить сборку из множества контигов в один «псевдогеном».

```
genomes/X.fna  →  genomes_merged/X.fna
[contig1, contig2, ...]  →  contig1 + "NNNNNNNNNN" + contig2 + "NN..." + ...
```

**Что делает `stage_merge`:**
1. Сканирует `--genomes-dir` на геномные FASTA: `*.fna *.fasta *.fa *.fsa`
   и их gzip-варианты `*.fna.gz *.fasta.gz *.fa.gz *.fsa.gz` (декомпрессия
   прозрачная). Файлы FASTQ (`*.fastq` / `*.fq`, в т.ч. `.gz`) **не
   принимаются** — пайплайн типирует сборки, а не сырые риды. Имя генома
   берётся без расширения, поэтому `X.fna` и `X.fna.gz` дают один и тот же id.
2. Для каждого файла: читает все записи (через `Bio.SeqIO`).
3. Фильтрует контиги короче `--min-contig` (200 п.о. по умолчанию) — они
   отбрасываются (пишется примечание в описание записи).
4. Сливает оставшиеся контиги через спейсер `"N"*10`. Десять N достаточно,
   чтобы разорвать cross-contig выравнивания без раздувания генома.
5. Пишет один FASTA с заголовком `>X [merged: ctg1+ctg2+...]`.
6. Если merged-файл уже существует и не задан `--force` — пропускает с ошибкой
   (защита от случайной перезаписи).

**Почему именно так:** один псевдогеном на геном упрощает координатную
адресацию и экстракцию. Спейсер из N разрывает любые случайные выравнивания,
переходящие через границу контигов (которых в реальности нет в геноме).

### Stage 2 — `index` (LexicMap-индекс)

```bash
lexicmap index -I genomes_merged/ -O DBS_merged/
```

LexicMap строит memory-mapped индекс всех псевдогеномов. Дальше поиск идёт по
этому индексу — без повторного чтения FASTA. Индекс переиспользуется между
несколькими поисками (Pass1, Pass2, Pass3).

### Stage 3 — `search` (Pass1)

```bash
lexicmap search -d DBS_merged/ pass1.fasta \
    -o res_merged.tsv \
    --min-qcov-per-hsp 70 \
    --align-min-match-pident 80 \
    -a          # ← добавить колонки qseq/sseq с последовательностями
```

**Pass1-референс** — это FASTA, где на каждый локус приходится по одной записи
(allele 1 = референс). LexicMap ищет все 1861 референсов против индекса
48 геномов за ~15 секунд. Флаг `-a` добавляет в TSV колонки с выровненными
последовательностями (`qseq` — референс, `sseq` — геномный HSP).

`res_merged.tsv` содержит для каждого хита: `query` (локус), `sgenome` (геном),
`pident`, `qcovHSP`, `qlen`, `alenHSP`, `sstr` (+/-), `qstart/qend`,
`sstart/send` и т.д. Колонки `qseq`/`sseq` — это **pre-typing HSP**
(важный нюанс, см. Stage validate).

### Stage 4 — `type` (ядро типирования)

Самая содержательная стадия. Для **каждой строки** `res_merged.tsv` вызывается
`_type_one_hit`, которая:

**4.1. Порог идентичности.** Если `pident < --min-identity` (90%) → строка
помечается `status=low_identity` (позже её попробует спасти Pass3).
Если генома нет в merged-каталоге → `status=genome_not_found`.

**4.2. Извлечение последовательности по координатам:**
```python
seq = genome_seq[sstart-1 : send]      # 1-индексные → 0-индексный срез
if sstr == "-":
    seq = rc(seq)                        # всегда в ориентации референса
```
LexicMap всегда сообщает `sstart < send`; ориентация живёт только в `sstr`.
После RC последовательность оказывается в ориентации запроса (референса) — это
ключевое свойство, проверенное на тысячах хитов.

**4.3. Edge Extension (достраивание краев гена).** Если BLAST-free хит короче референса (`alenHSP < qlen`), края последовательности могут быть усечены. Процесс достраивания краев выполняется следующим образом:

1. **Определение дефицита и пороги:** Вычисляются дефициты выравнивания слева (`qstart - 1`) и справа (`qlen - qend`). Достраивание запускается только тогда, когда хотя бы один дефицит больше 0, но строго меньше **16 п.о.** (`NW_EDGE_THRESHOLD`). Если дефицит с любой стороны превышает или равен 16 п.о., расширение отклоняется, чтобы избежать некорректных выравниваний.
2. **Экстракция расширенного окна:** Извлекается расширенный геномный локус с фланкирующим запасом `flank_margin = 16`. Координаты сдвигаются с учетом направления цепи (`+` или `-`). Полученный кандидатный фрагмент разворачивается в обратный комплемент (RC) при `sstr == '-'`.
3. **Глобальное NW-выравнивание:** Выполняется глобальное выравнивание Needleman-Wunsch фрагмента генома против референсного аллеля (allele 1) с помощью `parasail.nw_trace` (штраф за открытие гэпа 5, за продление 1, матрица dnafull).
4. **Проекция на референс (CIGAR):** На основе полученной CIGAR-строки восстанавливается последовательность:
   - **Удаление флангов:** Лидирующие и хвостовые вставки в запрос (`I`), находящиеся за пределами референсного аллеля, отбрасываются как мусорные фланги расширенного окна.
   - **Сохранение внутренних инсерций:** Все внутренние вставки генома относительно референса сохраняются. Это необходимо для последующей биологической проверки рамки считывания и длины в `qc_extracted`.
   - **Блокировка делеций референса:** Любые делеции со стороны референса (`D`), приводящие к пробелам в выравнивании генома, вызывают отмену расширения (возвращается `None`), так как это указывает на структурные изменения.
5. **Маппинг абсолютных координат:** Вычисленные 0-индексные относительные координаты спроецированного сегмента переводятся обратно в 1-индексные абсолютные координаты генома:
   - Для цепи `+`: `(window_start + first_query_pos, window_start + last_query_pos)`
   - Для цепи `-`: `(window_end - last_query_pos, window_end - first_query_pos)`
6. **Совместимый Fallback:** Если библиотека `parasail` не установлена в окружении или референсный аллель локуса не удалось загрузить, пайплайн автоматически переключается на старый эвристический алгоритм `extract_with_edge_extension`. Этот алгоритм пошагово (±3, ±6, ±9 п.о.) расширяет окно в геноме и сверяет концевые триплеты со стартовыми/стоповыми кодонами локуса из базы данных. Если же `parasail` доступен, но NW-выравнивание отклонило расширение (например, из-за делеций), эвристический поиск не запускается, предотвращая ложноположительные результаты.

**4.4. QC (8 проверок через `qc_extracted`):**

| Проверка | Full CDS | Fragment |
|---|---|---|
| `qc_query_covered` | qstart=1 AND qend=qlen | ✅ |
| `qc_len_ok` | длина ∈ ±9 п.о. от любого известного аллеля (multi-allele scan gate) | ✅ |
| `qc_no_ambig` | только A,T,G,C | ✅ |
| `qc_in_frame` | len % 3 == 0 | ✅ |
| `qc_start_codon` | старт-кодон в БД (FWD или RC) | SKIP |
| `qc_stop_codon` | стоп-кодон в БД | SKIP |
| `qc_no_internal_stop` | нет внутренних стопов | SKIP |

Локусы делятся на два класса:
- **Full CDS** (≈900/1861): хотя бы у одного аллеля валидные ATG+STOP → все
  7 проверок активны.
- **Fragment** (≈961/1861): ни у одного аллеля нет полных кодонов → проверки
  кодонов SKIPаются (рамка считывания не определена).

**Strand-aware codon checking:** для Full CDS собираются старт/стоп-кодоны
allele 1 на обеих цепях, выбирается ориентация, где есть и ATG, и STOP.

**Catalog-relaxed QC (`--novel-trust-catalog-qc`, on по умолчанию):** если
какую-то проверку фейлит хотя бы один каталогный аллель локуса, эта проверка
считается «терпимой» и для novel-кандидатов понижается FAIL →
`PASS:catalog_relaxed`. Идея: нет двойных стандартов — если каталог уже
терпит дефект, новому аллелю нельзя отказывать по тому же критерию.

**4.5. Идентификация аллеля (md5 → LMDB):**
```python
md5_f = md5(seq)               # md5 от uppercase-последовательности
md5_r = md5(rc(seq))
allele_id = lmdb.get(md5_f) or lmdb.get(md5_r)        # каноническая LMDB
if not allele_id:
    allele_id = overlay_lookup(md5_f) or overlay_lookup(md5_r)  # overlay
```
LMDB — key-value `md5(seq) → allele_id`, открытое как memory-mapped
point-lookup (review №5: O(1)-get без выгрузки всей базы в dict).

**4.6. Итоговый статус строки:**
- `known` — md5 найден в LMDB → присвоен `allele_id`.
- `novel_candidate` — QC PASS, но md5 не найден → кандидат на новое (если
  `--register-novel`, регистрируется).
- `invalid` — QC FAIL → записываются причины в `note`.
- `low_identity` / `genome_not_found` — см. 4.1.

**4.7. Параллелизм (`--workers`, `--chunk-size`).** При `workers>1` геномы
бьются на чанки по `chunk_size`, каждый чанк обрабатывается отдельным воркером
в process pool. Это ограничивает пиковую RAM размером чанка × размер генома.
По умолчанию `workers=1` — серийный режим (старое поведение).

**4.8. Предупреждение по геному.** Если геном типирован ниже
`--min-genome-typing` (70% по умолчанию) → WARNING (возможен чужой вид или
плохая сборка). Прогон **не фейлится**. `0` отключает проверку.

### Stage 5 — `pass2` (multi-allele no-HSP rescue)

Для пар `(genome, locus)`, где в Pass1 **вообще не было хита** (не QC-фейлы, а
полное отсутствие):

1. Из `untyped_full.txt` берутся пары, отсутствующие в `results.tsv`.
2. Для уникальных локусов строится **multi-allele reference**: до **200 аллелей**
   на локус из FASTA-базы. Заголовки вида `>{locus}_a{count}`
   (парсятся обратно через `parse_allele_query`).
3. Чувствительный поиск:
   ```
   lexicmap search -d DBS_merged/ pass2_reference.fasta \
       -o res_pass2.tsv \
       -q 70 -i 70 -p 13 -P 14 --seed-max-gap 100 --seed-max-dist 2000 -a
   ```
4. Извлечение через `lexicmap utils subseq` → `extracted_pass2.fasta`.
5. Для каждой найденной пары: QC + LMDB-lookup (каноническая → overlay).
6. Найденные известные → дописываются в `results.tsv` как `known`.
7. novel (при `--register-novel`) → регистрируются симметрично `stage_type`.

**Идея:** allele 1 (референс) может быть слишком далёк от популяции. Если
искать по 200 аллелям, какой-то из них точно ближе и LexicMap его находит.

### Stage 6 — `pass3` (multi-allele low_identity rescue)

Для пар со `status=low_identity` (`pident` чуть ниже 90% порога):

1. До **500 аллелей** на локус (больше охват → больше шанс попасть).
2. Те же чувствительные параметры, что в Pass2.
3. Правильный аллель находится через LMDB, статус меняется на `known`.

**Классический пример:** локус SACOL0861 — allele 1 даёт pident < 90% у всех
48 геномов, но multi-allele поиск находит для каждого свой известный аллель.

### Stage 7 — `qc_rescue` (parasail re-alignment)

LexicMap — k-мерная эвристика, его gap placement может создавать артефактные
frameshift'ы (сдвиги рамки). Parasail делает точное динамическое
программирование:

**Алгоритм `stage_qc_rescue`:**
1. Отбирает строки с QC-фейлами, связанными со сдвигом рамки (mod ≠ 0 и т.п.).
2. Для каждой через `_do_rescue` в двух режимах:
   - **NW (Needleman-Wunsch)** — глобальное выравнивание, исправляет смещённые
     гэпы (`align_mode='nw'`).
   - **SW (Smith-Waterman)** — локальное выравнивание, для крупных инделов и
     усечений (`align_mode='sw'`).
3. `rebuild_seq` собирает query-последовательность из CIGAR (выкидывает
   insertion'ы).
4. Повторный QC + LMDB-lookup → `known` или `novel_candidate` (→ регистрация
   при `--register-novel`).

Параметры parasail: gap_open=5, gap_extend=1, матрица dnafull. Результат:
сотни frameshift-локусов спасены (значимая доля от кандидатов).

### Stage `profile` (матрица профилей)

`stage_profile_matrix` строит матрицу: **строки — геномы, колонки — локусы
(в порядке `ref_loci.csv`), ячейка — `allele_id`**.

- Статусы `known`/`registered`/`novel_candidate` учитываются (их allele_id идёт
  в матрицу).
- Считается `typed_pct` и `typed_count` на геном.
- Колонка `short_name` — сокращённое имя генома для удобства чтения.

### Stage `manifest` (JSON-манифест)

`stage_manifest` пишет `run_manifest.json` — машиночитаемый отчёт о прогоне:
- `pipeline_version` (1.1.0), `schema`, `created_utc`
- `run_params` (какие флаги были активны)
- `inputs`: пути + **sha256** всех геномов, ref_fasta, alleles_dir
- `outputs`: мета (путь, sha256, размер, mtime) каждого артефакта
- `results_summary`: typed/total, typing %, число геномов

Манифест — для воспроизводимости и аудита: по sha256 входов можно доказать,
что два прогона делались на идентичных данных.

---

## 11. Избирательная валидация аллелей (stage validate)

**Опциональная read-only** стадия. Не мутирует `results.tsv` — только пишет
отчёт `validation_report.tsv`. Запускается либо как `--stage validate`
(отдельный прогон), либо включается флагом `--validate` внутри полного `all`.

### Идея

Подтвердить, что назначенные аллели действительно присутствуют в геноме и
гомологичны каталогу — двумя независимыми шагами выравнивания через **parasail**.

### Алгоритм (`stage_validate` + `_validate_row`)

**0. Формирование пула кандидатов.** Из `results.tsv` берутся строки со
статусом, реально назначающим аллель (исключаются `low_identity`,
`genome_not_found`, `novel_candidate`, строки с пустым `allele_id`).

**1. Детерминированный сэмпл.** `random.Random(seed).sample(pool, n)` —
повторный прогон с тем же seed даёт тот же набор строк. `--validate-n 0` =
валидировать весь пул.

**2. Ленивая загрузка геномов.** Грузятся только нужные для сэмпла геномы.

**3. Для каждой строки — два шага:**

**Шаг 1: каталог-аллель → геном.**
- Загружается референсная последовательность аллеля (из канонической FASTA или
  из overlay, если статус `registered`).
- Берётся окно вокруг заявленных координат `[gs, ge]` (`--validate-window`,
  5000 п.о. по умолчанию).
- `parasail.sw_trace(ref_seq, window)` → identity (matches/qspan) и coverage
  (qspan/len(ref)).
- Считается IoU перекрытия интервала хита с заявленным `[gs, ge]`.
- PASS если identity ≥ `--validate-identity` (95) AND coverage ≥
  `--validate-coverage` (90) AND IoU ≥ 50%.
- При FAIL — **эскалация** на full-genome (forward + RC), берётся лучший хит.

**Шаг 2: реконструированный аллель → каталог-аллель (подтверждение гомологии).**
- **Реконструкция** из координат: `rseq = genome[gs-1:ge]` (+ RC при strand='-').
  Именно так типирование и получало последовательность; реконструкция
  точно воспроизводит хранящийся md5.
- **md5-shortcut:** если `md5(rseq) == md5(ref)` или `md5(rseq) == md5(rc(ref))`
  → 100% identity, без выравнивания (быстрый путь для большинства строк).
- **Иначе SW + NW** выравнивание `rseq` против `ref_seq`, берётся
  `max(sw_id, nw_id)`. PASS если ≥ порога.

**Почему реконструкция, а не `sseq`:** колонка `sseq` из `res_merged.tsv`
(флаг `-a`) и вывод `utils subseq` — это **pre-typing HSP** (до edge extension
и до LMDB-идентификации), а не типизированный аллель. Эмпирически проверено:
`results.length ≠ alenHSP`, md5 `sseq` совпадает с сохранённым md5 только у части
строк. Только реконструкция из координат воспроизводит именно то, что было
затипировано.

**Колонка `extended`** — это **булев флаг** (расширены ли границы), а не
последовательность. Это была ключевая ловушка при первой реализации Шага 2
(NW по булеву значению давал ~20% identity → 200/200 FAIL); переход к
реконструкции из координат решил проблему.

**Итоговый verdict:** `PASS` если оба шага прошли; `FAIL` если любой провален;
`ERROR` при исключении (например, генома нет в merged).

### Отчёт `validation_report.tsv`

```
genome  locus  allele_id  status  ref_len
step1_level  step1_identity  step1_coverage  step1_coord_overlap  step1_pass
step2_method  step2_identity  step2_pass
verdict  detail
```
- `step1_level`: `window` или `full` (эскалация).
- `step2_method`: `md5_shortcut` / `sw_nw` / `reconstruct` (координаты невалидны).

### Реальные метрики (48 геномов, выборка 200, seed=42)

- **PASS=199, FAIL=1, ERROR=0**
- step2_method: md5_shortcut=197, sw_nw=2, reconstruct=1
- Единственный FAIL — строка с пустыми координатами (`gs=0 ge=0`) — артефакт
  исходных данных, валидатор корректно его флагает.

---

## 12. Новые аллели и overlay-слой

### Принцип overlay

**Каноническая схема cgmlst.org (`cgmlst_prep_dbs_alleles/*.fasta + *.lmdb`)
никогда не мутируется.** Новые аллели пишутся в отдельный overlay-каталог
(`--novel-overlay-dir`, по умолчанию `./novel_overlay`):

```
novel_overlay/
├── SACOLxxxx.fasta       # appended novel seqs
├── SACOLxxxx.lmdb/       # {md5(seq) → overlay_id}
└── SACOLxxxx.meta.json   # {canonical_max_id, next_overlay_offset}
```

**Overlay-ID** = `canonical_max_id + offset` (offset стартует с 1).
`canonical_max_id` пинится при первой регистрации → ID стабильны даже если
каноническая схема потом обновится.

### Регистрация (`register_novel_allele`)

При `--register-novel` для novel-кандидата:
1. **Дивергенция vs allele 1:** WARNING если identity < `--novel-warn-identity`
   (70%) — возможен mis-alignment, контаминация или высоковариабельный локус.
2. **Idempotence:** если md5 уже в overlay → возвращается существующий ID
   (повторные прогоны на тех же геномах идемпотентны).
3. **Process-safe:** назначение offset'а сериализовано через atomic-mkdir lock
   (`_novel_overlay_lock`) — два параллельных прогона не получат один offset.
   Double-checked locking: повторная проверка idempotence внутри блокировки.
4. **Запись:** append в overlay FASTA (`>ID [novel from GENOME date=...]`),
   put в overlay LMDB, bump `next_overlay_offset` в meta, append в реестр
   `novel_alleles.tsv`.
5. **Кэш:** в памяти хранится только allele 1 локуса + max_id + meta (не тысячи
   последовательностей).

### Симметрия на всех стадиях

novel-логика одинакова в `stage_type`, `stage_pass2`, `stage_pass3`,
`stage_qc_rescue`: кандидат проходит `qc_extracted` (с catalog-relaxed), затем
или находится в LMDB/overlay (`known`/`registered`), или регистрируется
(`registered`). Это сделано осознанно — нет рассинхрона между стадиями.

### Порядок lookup

```
md5_f в канонической LMDB?  → known (canonical allele_id)
   ↓ нет
md5_r (RC) в канонической?  → known
   ↓ нет
md5_f в overlay LMDB?       → known/registered (overlay_id)
   ↓ нет
md5_r в overlay?            → known/registered
   ↓ нет  (и --register-novel)
register_novel_allele       → registered, новый overlay_id
```

---

## 13. Выходные артефакты

### `results.tsv` — главная таблица типирования

Заголовок (21 колонка):
```
genome  locus  allele_id  status  length
pident  qcov  extended  strand  genome_start  genome_end  md5
qc_overall  qc_query_covered  qc_len_ok  qc_no_ambig  qc_in_frame
qc_start_codon  qc_stop_codon  qc_no_internal_stop  note
```

- `allele_id` — номер аллеля (`known`/`registered`) или пусто.
- `status` — `known` / `registered` / `novel_candidate` / `invalid` /
  `low_identity` / `genome_not_found`.
- `extended` — **булев** флаг (было ли edge-extension).
- `genome_start/genome_end` — **1-индексные включающие** координаты в геноме.
- `md5` — `md5(seq.upper())` (обычный MD5, не strand-canonical).
- QC-колонки — `PASS`/`FAIL:...`/`SKIP:fragment`/`PASS:catalog_relaxed`.

### `allele_profile_matrix.tsv` — матрица профилей

```
genome  short_name  typed_pct  typed_count  SACOL0001  SACOL0002  ...
GCA_...  GCA_...     98.4%      1832        1          3          ...
```

### `novel_alleles.tsv` — реестр новых аллелей

```
locus  allele_id  genome  pident  qcov  length  md5  date  warning
```

### `untyped_full.txt`

Пары `genome\tlocus`, которым не назначен аллель (для Pass2/Pass3/qc_rescue).

### `validation_report.tsv` — отчёт stage validate

(см. раздел 11).

### `run_manifest.json`

Структурированный JSON: версия пайплайна, параметры, sha256 входов/выходов,
сводка типирования (для аудита и воспроизводимости).

### Временные артефакты

- `res_merged.tsv`, `res_pass2.tsv`, `res_pass3.tsv` — сырые LexicMap search.
- `pass2_reference.fasta`, `pass3_reference.fasta` — multi-allele референсы.
- `extracted_pass2.fasta`, `extracted_pass3.fasta` — subseq-вывод.
- `DBS_merged/` — LexicMap-индекс.

---

## 14. Типичные сценарии запуска

### 14.1. Первый полный прогон на новом наборе геномов

```bash
# (один раз) подготовка БД
python cgmlst_run.py --prepare-cgmlst --schema "Staphylococcus aureus" \
    --skip-blast --skip-pass1-blast

# полный прогон с регистрацией новых аллелей + валидацией
python cgmlst_run.py --genomes-dir ./genomes --register-novel --validate
```

### 14.2. Перетипирование после добавления геномов

```bash
# добавить новые .fna в genomes/, затем
python cgmlst_run.py --stage merge --force   # переслить с учётом новых
python cgmlst_run.py --stage all
```
(overlay уже содержит ранее зарегистрированные novel-аллели — они найдутся как
known, повторной регистрации не будет.)

### 14.3. Только валидация существующих результатов

```bash
python cgmlst_run.py --stage validate --validate-n 500 --validate-seed 7
```

### 14.4. Параллельное типирование большого числа геномов

```bash
python cgmlst_run.py --stage type --workers 8 --chunk-size 25 --register-novel
```

### 14.5. Standalone extracted FASTA (для инспекции)

```bash
python cgmlst_run.py --stage subseq
# → extracted.fasta с HSP-последовательностями
```

### 14.6. Эксперимент валидации novel-детекции (`subset_schema.py`)

```bash
# 1. Создать подмножество схемы (удалить ~5% аллелей из 100 локусов)
python subset_schema.py make \
    --src cgmlst_prep_dbs_alleles --dst test_schema_subset \
    --results results.tsv --n-loci 100 --frac 0.05 \
    --keep-allele1 --golden golden.json --seed 42

# 2. Прогнать на подмножестве
python cgmlst_run.py --stage type --register-novel \
    --alleles-dir test_schema_subset \
    --novel-overlay-dir novel_overlay_after \
    --output results_after.tsv

# 3. Сравнить before vs after
python subset_schema.py verify \
    --before results.tsv --after results_after.tsv \
    --golden golden.json --report report.json
```
Ожидание: удалённые аллели детектируются как novel/registered с тем же md5,
остальные (контрольная группа) не меняются.

---

## 15. Дизайн-решения и их обоснование

| Решение | Почему так |
|---|---|
| **LexicMap вместо BLAST** | поиск 1861×48 за 15 с вместо часов; встроенная экстракция; mmap-индекс |
| **Извлечение по координатам, без subseq-файла** | `stage_type` срезает геном напрямую — быстрее, нет промежуточного FASTA. `subseq` оставлен только для standalone-инспекции |
| **Обычный md5, не strand-canonical** | все аллели в одной ориентации, subseq/reconstruction всегда в ориентации референса. Strand-canonical `min(seq, RC)` давал 30% ложных пропусков известных аллелей |
| **LMDB как point-lookup (mmap)** | O(1)-get без выгрузки 3.6 млн записей в dict (сотни МБ RAM) |
| **Edge extension на базе NW и CIGAR** | Достраивание краев до 15 п.о. через глобальное выравнивание Needleman-Wunsch (`parasail.nw_trace`) против референса. Отбрасывает внешние вставки, сохраняет внутренние, отклоняет референсные делеции. Strand-aware маппинг координат. Имеется совместимый кодоновый fallback при отсутствии parasail |
| **Три rescue-пасса** | Pass2 — для no-HSP; Pass3 — для low_identity; qc_rescue — для frameshift. Каждый ловит свой класс ошибок |
| **Parasail для точности** | LexicMap — эвристика, gap placement артефактный; parasail = полное ДП |
| **Overlay для novel, канон не мутируется** | безопасность повторных прогонов, идемпотентность, стабильные overlay-ID |
| **`--novel-trust-catalog-qc` (on)** | нет двойных стандартов: дефект, терпимый каталогом, принимается и у novel |
| **70% порог дивергенции vs allele 1** | сравнение с референсом, а не со всеми аллелями; убирает ложные WARNING в вариабельных локусах |
| **10×N спейсер** | достаточен для разрыва cross-contig выравниваний без раздувания генома |
| **Валидация как read-only** | не мутирует результаты, только подтверждает; опциональна, на сэмпле |

---

## 16. Вспомогательные инструменты

### `prepare_cgmlst.py`

Подготовка ресурсов (см. раздел 8). Скачивает схему cgmlst.org, строит LMDB,
Pass1-референс. Поддерживает subcommands (`schema`, `build-lmdb`, `build-blast`,
`pass1`) и плоский интерфейс «всё сразу». Параллельное построение LMDB через
`ProcessPoolExecutor`.

### `subset_schema.py`

Контролируемый эксперимент валидации novel-детекции:
- `make` — копирует схему, удаляет часть аллелей (FASTA + LMDB), пишет golden
  set. Для нетронутых локусов — hardlink (дёшево), для затронутых — копия +
  пересоздание LMDB.
- `verify` — сравнивает before/after `results.tsv`: удалённые аллели должны
  стать novel/registered с тем же md5, контрольная группа — без изменений.

ОРИГИНАЛ канонической схемы не мутируется.

### `test_validate.py`

Unit-тесты `stage_validate` / `_validate_row` (22 теста). Синтетический геном
с встроенными аллелями (ALLELE_A, ALLELE_B_RC, SNP_ALLELE), покрыты: точное
совпадение (md5_shortcut), SNP-варианты (sw_nw), невалидные координаты
(reconstruct), эскалация на full-genome, RC-геометрия, leading-deletion handling.
Запуск: `python -W error::ResourceWarning -m unittest test_validate` (22/22
pass, без ResourceWarning'ов).

### `test_edge_extension.py`

Unit-тесты для алгоритмов достраивания краев (14 тестов). Проверяют:
- Проекцию запроса на референс по CIGAR (отбрасывание концевых вставок, сохранение внутренних вставок, детекцию и отклонение референсных делегаций `D`).
- Strand-aware пересчет абсолютных геномных координат для плюс и минус-цепей.
- Лимиты порогов дефицита (достраивание только при дефиците < 16 п.о.).
- Корректный парсинг многострочных/завернутых FASTA-файлов с помощью `load_all_allele_lengths` (проверка отсутствия влияния переносов строк на расчет длин).
- Прогоны как с имитацией отсутствия зависимости `parasail` (проверка кодонового fallback), так и нативных alignment-проверок.
Запуск: `.venv\Scripts\python.exe -m unittest test_edge_extension` (все тесты проходят успешно).

---

## 17. Производительность и метрики

### Тайминги (48 геномов, 1861 локус, однопоток)

| Стадия | Время |
|---|---|
| merge | ~2.2 с |
| index | ~32 с |
| search (Pass1) | ~15 с |
| type (с LMDB) | ~56 с |
| pass2 | ~2 мин |
| pass3 | ~92 с |
| qc_rescue | ~23 с |
| validate (200 строк) | ~32 с |
| **Total** | **~5–12 минут** |

### Результаты типирования (финальный прогон)

| Метрика | Значение |
|---|---|
| Всего HSP | 89 346 |
| Known alleles | 86 838 |
| Registered (novel → known) | 875 |
| **Typed** | **87 708 (98.2%)** |
| Invalid (QC FAIL) | 1 600 |
| Low identity (→ после Pass3) | 6 |

**Вклад стадий rescue (накопительно typed):**

| Стадия | Спасено | Накопительно |
|---|---|---|
| Pass1 (type) | — | 86 894 |
| Pass2 (no-HSP) | +52 | 86 946 |
| Pass3 (low_identity) | +77 | 87 023 |
| qc_rescue (parasail) | +760 | **87 708** |

**Диапазон по геномам:** 93.8% – 99.8%.

### Воспроизводимость

- Детерминированный сэмпл валидации (`random.Random(seed)`).
- Idempotent overlay-регистрация (повторные прогоны не дублируют novel).
- `run_manifest.json` фиксирует sha256 входов — доказуемо идентичные данные.

---

## Краткая шпаргалка по командам

```bash
# ── Подготовка (один раз на вид) ──
python cgmlst_run.py --prepare-cgmlst --schema "Staphylococcus aureus" \
    --skip-blast --skip-pass1-blast

# ── Полный прогон ──
python cgmlst_run.py --genomes-dir ./genomes --register-novel

# ── С валидацией ──
python cgmlst_run.py --genomes-dir ./genomes --register-novel --validate

# ── Отдельная стадия ──
python cgmlst_run.py --stage {merge|index|search|type|pass2|pass3|qc_rescue|validate|profile|manifest}

# ── Тесты ──
python -W error::ResourceWarning -m unittest test_validate
python -m unittest test_edge_extension

# ── Эксперимент novel-детекции ──
python subset_schema.py make  --src ... --dst ... --golden golden.json
python cgmlst_run.py --stage type --register-novel --alleles-dir test_schema_subset \
    --novel-overlay-dir novel_overlay_after --output results_after.tsv
python subset_schema.py verify --before results.tsv --after results_after.tsv \
    --golden golden.json --report report.json
```

---

*Документ описывает состояние пайплайна на версию `cgmlst_run.py` 1.1.0.
За детальным техническим разбором см. также `ideology.md`, `TECHNICAL_REPORT.md`
и `STEP_BY_STEP_GUIDE.md`; за быстрой справкой по командам — `INSTRUCTIONS.md`.*
