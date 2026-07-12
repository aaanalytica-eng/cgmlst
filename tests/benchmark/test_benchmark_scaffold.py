"""Visible scaffold for the future C12 benchmark and concordance gate."""

import pytest


@pytest.mark.benchmark
def test_c12_benchmark_gate_is_visible() -> None:
    """Keep the C12 gate discoverable until benchmark runner fixtures exist."""
    pytest.skip(
        "C12 scaffold: benchmark runner, pinned fixture, and optional external truth surface "
        "are not implemented yet; replace this skip with concordance/performance assertions "
        "after C11."
    )
