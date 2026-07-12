#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from colab_cli_args import LaunchArgs, parse_args, validate_launch_args
from colab_cli_drive import drive_mount_check_code


PROJECT_FILES = (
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
    "run_cgmlst_colab_job.py",
)

TOOL_FILES = ("lexicmap", "blastn", "minimap2")

def run(cmd: list[str], dry_run: bool, env: dict[str, str] | None = None) -> None:
    prefix = ""
    if env is not None and "REQUEST_TIMEOUT" in env and cmd and cmd[0] == "colab":
        prefix = f"REQUEST_TIMEOUT={env['REQUEST_TIMEOUT']} "
    print("+", prefix + shlex.join(cmd), flush=True)
    if dry_run:
        return
    try:
        subprocess.run(cmd, check=True, env=env)
    except subprocess.CalledProcessError as exc:
        hint = colab_failure_hint(cmd)
        if hint:
            print(hint, file=sys.stderr, flush=True)
        raise SystemExit(exc.returncode) from exc


def run_colab_code(
    args: LaunchArgs,
    code: str,
    label: str,
    request_timeout: int | None = None,
    failure_message: str | None = None,
) -> None:
    cmd = [*colab_base(args), "exec", "-s", args.session]
    timeout = request_timeout if request_timeout is not None else args.colab_request_timeout
    print(
        "+",
        f"REQUEST_TIMEOUT={timeout} " + shlex.join(cmd) + f"  # {label}",
        flush=True,
    )
    if args.dry_run:
        return
    try:
        subprocess.run(cmd, input=code, text=True, check=True, env=colab_env(args, timeout))
    except subprocess.CalledProcessError as exc:
        print(
            failure_message
            or "\nGoogle Drive mount verification failed. Re-open the Drive authorization link, "
            "make sure the correct Google account is selected, then rerun with --reset-session.",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(exc.returncode) from exc


def colab_failure_hint(cmd: list[str]) -> str:
    if "colab" not in cmd:
        return ""
    if "new" in cmd:
        return (
            "\nColab could not create a new session. If the session already exists "
            "or the account reached its assignment limit, run the launcher again "
            "with --reuse-session, or stop unused sessions with: colab sessions; "
            "colab stop -s <session>."
        )
    if "drivemount" in cmd or "exec" in cmd:
        return (
            "\nColab runtime did not respond through the stored session endpoint. "
            "If the traceback mentions Timeout waiting for reply during drivemount, "
            "rerun with --drive-mount-timeout 600. If it mentions 404 /api/kernels, "
            "the session is stale; rerun with --reset-session to stop that record "
            "and create a fresh Colab runtime."
        )
    return ""


def colab_env(args: LaunchArgs, request_timeout: int | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["REQUEST_TIMEOUT"] = str(request_timeout if request_timeout is not None else args.colab_request_timeout)
    return env


def colab_base(args: LaunchArgs) -> list[str]:
    cmd = ["colab"]
    if args.colab_config is not None:
        cmd += ["--config", str(args.colab_config)]
    if args.auth:
        cmd += ["--auth", args.auth]
    return cmd


def require_files(paths: list[Path]) -> None:
    missing = [str(path) for path in paths if not path.exists()]
    if missing:
        raise FileNotFoundError("Missing local files: " + ", ".join(missing))


def remote_input_path(args: LaunchArgs) -> str:
    match args.source:
        case "ncbi":
            return "/content/st131_ncbi_biosamples.txt"
        case "bakrep":
            return "/content/bakrep_export.tsv"
        case unreachable:
            raise ValueError(f"Unsupported source: {unreachable}")


def colab_contents_path(remote: str) -> str:
    return remote.lstrip("/")


def write_remote_config(args: LaunchArgs, out: Path) -> None:
    remote_input = remote_input_path(args)
    config = {
        "run_id": args.run_id,
        "download_source": args.source,
        "ncbi_metadata_tsv": remote_input if args.source == "ncbi" else "/content/st131_ncbi_biosamples.txt",
        "ncbi_accession_kind": args.ncbi_accession_kind,
        "ncbi_species_filter": args.ncbi_species_filter,
        "ncbi_max_accessions": args.ncbi_max_accessions,
        "ncbi_chunk_size": args.ncbi_chunk_size,
        "bakrep_tsv": remote_input if args.source == "bakrep" else "/content/bakrep_export.tsv",
        "bakrep_match": args.bakrep_match,
        "sensitivity_mode": args.sensitivity_mode,
        "blastn_fallback": args.blastn_fallback,
        "minimap2_fallback": args.minimap2_fallback,
        "min_identity": args.min_identity,
        "lexicmap_min_pident": args.lexicmap_min_pident,
        "lexicmap_timeout": args.lexicmap_timeout,
        "min_contig": args.min_contig,
        "min_genome_typing": args.min_genome_typing,
        "batch_size": args.batch_size,
        "watch_sleep": args.watch_sleep,
        "watch_idle_timeout": args.watch_idle_timeout,
        "max_runtime_seconds": args.max_runtime_seconds,
        "min_runtime_for_new_batch": args.min_runtime_for_new_batch,
        "download_wait_seconds": args.download_wait_seconds,
        "download_poll_seconds": args.download_poll_seconds,
        "multi_allele_ref_mode": args.multi_allele_ref_mode,
        "multi_allele_reps_per_length": args.multi_allele_reps_per_length,
        "pass3_mode": args.pass3_mode,
        "schema_preset": args.schema_preset,
        "prepare_pass1_schema": args.prepare_pass1_schema,
        "prepare_schema": args.prepare_schema,
        "skip_install": args.skip_install,
        "skip_download": args.skip_download,
        "skip_prepare": args.skip_prepare,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def upload_file(args: LaunchArgs, local: Path, remote: str) -> None:
    run(
        [*colab_base(args), "upload", "-s", args.session, str(local), colab_contents_path(remote)],
        args.dry_run,
        colab_env(args),
    )


def stop_session(args: LaunchArgs) -> None:
    cmd = [*colab_base(args), "stop", "-s", args.session]
    print("+", f"REQUEST_TIMEOUT={args.colab_request_timeout} " + shlex.join(cmd), flush=True)
    if args.dry_run:
        return
    result = subprocess.run(cmd, env=colab_env(args), check=False)
    if result.returncode != 0:
        print(
            f"colab stop returned {result.returncode}; the stored endpoint may already be stale. "
            "Continuing with new session creation.",
            file=sys.stderr,
            flush=True,
        )


def create_session(args: LaunchArgs) -> None:
    if args.reuse_session and not args.reset_session:
        return
    cmd = [*colab_base(args), "new", "-s", args.session]
    if args.gpu:
        cmd += ["--gpu", args.gpu]
    run(cmd, args.dry_run, colab_env(args))


def verify_reused_session(args: LaunchArgs) -> None:
    if not args.reuse_session or args.reset_session:
        return
    if not (args.skip_drivemount or args.skip_install or args.skip_download or args.skip_prepare):
        return
    run_colab_code(
        args,
        "print('cgmlst_colab_session_alive')\n",
        "verify reused Colab session is alive before upload",
        args.colab_request_timeout,
        "\nThe stored Colab session did not respond before upload. "
        "The VM was probably stopped by Colab, so local /content files are gone. "
        "Rerun with --reset-session and remove --skip-drivemount --skip-install "
        "--skip-download --skip-prepare.",
    )


def upload_project(args: LaunchArgs, repo: Path, config_path: Path) -> None:
    for name in PROJECT_FILES:
        upload_file(args, repo / name, f"/content/{name}")
    for name in TOOL_FILES:
        local = repo / name
        if local.exists():
            upload_file(args, local, f"/content/{name}")
    upload_file(args, args.input_file, remote_input_path(args))
    upload_file(args, config_path, "/content/cgmlst_colab_config.json")


def launch(args: LaunchArgs) -> None:
    validate_launch_args(args)
    repo = Path(__file__).resolve().parent
    local_files = [repo / name for name in PROJECT_FILES]
    local_files.append(args.input_file)
    require_files(local_files)
    config_path = repo / ".colab_cli" / f"{args.run_id}.json"
    write_remote_config(args, config_path)
    if args.reset_session:
        stop_session(args)
    create_session(args)
    verify_reused_session(args)
    if not args.skip_drivemount:
        run(
            [*colab_base(args), "drivemount", "-s", args.session],
            args.dry_run,
            colab_env(args, args.drive_mount_timeout),
        )
        run_colab_code(
            args,
            drive_mount_check_code(),
            "verify Google Drive mount",
            args.drive_mount_timeout,
        )
    upload_project(args, repo, config_path)
    run(
        [
            *colab_base(args),
            "exec",
            "-s",
            args.session,
            "--timeout",
            str(args.exec_timeout),
            "-f",
            str(repo / "run_cgmlst_colab_job.py"),
        ],
        args.dry_run,
        colab_env(args),
    )


def main() -> int:
    launch(parse_args())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
