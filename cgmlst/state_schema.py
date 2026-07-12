"""SQLite DDL for resumable cgMLST run state."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    import sqlite3

STATE_SCHEMA_VERSION: Final = 1

SCHEMA_SQL: Final = f"""
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS run(
    run_id TEXT PRIMARY KEY,
    schema_fingerprint TEXT NOT NULL,
    semantic_config_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS batch(
    batch_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES run(run_id),
    ordinal INTEGER NOT NULL,
    status TEXT NOT NULL,
    started_utc TEXT NOT NULL,
    committed_utc TEXT,
    ledger_path TEXT NOT NULL,
    ledger_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS genome(
    genome_id TEXT PRIMARY KEY,
    input_path TEXT NOT NULL,
    input_sha256 TEXT NOT NULL,
    batch_id TEXT NOT NULL REFERENCES batch(batch_id),
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS final_call(
    genome_id TEXT NOT NULL REFERENCES genome(genome_id),
    locus TEXT NOT NULL,
    status TEXT NOT NULL,
    allele_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    decision_reason TEXT NOT NULL,
    PRIMARY KEY(genome_id, locus)
);
CREATE TABLE IF NOT EXISTS novel_reference(
    locus TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    local_allele_id TEXT NOT NULL,
    sequence_md5 TEXT NOT NULL,
    fasta_path TEXT NOT NULL,
    PRIMARY KEY(locus, sequence_sha256)
);
CREATE TABLE IF NOT EXISTS export(
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    checkpoint_id TEXT NOT NULL,
    PRIMARY KEY(kind, path)
);
CREATE TABLE IF NOT EXISTS checkpoint(
    checkpoint_id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL,
    sqlite_sha256 TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    status TEXT NOT NULL
);
PRAGMA user_version = {STATE_SCHEMA_VERSION};
"""


def create_schema(connection: sqlite3.Connection) -> None:
    """Create or migrate the state schema in-place."""
    _ = connection.executescript(SCHEMA_SQL)
