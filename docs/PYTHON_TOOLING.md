# Python tooling

Todo 2 introduces project tooling for new modules without changing the legacy
runtime entry point. The current public launcher remains `cgmlst_run.py`; new
typed implementation work should live under `cgmlst/`.

## Gates

- `uv sync --frozen`
- `ruff check cgmlst tests`
- `basedpyright cgmlst`
- `python -m pytest -q tests/test_contract_baseline.py`

`basedpyright` is scoped to `cgmlst/` so future package modules start in strict
mode. Existing flat legacy modules are intentionally outside the type-check gate
until later migration todos move behavior behind typed package boundaries.

## Dependency intent

`pyproject.toml` pins runtime dependencies used by the legacy Colab/runtime
surface: Biopython, lmdb, Parasail, requests, BeautifulSoup, tqdm, urllib3 and
lxml. `requirements-colab.txt` mirrors the runtime dependency set and excludes
test and static-analysis tools.

Parasail is declared as a runtime dependency for complete future `ultimate`
runs. The later preflight-policy todo owns the behavior change: missing Parasail
must become a mode-aware preflight result before processing starts, not an
unexpected import-time crash or a silent incomplete run.
