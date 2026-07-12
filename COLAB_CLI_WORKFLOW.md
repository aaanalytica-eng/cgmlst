# cgMLST через Google Colab CLI

Эта инструкция описывает запуск проекта cgMLST через `google-colab-cli` из WSL/Linux: как создаются Colab-сессии, куда сохраняются токены, как запускать несколько аккаунтов и как продолжать уже созданную сессию.

## 1. Общая идея

`colab_cli_launcher.py` запускается локально из WSL. Он делает следующее:

1. Создает или использует существующую Colab-сессию.
2. Монтирует Google Drive в Colab.
3. Загружает в `/content` только необходимые файлы проекта, а не всю папку.
4. Загружает входной файл со списком геномов/BioSample.
5. Создает локальный JSON-конфиг `.colab_cli/<RUN_ID>.json` и загружает его как `/content/cgmlst_colab_config.json`.
6. Запускает в Colab файл `/content/run_cgmlst_colab_job.py`.

На стороне Colab `run_cgmlst_colab_job.py`:

1. Устанавливает Python-зависимости: `biopython`, `lmdb`, `parasail`, `requests`, `beautifulsoup4`, `tqdm`, `urllib3`.
2. Проверяет входные файлы.
3. Запускает скачивание геномов через `download_genomes.py`.
4. Готовит cgMLST-схему через `prepare_cgmlst.py`.
5. Запускает основной анализ через `cgmlst_run.py`.
6. Запускает архиватор результатов на Google Drive.

## 2. Что загружается в Colab

Launcher загружает только файлы из списка `PROJECT_FILES` внутри `colab_cli_launcher.py`:

```text
cgmlst_run.py
download_genomes.py
prepare_cgmlst.py
tool_resolver.py
blastn_fallback.py
blastn_pairs.py
candidate_audit.py
candidate_sequences.py
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
colab_job_config.py
colab_job_archive.py
colab_job_runtime.py
run_cgmlst_colab_job.py
```

Также загружаются бинарники, если они есть в корне проекта:

```text
lexicmap
blastn
minimap2
```

И отдельно загружаются:

```text
входной файл, например st131_ncbi_biosamples.txt
.colab_cli/<RUN_ID>.json -> /content/cgmlst_colab_config.json
```

Вся папка проекта целиком не загружается.

## 3. Установка Colab CLI в WSL

Перейти в папку проекта:

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt
source .venv_wsl/bin/activate
```

Установить CLI:

```bash
python -m pip install --upgrade pip
pip install -U google-colab-cli
```

Проверить:

```bash
colab --help
```

## 4. Где хранятся токены и session config

По умолчанию Colab CLI хранит файлы в WSL home:

```bash
~/.config/colab-cli/
```

Для обычного WSL-пользователя `dimba` это:

```bash
/home/dimba/.config/colab-cli/
```

Основные файлы:

```text
token.json       OAuth-токен аккаунта
sessions.json    состояние/список Colab-сессий
settings.json    настройки Colab CLI
colab.log        общий лог Colab CLI
history/*.jsonl  история команд по сессиям
```

Посмотреть:

```bash
ls -lh ~/.config/colab-cli/
```

Важно: если нужен другой Google-аккаунт, лучше изолировать весь `HOME`, а не только `--config`. Так токены разных аккаунтов не смешиваются.

## 5. Первый аккаунт

Без GPU:

```bash
python colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --drive-mount-timeout 300 \
  --schema-preset ecoli \
  --sensitivity-mode ultimate \
  --blastn-fallback auto \
  --minimap2-fallback off \
  --min-identity 80 \
  --lexicmap-min-pident 70 \
  --lexicmap-timeout 0 \
  --ncbi-chunk-size 200 \
  --download-wait-seconds 3600 \
  --download-poll-seconds 30 \
  --batch-size 200 \
  --watch-sleep 10 \
  --watch-idle-timeout 300 \
  --max-runtime-seconds 36000 \
  --min-runtime-for-new-batch 1200 \
  --multi-allele-ref-mode representatives-then-full \
  --multi-allele-reps-per-length 2 \
  --pass3-mode auto
```

При первом запуске Colab CLI даст ссылку авторизации Google. Открой ссылку в браузере, выбери нужный аккаунт, вставь код в терминал.

Потом Colab попросит Drive-доступ. Открой вторую ссылку, разреши доступ и нажми Enter в терминале.

`--watch-idle-timeout 300` означает: если `cgmlst_run.py` в режиме `--watch` 5 минут подряд не видит новых геномов для обработки, он сам завершится. Если нужен старый бесконечный режим ожидания, укажи `--watch-idle-timeout 0`.

`--colab-request-timeout 60` поднимает низкоуровневый HTTP timeout самого Colab CLI. Это не время работы анализа, а время ожидания ответа от Colab runtime на служебные запросы вроде проверки kernel.

`--drive-mount-timeout 300` отдельно задает ожидание для Google Drive mount. Если после Drive authorization появляется `Timeout waiting for reply`, увеличь до `--drive-mount-timeout 600`.

## 6. Dry-run перед реальным запуском

Перед реальным запуском полезно проверить команды:

```bash
python colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli \
  --dry-run
```

`--dry-run` ничего не запускает и ничего не загружает в Colab. Он только показывает, какие команды будут выполнены.

## 7. Продолжить существующую сессию

Если сессия уже создана, используй `--reuse-session`. Это важно, если `colab new` падает с `TooManyAssignmentsError` или если VM уже существует.

```bash
python colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli \
  --reuse-session
```

Если при `--reuse-session` появляется `HTTPError: 404 ... /api/kernels`, эта сохраненная сессия уже мертвая. Тогда используй `--reset-session`: launcher сначала выполнит `colab stop -s <session>`, потом создаст свежую VM с тем же именем.

```bash
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli \
  --reset-session
```

Launcher заново загрузит исправленные `.py` файлы и конфиг, затем выполнит job в уже существующей сессии.

Если загрузка геномов и подготовка схемы уже завершились, а упал только анализ,
добавь к повторному запуску:

```bash
--reuse-session \
--skip-drivemount \
--skip-install \
--skip-download \
--skip-prepare
```

Эти флаги сохраняют локальные файлы живой Colab VM и не запускают повторную
загрузку геномов параллельно с анализом. Их нельзя использовать после
`--reset-session`, потому что новая VM еще не содержит геномов и схемы.

## 8. Второй/третий Google-аккаунт

Для другого аккаунта лучше создать отдельный `HOME`.

Второй аккаунт:

```bash
mkdir -p /mnt/c/colab_accounts/acc2/home
```

Создать/авторизовать сессию:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
colab --auth oauth2 new -s eco-st131-2
```

После авторизации токены второго аккаунта будут здесь:

```bash
/mnt/c/colab_accounts/acc2/home/.config/colab-cli/token.json
/mnt/c/colab_accounts/acc2/home/.config/colab-cli/sessions.json
```

Запуск через launcher:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
python colab_cli_launcher.py \
  --session eco-st131-2 \
  --run-id colab_eco_st131_2 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli
```

Если сессия уже есть:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
python colab_cli_launcher.py \
  --session eco-st131-2 \
  --run-id colab_eco_st131_2 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli \
  --reuse-session
```

Третий аккаунт:

```bash
mkdir -p /mnt/c/colab_accounts/acc3/home
HOME=/mnt/c/colab_accounts/acc3/home colab --auth oauth2 new -s eco-st131-3
```

Запуск:

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli
```

## 9. Проверка сессий

Для текущего default-аккаунта:

```bash
colab --auth oauth2 sessions
```

Для второго аккаунта:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
colab --auth oauth2 sessions
```

Для третьего аккаунта:

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
colab --auth oauth2 sessions
```

Статус конкретной сессии:

```bash
colab --auth oauth2 status -s eco-st131-1
```

Остановить сессию:

```bash
colab --auth oauth2 stop -s eco-st131-1
```

Остановить сессию второго аккаунта:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
colab --auth oauth2 stop -s eco-st131-2
```

## 10. Где результаты на Google Drive

Для каждого `RUN_ID` создается папка:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>
```

Например:

```text
/content/drive/MyDrive/cgmlst_runs/colab_eco_st131_1
/content/drive/MyDrive/cgmlst_runs/colab_eco_st131_2
/content/drive/MyDrive/cgmlst_runs/colab_eco_st131_3
```

Основные файлы:

```text
results.tsv.gz
novel_alleles.tsv
novel_overlay/
candidate_audit.tsv.gz
download_genomes.log
download_manifest.tsv
cgmlst_run.log
archive_watch.log
run_manifest.json
```

Тяжелые временные файлы остаются на локальном диске Colab:

```text
/content/cgmlst_work/<RUN_ID>
```

Это сделано, чтобы не забивать Google Drive.

## 11. Где локальный JSON-конфиг запуска

Launcher создает локальный файл:

```text
.colab_cli/<RUN_ID>.json
```

Например:

```bash
cat .colab_cli/colab_eco_st131_1.json
```

Этот файл загружается в Colab как:

```text
/content/cgmlst_colab_config.json
```

Там хранятся параметры запуска:

```json
{
  "run_id": "colab_eco_st131_1",
  "download_source": "ncbi",
  "ncbi_accession_kind": "biosample",
  "sensitivity_mode": "ultimate",
  "blastn_fallback": "auto",
  "minimap2_fallback": "off",
  "min_identity": 80.0,
  "lexicmap_min_pident": 70.0,
  "batch_size": 200,
  "schema_preset": "ecoli",
  "prepare_pass1_schema": "Escherichia_coli",
  "prepare_schema": "Ecoli"
}
```

Обычно руками этот JSON менять не нужно. Лучше передавать параметры через `colab_cli_launcher.py`.

## 12. Schema preset

Для E. coli используй:

```bash
--schema-preset ecoli
```

Он автоматически разворачивается во внутренние значения:

```text
prepare_pass1_schema = Escherichia_coli
prepare_schema       = Ecoli
```

Это нужно потому, что pass1 reference и cgmlst.org используют разные идентификаторы схемы.

Ручные override-флаги оставлены только для нестандартных случаев:

```bash
--prepare-pass1-schema ...
--prepare-schema ...
```

В обычном запуске их указывать не нужно.

## 13. Частые ошибки

### `--sensitivity-mode: command not found`

Причина: в многострочной bash-команде пропущен `\` в предыдущей строке.

Неправильно:

```bash
--schema-preset ecoli
--sensitivity-mode ultimate \
```

Правильно:

```bash
--schema-preset ecoli \
--sensitivity-mode ultimate \
```

### `TooManyAssignmentsError`

Colab не смог создать новую VM. Возможные причины:

1. Сессия уже существует.
2. Аккаунт достиг лимита активных Colab-сессий.
3. Есть зависшая сессия без имени.

Проверить:

```bash
colab --auth oauth2 sessions
```

Если нужная сессия уже есть, запусти launcher с:

```bash
--reuse-session
```

Если есть лишние сессии, останови их:

```bash
colab --auth oauth2 stop -s <session>
```

### `ModuleNotFoundError: No module named 'Bio'`

Старая версия `run_cgmlst_colab_job.py` не устанавливала Python-зависимости. В текущей версии установка выполняется автоматически перед prepare/run.

Если это случилось в уже созданной сессии, просто перезапусти launcher с `--reuse-session`, чтобы он перезалил исправленные файлы:

```bash
python colab_cli_launcher.py ... --reuse-session
```

### `lmdb не установлен`

Та же причина: не был установлен пакет `lmdb`. Текущий job ставит его автоматически.

### Неправильный `run-id`

`--session` и `--run-id` должны быть согласованы. Текущий launcher по умолчанию блокирует ситуацию, когда номер в конце `--session` и номер в конце `--run-id` отличаются.

Хорошо:

```text
session = eco-st131-1
run-id  = colab_eco_st131_1
```

```text
session = eco-st131-2
run-id  = colab_eco_st131_2
```

Плохо:

```text
session = eco-st131-3
run-id  = colab_eco_st131_2
```

Такой запуск теперь остановится до загрузки файлов. Это сделано специально, чтобы третий аккаунт случайно не писал результаты в папку второго запуска на Google Drive.

Если несовпадение действительно нужно, можно добавить:

```bash
--allow-run-id-session-mismatch
```

### `ReadTimeout ... read timeout=10` на `colab exec`

Это не ошибка `cgmlst_run.py`. Это Colab CLI не дождался служебного ответа от Colab runtime за 10 секунд при старте `exec`.

### `lexicmap 'pass2-full-search' timed out after 1800s`

Это был внутренний жесткий лимит старой версии `cgmlst_run.py`. В текущей
версии используется `--lexicmap-timeout`: `0` отключает внутренний лимит, а
положительное число задает максимум в секундах для одной команды LexicMap.
Общий предел Colab job по-прежнему контролируется параметром
`--exec-timeout` launcher-а.

Что делать:

1. Перезапусти ту же команду с `--reuse-session`.
2. Убедись, что в команде есть `--colab-request-timeout 60`.
3. Проверь, что `--session eco-st131-3` идет вместе с `--run-id colab_eco_st131_3`, а не `colab_eco_st131_2`.
4. Если сессия зависла, проверь статус и при необходимости останови ее:

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
colab --auth oauth2 status -s eco-st131-3

HOME=/mnt/c/colab_accounts/acc3/home \
colab --auth oauth2 stop -s eco-st131-3
```

### `HTTPError: 404 ... /api/kernels` на `drivemount`

Это означает, что `--reuse-session` взял старую запись о сессии, но сам Colab runtime уже недоступен. Для такого случая запускай не `--reuse-session`, а `--reset-session`.

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --drive-mount-timeout 600 \
  --schema-preset ecoli \
  --reset-session
```

### `TimeoutError: Timeout waiting for reply` на `drivemount`

Это означает, что Colab VM получила Drive credentials, но `drive.mount('/content/drive')` не успел вернуть ответ в пределах timeout. Это не ошибка cgMLST и не ошибка списка геномов.

Что делать:

1. Повтори запуск с большим Drive timeout:

```bash
--drive-mount-timeout 600
```

2. Оставь `--colab-request-timeout 60` для обычных служебных команд.
3. Если повторяется даже с `600`, запусти с `--reset-session` и заново пройди Drive authorization под правильным аккаунтом.

### `ValueError: mount failed` после Drive authorization

Иногда Colab CLI получает Drive credentials, но сам `drive.mount('/content/drive')` внутри VM завершается ошибкой:

```text
ValueError: mount failed
```

Текущий launcher после `drivemount` выполняет отдельную проверку: `/content/drive` должен быть настоящей mount-точкой, а `/content/drive/MyDrive` должен быть доступен для записи. Если проверка не пройдет, запуск остановится до анализа.

Что делать:

1. Останови текущую команду, если она продолжила upload после `mount failed`.
2. Подожди 1-2 минуты.
3. Запусти снова с `--reset-session`.
4. В окне авторизации Drive проверь, что выбран тот же аккаунт, который соответствует `HOME=/mnt/c/colab_accounts/accN/home`.

## 14. Рекомендуемые команды для трех аккаунтов

Аккаунт 1:

```bash
python colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli
```

Аккаунт 2:

```bash
HOME=/mnt/c/colab_accounts/acc2/home \
python colab_cli_launcher.py \
  --session eco-st131-2 \
  --run-id colab_eco_st131_2 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli
```

Аккаунт 3:

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --schema-preset ecoli
```

Если сессии уже существуют, добавь:

```bash
--reuse-session
```

## 15. Локальная сборка финальной матрицы после Colab

Когда архивы/результаты с нескольких аккаунтов окажутся в общей папке, финальную унификацию новых аллелей выполняй локально:

```powershell
python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

На выходе будут:

```text
local_merge/global/results.tsv.gz
local_merge/global/allele_profile_matrix.tsv.gz
```

## 16. Update 2026-07-10: текущие важные изменения

### LexicMap timeout

В текущей версии `cgmlst_run.py` больше нет жесткого внутреннего лимита 1800 секунд для одной команды LexicMap.
Параметр:

```bash
--lexicmap-timeout 0
```

означает: не убивать отдельный `lexicmap search` внутри `cgmlst_run.py`. Общий лимит всей Colab-задачи по-прежнему задается:

```bash
--exec-timeout 86400
```

Если `pass2-full-search` работает долго, это нормально: он может быть тяжелым, особенно при `representatives-then-full`, когда после поиска по представителям остается много нерешенных пар и запускается полный fallback.

### Безопасный повтор после падения только анализа

### Runtime watchdog для бесплатного Colab

Launcher по умолчанию передает в `cgmlst_run.py`:

```bash
--max-runtime-seconds 36000 \
--min-runtime-for-new-batch 1200
```

Это мягкий контроль времени: текущий batch не убивается посередине, но после завершения batch или во время idle-ожидания
скрипт чисто выходит. Если до лимита осталось меньше 20 минут, новый batch не стартует. Для платного Colab или локального
запуска watchdog можно отключить:

```bash
--max-runtime-seconds 0 \
--min-runtime-for-new-batch 0
```

Если VM Colab еще живая, геномы уже скачаны, схема уже подготовлена, а упал только `cgmlst_run.py`, используй:

```bash
--reuse-session \
--skip-drivemount \
--skip-install \
--skip-download \
--skip-prepare
```

Эти флаги подходят только для той же живой VM. После `--reset-session` их использовать нельзя: новая VM будет пустой.

Launcher теперь перед upload делает быстрый `colab exec`-ping для такого reuse-режима. Если VM уже завершилась,
он остановится до загрузки файлов и подскажет перейти на `--reset-session`.

### Если сессия Colab уже завершилась

Если `--reuse-session --skip-*` больше не работает, значит Colab, скорее всего, остановил VM. В этом случае локальные файлы
в `/content` потеряны: скачанные геномы, локальный work-dir, подготовленная схема и временные batch-файлы. Файлы на Google Drive
сохраняются.

Запускай заново с `--reset-session` и убери все skip-флаги:

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --drive-mount-timeout 600 \
  --exec-timeout 86400 \
  --schema-preset ecoli \
  --sensitivity-mode ultimate \
  --blastn-fallback auto \
  --minimap2-fallback off \
  --min-identity 80 \
  --lexicmap-min-pident 70 \
  --lexicmap-timeout 0 \
  --ncbi-chunk-size 100 \
  --download-wait-seconds 3600 \
  --download-poll-seconds 30 \
  --batch-size 200 \
  --watch-sleep 10 \
  --watch-idle-timeout 300 \
  --max-runtime-seconds 36000 \
  --min-runtime-for-new-batch 1200 \
  --multi-allele-ref-mode representatives-then-full \
  --multi-allele-reps-per-length 2 \
  --pass3-mode auto \
  --reset-session
```

Повторный запуск не должен дублировать уже записанные финальные строки: `cgmlst_run.py` ориентируется на Drive-файл
`results.tsv.gz` и пропускает уже обработанные геномы. Но если предыдущий batch упал до записи в общий `results.tsv.gz`,
этот batch будет пересчитан с начала.

### Ошибка `Upload failed: File or directory not found: /content/cgmlst_run.py`

Это была особенность `google-colab-cli`: команда `colab upload` работает через Jupyter Contents API и ожидает удаленный путь в форме:

```text
content/cgmlst_run.py
```

а не:

```text
/content/cgmlst_run.py
```

Launcher теперь нормализует путь только для самой команды `colab upload`. Внутри JSON-конфига и внутри Colab все рабочие пути остаются абсолютными:

```text
/content/cgmlst_run.py
/content/cgmlst_colab_config.json
/content/st131_ncbi_biosamples.txt
```

То есть руками менять команду не нужно: просто запускай `colab_cli_launcher.py` заново.

### Актуальный список файлов, которые launcher загружает в Colab

Сейчас загружаются только нужные файлы проекта:

```text
cgmlst_run.py
download_genomes.py
prepare_cgmlst.py
pass1_reference.py
tool_resolver.py
blastn_fallback.py
blastn_pairs.py
candidate_audit.py
candidate_sequences.py
merge_novel_overlays.py
archive_merge.py
novel_overlay_merge.py
novel_results_remap.py
colab_job_config.py
colab_job_archive.py
colab_job_runtime.py
colab_job_wait.py
run_cgmlst_colab_job.py
```

Если в корне проекта есть бинарники, дополнительно загружаются:

```text
lexicmap
blastn
minimap2
```

### Команда для продолжения текущей живой сессии `eco-st131-3`

```bash
HOME=/mnt/c/colab_accounts/acc3/home \
python colab_cli_launcher.py \
  --session eco-st131-3 \
  --run-id colab_eco_st131_3 \
  --source ncbi \
  --input-file st131_ncbi_biosamples.txt \
  --auth oauth2 \
  --colab-request-timeout 60 \
  --drive-mount-timeout 600 \
  --exec-timeout 86400 \
  --schema-preset ecoli \
  --sensitivity-mode ultimate \
  --blastn-fallback auto \
  --minimap2-fallback off \
  --min-identity 80 \
  --lexicmap-min-pident 70 \
  --lexicmap-timeout 0 \
  --ncbi-chunk-size 100 \
  --download-wait-seconds 3600 \
  --download-poll-seconds 30 \
  --batch-size 200 \
  --watch-sleep 10 \
  --watch-idle-timeout 300 \
  --max-runtime-seconds 36000 \
  --min-runtime-for-new-batch 1200 \
  --multi-allele-ref-mode representatives-then-full \
  --multi-allele-reps-per-length 2 \
  --pass3-mode auto \
  --reuse-session \
  --skip-drivemount \
  --skip-install \
  --skip-download \
  --skip-prepare
```
