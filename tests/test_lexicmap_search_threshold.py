from __future__ import annotations

from pathlib import Path

import cgmlst_run


def test_stage_search_uses_explicit_lexicmap_identity_threshold(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[tuple[list[str], str]] = []

    def fake_run_lexicmap(cmd_args: list[str], desc: str, log: bool = True) -> None:
        calls.append((cmd_args, desc))

    monkeypatch.setattr(cgmlst_run, "run_lexicmap", fake_run_lexicmap)

    cgmlst_run.stage_search(
        tmp_path / "index",
        tmp_path / "ref.fasta",
        tmp_path / "search.tsv",
        min_identity=80.0,
        min_qcov=90.0,
        lexicmap_min_pident=70.0,
    )

    cmd_args, desc = calls[0]
    assert desc == "search"
    assert cmd_args[cmd_args.index("--align-min-match-pident") + 1] == "70.0"
    assert cmd_args[cmd_args.index("--min-qcov-per-hsp") + 1] == "80.0"
