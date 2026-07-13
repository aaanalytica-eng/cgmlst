"""cgmlst/config.py.

C10 / original Todo18: single config-source contract shared by
notebook, Colab CLI, and local CLI.

Per plan: notebook, Colab CLI and local CLI share one truthful CPU-only
config contract. Presets (standard/high/ultimate) map to concrete parameter
values. The contract is versioned and hashable for resume identity.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

CONFIG_VERSION = 1


@dataclass(frozen=True, slots=True)
class CgmlstConfig:
    """Single source of truth for cgMLST run configuration (C10).

    Shared by notebook, Colab CLI, and local CLI. Presets map to concrete
    parameter values at the CLI facade layer.
    """

    config_version: int = CONFIG_VERSION
    run_id: str = ""
    schema_fingerprint: str = ""
    schema_code: str = ""
    sensitivity_mode: str = "standard"
    min_identity: float = 90.0
    min_qcov: int = 80
    lexicmap_min_pident: float = 70.0
    min_contig: int = 200
    min_genome_typing: float = 70.0
    batch_size: int = 200
    multi_allele_ref_mode: str = "representatives-then-full"
    multi_allele_reps_per_length: int = 2
    pass3_mode: str = "auto"
    blastn_fallback: str = "off"
    final_validation: str = "off"
    register_novel: bool = False
    workers: int = 1
    chunk_size: int = 50
    extra: dict[str, str] = field(default_factory=dict)


PRESETS: dict[str, CgmlstConfig] = {
    "standard": CgmlstConfig(
        sensitivity_mode="standard",
        min_identity=90.0,
        min_qcov=80,
        lexicmap_min_pident=70.0,
        blastn_fallback="off",
    ),
    "high": CgmlstConfig(
        sensitivity_mode="high",
        min_identity=90.0,
        min_qcov=80,
        lexicmap_min_pident=70.0,
        blastn_fallback="auto",
    ),
    "ultimate": CgmlstConfig(
        sensitivity_mode="ultimate",
        min_identity=80.0,
        min_qcov=80,
        lexicmap_min_pident=70.0,
        blastn_fallback="auto",
        final_validation="sample",
    ),
}


def config_from_preset(preset: str, **overrides: object) -> CgmlstConfig:
    """Build a CgmlstConfig from a named preset with optional overrides."""
    if preset not in PRESETS:
        msg = f"unknown sensitivity preset: {preset!r}; expected one of {sorted(PRESETS)}"
        raise ValueError(msg)
    base = PRESETS[preset]
    return replace(base, **overrides) if overrides else base


def config_to_json(config: CgmlstConfig) -> str:
    """Serialize a CgmlstConfig to a JSON string."""
    return json.dumps(asdict(config), ensure_ascii=False, indent=2)


def config_from_json(raw: str | Mapping[str, object]) -> CgmlstConfig:
    """Deserialize a CgmlstConfig from JSON string or mapping."""
    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    version = data.get("config_version", 0)
    if version != CONFIG_VERSION:
        msg = f"unsupported config version: {version} (expected {CONFIG_VERSION})"
        raise ValueError(msg)
    return CgmlstConfig(
        config_version=version,
        run_id=str(data.get("run_id", "")),
        schema_fingerprint=str(data.get("schema_fingerprint", "")),
        schema_code=str(data.get("schema_code", "")),
        sensitivity_mode=str(data.get("sensitivity_mode", "standard")),
        min_identity=float(data.get("min_identity", 90.0)),
        min_qcov=int(data.get("min_qcov", 80)),
        lexicmap_min_pident=float(data.get("lexicmap_min_pident", 70.0)),
        min_contig=int(data.get("min_contig", 200)),
        min_genome_typing=float(data.get("min_genome_typing", 70.0)),
        batch_size=int(data.get("batch_size", 200)),
        multi_allele_ref_mode=str(data.get("multi_allele_ref_mode", "representatives-then-full")),
        multi_allele_reps_per_length=int(data.get("multi_allele_reps_per_length", 2)),
        pass3_mode=str(data.get("pass3_mode", "auto")),
        blastn_fallback=str(data.get("blastn_fallback", "off")),
        final_validation=str(data.get("final_validation", "off")),
        register_novel=bool(data.get("register_novel", False)),
        workers=int(data.get("workers", 1)),
        chunk_size=int(data.get("chunk_size", 50)),
        extra=dict(data.get("extra", {})),
    )


def config_semantic_hash(config: CgmlstConfig) -> str:
    """Hash the semantic config for resume identity verification.

    Only scientific parameters are hashed (not run_id or extra dict).
    """
    parts = [
        config.schema_fingerprint,
        str(config.min_identity),
        str(config.min_qcov),
        config.sensitivity_mode,
        str(config.register_novel),
        str(config.min_contig),
        config.blastn_fallback,
        config.multi_allele_ref_mode,
        str(config.multi_allele_reps_per_length),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


__all__ = [
    "CONFIG_VERSION",
    "PRESETS",
    "CgmlstConfig",
    "config_from_json",
    "config_from_preset",
    "config_semantic_hash",
    "config_to_json",
]
