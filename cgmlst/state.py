"""Transactional SQLite state for resumable cgMLST runs."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum, unique
from typing import TYPE_CHECKING

from cgmlst.state_schema import create_schema

if TYPE_CHECKING:
    from pathlib import Path

    from cgmlst.models import FinalCall

@dataclass(frozen=True, slots=True)
class RunIdentity:
    """Scientific identity for a resumable run."""

    run_id: str
    schema_fingerprint: str
    semantic_config_sha256: str


@dataclass(frozen=True, slots=True)
class GenomeState:
    """One genome committed inside a batch."""

    genome_id: str
    input_path: str
    input_sha256: str


@dataclass(frozen=True, slots=True)
class BatchCommit:
    """Atomic batch payload written into SQLite."""

    batch_id: str
    run_id: str
    ordinal: int
    genomes: tuple[GenomeState, ...]
    final_calls: tuple[FinalCall, ...]
    ledger_path: str
    ledger_sha256: str


@dataclass(frozen=True, slots=True)
class CheckpointRecord:
    """Hash-verified SQLite snapshot."""

    checkpoint_id: str
    batch_id: str
    sqlite_sha256: str
    snapshot_path: Path


@unique
class StateErrorCode(StrEnum):
    """Machine-readable transactional state failure."""

    NO_VALID_CHECKPOINT = "no valid checkpoint found"
    RUN_IDENTITY_MISMATCH = "run semantic identity mismatch"
    EMPTY_BATCH = "batch has no genomes"
    EMPTY_FINAL_CALLS = "batch has no final calls"
    GENOME_WITHOUT_FINAL_CALL = "committed genome has no final calls"
    INVALID_CHECKPOINT_MANIFEST = "invalid checkpoint manifest"


class StateError(RuntimeError):
    """Raised when transactional state invariants fail."""

    def __init__(self, code: StateErrorCode) -> None:
        """Store a machine-readable state error code."""
        self.code: StateErrorCode = code
        super().__init__(code.value)


def initialize_state(db_path: Path, run: RunIdentity) -> None:
    """Create run state if needed and verify its scientific identity."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as connection:
        create_schema(connection)
        now = _utc_now()
        _ = connection.execute(
            """
            INSERT INTO run(
                run_id,
                schema_fingerprint,
                semantic_config_sha256,
                status,
                created_utc,
                updated_utc
            )
            VALUES (?, ?, ?, 'active', ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                updated_utc=excluded.updated_utc
            """,
            (run.run_id, run.schema_fingerprint, run.semantic_config_sha256, now, now),
        )
        connection.commit()
        assert_run_matches(connection, run)


def commit_batch(db_path: Path, commit: BatchCommit) -> None:
    """Atomically commit one completed batch and all final calls."""
    _validate_batch_payload(commit)
    with _connect(db_path) as connection, connection:
        now = _utc_now()
        _ = connection.execute(
            """
            INSERT INTO batch(
                batch_id,
                run_id,
                ordinal,
                status,
                started_utc,
                committed_utc,
                ledger_path,
                ledger_sha256
            )
            VALUES (?, ?, ?, 'committed', ?, ?, ?, ?)
            """,
            (
                commit.batch_id,
                commit.run_id,
                commit.ordinal,
                now,
                now,
                commit.ledger_path,
                commit.ledger_sha256,
            ),
        )
        for genome in commit.genomes:
            _ = connection.execute(
                """
                INSERT INTO genome(genome_id, input_path, input_sha256, batch_id, status)
                VALUES (?, ?, ?, ?, 'committed')
                """,
                (genome.genome_id, genome.input_path, genome.input_sha256, commit.batch_id),
            )
        for call in commit.final_calls:
            _ = connection.execute(
                """
                INSERT INTO final_call(
                    genome_id,
                    locus,
                    status,
                    allele_id,
                    candidate_id,
                    decision_reason
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    call.genome.genome,
                    call.locus,
                    call.status.value,
                    call.allele_id,
                    call.candidate_id,
                    call.decision_reason,
                ),
            )


def create_checkpoint(db_path: Path, checkpoint_dir: Path, batch_id: str) -> CheckpointRecord:
    """Write a hash-verified SQLite backup snapshot for a committed batch."""
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_id = f"{batch_id}-{_sha256_text(_utc_now())[:12]}"
    snapshot_tmp = checkpoint_dir / f".{checkpoint_id}.sqlite3.tmp"
    snapshot_path = checkpoint_dir / f"{checkpoint_id}.sqlite3"
    manifest_path = checkpoint_dir / f"{checkpoint_id}.manifest.tsv"
    with _connect(db_path) as source:
        _ = source.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        target = sqlite3.connect(snapshot_tmp)
        try:
            source.backup(target)
        finally:
            target.close()
    sqlite_hash = _sha256_file(snapshot_tmp)
    _ = snapshot_tmp.replace(snapshot_path)
    record = CheckpointRecord(
        checkpoint_id=checkpoint_id,
        batch_id=batch_id,
        sqlite_sha256=sqlite_hash,
        snapshot_path=snapshot_path,
    )
    _ = manifest_path.write_text(_checkpoint_manifest_text(record), encoding="utf-8")
    with _connect(db_path) as connection:
        _ = connection.execute(
            """
            INSERT INTO checkpoint(checkpoint_id, batch_id, sqlite_sha256, created_utc, status)
            VALUES (?, ?, ?, ?, 'committed')
            """,
            (checkpoint_id, batch_id, sqlite_hash, _utc_now()),
        )
        connection.commit()
    return record


def restore_newest_valid_checkpoint(checkpoint_dir: Path, target_db_path: Path) -> CheckpointRecord:
    """Restore the newest checkpoint whose SQLite snapshot matches its hash."""
    manifests = sorted(checkpoint_dir.glob("*.manifest.tsv"), reverse=True)
    for manifest_path in manifests:
        data = _load_checkpoint_manifest(manifest_path)
        snapshot_path = checkpoint_dir / data["snapshot_name"]
        expected_hash = data["sqlite_sha256"]
        if snapshot_path.is_file() and _sha256_file(snapshot_path) == expected_hash:
            target_db_path.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copy2(snapshot_path, target_db_path)
            return CheckpointRecord(
                checkpoint_id=data["checkpoint_id"],
                batch_id=data["batch_id"],
                sqlite_sha256=expected_hash,
                snapshot_path=snapshot_path,
            )
    raise StateError(StateErrorCode.NO_VALID_CHECKPOINT)


def assert_run_matches(connection: sqlite3.Connection, run: RunIdentity) -> None:
    """Raise when an existing state DB belongs to another semantic run."""
    before = connection.total_changes
    _ = connection.execute(
        """
        UPDATE run
        SET updated_utc = ?
        WHERE run_id = ?
          AND schema_fingerprint = ?
          AND semantic_config_sha256 = ?
        """,
        (_utc_now(), run.run_id, run.schema_fingerprint, run.semantic_config_sha256),
    )
    if connection.total_changes == before:
        raise StateError(StateErrorCode.RUN_IDENTITY_MISMATCH)


def _validate_batch_payload(commit: BatchCommit) -> None:
    genome_ids = {genome.genome_id for genome in commit.genomes}
    call_genomes = {str(call.genome.genome) for call in commit.final_calls}
    if not commit.genomes:
        raise StateError(StateErrorCode.EMPTY_BATCH)
    if not commit.final_calls:
        raise StateError(StateErrorCode.EMPTY_FINAL_CALLS)
    if genome_ids - call_genomes:
        raise StateError(StateErrorCode.GENOME_WITHOUT_FINAL_CALL)


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    _ = connection.execute("PRAGMA foreign_keys = ON")
    _ = connection.execute("PRAGMA journal_mode = WAL")
    return connection


def _checkpoint_manifest_text(record: CheckpointRecord) -> str:
    fields = {
        "checkpoint_id": record.checkpoint_id,
        "batch_id": record.batch_id,
        "sqlite_sha256": record.sqlite_sha256,
        "snapshot_name": record.snapshot_path.name,
    }
    return "".join(f"{key}\t{value}\n" for key, value in fields.items())


def _load_checkpoint_manifest(path: Path) -> dict[str, str]:
    raw: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("\t")
        if separator:
            raw[key] = value
    required_keys = ("checkpoint_id", "batch_id", "sqlite_sha256", "snapshot_name")
    if any(key not in raw for key in required_keys):
        raise StateError(StateErrorCode.INVALID_CHECKPOINT_MANIFEST)
    return {key: raw[key] for key in required_keys}


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")
