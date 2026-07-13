"""C10 config contract tests.

Verifies the single config-source contract shared by notebook,
Colab CLI, and local CLI.
"""

from __future__ import annotations

import json

import pytest

from cgmlst.config import (
    CONFIG_VERSION,
    CgmlstConfig,
    PRESETS,
    config_from_json,
    config_from_preset,
    config_semantic_hash,
    config_to_json,
)


def test_presets_contain_standard_high_ultimate() -> None:
    """All three plan-defined presets exist."""
    assert set(PRESETS) == {"standard", "high", "ultimate"}


def test_ultimate_preset_enables_blastn_and_validation() -> None:
    """Ultimate preset enables BLASTN fallback and sample validation."""
    cfg = PRESETS["ultimate"]
    assert cfg.blastn_fallback == "auto"
    assert cfg.final_validation == "sample"


def test_config_from_perset_with_overrides() -> None:
    """config_from_preset applies overrides on top of preset defaults."""
    cfg = config_from_preset("standard", run_id="test_001", min_identity=85.0)
    assert cfg.sensitivity_mode == "standard"
    assert cfg.run_id == "test_001"
    assert cfg.min_identity == 85.0


def test_config_from_preset_rejects_unknown() -> None:
    """Unknown preset name raises ValueError."""
    with pytest.raises(ValueError, match="unknown sensitivity preset"):
        config_from_preset("invalid")


def test_config_json_roundtrip() -> None:
    """config_to_json + config_from_json preserves all fields."""
    original = config_from_preset(
        "high", run_id="r1", schema_fingerprint="f" * 64, schema_code="Ecoli"
    )
    raw = config_to_json(original)
    restored = config_from_json(raw)

    assert restored.run_id == "r1"
    assert restored.schema_fingerprint == "f" * 64
    assert restored.sensitivity_mode == "high"
    assert restored.config_version == CONFIG_VERSION


def test_config_from_json_rejects_wrong_version() -> None:
    """Unsupported config version raises ValueError."""
    bad = json.dumps({"config_version": 999, "run_id": "x"})
    with pytest.raises(ValueError, match="unsupported config version"):
        config_from_json(bad)


def test_config_semantic_hash_stable_for_same_config() -> None:
    """Same scientific parameters produce same hash regardless of run_id."""
    cfg1 = config_from_preset("standard", run_id="run_a")
    cfg2 = config_from_preset("standard", run_id="run_b")
    assert config_semantic_hash(cfg1) == config_semantic_hash(cfg2)


def test_config_semantic_hash_differs_for_different_params() -> None:
    """Different scientific parameters produce different hashes."""
    cfg1 = PRESETS["standard"]
    cfg2 = PRESETS["ultimate"]
    assert config_semantic_hash(cfg1) != config_semantic_hash(cfg2)
