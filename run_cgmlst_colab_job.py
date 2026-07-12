#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from colab_job_archive import outputs_are_stable, start_archive_watcher, write_run_archive
from colab_job_config import build_paths, load_config
from colab_job_runtime import (
    chmod_tools,
    ensure_dirs,
    install_python_packages,
    prepare_schema,
    run_cgmlst,
    start_download,
    validate_inputs,
)
from colab_job_wait import wait_for_first_genome


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run the cgMLST Colab workflow from Google Colab CLI.")
    p.add_argument("--config", type=Path, default=Path("/content/cgmlst_colab_config.json"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-install", action="store_true")
    p.add_argument("--skip-download", action="store_true")
    p.add_argument("--skip-prepare", action="store_true")
    return p


def main() -> int:
    args, _unknown = parser().parse_known_args()
    config = load_config(args.config)
    paths = build_paths(config)
    ensure_dirs(paths)
    chmod_tools(paths)
    if not (args.skip_install or config.skip_install):
        install_python_packages(args.dry_run)
    validate_inputs(config)
    print("RUN_ID:", config.run_id)
    print("RUN_DIR:", paths.run_dir)
    print("WORK_DIR:", paths.work_dir)
    print("DOWNLOAD_SOURCE:", config.download_source)
    download_proc = None
    if not (args.skip_download or config.skip_download):
        download_proc = start_download(config, paths, args.dry_run)
    if not (args.skip_prepare or config.skip_prepare):
        prepare_schema(config, args.dry_run)
    if not (args.skip_download or config.skip_download):
        wait_for_first_genome(config, paths, download_proc, args.dry_run)
    start_archive_watcher(config, paths)
    code = run_cgmlst(config, paths, args.dry_run)
    if code == 0 and outputs_are_stable(paths):
        write_run_archive(config, paths, "final")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
