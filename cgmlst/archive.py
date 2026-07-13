"""cgmlst/archive.py.

C9 / original Todo17: archive v2 format with manifest version,
schema metadata, and per-member SHA-256 hashes for integrity validation.

Per plan: v2 adds schema/state metadata but still contains
FASTA/registry/results. Merge accepts archive format v1 and v2.
Readers must dispatch by version and reject future unknown major versions.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path  # noqa: TC003
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

ARCHIVE_VERSION = 2
_CHUNK = 65536


@dataclass(frozen=True, slots=True)
class ArchiveManifest:
    """v2 archive manifest with schema metadata and member hashes."""

    archive_version: int
    schema_fingerprint: str
    schema_code: str
    created_utc: str
    members: dict[str, str]


class ArchiveError(RuntimeError):
    """Raised when archive integrity validation fails."""

    def __init__(self, reason: str) -> None:
        """Store the failure reason."""
        self.reason = reason
        super().__init__(reason)


def write_archive_v2(  # noqa: PLR0913
    archive_path: Path,
    run_dir: Path,
    *,
    schema_fingerprint: str,
    schema_code: str,
    run_id: str,
    extra_members: Sequence[Path] | None = None,
) -> Path:
    """Write a v2 archive ZIP with an embedded archive_manifest.json.

    The manifest contains archive_version, schema metadata, created_utc,
    and per-member SHA-256 hashes. Uses temp + atomic replace.
    """
    members: list[tuple[Path, str]] = []
    for path in sorted(run_dir.rglob("*")):
        if path.is_file():
            arcname = f"{run_id}/{path.relative_to(run_dir)}".replace("\\", "/")
            members.append((path, arcname))
    for path in (extra_members or []):
        if path.is_file():
            arcname = f"{run_id}/{path.name}".replace("\\", "/")
            members.append((path, arcname))

    member_hashes: dict[str, str] = {}
    for path, arcname in members:
        member_hashes[arcname] = _sha256_file(path)

    manifest = ArchiveManifest(
        archive_version=ARCHIVE_VERSION,
        schema_fingerprint=schema_fingerprint,
        schema_code=schema_code,
        created_utc=datetime.now(UTC).isoformat(),
        members=member_hashes,
    )
    manifest_json = json.dumps(
        {
            "archive_version": manifest.archive_version,
            "schema_fingerprint": manifest.schema_fingerprint,
            "schema_code": manifest.schema_code,
            "created_utc": manifest.created_utc,
            "members": manifest.members,
        },
        ensure_ascii=False,
        indent=2,
    )

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = archive_path.with_suffix(".tmp" + archive_path.suffix)
    with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest_arcname = f"{run_id}/archive_manifest.json"
        zf.writestr(manifest_arcname, manifest_json)
        for path, arcname in members:
            if arcname != manifest_arcname:
                zf.write(path, arcname)
    temp_path.replace(archive_path)
    return archive_path


def read_archive_manifest(archive_path: Path) -> ArchiveManifest:
    """Read and parse the archive_manifest.json from a v2 archive.

    Raises ArchiveError if the manifest is missing, malformed, or has an
    unsupported archive version.
    """
    if not archive_path.is_file():
        msg = f"archive not found: {archive_path}"
        raise ArchiveError(msg)

    try:
        with zipfile.ZipFile(archive_path) as zf:
            manifest_names = [
                n for n in zf.namelist() if n.endswith("archive_manifest.json")
            ]
            if not manifest_names:
                msg = f"archive_manifest.json not found in {archive_path}"
                raise ArchiveError(msg)
            raw = zf.read(manifest_names[0])
    except zipfile.BadZipFile as exc:
        msg = f"invalid zip archive: {archive_path}"
        raise ArchiveError(msg) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        msg = f"malformed archive_manifest.json: {exc}"
        raise ArchiveError(msg) from exc

    version = data.get("archive_version", 0)
    if version != ARCHIVE_VERSION:
        msg = f"unsupported archive version: {version} (expected {ARCHIVE_VERSION})"
        raise ArchiveError(msg)

    return ArchiveManifest(
        archive_version=version,
        schema_fingerprint=data.get("schema_fingerprint", ""),
        schema_code=data.get("schema_code", ""),
        created_utc=data.get("created_utc", ""),
        members=data.get("members", {}),
    )


def validate_archive(archive_path: Path) -> ArchiveManifest:
    """Validate a v2 archive: read manifest and verify all member hashes.

    Raises ArchiveError if any member's SHA-256 does not match the manifest,
    or if a manifest-listed member is missing from the archive.
    """
    manifest = read_archive_manifest(archive_path)

    try:
        with zipfile.ZipFile(archive_path) as zf:
            actual_names = set(zf.namelist())
            for arcname, expected_hash in manifest.members.items():
                if arcname not in actual_names:
                    msg = f"archive member missing: {arcname}"
                    raise ArchiveError(msg)
                actual_hash = _sha256_bytes(zf.read(arcname))
                if actual_hash != expected_hash:
                    msg = (
                        f"archive member hash mismatch: {arcname} "
                        f"(expected {expected_hash[:12]}, got {actual_hash[:12]})"
                    )
                    raise ArchiveError(msg)
    except zipfile.BadZipFile as exc:
        msg = f"invalid zip archive: {archive_path}"
        raise ArchiveError(msg) from exc

    return manifest


def _sha256_file(path: Path) -> str:
    """Compute SHA-256 of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            hasher.update(chunk)
    return hasher.hexdigest()


def _sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 of a bytes object."""
    return hashlib.sha256(data).hexdigest()


__all__ = [
    "ARCHIVE_VERSION",
    "ArchiveError",
    "ArchiveManifest",
    "read_archive_manifest",
    "validate_archive",
    "write_archive_v2",
]

