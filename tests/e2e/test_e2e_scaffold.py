"""Visible scaffold for the future C11 real-tool end-to-end gate."""

import pytest


@pytest.mark.e2e
@pytest.mark.tool_required
def test_c11_real_tool_e2e_gate_is_visible() -> None:
    """Keep the C11 gate discoverable until the public v2 pipeline surface exists."""
    pytest.skip(
        "C11 scaffold: real LexicMap/BLASTN/Parasail public-CLI pipeline surface is "
        "not implemented yet; replace this skip with real-tool assertions when C6-C10 land."
    )
