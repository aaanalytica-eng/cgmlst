# Synthetic cgMLST Fixture

This directory is a sanitized, deterministic cgMLST micro-schema for tests.
It contains no user data, no network-derived data, and no runtime output.

The `metadata.json` file is the source of truth for expected calls and sequence
hashes. Runtime code must not rewrite these fixtures.
