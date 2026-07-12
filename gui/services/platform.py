"""
Platform and environment detection helpers.
Intended to run inside WSL on Windows hosts.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path

from gui.config import get_venv_path, PROJECT_ROOT


def is_wsl() -> bool:
    """Detect if we are running inside WSL."""
    try:
        with open("/proc/version", "r") as f:
            return "microsoft" in f.read().lower() or "wsl" in f.read().lower()
    except Exception:
        return False


def get_platform_info() -> dict:
    """Return basic platform information."""
    system = platform.system()
    machine = platform.machine()
    python_version = platform.python_version()

    in_wsl = is_wsl()
    venv_path = get_venv_path()
    venv_active = str(venv_path) in os.environ.get("VIRTUAL_ENV", "") or sys.prefix != getattr(sys, "base_prefix", sys.prefix)

    return {
        "system": system,
        "machine": machine,
        "python": python_version,
        "in_wsl": in_wsl,
        "project_root": str(PROJECT_ROOT),
        "venv_path": str(venv_path),
        "venv_active": venv_active,
    }


def detect_venv() -> dict:
    """Check if recommended venv exists and is usable."""
    venv = get_venv_path()
    python_exe = venv / "bin" / "python" if not platform.system() == "Windows" else venv / "Scripts" / "python.exe"

    exists = venv.exists() and python_exe.exists()
    return {
        "exists": exists,
        "path": str(venv),
        "python": str(python_exe) if exists else None,
    }


import sys  # used for venv detection in some edge cases
