from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import run_cgmlst_colab_job
from colab_cli_args import parse_args
from colab_cli_launcher import write_remote_config
from colab_job_config import DEFAULT_CONFIG, build_paths, load_config


def test_launcher_serializes_skip_setup_options(monkeypatch, tmp_path: Path) -> None:
    config_path = tmp_path / "job.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "colab_cli_launcher.py",
            "--session",
            "s1",
            "--run-id",
            "run1",
            "--input-file",
            "biosamples.txt",
            "--skip-install",
            "--skip-download",
            "--skip-prepare",
        ],
    )

    launch_args = parse_args()
    write_remote_config(launch_args, config_path)
    config = load_config(config_path)

    assert config.skip_install is True
    assert config.skip_download is True
    assert config.skip_prepare is True


def test_colab_job_skips_completed_setup_from_config(monkeypatch) -> None:
    calls: list[str] = []
    config = replace(
        DEFAULT_CONFIG,
        skip_install=True,
        skip_download=True,
        skip_prepare=True,
    )
    paths = build_paths(config)

    monkeypatch.setattr(sys, "argv", ["run_cgmlst_colab_job.py"])
    monkeypatch.setattr(run_cgmlst_colab_job, "load_config", lambda _path: config)
    monkeypatch.setattr(run_cgmlst_colab_job, "build_paths", lambda _config: paths)
    monkeypatch.setattr(run_cgmlst_colab_job, "ensure_dirs", lambda _paths: None)
    monkeypatch.setattr(run_cgmlst_colab_job, "chmod_tools", lambda _paths: None)
    monkeypatch.setattr(run_cgmlst_colab_job, "validate_inputs", lambda _config: None)
    monkeypatch.setattr(run_cgmlst_colab_job, "install_python_packages", lambda _dry: calls.append("install"))
    monkeypatch.setattr(run_cgmlst_colab_job, "start_download", lambda *_args: calls.append("download"))
    monkeypatch.setattr(run_cgmlst_colab_job, "prepare_schema", lambda *_args: calls.append("prepare"))
    monkeypatch.setattr(run_cgmlst_colab_job, "wait_for_first_genome", lambda *_args: calls.append("wait"))
    monkeypatch.setattr(run_cgmlst_colab_job, "start_archive_watcher", lambda *_args: None)
    monkeypatch.setattr(run_cgmlst_colab_job, "run_cgmlst", lambda *_args: 1)

    exit_code = run_cgmlst_colab_job.main()

    assert exit_code == 1
    assert calls == []
