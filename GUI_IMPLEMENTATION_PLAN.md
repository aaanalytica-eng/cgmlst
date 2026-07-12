# cgMLST GUI — Implementation Plan (NiceGUI)

**Date:** 2026-07-09  
**Goal:** Build a modern, user-friendly HTML-based GUI using **NiceGUI** for scientists with no command-line experience.  
**Target users:** Biologists who want to run cgMLST on large collections (primarily E. coli ST131) via Colab + local merge.  
**Core constraint:** Wrap and improve the existing powerful CLI pipeline instead of rewriting it.

---

## 1. Chosen Implementation Trajectory

**Decision: Plan-first + "грубые мазки" (core services) first, with early NiceGUI skeleton for visual feedback.**

### Why this order?
- The domain is complex (multi-account OAuth, platform-specific tool downloads, long-running prep, subprocess orchestration, WSL specifics).
- Starting with UI alone risks poor architecture and rework.
- "Грубые мазки" = solid backend services + data models + wrappers first → makes UI development safe and fast.
- We will bootstrap a **minimal runnable NiceGUI app very early** (skeleton + navigation) so the user can see modern UI progress quickly.
- Then implement features in vertical slices (full working step before moving to next).

**Overall flow:**
1. Write this plan + define architecture/models.
2. Create project structure (`gui/` folder).
3. Implement core services (ToolInstaller, AccountManager, SetupState, etc.).
4. Create minimal NiceGUI skeleton (app shell + stepper/tabs navigation + dummy pages).
5. Implement steps one by one (vertical slices):
   - Environment & Venv
   - Tools download
   - Schema preparation
   - Google Accounts (with improved OAuth UX)
   - Job configuration & launch
   - Monitoring + Merge
6. Polish, error handling, persistence, logging.

This gives fast visual progress while keeping the foundation strong.

---

## 2. High-Level Goals & Non-Goals

### Goals
- Lower the barrier: scientists should be able to go from "nothing installed" to "final allele profile matrix" with minimal pain.
- Guided wizard / step-by-step experience.
- Modern, clean UI (NiceGUI advantage).
- Reuse existing code as much as possible (`prepare_cgmlst.py`, `colab_cli_launcher.py`, merge scripts, `tool_resolver.py`).
- Excellent handling of the painful parts: WSL setup, tool binaries, multiple Google accounts, OAuth.
- Clear status, progress, logs, and recovery from errors.

### Non-Goals (v1)
- Full replacement of all CLI flags (use sensible defaults + "Advanced" section).
- Direct heavy computation inside the GUI process (always delegate to existing scripts).
- Web service / multi-user (local single-user app only).
- Beautiful visualizations of results (basic table + download links are enough).
- Complete non-interactive OAuth (impossible without custom OAuth app registration).

---

## 3. Architecture

### Directory Structure (add to existing project)

```
cgmlst_chatgpt/
├── gui/                          # NEW
│   ├── __init__.py
│   ├── app.py                    # Main NiceGUI entrypoint (ui.run())
│   ├── main.py                   # Convenience launcher
│   ├── models.py                 # Dataclasses: AccountProfile, SetupState, etc.
│   ├── services/
│   │   ├── __init__.py
│   │   ├── platform.py           # Detect OS, WSL, arch, venv status
│   │   ├── venv_manager.py       # Create/activate venv, install packages
│   │   ├── tool_installer.py     # Download lexicmap, blastn, etc. (auto + manual)
│   │   ├── schema_prep.py        # Wrapper around prepare_cgmlst.py
│   │   ├── account_manager.py    # Profiles, improved OAuth flow, config isolation
│   │   ├── job_launcher.py       # Wrapper for colab_cli_launcher + monitoring
│   │   └── merge_service.py      # Wrapper for merge_novel_overlays.py
│   ├── ui/
│   │   ├── components/           # Reusable NiceGUI components (cards, progress, etc.)
│   │   ├── pages/                # Or use tabs/stepper in one file initially
│   │   └── state.py              # NiceGUI storage + reactive state
│   ├── config.py                 # Paths, defaults, gui_accounts.json location
│   └── utils/
│       ├── subprocess.py         # Safe Popen helpers, output streaming, WSL tricks
│       └── browser.py            # Reliable browser opening from WSL
├── GUI_IMPLEMENTATION_PLAN.md    # This file
├── gui_accounts.json             # Will be created by GUI (or in .gui_state/)
└── ... (existing project files)
```

### Layers
- **Models**: Pure data (no logic).
- **Services**: Business logic, call existing Python modules or subprocess.
- **Wrappers**: Thin adapters for `prepare_cgmlst`, `colab_cli_launcher`, merge scripts.
- **UI**: NiceGUI only — no business logic.
- **Utils**: Cross-cutting (subprocess, platform, logging).

### Persistence
- `gui_accounts.json` — list of AccountProfile (id, friendly_name, config_path, created_at).
- Simple `gui_state.json` or per-user state for "which steps completed".
- Leverage existing `.colab_cli/<run_id>.json` where possible.
- Store inside project folder or user config dir (prefer project for portability).

### Integration Strategy
- Prefer **importing** existing modules when possible (`from prepare_cgmlst import ...`).
- Fall back to **subprocess** for launchers and long-running commands (better isolation, logging).
- For `colab` CLI: always use isolated `--config`.
- Never mutate canonical `cgmlst_prep_dbs_alleles/` or existing behavior.

---

## 4. NiceGUI Approach & UX Principles

- Use **ui.stepper** or a combination of `ui.tabs` + left drawer for navigation.
- Clear visual states: "Not started", "In progress", "Completed", "Needs attention".
- Big, friendly buttons for scary actions.
- Progress bars + live log streaming for long operations (LMDB build, downloads, Colab jobs).
- Cards for Google accounts and runs.
- Russian language by default (or bilingual).

**Early skeleton goal**: User can run `python -m gui.app` inside WSL venv and see a modern multi-step interface (even if most buttons are placeholders).

---

## 5. Detailed Phases & Implementation Order

### Phase 0: Foundation (1-2 days)
- Create `gui/` structure.
- Add `nicegui` to dependencies (or document installation).
- Basic `app.py` that starts NiceGUI.
- Models: `AccountProfile`, `ToolStatus`, `SetupStatus`.
- Simple platform detection (`services/platform.py`).
- `gui_accounts.json` read/write helpers.
- Minimal UI shell with navigation (stepper or tabs): "Подготовка окружения", "Инструменты", "Схема", "Google Accounts", "Запуски", "Результаты".

**Deliverable**: Runnable NiceGUI app with placeholder pages.

### Phase 1: Environment & Venv (high value for Windows users)
- Detect if running in WSL.
- Guide / button to create venv (recommend name `.venv_wsl`).
- Install required packages (list from `prepare_cgmlst.py` + `colab` deps + `nicegui`).
- Status checks and "Repair" button.
- WSL-specific instructions if not in WSL.

### Phase 2: External Tools Installer
- Platform detection (windows-amd64, linux-amd64, etc.).
- Sources:
  - LexicMap: https://github.com/shenwei356/LexicMap/releases (latest or pinned good version).
  - BLAST+: https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/
  - NCBI datasets: already partially present.
- One big "Установить недостающие инструменты" button (auto-download + place in `tools/<platform>/`).
- Per-tool status table + individual "Download" / "Browse for file".
- Make executable + verify (`--version`).
- Store resolved paths and update `tool_resolver` behavior if needed.

### Phase 3: Schema Preparation
- Fetch schema list from cgmlst.org (reuse `_fetch_schema_table` from `prepare_cgmlst.py`).
- Dropdown + search for schema (E. coli, S. aureus, others).
- Auto-suggest Pass1 ref from https://github.com/dimbage/cgmlst_refs.
- Run preparation steps (schema download, pass1, build-lmdb) with progress.
- Status: "Схема готова" + path to `cgmlst_prep_dbs_alleles`.

### Phase 4: Google Accounts + Improved OAuth UX (critical)
**Detailed Auth Flow Design** (improved from raw CLI):

- Profile management:
  - List as NiceGUI cards.
  - "Добавить аккаунт" → opens dialog.
- Inside auth dialog:
  1. User enters friendly name.
  2. GUI creates isolated config dir (e.g. `~/.config/cgmlst-gui-accounts/<slug>/` or inside project).
  3. Starts `colab --config <path> --auth oauth2 new -s <generated-session>` (or equivalent) via controlled Popen.
  4. Streams output, extracts the Google OAuth URL.
  5. UI shows:
     - Big friendly "Открыть ссылку в браузере" button.
     - Reliable open (try webbrowser + `cmd.exe /c start` for WSL).
     - Copyable URL + clear Russian instructions.
     - Input field: "Вставьте код подтверждения, который показал Google"
     - "Подтвердить" button.
  6. Feed code back (stdin or re-invocation).
  7. On success: save profile to `gui_accounts.json`, show success card.
- Additional features:
  - "Проверить аккаунт" → run `colab sessions --config ...`
  - Ability to re-authorize.
  - Warning about Colab limits per account.

This directly addresses the user's request for "кликабельная ссылка + что делать дальше".

### Phase 5: Job Configuration & Launch
- Input source selection (file upload for biosample list, local genomes dir, bakrep).
- Key settings with good defaults + explanations:
  - Sensitivity mode (Ultimate recommended)
  - Register novel alleles
  - Batch size, watch options
- Select one or more Google accounts to run on (parallelism).
- "Запустить" button → calls `colab_cli_launcher.py` (or refactored logic) with proper `--colab-config` per account.
- Support dry-run.

### Phase 6: Monitoring, Collection & Merge
- Table of active/past runs (run_id, account, status).
- Live-ish status via logs or polling.
- "Собрать результаты с Google Drive" (initially via launcher logic or simple Drive mount guidance).
- Select runs → "Объединить" → call `merge_novel_overlays.py` with progress.
- Final outputs: download links for matrix, results, novel registry, etc.

### Phase 7: Polish
- Error handling & recovery.
- Logging panel.
- State persistence across restarts.
- Help / tooltips.
- Packaging / easy launch from Windows (PowerShell helper that starts WSL + GUI + opens browser).

---

## 6. Key Technical Decisions

- **NiceGUI run location**: Inside WSL venv. Provide Windows helper script.
- **Browser opening from WSL**: `webbrowser` + fallback to `cmd.exe /c start`.
- **Subprocess handling**: Create reusable `utils/subprocess.py` with line streaming, timeout, capture.
- **Auth isolation**: Prefer `--colab-config` (modern). Offer full HOME isolation as advanced option.
- **Long operations**: Always run in background threads/tasks. Use NiceGUI `ui.timer` or async for progress updates.
- **Language**: Russian-first (clear scientific language, not CLI jargon).
- **Defaults**: Bias toward "Ultimate" sensitivity + register novel (with good explanations).

---

## 7. Risks & Mitigations

- `google-colab-cli` auth flow is black-box → Mitigate by output parsing + good fallback instructions.
- Tool binary URLs change → Pin versions or have update mechanism + manual fallback.
- WSL detection and paths → Heavy testing on the actual environment.
- Long prep steps (LMDB) → Excellent progress + ability to resume.
- Multiple accounts complexity → Clear UI + status.

---

## 8. Recommended Starting Actions (after this plan)

1. Create `gui/` skeleton + basic NiceGUI `app.py` that runs (Phase 0).
2. Implement `services/platform.py` + simple status page.
3. Build `services/tool_installer.py` + UI page for tools (very high user value).
4. Build `services/account_manager.py` + the improved OAuth dialog (biggest UX win).
5. Wire the rest incrementally.

---

## 9. Verification

- Non-technical tester can complete full flow on a small test set without touching terminal (except initial WSL/venv if needed).
- Multiple accounts work and results merge correctly.
- Existing CLI behavior is not broken.
- App feels modern and guided.

---

**End of Plan**

This document will be updated as we implement. The trajectory is: **solid core services + early visual NiceGUI skeleton → vertical implementation of each major step, starting with the most painful parts for scientists (tools, accounts, schema).**

Next step after review: create the initial `gui/` structure and a runnable skeleton.

---

## 10. Update 2026-07-10: Current CLI Backend Contract

The GUI should treat `colab_cli_launcher.py` as the canonical Colab backend.
Do not reimplement Colab upload, Drive mount, or job command construction in
the UI layer.

Current launcher behavior that GUI wrappers must preserve:

- Use `--schema-preset ecoli` for E. coli instead of asking users to manually
  choose `Escherichia_coli` vs `Ecoli`.
- Use `--lexicmap-timeout 0` by default for Ultimate mode so long LexicMap
  pass2/pass3 searches are bounded only by the outer `--exec-timeout`.
- Use `--max-runtime-seconds 36000` and `--min-runtime-for-new-batch 1200`
  by default for free-tier Colab safety. Surface both as advanced controls.
- For a live VM resume after only the analysis failed, use:
  `--reuse-session --skip-drivemount --skip-install --skip-download --skip-prepare`.
- Never combine the skip flags with `--reset-session`, because a fresh VM has
  no downloaded genomes or prepared schema.
- The launcher uploads local files through Colab CLI using Jupyter Contents
  paths such as `content/cgmlst_run.py`, while all runtime paths inside Colab
  remain absolute paths such as `/content/cgmlst_run.py`.

GUI status pages should surface these distinctions clearly: "fresh VM",
"reuse existing live VM", and "reset dead VM" are different actions.
