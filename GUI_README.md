# cgMLST NiceGUI — Быстрый старт

## Запуск (рекомендуется из WSL)

```bash
cd /mnt/c/Users/dmist/cgmlst_chatgpt

# Если ещё нет venv
python3 -m venv .venv_wsl
source .venv_wsl/bin/activate

# Установите зависимости
pip install -U pip
pip install nicegui biopython lmdb parasail requests beautifulsoup4 tqdm

# Запуск GUI
python -m gui.app
```

После запуска GUI напишет URL-ы. Откройте **в браузере Windows**:

    http://localhost:8501

(или один из других IP, которые напишет скрипт).

Авто-открытие браузера отключено, потому что в WSL оно падает с ошибкой "gio".

## Что уже работает в скелете

- Навигация по основным шагам
- Страница Google-аккаунтов с **улучшенным OAuth UX** (кнопка открытия ссылки + поле для кода)
- Базовое определение WSL и статуса окружения
- Логирование действий (в памяти)

## Следующие шаги (по плану)

Смотрите `GUI_IMPLEMENTATION_PLAN.md`:
- Реальные модули `services/tool_installer.py`, `account_manager.py`
- Интеграция с `prepare_cgmlst.py` и `colab_cli_launcher.py`
- Настоящее скачивание инструментов и запуск заданий

## Советы

- Всегда запускайте GUI внутри того же venv, где будут работать основные скрипты.
- Для нескольких Google-аккаунтов используйте изолированные профили (уже заложено в дизайне).

## Update 2026-07-10

CLI-backend для Colab сейчас уже поддерживает:

- `--lexicmap-timeout 0`, чтобы долгий `pass2-full-search` не прерывался через 1800 секунд;
- `--max-runtime-seconds 36000` и `--min-runtime-for-new-batch 1200`, чтобы free-tier Colab чисто завершал анализ до вероятного лимита VM;
- `--reuse-session` вместе с `--skip-drivemount --skip-install --skip-download --skip-prepare` для повторного запуска анализа в той же живой VM;
- нормализацию upload-путей Colab CLI: в команду `colab upload` передается `content/...`, а внутри Colab и в JSON-конфиге сохраняются абсолютные `/content/...` пути.

При реализации GUI страницу запуска нужно строить поверх этих флагов, а не поверх старого ручного запуска notebook.
