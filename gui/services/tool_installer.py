"""
ToolInstaller — responsible for downloading and verifying external binaries.

Implements real (or close to real) downloads for:
- lexicmap from https://github.com/shenwei356/LexicMap/releases
- blastn from NCBI BLAST+ 

Current focus: making the Tools page actually useful.
"""
from __future__ import annotations

import platform
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Dict, Optional, Tuple

import requests

from gui.config import TOOLS_DIR


class ToolInstaller:
    SUPPORTED_TOOLS = ["lexicmap", "blastn"]

    # Known good versions (update as needed)
    LEXICMAP_VERSION = "0.9.0"  # recent stable
    BLAST_VERSION = "2.17.0"    # fallback / Windows/macOS LATEST filenames use this pattern

    def __init__(self, tools_dir: Path = TOOLS_DIR):
        self.tools_dir = tools_dir
        self.tools_dir.mkdir(parents=True, exist_ok=True)

    def get_platform_key(self) -> str:
        """Return 'linux-amd64', 'windows-amd64', 'macos-amd64' etc."""
        system = platform.system().lower()
        machine = platform.machine().lower()

        if system.startswith("win"):
            os_name = "windows"
        elif system.startswith("linux"):
            os_name = "linux"
        elif system.startswith("darwin"):
            os_name = "macos"
        else:
            os_name = system

        if "arm" in machine or "aarch" in machine:
            arch = "arm64"
        else:
            arch = "amd64"

        return f"{os_name}-{arch}"

    def _get_lexicmap_download_info(self) -> Tuple[str, str]:
        """Return (url, filename) for current platform."""
        plat = self.get_platform_key()
        version = self.LEXICMAP_VERSION

        if plat == "windows-amd64":
            filename = f"lexicmap_windows_amd64.zip"
            url = f"https://github.com/shenwei356/LexicMap/releases/download/v{version}/{filename}"
        elif plat == "linux-amd64":
            filename = f"lexicmap_linux_amd64.tar.gz"
            url = f"https://github.com/shenwei356/LexicMap/releases/download/v{version}/{filename}"
        elif plat == "macos-amd64":
            filename = f"lexicmap_darwin_amd64.tar.gz"
            url = f"https://github.com/shenwei356/LexicMap/releases/download/v{version}/{filename}"
        else:
            raise RuntimeError(f"Unsupported platform for lexicmap: {plat}")

        return url, filename

    def _get_blast_download_info(self) -> Tuple[str, str]:
        """Return (url, filename) for BLAST+.

        Uses LATEST directory for consistency across platforms.
        For Linux we use the exact tarball requested by user.
        """
        plat = self.get_platform_key()

        if plat == "linux-amd64":
            # User-specified LATEST link for Linux (WSL)
            filename = "ncbi-blast-2.17.0+-x64-linux.tar.gz"
            url = f"https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/{filename}"
        elif plat == "windows-amd64":
            filename = "ncbi-blast-2.17.0+-win64.exe"
            url = f"https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/{filename}"
        elif plat == "macos-amd64":
            filename = "ncbi-blast-2.17.0+-x64-macos.tar.gz"
            url = f"https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/{filename}"
        elif "linux" in plat:  # arm etc fallback
            filename = "ncbi-blast-2.17.0+-x64-linux.tar.gz"
            url = f"https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/{filename}"
        else:
            filename = "ncbi-blast-2.17.0+-x64-linux.tar.gz"
            url = f"https://ftp.ncbi.nlm.nih.gov/blast/executables/blast+/LATEST/{filename}"

        return url, filename

    def get_tool_path(self, tool_name: str) -> Path:
        """Where the final executable should live."""
        platform_key = self.get_platform_key()
        target_dir = self.tools_dir / platform_key
        target_dir.mkdir(exist_ok=True)

        if tool_name == "lexicmap":
            if "windows" in platform_key:
                return target_dir / "lexicmap.exe"
            return target_dir / "lexicmap"
        elif tool_name == "blastn":
            if "windows" in platform_key:
                return target_dir / "blastn.exe"
            return target_dir / "blastn"
        else:
            raise ValueError(f"Unknown tool: {tool_name}")

    def is_tool_available(self, tool_name: str) -> bool:
        return self.get_tool_path(tool_name).exists()

    def get_version(self, tool_name: str) -> Optional[str]:
        """Try to get --version output."""
        path = self.get_tool_path(tool_name)
        if not path.exists():
            return None
        try:
            if tool_name == "lexicmap":
                result = subprocess.run([str(path), "version"], capture_output=True, text=True, timeout=5)
            else:  # blastn
                result = subprocess.run([str(path), "-version"], capture_output=True, text=True, timeout=5)
            return result.stdout.strip().split("\n")[0][:60]
        except Exception:
            return "unknown"

    def download_tool(self, tool_name: str, progress_callback=None) -> Tuple[bool, str]:
        """
        Download and install the tool.
        Returns (success, message)
        """
        target_path = self.get_tool_path(tool_name)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if tool_name == "lexicmap":
            url, archive_name = self._get_lexicmap_download_info()
        elif tool_name == "blastn":
            url, archive_name = self._get_blast_download_info()
        else:
            return False, f"Unknown tool: {tool_name}"

        temp_archive = target_path.parent / archive_name

        try:
            if progress_callback:
                progress_callback(f"Starting download of {tool_name} from {url}")

            if progress_callback:
                progress_callback(f"Connecting to {url}...")

            resp = requests.get(url, stream=True, timeout=60)
            resp.raise_for_status()

            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            last_reported_mb = 0

            with open(temp_archive, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback:
                            if total > 0:
                                pct = int(downloaded * 100 / total)
                                progress_callback(f"Downloading {tool_name}... {pct}%")
                            else:
                                mb = downloaded // (1024 * 1024)
                                if mb > last_reported_mb:
                                    last_reported_mb = mb
                                    progress_callback(f"Downloading {tool_name}... {mb} MB")

            if progress_callback:
                progress_callback(f"Extracting {archive_name}...")

            # --- Platform-aware extraction for blastn ---
            # Goal: end up with ONLY the blastn binary at target_path
            # and clean up everything else.

            if tool_name == "blastn" and archive_name.endswith(".exe"):
                # Windows: LATEST is the installer .exe
                # Place it as blastn.exe (portable use may require running installer manually
                # or using the files after install; this keeps cross-platform logic simple)
                if temp_archive.exists():
                    shutil.move(str(temp_archive), str(target_path))
                    if progress_callback:
                        progress_callback("Placed Windows blastn package")
            else:
                # Archive case (tar.gz / zip for Linux/macOS, and fallback)
                extracted_binary = None

                if archive_name.endswith(".tar.gz") and tool_name == "blastn":
                    # Linux LATEST tarball (user requested): unpack, take ONLY blastn, delete rest
                    import tarfile
                    extract_dir = target_path.parent / "blastn_extracted"
                    extract_dir.mkdir(exist_ok=True)

                    with tarfile.open(temp_archive, "r:gz") as t:
                        t.extractall(extract_dir)

                    for p in extract_dir.rglob("blastn"):
                        if p.is_file():
                            extracted_binary = p
                            break

                    if extracted_binary:
                        shutil.move(str(extracted_binary), str(target_path))
                        if progress_callback:
                            progress_callback("Extracted only blastn binary")

                    if extract_dir.exists():
                        shutil.rmtree(extract_dir, ignore_errors=True)

                else:
                    # General archive extraction (lexicmap, macOS, etc.)
                    if archive_name.endswith(".zip"):
                        import zipfile
                        with zipfile.ZipFile(temp_archive) as z:
                            for member in z.namelist():
                                name_lower = member.lower()
                                if (tool_name in name_lower or
                                        (tool_name == "blastn" and "blastn" in name_lower) or
                                        member.endswith((".exe", tool_name))):
                                    z.extract(member, target_path.parent)
                                    candidate = target_path.parent / member
                                    if candidate.is_file() and (tool_name in candidate.name.lower() or "blastn" in candidate.name.lower()):
                                        extracted_binary = candidate
                                        break
                    elif archive_name.endswith(".tar.gz"):
                        import tarfile
                        with tarfile.open(temp_archive, "r:gz") as t:
                            for member in t.getmembers():
                                name_lower = member.name.lower()
                                if tool_name in name_lower or (tool_name == "blastn" and "blastn" in name_lower):
                                    t.extract(member, target_path.parent)
                                    candidate = target_path.parent / member.name
                                    if candidate.is_file() and (tool_name in candidate.name.lower() or "blastn" in candidate.name.lower()):
                                        extracted_binary = candidate
                                        break

                    if extracted_binary and extracted_binary.exists():
                        shutil.move(str(extracted_binary), str(target_path))
                        if progress_callback:
                            progress_callback(f"Extracted {tool_name} to final location")
                    else:
                        # Fallback recursive search
                        for p in target_path.parent.rglob("*"):
                            if p.is_file() and tool_name in p.name.lower():
                                shutil.move(str(p), str(target_path))
                                if progress_callback:
                                    progress_callback(f"Found and placed {tool_name}")
                                break
                        else:
                            if progress_callback:
                                progress_callback("Extraction completed, verifying binary...")

            # Cleanup the downloaded archive
            temp_archive.unlink(missing_ok=True)

            # Cleanup: for blastn keep ONLY the binary; for other tools (lexicmap) also clean siblings
            # (prevents leftover dirs/files from tar/zip extraction)
            if target_path.exists():
                parent = target_path.parent
                for item in list(parent.iterdir()):
                    if item != target_path:
                        try:
                            if item.is_dir():
                                shutil.rmtree(item, ignore_errors=True)
                            else:
                                item.unlink(missing_ok=True)
                        except Exception:
                            pass

            # Make executable on Unix
            if not target_path.name.endswith(".exe"):
                target_path.chmod(target_path.stat().st_mode | stat.S_IEXEC)

            # Verify
            if self.is_tool_available(tool_name):
                version = self.get_version(tool_name) or "installed"
                return True, f"{tool_name} installed successfully ({version})"
            else:
                return False, f"Downloaded but {tool_name} not found at expected location"

        except Exception as e:
            if temp_archive.exists():
                temp_archive.unlink(missing_ok=True)
            return False, f"Failed to install {tool_name}: {str(e)}"

    def get_all_status(self) -> Dict[str, dict]:
        status = {}
        plat = self.get_platform_key()
        for tool in self.SUPPORTED_TOOLS:
            path = self.get_tool_path(tool)
            status[tool] = {
                "found": path.exists(),
                "path": str(path),
                "platform": plat,
                "version": self.get_version(tool) if path.exists() else None,
            }
        return status

    def install_all_missing(self, progress_callback=None) -> Dict[str, str]:
        results = {}
        for tool in self.SUPPORTED_TOOLS:
            if not self.is_tool_available(tool):
                ok, msg = self.download_tool(tool, progress_callback)
                results[tool] = msg
            else:
                results[tool] = "already installed"
        return results

    def install_from_path(self, tool_name: str, source_path: Path) -> Tuple[bool, str]:
        """Manually use an existing binary from user-specified path."""
        if not source_path.exists():
            return False, f"File not found: {source_path}"

        target = self.get_tool_path(tool_name)
        target.parent.mkdir(parents=True, exist_ok=True)

        try:
            shutil.copy2(source_path, target)
            if not target.name.endswith(".exe"):
                target.chmod(target.stat().st_mode | stat.S_IEXEC)
            return True, f"Installed {tool_name} from {source_path}"
        except Exception as e:
            return False, str(e)
