from __future__ import annotations

import subprocess
import time
from pathlib import Path

from colab_job_config import JobConfig, JobPaths


GENOME_PATTERNS = ("*.fna.gz", "*.fasta.gz", "*.fa.gz", "*.fna", "*.fasta", "*.fa")


def genome_files(genomes_dir: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in GENOME_PATTERNS:
        files.extend(genomes_dir.rglob(pattern))
    return sorted(set(files))


def tail_text(path: Path, max_lines: int = 80) -> str:
    if not path.exists():
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-max_lines:])


def wait_for_first_genome(
    config: JobConfig,
    paths: JobPaths,
    download_proc: subprocess.Popen[str] | None,
    dry_run: bool,
) -> None:
    if dry_run:
        print("dry-run: skip waiting for downloaded genomes", flush=True)
        return
    if genome_files(paths.genomes_dir):
        print("Downloaded genomes already present; starting cgMLST.", flush=True)
        return
    if config.download_wait_seconds <= 0:
        print("Download wait disabled; starting cgMLST immediately.", flush=True)
        return

    start = time.monotonic()
    poll_seconds = max(1, config.download_poll_seconds)
    print(
        "Waiting for first downloaded genome before cgMLST: "
        f"timeout={config.download_wait_seconds}s poll={poll_seconds}s",
        flush=True,
    )
    while True:
        genomes = genome_files(paths.genomes_dir)
        if genomes:
            print(f"First downloaded genomes detected: {len(genomes)} file(s). Starting cgMLST.", flush=True)
            return

        elapsed = int(time.monotonic() - start)
        if download_proc is not None and download_proc.poll() is not None:
            raise RuntimeError(
                "Genome download process exited before any FASTA files appeared. "
                f"Exit code: {download_proc.returncode}\n"
                f"Last download log lines:\n{tail_text(paths.download_log, max_lines=120)}"
            )
        if elapsed >= config.download_wait_seconds:
            raise RuntimeError(
                "Timed out waiting for downloaded genomes before cgMLST. "
                f"Waited {elapsed}s; genomes dir: {paths.genomes_dir}\n"
                f"Last download log lines:\n{tail_text(paths.download_log, max_lines=120)}"
            )

        print(
            f"No downloaded genomes yet. Waiting {poll_seconds}s... "
            f"({elapsed}s/{config.download_wait_seconds}s)",
            flush=True,
        )
        time.sleep(poll_seconds)
