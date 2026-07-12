"""
Configuration and paths for the cgMLST GUI.
"""
from __future__ import annotations

from pathlib import Path
import os

# Base project root (assumes this file is inside gui/)
GUI_DIR = Path(__file__).parent.resolve()
PROJECT_ROOT = GUI_DIR.parent

# Where we store GUI-specific state
GUI_STATE_DIR = PROJECT_ROOT / ".gui_state"
GUI_STATE_DIR.mkdir(parents=True, exist_ok=True)

GUI_ACCOUNTS_FILE = GUI_STATE_DIR / "gui_accounts.json"
GUI_STATE_FILE = GUI_STATE_DIR / "gui_state.json"

# Default names for venv (recommended for WSL)
DEFAULT_VENV_NAME = ".venv_wsl"

# Recommended tools directory structure
TOOLS_DIR = PROJECT_ROOT / "tools"

# NiceGUI settings
NICEGUI_HOST = "0.0.0.0"   # Accessible from host browser when running in WSL
NICEGUI_PORT = 8501

def get_venv_path() -> Path:
    """Return the recommended venv path inside the project."""
    return PROJECT_ROOT / DEFAULT_VENV_NAME
