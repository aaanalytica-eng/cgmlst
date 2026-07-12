# Запуск cgMLST через Google Colab CLI из WSL

Эта инструкция описывает новый способ запуска проекта без ручного кликанья по `cgmlst.ipynb`.

Идея:

1. В WSL запускается локальный скрипт `colab_cli_launcher.py`.
2. Он создает или использует Colab-сессию.
3. Монтирует Google Drive.
4. Загружает в `/content` все нужные `.py` файлы, входной список геномов и бинарники `lexicmap`/`blastn`.
5. Запускает внутри Colab `run_cgmlst_colab_job.py`.
6. Внутренний job повторяет основную логику notebook: скачивание геномов, подготовка схемы, запуск `cgmlst_run.py`, запись логов и hourly archive на Google Drive.

## 1. Важное про Windows

Официальный `google-colab-cli` сейчас рассчитан на Linux/macOS. Поэтому на Windows лучше запускать его из WSL.

Открой WSL Ubuntu и перейди в папку проекта:

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt
```

Проверь:

```bash
pwd
ls
```

## 2. Установка Google Colab CLI в WSL

Рекомендуемый вариант:

```bash
uv tool install google-colab-cli
```

Если `uv` не установлен:

```bash
python3 -m pip install --user pipx
python3 -m pipx ensurepath
pipx install google-colab-cli
```

Или проще через pip:

```bash
python3 -m pip install --user google-colab-cli
```

Проверь, что команда доступна:

```bash
colab version
colab --help
```

## 3. Первый запуск и авторизация

Для одного аккаунта можно использовать стандартный конфиг:

```bash
colab sessions
```

Если CLI попросит авторизацию, открой ссылку, войди в нужный Google-аккаунт и вставь код обратно в терминал.

Для нескольких аккаунтов лучше заранее создать отдельные папки конфигурации:

```bash
mkdir -p ~/.config/colab-cli-acc1
mkdir -p ~/.config/colab-cli-acc2
mkdir -p ~/.config/colab-cli-acc3
```

Пример проверки первого аккаунта:

```bash
colab --config ~/.config/colab-cli-acc1/sessions.json sessions
```

Второго:

```bash
colab --config ~/.config/colab-cli-acc2/sessions.json sessions
```

При первом использовании каждого `--config` авторизуйся под соответствующим Google-аккаунтом.

## 4. Какие локальные файлы launcher загрузит в Colab

`colab_cli_launcher.py` автоматически загрузит в `/content`:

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

Если в папке проекта есть бинарники, он также загрузит:

```text
lexicmap
blastn
minimap2
```

`minimap2` необязателен. Сейчас основной pipeline работает без него.

## 5. Запуск одного ST131/E. coli задания через NCBI BioSample

В WSL:

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt
```

Команда:

```bash
python3 colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt \
  --ncbi-accession-kind biosample \
  --ncbi-chunk-size 200 \
  --exec-timeout 86400
```

Что произойдет:

1. Будет создана Colab-сессия `eco-st131-1`.
2. Google Drive будет смонтирован.
3. Файлы проекта будут загружены в `/content`.
4. `st131/st131_ncbi_biosamples.txt` будет загружен как `/content/st131_ncbi_biosamples.txt`.
5. В Colab запустится `run_cgmlst_colab_job.py`.
6. Результаты будут писаться в:

```text
/content/drive/MyDrive/cgmlst_runs/colab_eco_st131_1/
```

Архив будет появляться здесь:

```text
/content/drive/MyDrive/cgmlst_runs/archives/colab_eco_st131_1_cgmlst_run.zip
```

## 6. Запуск с GPU или без GPU

Для cgMLST GPU обычно не нужен: `lexicmap`, `blastn`, gzip, LMDB и сборка матриц в основном CPU/IO-задачи.

Поэтому можно запускать без `--gpu`.

Если всё-таки хочешь запросить GPU:

```bash
python3 colab_cli_launcher.py \
  --session eco-st131-gpu1 \
  --run-id colab_eco_st131_gpu1 \
  --gpu T4 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

Но для этого проекта я бы сначала пробовал CPU-сессии.

## 7. Запуск через отдельный Google-аккаунт

Пример для аккаунта 1:

```bash
python3 colab_cli_launcher.py \
  --colab-config ~/.config/colab-cli-acc1/sessions.json \
  --session eco-acc1 \
  --run-id colab_eco_acc1 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

Пример для аккаунта 2:

```bash
python3 colab_cli_launcher.py \
  --colab-config ~/.config/colab-cli-acc2/sessions.json \
  --session eco-acc2 \
  --run-id colab_eco_acc2 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

Важно: `--run-id` должен быть разным для разных запусков, иначе они будут писать в одну папку Google Drive.

## 8. Параллельный запуск нескольких аккаунтов

Открой несколько WSL-терминалов.

Терминал 1:

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt
python3 colab_cli_launcher.py \
  --colab-config ~/.config/colab-cli-acc1/sessions.json \
  --session eco-acc1 \
  --run-id colab_eco_acc1 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

Терминал 2:

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt
python3 colab_cli_launcher.py \
  --colab-config ~/.config/colab-cli-acc2/sessions.json \
  --session eco-acc2 \
  --run-id colab_eco_acc2 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

Если списки геномов разные, укажи разные `--input-file`.

## 9. Тестовый запуск на первых N BioSample

Чтобы проверить pipeline быстро:

```bash
python3 colab_cli_launcher.py \
  --session eco-test \
  --run-id colab_eco_test \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt \
  --ncbi-max-accessions 10 \
  --ncbi-chunk-size 5
```

Это скачает только первые 10 записей после чтения входного файла.

## 10. Dry-run локального launcher

Перед настоящим запуском полезно посмотреть, какие команды будут выполнены:

```bash
python3 colab_cli_launcher.py \
  --session eco-dry \
  --run-id colab_eco_dry \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt \
  --dry-run
```

`--dry-run` ничего не запускает в Colab, только печатает команды `colab new`, `colab upload`, `colab exec`.

## 11. Использовать уже созданную сессию

Если сессия уже есть:

```bash
colab sessions
```

Можно не создавать её заново:

```bash
python3 colab_cli_launcher.py \
  --reuse-session \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

## 12. Мониторинг

Список сессий:

```bash
colab sessions
```

Статус:

```bash
colab status -s eco-st131-1
```

Открыть терминал Colab:

```bash
colab console -s eco-st131-1
```

Посмотреть URL:

```bash
colab url -s eco-st131-1
```

## 13. Где смотреть логи на Google Drive

Для `RUN_ID = colab_eco_st131_1`:

```text
MyDrive/cgmlst_runs/colab_eco_st131_1/download_genomes.log
MyDrive/cgmlst_runs/colab_eco_st131_1/cgmlst_run.log
MyDrive/cgmlst_runs/colab_eco_st131_1/archive_watch.log
MyDrive/cgmlst_runs/colab_eco_st131_1/run_manifest.json
```

Архив:

```text
MyDrive/cgmlst_runs/archives/colab_eco_st131_1_cgmlst_run.zip
```

## 14. Скачать файл из Colab VM

Большинство важных результатов пишется в Google Drive, поэтому обычно скачивать через CLI не нужно.

Но если нужно скачать файл прямо из `/content`:

```bash
colab download -s eco-st131-1 /content/some_file.txt ./some_file.txt
```

## 15. Остановить сессию

```bash
colab stop -s eco-st131-1
```

Если используешь отдельный config:

```bash
colab --config ~/.config/colab-cli-acc1/sessions.json stop -s eco-acc1
```

## 16. Что делает remote job внутри Colab

`run_cgmlst_colab_job.py` внутри Colab делает следующее:

1. Читает `/content/cgmlst_colab_config.json`.
2. Создает папки:

```text
/content/drive/MyDrive/cgmlst_runs/<RUN_ID>
/content/drive/MyDrive/cgmlst_runs/archives
/content/cgmlst_work/<RUN_ID>
/content/st131_genomes
/content/tools
```

3. Запускает `download_genomes.py`.
4. Запускает:

```bash
python /content/prepare_cgmlst.py pass1 --schema Escherichia_coli
python /content/prepare_cgmlst.py --schema Ecoli --skip-pass1
```

5. Запускает `cgmlst_run.py` с:

```text
--sensitivity-mode ultimate
--blastn-fallback auto
--no-novel-lmdb
--batch-size 200
--watch
```

6. Каждый час пытается создать lean archive, если `results.tsv.gz` стабилен.

## 17. Финальное объединение архивов

Когда архивы появились в Google Drive, можно скачать их локально или работать из локальной папки `local_merge\archives`.

Подробная локальная инструкция:

```text
files/LOCAL_ARCHIVE_MERGE_INSTRUCTIONS.md
```

Главная локальная команда:

```powershell
python merge_novel_overlays.py `
  --alleles-dir .\cgmlst_prep_dbs_alleles `
  --archives-dir .\local_merge\archives `
  --work-dir .\local_merge\archive_merge_work `
  --out-dir .\local_merge\global `
  --ref-loci .\ref_loci.csv
```

## 18. Важные ограничения

1. Google Colab лимиты всё равно действуют.
2. Несколько аккаунтов технически можно разделять через `--config`, но правила Google и лимиты аккаунтов остаются.
3. Для долгого `cgmlst_run.py --watch` нужен большой `--exec-timeout`; launcher по умолчанию ставит `86400` секунд.
4. Если Colab CLI изменит синтаксис, проверь:

```bash
colab new --help
colab upload --help
colab exec --help
```

## 19. Самая короткая команда для старта

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt

python3 colab_cli_launcher.py \
  --session eco-st131-1 \
  --run-id colab_eco_st131_1 \
  --source ncbi \
  --input-file st131/st131_ncbi_biosamples.txt
```

