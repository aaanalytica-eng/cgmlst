"""
VenvManager — handles creation of virtual environment and installation of Python dependencies.

This is part of the preparatory steps for non-technical users.
Focus: WSL-friendly, clear feedback, idempotent operations.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List, Callable, Tuple

from gui.config import get_venv_path, PROJECT_ROOT


REQUIRED_PACKAGES = [
    "biopython>=1.81",
    "lmdb>=1.4",
    "parasail>=1.3",
    "requests>=2.28",
    "beautifulsoup4>=4.11",
    "tqdm>=4.64",
    "urllib3>=1.26",
    "lxml>=4.9",
    "nicegui>=1.4",  # for the GUI itself
]


class VenvManager:
    def __init__(self, venv_path: Path | None = None):
        self.venv_path = venv_path or get_venv_path()
        self.python_exe = self._get_python_exe()
        self.pip_exe = self._get_pip_exe()

    def _get_python_exe(self) -> Path:
        if sys.platform == "win32":
            return self.venv_path / "Scripts" / "python.exe"
        return self.venv_path / "bin" / "python"

    def _get_pip_exe(self) -> Path:
        if sys.platform == "win32":
            return self.venv_path / "Scripts" / "pip.exe"
        return self.venv_path / "bin" / "pip"

    def venv_exists(self) -> bool:
        return self.python_exe.exists()

    def create_venv(self, progress_callback: Callable[[str], None] | None = None) -> Tuple[bool, str]:
        """Create the virtual environment if it doesn't exist."""
        if self.venv_exists():
            msg = f"Virtual environment already exists at {self.venv_path}"
            if progress_callback:
                progress_callback(msg)
            return True, msg

        try:
            if progress_callback:
                progress_callback(f"Creating virtual environment at {self.venv_path} ...")

            # Use system python to create venv
            cmd = [sys.executable, "-m", "venv", str(self.venv_path)]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)

            if result.returncode != 0:
                return False, f"Failed to create venv: {result.stderr or result.stdout}"

            # Refresh paths after creation
            self.python_exe = self._get_python_exe()
            self.pip_exe = self._get_pip_exe()

            msg = f"Virtual environment created successfully at {self.venv_path}"
            if progress_callback:
                progress_callback(msg)
            return True, msg

        except Exception as e:
            return False, str(e)

    def install_packages(self, packages: List[str] | None = None,
                         progress_callback: Callable[[str], None] | None = None) -> Tuple[bool, str]:
        """Install required packages into the venv."""
        if not self.venv_exists():
            return False, "Virtual environment does not exist. Create it first."

        pkgs = packages or REQUIRED_PACKAGES

        try:
            if progress_callback:
                progress_callback("Upgrading pip...")

            # Upgrade pip first
            upgrade_cmd = [str(self.pip_exe), "install", "--upgrade", "pip"]
            subprocess.run(upgrade_cmd, capture_output=True, text=True, timeout=60)

            for pkg in pkgs:
                if progress_callback:
                    progress_callback(f"Installing {pkg} ...")

                cmd = [str(self.pip_exe), "install", pkg]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

                if result.returncode != 0:
                    err = result.stderr or result.stdout
                    return False, f"Failed to install {pkg}: {err}"

            msg = "All packages installed successfully"
            if progress_callback:
                progress_callback(msg)
            return True, msg

        except subprocess.TimeoutExpired:
            return False, "Installation timed out. Check your internet connection."
        except Exception as e:
            return False, str(e)

    def get_installed_packages(self) -> List[str]:
        """Return list of installed packages (simple version)."""
        if not self.venv_exists():
            return []
        try:
            result = subprocess.run(
                [str(self.pip_exe), "list", "--format=freeze"],
                capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                return result.stdout.strip().splitlines()
        except Exception:
            pass
        return []

    def ensure_ready(self, progress_callback: Callable[[str], None] | None = None) -> Tuple[bool, str]:
        """Idempotent: create venv if needed + install packages."""
        if not self.venv_exists():
            ok, msg = self.create_venv(progress_callback)
            if not ok:
                return False, msg

        return self.install_packages(progress_callback=progress_callback)
