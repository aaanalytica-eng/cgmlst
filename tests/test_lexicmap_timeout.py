from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cgmlst_run
from colab_cli_args import parse_args
from colab_cli_launcher import write_remote_config
from colab_job_config import build_paths, load_config
from colab_job_runtime import build_cgmlst_cmd


def test_run_lexicmap_has_no_inner_timeout_when_configured_zero(monkeypatch) -> None:
    observed_timeouts: list[float | None] = []

    def fake_run(cmd, *, check, capture_output, text, timeout):
        assert check is False
        observed_timeouts.append(timeout)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(cgmlst_run.subprocess, "run", fake_run)
    monkeypatch.setattr(cgmlst_run, "LEXICMAP_TIMEOUT_SECONDS", None)

    cgmlst_run.run_lexicmap(["version"], "version")

    assert observed_timeouts == [None]


def test_colab_launcher_forwards_lexicmap_timeout(monkeypatch, tmp_path: Path) -> None:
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
            "--lexicmap-timeout",
            "14400",
        ],
    )

    launch_args = parse_args()
    write_remote_config(launch_args, config_path)
    config = load_config(config_path)
    command = build_cgmlst_cmd(config, build_paths(config))

    assert config.lexicmap_timeout == 14400
    assert command[command.index("--lexicmap-timeout") + 1] == "14400"
