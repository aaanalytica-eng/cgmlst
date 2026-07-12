"""
Core data models for the cgMLST GUI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal


@dataclass(slots=True)
class AccountProfile:
    """Represents an isolated Google account profile for Colab runs."""
    id: str
    name: str                    # Friendly name, e.g. "Lab account 1"
    config_path: Path            # Path to isolated sessions.json / token
    created: datetime = field(default_factory=datetime.utcnow)
    last_checked: datetime | None = None
    status: Literal["unknown", "valid", "needs_auth", "error"] = "unknown"


@dataclass(slots=True)
class ToolStatus:
    """Status of an external binary tool."""
    name: str
    found: bool = False
    version: str | None = None
    path: Path | None = None
    platform: str = ""


@dataclass(slots=True)
class SchemaStatus:
    """Status of a prepared cgMLST schema."""
    schema_name: str
    prepared: bool = False
    alleles_dir: Path | None = None
    pass1_ref: Path | None = None
    last_prepared: datetime | None = None


@dataclass(slots=True)
class GuiState:
    """Lightweight persistent state for the GUI."""
    project_root: Path
    accounts: list[AccountProfile] = field(default_factory=list)
    current_schema: SchemaStatus | None = None
    tools: dict[str, ToolStatus] = field(default_factory=dict)
    last_run_id: str | None = None
