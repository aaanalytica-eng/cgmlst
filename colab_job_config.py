from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class JobConfig:
    run_id: str
    download_source: str
    ncbi_metadata_tsv: Path
    ncbi_accession_kind: str
    ncbi_species_filter: str
    ncbi_max_accessions: int
    ncbi_chunk_size: int
    bakrep_tsv: Path
    bakrep_match: str
    sensitivity_mode: str
    blastn_fallback: str
    minimap2_fallback: str
    min_identity: float
    lexicmap_min_pident: float
    lexicmap_timeout: int
    min_contig: int
    min_genome_typing: float
    batch_size: int
    watch_sleep: int
    watch_idle_timeout: int
    max_runtime_seconds: int
    min_runtime_for_new_batch: int
    download_wait_seconds: int
    download_poll_seconds: int
    multi_allele_ref_mode: str
    multi_allele_reps_per_length: int
    pass3_mode: str
    schema_preset: str
    prepare_pass1_schema: str
    prepare_schema: str
    skip_install: bool
    skip_download: bool
    skip_prepare: bool


@dataclass(frozen=True, slots=True)
class JobPaths:
    run_root: Path
    run_dir: Path
    global_dir: Path
    archives_dir: Path
    genomes_dir: Path
    tools_dir: Path
    work_dir: Path
    merged_dir: Path
    index_dir: Path
    batch_work_dir: Path
    matrix_out: Path
    untyped_out: Path
    candidate_audit_out: Path
    candidate_fasta_out: Path
    pass1_ref: Path
    download_work_dir: Path
    download_log: Path
    download_manifest: Path


DEFAULT_CONFIG = JobConfig(
    run_id="colab1",
    download_source="ncbi",
    ncbi_metadata_tsv=Path("/content/st131_ncbi_biosamples.txt"),
    ncbi_accession_kind="biosample",
    ncbi_species_filter="",
    ncbi_max_accessions=0,
    ncbi_chunk_size=200,
    bakrep_tsv=Path("/content/bakrep_export.tsv"),
    bakrep_match="tool:bakta,filetype:fna",
    sensitivity_mode="ultimate",
    blastn_fallback="auto",
    minimap2_fallback="off",
    min_identity=80.0,
    lexicmap_min_pident=70.0,
    lexicmap_timeout=0,
    min_contig=200,
    min_genome_typing=70.0,
    batch_size=200,
    watch_sleep=10,
    watch_idle_timeout=300,
    max_runtime_seconds=36_000,
    min_runtime_for_new_batch=1_200,
    download_wait_seconds=3600,
    download_poll_seconds=30,
    multi_allele_ref_mode="representatives-then-full",
    multi_allele_reps_per_length=2,
    pass3_mode="auto",
    schema_preset="ecoli",
    prepare_pass1_schema="Escherichia_coli",
    prepare_schema="Ecoli",
    skip_install=False,
    skip_download=False,
    skip_prepare=False,
)

REQUIRED_PROJECT_FILES = (
    "cgmlst_run.py",
    "download_genomes.py",
    "prepare_cgmlst.py",
    "pass1_reference.py",
    "tool_resolver.py",
    "blastn_fallback.py",
    "blastn_pairs.py",
    "candidate_audit.py",
    "candidate_sequences.py",
    "merge_novel_overlays.py",
    "archive_merge.py",
    "novel_overlay_merge.py",
    "novel_results_remap.py",
    "colab_job_config.py",
    "colab_job_archive.py",
    "colab_job_runtime.py",
    "colab_job_wait.py",
)


def load_config(path: Path) -> JobConfig:
    if not path.exists():
        return DEFAULT_CONFIG
    raw = json.loads(path.read_text(encoding="utf-8"))
    return JobConfig(
        run_id=str(raw.get("run_id", DEFAULT_CONFIG.run_id)),
        download_source=str(raw.get("download_source", DEFAULT_CONFIG.download_source)),
        ncbi_metadata_tsv=Path(raw.get("ncbi_metadata_tsv", str(DEFAULT_CONFIG.ncbi_metadata_tsv))),
        ncbi_accession_kind=str(raw.get("ncbi_accession_kind", DEFAULT_CONFIG.ncbi_accession_kind)),
        ncbi_species_filter=str(raw.get("ncbi_species_filter", DEFAULT_CONFIG.ncbi_species_filter)),
        ncbi_max_accessions=int(raw.get("ncbi_max_accessions", DEFAULT_CONFIG.ncbi_max_accessions)),
        ncbi_chunk_size=int(raw.get("ncbi_chunk_size", DEFAULT_CONFIG.ncbi_chunk_size)),
        bakrep_tsv=Path(raw.get("bakrep_tsv", str(DEFAULT_CONFIG.bakrep_tsv))),
        bakrep_match=str(raw.get("bakrep_match", DEFAULT_CONFIG.bakrep_match)),
        sensitivity_mode=str(raw.get("sensitivity_mode", DEFAULT_CONFIG.sensitivity_mode)),
        blastn_fallback=str(raw.get("blastn_fallback", DEFAULT_CONFIG.blastn_fallback)),
        minimap2_fallback=str(raw.get("minimap2_fallback", DEFAULT_CONFIG.minimap2_fallback)),
        min_identity=float(raw.get("min_identity", DEFAULT_CONFIG.min_identity)),
        lexicmap_min_pident=float(raw.get("lexicmap_min_pident", DEFAULT_CONFIG.lexicmap_min_pident)),
        lexicmap_timeout=int(raw.get("lexicmap_timeout", DEFAULT_CONFIG.lexicmap_timeout)),
        min_contig=int(raw.get("min_contig", DEFAULT_CONFIG.min_contig)),
        min_genome_typing=float(raw.get("min_genome_typing", DEFAULT_CONFIG.min_genome_typing)),
        batch_size=int(raw.get("batch_size", DEFAULT_CONFIG.batch_size)),
        watch_sleep=int(raw.get("watch_sleep", DEFAULT_CONFIG.watch_sleep)),
        watch_idle_timeout=int(raw.get("watch_idle_timeout", DEFAULT_CONFIG.watch_idle_timeout)),
        max_runtime_seconds=int(raw.get("max_runtime_seconds", DEFAULT_CONFIG.max_runtime_seconds)),
        min_runtime_for_new_batch=int(
            raw.get("min_runtime_for_new_batch", DEFAULT_CONFIG.min_runtime_for_new_batch),
        ),
        download_wait_seconds=int(raw.get("download_wait_seconds", DEFAULT_CONFIG.download_wait_seconds)),
        download_poll_seconds=int(raw.get("download_poll_seconds", DEFAULT_CONFIG.download_poll_seconds)),
        multi_allele_ref_mode=str(raw.get("multi_allele_ref_mode", DEFAULT_CONFIG.multi_allele_ref_mode)),
        multi_allele_reps_per_length=int(raw.get("multi_allele_reps_per_length", DEFAULT_CONFIG.multi_allele_reps_per_length)),
        pass3_mode=str(raw.get("pass3_mode", DEFAULT_CONFIG.pass3_mode)),
        schema_preset=str(raw.get("schema_preset", DEFAULT_CONFIG.schema_preset)),
        prepare_pass1_schema=str(raw.get("prepare_pass1_schema", DEFAULT_CONFIG.prepare_pass1_schema)),
        prepare_schema=str(raw.get("prepare_schema", DEFAULT_CONFIG.prepare_schema)),
        skip_install=bool(raw.get("skip_install", DEFAULT_CONFIG.skip_install)),
        skip_download=bool(raw.get("skip_download", DEFAULT_CONFIG.skip_download)),
        skip_prepare=bool(raw.get("skip_prepare", DEFAULT_CONFIG.skip_prepare)),
    )


def build_paths(config: JobConfig) -> JobPaths:
    run_root = Path("/content/drive/MyDrive/cgmlst_runs")
    run_dir = run_root / config.run_id
    work_dir = Path("/content/cgmlst_work") / config.run_id
    return JobPaths(
        run_root=run_root,
        run_dir=run_dir,
        global_dir=run_root / "global",
        archives_dir=run_root / "archives",
        genomes_dir=Path("/content/st131_genomes"),
        tools_dir=Path("/content/tools"),
        work_dir=work_dir,
        merged_dir=work_dir / "genomes_merged",
        index_dir=work_dir / "DBS_merged",
        batch_work_dir=work_dir / "batch_tmp",
        matrix_out=work_dir / "allele_profile_matrix.local.tsv.gz",
        untyped_out=work_dir / "untyped_full.txt.gz",
        candidate_audit_out=run_dir / "candidate_audit.tsv.gz",
        candidate_fasta_out=work_dir / "candidate_sequences.fasta.gz",
        pass1_ref=Path(
            f"/content/cgmlst_prep_temp/01/pass1_reference/"
            f"{config.prepare_pass1_schema}_ref_downloaded_pass1.fasta",
        ),
        download_work_dir=Path("/content/genome_download_work") / config.run_id,
        download_log=run_dir / "download_genomes.log",
        download_manifest=run_dir / "download_manifest.tsv",
    )
