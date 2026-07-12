from __future__ import annotations

import sys

from colab_job_config import DEFAULT_CONFIG
from colab_job_runtime import prepare_schema


def test_prepare_schema_runs_combined_prepare_command(monkeypatch) -> None:
    commands: list[list[str]] = []

    def fake_run_cmd(cmd: list[str], log_path=None, dry_run: bool = False) -> int:
        commands.append(cmd)
        return 0

    monkeypatch.setattr("colab_job_runtime.run_cmd", fake_run_cmd)

    prepare_schema(DEFAULT_CONFIG, dry_run=False)

    assert commands == [
        [
            sys.executable,
            "/content/prepare_cgmlst.py",
            "--schema",
            "Ecoli",
            "--pass1-schema",
            "Escherichia_coli",
        ]
    ]
