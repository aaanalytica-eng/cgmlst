from __future__ import annotations

import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from colab_job_config import JobConfig, JobPaths, REQUIRED_PROJECT_FILES


REQUIRED_PYTHON_PACKAGES = (
    "biopython",
    "lmdb",
    "parasail",
    "requests",
    "beautifulsoup4",
    "tqdm",
    "urllib3",
)


@dataclass(frozen=True, slots=True)
class RuntimeFlags:
    dry_run: bool
    skip_download: bool
    skip_prepare: bool


class NullLog:
    def __enter__(self) -> "NullLog":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        return None

    def write(self, text: str) -> int:
        return len(text)

    def flush(self) -> None:
        return None


def run_cmd(cmd: list[str], log_path: Path | None = None, dry_run: bool = False) -> int:
    print("CMD:", shlex.join(cmd), flush=True)
    if dry_run:
        return 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1) as proc:
        if proc.stdout is None:
            raise RuntimeError("subprocess stdout was not captured")
        with (log_path.open("a", encoding="utf-8") if log_path else NullLog()) as log:
            for line in proc.stdout:
                print(line, end="", flush=True)
                log.write(line)
                log.flush()
        return proc.wait()


def ensure_dirs(paths: JobPaths) -> None:
    for path in (
        paths.run_root,
        paths.run_dir,
        paths.global_dir,
        paths.archives_dir,
        paths.genomes_dir,
        paths.tools_dir,
        paths.work_dir,
        paths.merged_dir,
        paths.index_dir,
        paths.batch_work_dir,
        paths.download_work_dir,
    ):
        path.mkdir(parents=True, exist_ok=True)


def chmod_tools(paths: JobPaths) -> None:
    for root in (Path("/content"), paths.tools_dir):
        for pattern in ("lexicmap*", "blastn*", "minimap2*"):
            tools = root.rglob(pattern) if root == paths.tools_dir else root.glob(pattern)
            for tool in tools:
                if tool.is_file():
                    tool.chmod(tool.stat().st_mode | 0o755)


def install_python_packages(dry_run: bool) -> None:
    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "-q",
        "--upgrade",
        *REQUIRED_PYTHON_PACKAGES,
    ]
    code = run_cmd(cmd, dry_run=dry_run)
    if code != 0:
        raise RuntimeError(f"Command failed: {shlex.join(cmd)}")


def validate_inputs(config: JobConfig) -> None:
    missing = [name for name in REQUIRED_PROJECT_FILES if not (Path("/content") / name).exists()]
    if missing:
        raise FileNotFoundError("Missing project files in /content: " + ", ".join(missing))
    source = config.download_source.lower().strip()
    if source == "ncbi" and not config.ncbi_metadata_tsv.exists():
        raise FileNotFoundError(f"Missing NCBI input: {config.ncbi_metadata_tsv}")
    if source == "bakrep" and not config.bakrep_tsv.exists():
        raise FileNotFoundError(f"Missing BakRep input: {config.bakrep_tsv}")
    if source not in {"ncbi", "bakrep"}:
        raise ValueError("download_source must be 'ncbi' or 'bakrep'")


def build_download_cmd(config: JobConfig, paths: JobPaths) -> list[str]:
    source = config.download_source.lower().strip()
    cmd = [
        sys.executable,
        "-u",
        "/content/download_genomes.py",
        "--source",
        source,
        "--out-dir",
        str(paths.genomes_dir),
        "--work-dir",
        str(paths.download_work_dir),
        "--tools-dir",
        str(paths.tools_dir),
        "--log-file",
        str(paths.download_log),
        "--manifest-out",
        str(paths.download_manifest),
        "--force",
    ]
    if source == "ncbi":
        cmd += [
            "--accessions-file",
            str(config.ncbi_metadata_tsv),
            "--ncbi-accession-kind",
            config.ncbi_accession_kind,
            "--ncbi-extra-arg=--no-progressbar",
        ]
        if config.ncbi_species_filter:
            cmd += ["--ncbi-species", config.ncbi_species_filter]
        if config.ncbi_max_accessions > 0:
            cmd += ["--ncbi-max-accessions", str(config.ncbi_max_accessions)]
        if config.ncbi_chunk_size > 0:
            cmd += ["--ncbi-chunk-size", str(config.ncbi_chunk_size)]
    else:
        cmd += ["--bakrep-tsv", str(config.bakrep_tsv), "--bakrep-match", config.bakrep_match]
    return cmd


def start_download(config: JobConfig, paths: JobPaths, dry_run: bool) -> subprocess.Popen[str] | None:
    cmd = build_download_cmd(config, paths)
    attempt_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (paths.run_dir / "download_attempt_id.txt").write_text(attempt_id + "\n", encoding="utf-8")
    print("download command:", shlex.join(cmd), flush=True)
    if dry_run:
        return None
    return subprocess.Popen(
        cmd,
        stdout=paths.download_log.open("a", encoding="utf-8"),
        stderr=subprocess.STDOUT,
        text=True,
    )


def prepare_schema(config: JobConfig, dry_run: bool) -> None:
    cmd = [
        sys.executable,
        "/content/prepare_cgmlst.py",
        "--schema",
        config.prepare_schema,
        "--pass1-schema",
        config.prepare_pass1_schema,
    ]
    code = run_cmd(cmd, dry_run=dry_run)
    if code != 0:
        raise RuntimeError(f"Command failed: {shlex.join(cmd)}")


def build_cgmlst_cmd(config: JobConfig, paths: JobPaths) -> list[str]:
    return [
        sys.executable,
        "-u",
        "/content/cgmlst_run.py",
        "--genomes-dir",
        str(paths.genomes_dir),
        "--ref-fasta",
        str(paths.pass1_ref),
        "--schema",
        config.prepare_schema,
        "--merged-dir",
        str(paths.merged_dir),
        "--index-dir",
        str(paths.index_dir),
        "--batch-work-dir",
        str(paths.batch_work_dir),
        "--tools-dir",
        str(paths.tools_dir),
        "--output",
        str(paths.run_dir / "results.tsv.gz"),
        "--matrix-out",
        str(paths.matrix_out),
        "--untyped",
        str(paths.untyped_out),
        "--candidate-audit-out",
        str(paths.candidate_audit_out),
        "--candidate-fasta-out",
        str(paths.candidate_fasta_out),
        "--sensitivity-mode",
        config.sensitivity_mode,
        "--blastn-fallback",
        config.blastn_fallback,
        "--minimap2-fallback",
        config.minimap2_fallback,
        "--min-identity",
        str(config.min_identity),
        "--lexicmap-min-pident",
        str(config.lexicmap_min_pident),
        "--lexicmap-timeout",
        str(config.lexicmap_timeout),
        "--min-contig",
        str(config.min_contig),
        "--min-genome-typing",
        str(config.min_genome_typing),
        "--multi-allele-ref-mode",
        config.multi_allele_ref_mode,
        "--multi-allele-reps-per-length",
        str(config.multi_allele_reps_per_length),
        "--pass3-mode",
        config.pass3_mode,
        "--novel-overlay-dir",
        str(paths.run_dir / "novel_overlay"),
        "--novel-registry",
        str(paths.run_dir / "novel_alleles.tsv"),
        "--manifest-out",
        str(paths.run_dir / "run_manifest.json"),
        "--register-novel",
        "--no-novel-lmdb",
        "--batch-size",
        str(config.batch_size),
        "--watch",
        "--watch-sleep",
        str(config.watch_sleep),
        "--watch-idle-timeout",
        str(config.watch_idle_timeout),
        "--max-runtime-seconds",
        str(config.max_runtime_seconds),
        "--min-runtime-for-new-batch",
        str(config.min_runtime_for_new_batch),
        "-r",
        "--pattern",
        "*.gz",
    ]


def run_cgmlst(config: JobConfig, paths: JobPaths, dry_run: bool) -> int:
    return run_cmd(build_cgmlst_cmd(config, paths), paths.run_dir / "cgmlst_run.log", dry_run=dry_run)
