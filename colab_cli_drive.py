from __future__ import annotations


def drive_mount_check_code() -> str:
    return """
from pathlib import Path
import os

drive_root = Path("/content/drive")
mydrive = Path("/content/drive/MyDrive")
if not os.path.ismount(drive_root):
    raise SystemExit("Google Drive mount verification failed: /content/drive is not a mounted filesystem")
if not mydrive.is_dir():
    raise SystemExit("Google Drive mount verification failed: /content/drive/MyDrive is not available")

sentinel = mydrive / ".cgmlst_drive_mount_check"
sentinel.write_text("ok\\n", encoding="utf-8")
sentinel.unlink()
print("Google Drive mount verified:", mydrive)
""".strip()
