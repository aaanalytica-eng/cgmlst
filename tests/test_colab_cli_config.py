from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from colab_cli_launcher import (
    LaunchArgs,
    colab_env,
    colab_failure_hint,
    parse_args,
    upload_file,
    validate_launch_args,
    verify_reused_session,
    write_remote_config,
)
from colab_cli_drive import drive_mount_check_code
from colab_job_config import build_paths, load_config
from colab_job_runtime import build_cgmlst_cmd, install_python_packages
from run_cgmlst_colab_job import parser


def test_launcher_writes_extended_colab_job_config(tmp_path: Path) -> None:
    config_path = tmp_path / "job.json"
    args = LaunchArgs(
        session="s1",
        run_id="run1",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth="oauth2",
        reuse_session=False,
        reset_session=False,
        skip_drivemount=False,
        dry_run=True,
        exec_timeout=86_400,
        colab_request_timeout=60,
        drive_mount_timeout=300,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="Escherichia coli",
        ncbi_chunk_size=123,
        ncbi_max_accessions=10,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="ultimate",
        blastn_fallback="auto",
        minimap2_fallback="off",
        min_identity=81.0,
        lexicmap_min_pident=70.0,
        min_contig=200,
        min_genome_typing=65.0,
        batch_size=50,
        watch_sleep=7,
        watch_idle_timeout=123,
        multi_allele_ref_mode="representatives-then-full",
        multi_allele_reps_per_length=3,
        pass3_mode="auto",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )

    write_remote_config(args, config_path)
    config = load_config(config_path)

    assert config.run_id == "run1"
    assert config.ncbi_species_filter == "Escherichia coli"
    assert config.ncbi_chunk_size == 123
    assert config.min_identity == 81.0
    assert config.lexicmap_min_pident == 70.0
    assert config.batch_size == 50
    assert config.watch_idle_timeout == 123
    assert config.max_runtime_seconds == 36_000
    assert config.min_runtime_for_new_batch == 1_200
    assert config.download_wait_seconds == 3600
    assert config.download_poll_seconds == 30
    assert config.multi_allele_reps_per_length == 3
    assert config.schema_preset == "ecoli"
    assert config.prepare_pass1_schema == "Escherichia_coli"
    assert config.prepare_schema == "Ecoli"


def test_colab_job_command_uses_extended_config(tmp_path: Path) -> None:
    config_path = tmp_path / "job.json"
    args = LaunchArgs(
        session="s1",
        run_id="run1",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth=None,
        reuse_session=False,
        reset_session=False,
        skip_drivemount=False,
        dry_run=True,
        exec_timeout=86_400,
        colab_request_timeout=60,
        drive_mount_timeout=300,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="",
        ncbi_chunk_size=200,
        ncbi_max_accessions=0,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="high",
        blastn_fallback="off",
        minimap2_fallback="off",
        min_identity=82.0,
        lexicmap_min_pident=71.0,
        min_contig=250,
        min_genome_typing=60.0,
        batch_size=25,
        watch_sleep=11,
        watch_idle_timeout=222,
        multi_allele_ref_mode="representatives",
        multi_allele_reps_per_length=4,
        pass3_mode="fast",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )
    write_remote_config(args, config_path)
    config = load_config(config_path)
    cmd = build_cgmlst_cmd(config, build_paths(config))

    assert cmd[cmd.index("--sensitivity-mode") + 1] == "high"
    assert cmd[cmd.index("--blastn-fallback") + 1] == "off"
    assert cmd[cmd.index("--min-identity") + 1] == "82.0"
    assert cmd[cmd.index("--lexicmap-min-pident") + 1] == "71.0"
    assert cmd[cmd.index("--min-contig") + 1] == "250"
    assert cmd[cmd.index("--batch-size") + 1] == "25"
    assert cmd[cmd.index("--watch-idle-timeout") + 1] == "222"
    assert cmd[cmd.index("--max-runtime-seconds") + 1] == "36000"
    assert cmd[cmd.index("--min-runtime-for-new-batch") + 1] == "1200"
    assert cmd[cmd.index("--multi-allele-ref-mode") + 1] == "representatives"
    assert cmd[cmd.index("--multi-allele-reps-per-length") + 1] == "4"
    assert cmd[cmd.index("--pass3-mode") + 1] == "fast"


def test_launcher_schema_preset_derives_prepare_schema_names(monkeypatch) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "colab_cli_launcher.py",
            "--session",
            "s1",
            "--run-id",
            "run1",
            "--input-file",
            "biosamples.txt",
            "--schema-preset",
            "ecoli",
        ],
    )

    args = parse_args()

    assert args.schema_preset == "ecoli"
    assert args.prepare_pass1_schema == "Escherichia_coli"
    assert args.prepare_schema == "Ecoli"


def test_colab_job_parser_tolerates_ipykernel_arguments() -> None:
    args, unknown = parser().parse_known_args(["--dry-run", "--skip-install", "-f", "/root/kernel.json"])

    assert args.dry_run is True
    assert args.skip_install is True
    assert unknown == ["-f", "/root/kernel.json"]


def test_colab_new_failure_hint_mentions_reuse_session() -> None:
    hint = colab_failure_hint(["colab", "--auth", "oauth2", "new", "-s", "s1"])

    assert "--reuse-session" in hint
    assert "colab stop" in hint


def test_colab_runtime_failure_hint_mentions_reset_session() -> None:
    hint = colab_failure_hint(["colab", "--auth", "oauth2", "drivemount", "-s", "s1"])

    assert "404 /api/kernels" in hint
    assert "--reset-session" in hint


def test_drive_mount_check_code_requires_writable_mydrive() -> None:
    code = drive_mount_check_code()

    assert "/content/drive/MyDrive" in code
    assert "os.path.ismount" in code
    assert ".cgmlst_drive_mount_check" in code
    assert "sentinel.write_text" in code


def test_launcher_colab_env_sets_request_timeout(tmp_path: Path) -> None:
    args = LaunchArgs(
        session="eco-st131-1",
        run_id="colab_eco_st131_1",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth=None,
        reuse_session=False,
        reset_session=False,
        skip_drivemount=False,
        dry_run=True,
        exec_timeout=86_400,
        colab_request_timeout=90,
        drive_mount_timeout=600,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="",
        ncbi_chunk_size=200,
        ncbi_max_accessions=0,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="ultimate",
        blastn_fallback="auto",
        minimap2_fallback="off",
        min_identity=80.0,
        lexicmap_min_pident=70.0,
        min_contig=200,
        min_genome_typing=70.0,
        batch_size=200,
        watch_sleep=10,
        watch_idle_timeout=300,
        multi_allele_ref_mode="representatives-then-full",
        multi_allele_reps_per_length=2,
        pass3_mode="auto",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )

    assert colab_env(args)["REQUEST_TIMEOUT"] == "90"
    assert colab_env(args, args.drive_mount_timeout)["REQUEST_TIMEOUT"] == "600"


def test_launcher_upload_uses_colab_contents_relative_path(monkeypatch, tmp_path: Path) -> None:
    calls: list[list[str]] = []
    local_file = tmp_path / "cgmlst_run.py"
    local_file.write_text("print('ok')\n", encoding="utf-8")
    args = LaunchArgs(
        session="eco-st131-1",
        run_id="colab_eco_st131_1",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth="oauth2",
        reuse_session=True,
        reset_session=False,
        skip_drivemount=True,
        dry_run=False,
        exec_timeout=86_400,
        colab_request_timeout=90,
        drive_mount_timeout=600,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="",
        ncbi_chunk_size=200,
        ncbi_max_accessions=0,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="ultimate",
        blastn_fallback="auto",
        minimap2_fallback="off",
        min_identity=80.0,
        lexicmap_min_pident=70.0,
        min_contig=200,
        min_genome_typing=70.0,
        batch_size=200,
        watch_sleep=10,
        watch_idle_timeout=300,
        multi_allele_ref_mode="representatives-then-full",
        multi_allele_reps_per_length=2,
        pass3_mode="auto",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )

    monkeypatch.setattr("colab_cli_launcher.run", lambda cmd, _dry_run, _env: calls.append(cmd))

    upload_file(args, local_file, "/content/cgmlst_run.py")

    assert calls[0][-1] == "content/cgmlst_run.py"


def test_reuse_session_preflight_stops_when_kernel_is_stale(monkeypatch, tmp_path: Path, capsys) -> None:
    args = LaunchArgs(
        session="eco-st131-3",
        run_id="colab_eco_st131_3",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth="oauth2",
        reuse_session=True,
        reset_session=False,
        skip_drivemount=True,
        dry_run=False,
        exec_timeout=86_400,
        colab_request_timeout=60,
        drive_mount_timeout=600,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="",
        ncbi_chunk_size=100,
        ncbi_max_accessions=0,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="ultimate",
        blastn_fallback="auto",
        minimap2_fallback="off",
        min_identity=80.0,
        lexicmap_min_pident=70.0,
        min_contig=200,
        min_genome_typing=70.0,
        batch_size=200,
        watch_sleep=10,
        watch_idle_timeout=300,
        multi_allele_ref_mode="representatives-then-full",
        multi_allele_reps_per_length=2,
        pass3_mode="auto",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )

    def fail_run(*_args, **_kwargs) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, ["colab", "exec"])

    monkeypatch.setattr("subprocess.run", fail_run)

    with pytest.raises(SystemExit) as exc_info:
        verify_reused_session(args)

    captured = capsys.readouterr()
    assert exc_info.value.code == 1
    assert "--reset-session" in captured.err
    assert "--skip-download" in captured.err


def test_launcher_rejects_mismatched_session_and_run_id(tmp_path: Path) -> None:
    args = LaunchArgs(
        session="eco-st131-3",
        run_id="colab_eco_st131_2",
        source="ncbi",
        input_file=tmp_path / "biosamples.txt",
        gpu="",
        colab_config=None,
        auth=None,
        reuse_session=True,
        reset_session=False,
        skip_drivemount=False,
        dry_run=True,
        exec_timeout=86_400,
        colab_request_timeout=60,
        drive_mount_timeout=300,
        allow_run_id_session_mismatch=False,
        ncbi_accession_kind="biosample",
        ncbi_species_filter="",
        ncbi_chunk_size=200,
        ncbi_max_accessions=0,
        bakrep_match="tool:bakta,filetype:fna",
        sensitivity_mode="ultimate",
        blastn_fallback="auto",
        minimap2_fallback="off",
        min_identity=80.0,
        lexicmap_min_pident=70.0,
        min_contig=200,
        min_genome_typing=70.0,
        batch_size=200,
        watch_sleep=10,
        watch_idle_timeout=300,
        multi_allele_ref_mode="representatives-then-full",
        multi_allele_reps_per_length=2,
        pass3_mode="auto",
        schema_preset="ecoli",
        prepare_pass1_schema="Escherichia_coli",
        prepare_schema="Ecoli",
    )

    with pytest.raises(ValueError, match="Session and run-id numbers differ"):
        validate_launch_args(args)


def test_install_python_packages_installs_runtime_dependencies(monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run_cmd(cmd: list[str], log_path=None, dry_run: bool = False) -> int:
        calls.append(cmd)
        return 0

    monkeypatch.setattr("colab_job_runtime.run_cmd", fake_run_cmd)

    install_python_packages(dry_run=False)

    cmd = calls[0]
    assert "biopython" in cmd
    assert "lmdb" in cmd
    assert "parasail" in cmd
    assert "beautifulsoup4" in cmd
