from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path


SCHEMA_PRESETS = {
    "ecoli": ("Escherichia_coli", "Ecoli"),
    "saureus": ("Staphylococcus_aureus", "Staphylococcus aureus"),
}


@dataclass(frozen=True, slots=True)
class LaunchArgs:
    session: str
    run_id: str
    source: str
    input_file: Path
    gpu: str
    colab_config: Path | None
    auth: str | None
    reuse_session: bool
    reset_session: bool
    skip_drivemount: bool
    dry_run: bool
    exec_timeout: int
    colab_request_timeout: int
    drive_mount_timeout: int
    allow_run_id_session_mismatch: bool
    ncbi_accession_kind: str
    ncbi_species_filter: str
    ncbi_chunk_size: int
    ncbi_max_accessions: int
    bakrep_match: str
    sensitivity_mode: str
    blastn_fallback: str
    minimap2_fallback: str
    min_identity: float
    lexicmap_min_pident: float
    min_contig: int
    min_genome_typing: float
    batch_size: int
    watch_sleep: int
    watch_idle_timeout: int
    multi_allele_ref_mode: str
    multi_allele_reps_per_length: int
    pass3_mode: str
    schema_preset: str
    prepare_pass1_schema: str
    prepare_schema: str
    download_wait_seconds: int = 3600
    download_poll_seconds: int = 30
    lexicmap_timeout: int = 0
    max_runtime_seconds: int = 36_000
    min_runtime_for_new_batch: int = 1_200
    skip_install: bool = False
    skip_download: bool = False
    skip_prepare: bool = False


def trailing_number(value: str) -> str | None:
    match = re.search(r"(?:^|[_-])(\d+)$", value)
    return match.group(1) if match else None


def validate_launch_args(args: LaunchArgs) -> None:
    if args.colab_request_timeout < 10:
        raise ValueError("--colab-request-timeout must be at least 10 seconds")
    if args.drive_mount_timeout < 30:
        raise ValueError("--drive-mount-timeout must be at least 30 seconds")
    if args.lexicmap_timeout < 0:
        raise ValueError("--lexicmap-timeout must be 0 or a positive number of seconds")
    if args.max_runtime_seconds < 0:
        raise ValueError("--max-runtime-seconds must be 0 or a positive number of seconds")
    if args.min_runtime_for_new_batch < 0:
        raise ValueError("--min-runtime-for-new-batch must be 0 or a positive number of seconds")
    session_number = trailing_number(args.session)
    run_number = trailing_number(args.run_id)
    if (
        session_number is not None
        and run_number is not None
        and session_number != run_number
        and not args.allow_run_id_session_mismatch
    ):
        raise ValueError(
            "Session and run-id numbers differ: "
            f"--session {args.session!r} but --run-id {args.run_id!r}. "
            f"Use --run-id ending in _{session_number}, or pass "
            "--allow-run-id-session-mismatch if this is intentional."
        )


def schema_names_from_preset(preset: str) -> tuple[str, str]:
    if preset not in SCHEMA_PRESETS:
        raise ValueError(f"Unsupported schema preset: {preset}")
    return SCHEMA_PRESETS[preset]


def parse_args() -> LaunchArgs:
    parser = argparse.ArgumentParser(description="Launch a cgMLST run on Google Colab CLI from WSL/Linux.")
    parser.add_argument("--session", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--source", choices=("ncbi", "bakrep"), default="ncbi")
    parser.add_argument("--input-file", type=Path, required=True)
    parser.add_argument("--gpu", default="")
    parser.add_argument("--colab-config", type=Path)
    parser.add_argument("--auth", choices=("oauth2", "adc"))
    parser.add_argument("--reuse-session", action="store_true")
    parser.add_argument(
        "--reset-session",
        action="store_true",
        help="Stop the named Colab session first, then create a fresh runtime. "
        "Use this when --reuse-session hits 404 /api/kernels.",
    )
    parser.add_argument("--skip-drivemount", action="store_true")
    parser.add_argument("--skip-install", action="store_true")
    parser.add_argument("--skip-download", action="store_true")
    parser.add_argument("--skip-prepare", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--exec-timeout", type=int, default=86_400)
    parser.add_argument(
        "--colab-request-timeout",
        type=int,
        default=60,
        help="Low-level Colab CLI HTTP request timeout in seconds. "
        "Raises the default 10s kernel-status timeout that can fail on busy Colab runtimes.",
    )
    parser.add_argument(
        "--drive-mount-timeout",
        type=int,
        default=300,
        help="Low-level Colab CLI timeout in seconds for Google Drive mount and mount verification.",
    )
    parser.add_argument(
        "--allow-run-id-session-mismatch",
        action="store_true",
        help="Allow session suffix and run-id suffix to differ. Normally this is blocked to avoid mixing Drive outputs.",
    )
    parser.add_argument("--ncbi-accession-kind", default="biosample")
    parser.add_argument("--ncbi-species-filter", default="")
    parser.add_argument("--ncbi-chunk-size", type=int, default=200)
    parser.add_argument("--ncbi-max-accessions", type=int, default=0)
    parser.add_argument("--bakrep-match", default="tool:bakta,filetype:fna")
    parser.add_argument("--sensitivity-mode", choices=("standard", "high", "ultimate"), default="ultimate")
    parser.add_argument("--blastn-fallback", choices=("off", "on", "auto"), default="auto")
    parser.add_argument("--minimap2-fallback", choices=("off", "on", "auto"), default="off")
    parser.add_argument("--min-identity", type=float, default=80.0)
    parser.add_argument("--lexicmap-min-pident", type=float, default=70.0)
    parser.add_argument(
        "--lexicmap-timeout",
        type=int,
        default=0,
        help="Maximum seconds for one LexicMap command. 0 = no inner timeout (default).",
    )
    parser.add_argument("--min-contig", type=int, default=200)
    parser.add_argument("--min-genome-typing", type=float, default=70.0)
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--watch-sleep", type=int, default=10)
    parser.add_argument(
        "--watch-idle-timeout",
        type=int,
        default=300,
        help="Exit cgmlst_run.py --watch after this many idle seconds with no new genomes. 0 = never exit.",
    )
    parser.add_argument(
        "--max-runtime-seconds",
        type=int,
        default=36_000,
        help="Soft cgmlst_run.py runtime watchdog. 0 = disabled. Default: 36000 (10h) for Colab free-tier safety.",
    )
    parser.add_argument(
        "--min-runtime-for-new-batch",
        type=int,
        default=1_200,
        help="Do not start a new cgMLST batch unless this many seconds remain before --max-runtime-seconds. "
        "0 = disabled. Default: 1200.",
    )
    parser.add_argument(
        "--download-wait-seconds",
        type=int,
        default=3600,
        help="Wait this long for the first downloaded genome before starting cgMLST. 0 = do not wait.",
    )
    parser.add_argument("--download-poll-seconds", type=int, default=30)
    parser.add_argument(
        "--multi-allele-ref-mode",
        choices=("all", "representatives", "representatives-then-full"),
        default="representatives-then-full",
    )
    parser.add_argument("--multi-allele-reps-per-length", type=int, default=2)
    parser.add_argument("--pass3-mode", choices=("auto", "fast", "full", "off"), default="auto")
    parser.add_argument("--schema-preset", choices=tuple(SCHEMA_PRESETS), default="ecoli")
    parser.add_argument("--prepare-pass1-schema", default=None)
    parser.add_argument("--prepare-schema", default=None)
    raw = parser.parse_args()
    preset_pass1_schema, preset_schema = schema_names_from_preset(raw.schema_preset)
    return LaunchArgs(
        session=raw.session,
        run_id=raw.run_id,
        source=raw.source,
        input_file=raw.input_file,
        gpu=raw.gpu,
        colab_config=raw.colab_config,
        auth=raw.auth,
        reuse_session=raw.reuse_session,
        reset_session=raw.reset_session,
        skip_drivemount=raw.skip_drivemount,
        dry_run=raw.dry_run,
        exec_timeout=raw.exec_timeout,
        colab_request_timeout=raw.colab_request_timeout,
        drive_mount_timeout=raw.drive_mount_timeout,
        allow_run_id_session_mismatch=raw.allow_run_id_session_mismatch,
        ncbi_accession_kind=raw.ncbi_accession_kind,
        ncbi_species_filter=raw.ncbi_species_filter,
        ncbi_chunk_size=raw.ncbi_chunk_size,
        ncbi_max_accessions=raw.ncbi_max_accessions,
        bakrep_match=raw.bakrep_match,
        sensitivity_mode=raw.sensitivity_mode,
        blastn_fallback=raw.blastn_fallback,
        minimap2_fallback=raw.minimap2_fallback,
        min_identity=raw.min_identity,
        lexicmap_min_pident=raw.lexicmap_min_pident,
        min_contig=raw.min_contig,
        min_genome_typing=raw.min_genome_typing,
        batch_size=raw.batch_size,
        watch_sleep=raw.watch_sleep,
        watch_idle_timeout=raw.watch_idle_timeout,
        max_runtime_seconds=raw.max_runtime_seconds,
        min_runtime_for_new_batch=raw.min_runtime_for_new_batch,
        multi_allele_ref_mode=raw.multi_allele_ref_mode,
        multi_allele_reps_per_length=raw.multi_allele_reps_per_length,
        pass3_mode=raw.pass3_mode,
        schema_preset=raw.schema_preset,
        prepare_pass1_schema=raw.prepare_pass1_schema or preset_pass1_schema,
        prepare_schema=raw.prepare_schema or preset_schema,
        download_wait_seconds=raw.download_wait_seconds,
        download_poll_seconds=raw.download_poll_seconds,
        lexicmap_timeout=raw.lexicmap_timeout,
        skip_install=raw.skip_install,
        skip_download=raw.skip_download,
        skip_prepare=raw.skip_prepare,
    )
