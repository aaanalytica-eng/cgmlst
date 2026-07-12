from __future__ import annotations

from types import SimpleNamespace

from colab_cli_launcher import parse_args, stop_session


def test_stop_session_continues_when_stale_endpoint_returns_not_found(monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "colab_cli_launcher.py",
            "--session",
            "eco-st131-3",
            "--run-id",
            "colab_eco_st131_3",
            "--input-file",
            "biosamples.txt",
            "--reset-session",
        ],
    )
    monkeypatch.setattr("subprocess.run", lambda *args, **kwargs: SimpleNamespace(returncode=1))

    stop_session(parse_args())

    assert "stale" in capsys.readouterr().err.lower()
