from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from colab_job_config import DEFAULT_CONFIG, JobPaths
from colab_job_wait import genome_files, wait_for_first_genome


def make_paths(root: Path) -> JobPaths:
    run_root = root / "drive"
    run_dir = run_root / "run1"
    work_dir = root / "work"
    genomes_dir = root / "genomes"
    return JobPaths(
        run_root=run_root,
        run_dir=run_dir,
        global_dir=run_root / "global",
        archives_dir=run_root / "archives",
        genomes_dir=genomes_dir,
        tools_dir=root / "tools",
        work_dir=work_dir,
        merged_dir=work_dir / "genomes_merged",
        index_dir=work_dir / "DBS_merged",
        batch_work_dir=work_dir / "batch_tmp",
        matrix_out=work_dir / "allele_profile_matrix.local.tsv.gz",
        untyped_out=work_dir / "untyped_full.txt.gz",
        candidate_audit_out=run_dir / "candidate_audit.tsv.gz",
        candidate_fasta_out=work_dir / "candidate_sequences.fasta.gz",
        pass1_ref=root / "pass1.fasta",
        download_work_dir=root / "download_work",
        download_log=run_dir / "download_genomes.log",
        download_manifest=run_dir / "download_manifest.tsv",
    )


def test_wait_for_first_genome_returns_when_genome_exists(tmp_path: Path) -> None:
    paths = make_paths(tmp_path)
    paths.genomes_dir.mkdir(parents=True)
    genome = paths.genomes_dir / "GCF_000001.fna.gz"
    genome.write_text(">contig\nACGT\n", encoding="utf-8")

    wait_for_first_genome(DEFAULT_CONFIG, paths, download_proc=None, dry_run=False)

    assert genome_files(paths.genomes_dir) == [genome]


def test_wait_for_first_genome_reports_download_exit_without_genomes(tmp_path: Path) -> None:
    paths = make_paths(tmp_path)
    paths.run_dir.mkdir(parents=True)
    paths.genomes_dir.mkdir(parents=True)
    paths.download_log.write_text("download failed\n", encoding="utf-8")
    config = replace(DEFAULT_CONFIG, download_wait_seconds=5, download_poll_seconds=1)
    proc = subprocess.Popen([sys.executable, "-c", "raise SystemExit(7)"])
    proc.wait(timeout=10)

    with pytest.raises(RuntimeError, match="exited before any FASTA"):
        wait_for_first_genome(config, paths, download_proc=proc, dry_run=False)
