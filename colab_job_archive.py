from __future__ import annotations

import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from colab_job_config import JobConfig, JobPaths

AUTO_ARCHIVE_INTERVAL_SECONDS = 60 * 60
AUTO_ARCHIVE_STABILITY_SECONDS = 60
ARCHIVE_FILES = (
    "results.tsv.gz",
    "novel_alleles.tsv",
    "run_manifest.json",
    "download_genomes.log",
    "download_manifest.tsv",
    "cgmlst_run.log",
    "archive_watch.log",
)


def archive_log(paths: JobPaths, message: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(line, flush=True)
    with (paths.run_dir / "archive_watch.log").open("a", encoding="utf-8") as log:
        log.write(line + "\n")


def outputs_are_stable(paths: JobPaths) -> bool:
    required = [paths.run_dir / "results.tsv.gz"]
    watched = [paths.run_dir / "results.tsv.gz", paths.run_dir / "novel_alleles.tsv"]
    if any(not path.exists() or path.stat().st_size == 0 for path in required):
        archive_log(paths, "skip archive: required results are missing or empty")
        return False
    before = {str(path): path.stat().st_size if path.exists() else None for path in watched}
    archive_log(paths, f"checking output size stability for {AUTO_ARCHIVE_STABILITY_SECONDS}s")
    time.sleep(AUTO_ARCHIVE_STABILITY_SECONDS)
    after = {str(path): path.stat().st_size if path.exists() else None for path in watched}
    if before != after:
        archive_log(paths, "skip archive: output sizes changed")
        return False
    return True


def write_run_archive(config: JobConfig, paths: JobPaths, reason: str) -> Path:
    archive_path = paths.archives_dir / f"{config.run_id}_cgmlst_run.zip"
    temp_path = paths.archives_dir / f".{config.run_id}_cgmlst_run.tmp.zip"
    with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in ARCHIVE_FILES:
            path = paths.run_dir / name
            if path.exists():
                zf.write(path, Path(config.run_id) / name)
        overlay = paths.run_dir / "novel_overlay"
        if overlay.is_dir():
            for path in sorted(overlay.rglob("*")):
                if path.is_file():
                    zf.write(path, Path(config.run_id) / "novel_overlay" / path.relative_to(overlay))
    temp_path.replace(archive_path)
    archive_log(paths, f"{reason} archive written: {archive_path}")
    return archive_path


def start_archive_watcher(config: JobConfig, paths: JobPaths) -> threading.Event:
    stop_event = threading.Event()

    def loop() -> None:
        archive_log(paths, "archive watcher started")
        while not stop_event.wait(AUTO_ARCHIVE_INTERVAL_SECONDS):
            if outputs_are_stable(paths):
                write_run_archive(config, paths, "hourly")

    threading.Thread(target=loop, daemon=True).start()
    return stop_event
