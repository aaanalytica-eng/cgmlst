from __future__ import annotations

import csv
import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest


FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_cgmlst"
METADATA = FIXTURES / "metadata.json"
EXPECTED_LOCI = 8


class SyntheticFixtureValidationError(Exception):
    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class Digest:
    md5: str
    sha256: str


def _digest(sequence: str) -> Digest:
    payload = sequence.encode("ascii")
    return Digest(md5=hashlib.md5(payload).hexdigest(), sha256=hashlib.sha256(payload).hexdigest())


def _reverse_complement(sequence: str) -> str:
    return sequence.translate(str.maketrans("ACGT", "TGCA"))[::-1]


def _read_fasta(path: Path) -> dict[str, str]:
    records: dict[str, list[str]] = {}
    current_header = ""
    for line in path.read_text(encoding="ascii").splitlines():
        if line.startswith(">"):
            current_header = line[1:]
            records[current_header] = []
            continue
        if not current_header:
            raise SyntheticFixtureValidationError(f"{path}: sequence before first FASTA header")
        records[current_header].append(line.strip())
    return {header: "".join(parts) for header, parts in records.items()}


def _read_metadata(path: Path = METADATA) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="ascii"))


def _assert_digest(sequence: str, expected_md5: str, expected_sha256: str, context: str) -> None:
    observed = _digest(sequence)
    if observed.md5 != expected_md5 or observed.sha256 != expected_sha256:
        raise SyntheticFixtureValidationError(f"{context}: digest mismatch")


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="ascii", newline="") as handle:
        return list(csv.DictReader(handle))


def _extract(contigs: dict[str, str], placement: dict[str, Any]) -> str:
    contig = str(placement["contig"])
    start = int(placement["start"])
    end = int(placement["end"])
    strand = str(placement["strand"])
    sequence = contigs[contig][start - 1 : end]
    if strand == "-":
        return _reverse_complement(sequence)
    return sequence


def _hamming_distance(left: str, right: str) -> int:
    return sum(left_base != right_base for left_base, right_base in zip(left, right, strict=True))


def _validate_schema(metadata: dict[str, Any]) -> dict[str, str]:
    loci = metadata["schema"]["loci"]
    ref_rows = _csv_rows(FIXTURES / "ref_loci.csv")
    pass1_records = _read_fasta(FIXTURES / "pass1_reference.fasta")

    if len(loci) != EXPECTED_LOCI or len(ref_rows) != EXPECTED_LOCI:
        raise SyntheticFixtureValidationError("fixture must contain exactly 8 loci")

    reference_sequences: dict[str, str] = {}
    for locus, row in zip(loci, ref_rows, strict=True):
        locus_id = str(locus["locus"])
        sequence = str(locus["sequence"])
        reference_sequences[locus_id] = sequence

        if row["locus"] != locus_id or row["reference_allele"] != str(locus["allele_id"]):
            raise SyntheticFixtureValidationError(f"{locus_id}: ref_loci.csv is not aligned")
        if int(row["length"]) != len(sequence):
            raise SyntheticFixtureValidationError(f"{locus_id}: ref_loci.csv length mismatch")

        _assert_digest(sequence, str(locus["md5"]), str(locus["sha256"]), f"{locus_id} metadata")
        _assert_digest(sequence, row["md5"], row["sha256"], f"{locus_id} ref_loci.csv")

        reference_header = str(locus["reference_header"])
        if pass1_records[reference_header] != sequence:
            raise SyntheticFixtureValidationError(f"{locus_id}: pass1 reference mismatch")

        allele_records = _read_fasta(FIXTURES / str(locus["allele_fasta"]))
        if allele_records[f"{locus_id}_1"] != sequence:
            raise SyntheticFixtureValidationError(f"{locus_id}: allele FASTA mismatch")

    return reference_sequences


def _validate_placed_call(call: dict[str, Any], reference_sequences: dict[str, str]) -> None:
    contigs = _read_fasta(FIXTURES / str(call["file"]))
    expected_sequence = str(call["sequence"])
    placements = call["placements"]
    extracted = tuple(_extract(contigs, placement) for placement in placements)

    for observed in extracted:
        if observed != expected_sequence:
            raise SyntheticFixtureValidationError(f"{call['case']}: placement sequence mismatch")

    _assert_digest(expected_sequence, str(call["md5"]), str(call["sha256"]), str(call["case"]))

    locus_sequence = reference_sequences[str(call["locus"])]
    status = str(call["status"])
    if status == "novel" and _hamming_distance(expected_sequence, locus_sequence) != 1:
        raise SyntheticFixtureValidationError("one-SNP novel fixture is not one SNP from reference")
    if status == "invalid_compensated_indel":
        if expected_sequence == locus_sequence or len(expected_sequence) != len(locus_sequence):
            raise SyntheticFixtureValidationError("compensated indel fixture is not a same-length variant")
    if status == "paralog" and len(extracted) != 2:
        raise SyntheticFixtureValidationError("paralog fixture must contain two exact copies")


def _validate_join_call(call: dict[str, Any]) -> None:
    contigs = _read_fasta(FIXTURES / str(call["file"]))
    expected_sequence = str(call["sequence"])
    joined = ""
    for fragment in call["fragments"]:
        observed = contigs[str(fragment["contig"])][int(fragment["start"]) - 1 : int(fragment["end"])]
        if observed != str(fragment["sequence"]):
            raise SyntheticFixtureValidationError(f"{call['case']}: fragment mismatch")
        joined += observed

    if joined != expected_sequence:
        raise SyntheticFixtureValidationError("cross-spacer fragments do not reconstruct expected locus")
    if any(expected_sequence in contig for contig in contigs.values()):
        raise SyntheticFixtureValidationError("cross-spacer fixture contains a contiguous false positive")
    _assert_digest(expected_sequence, str(call["md5"]), str(call["sha256"]), str(call["case"]))


def _validate_missing_call(call: dict[str, Any]) -> None:
    contigs = _read_fasta(FIXTURES / str(call["file"]))
    expected_sequence = str(call["sequence"])
    reverse_sequence = _reverse_complement(expected_sequence)
    if any(expected_sequence in contig or reverse_sequence in contig for contig in contigs.values()):
        raise SyntheticFixtureValidationError("missing fixture unexpectedly contains the target locus")
    _assert_digest(expected_sequence, str(call["md5"]), str(call["sha256"]), str(call["case"]))


def _validate_calls(metadata: dict[str, Any], reference_sequences: dict[str, str]) -> None:
    expected_cases = {
        "exact known",
        "one-SNP novel",
        "reverse strand",
        "target near contig edge",
        "artificial cross-spacer join",
        "compensated indel invalid",
        "paralog two-copy",
        "missing control",
    }
    calls = metadata["expected_calls"]
    if {call["case"] for call in calls} != expected_cases:
        raise SyntheticFixtureValidationError("expected call cases changed")

    for call in calls:
        status = str(call["status"])
        if status == "invalid_contig_boundary":
            _validate_join_call(call)
        elif status == "missing":
            _validate_missing_call(call)
        else:
            _validate_placed_call(call, reference_sequences)


def _validate_archive_scaffolds(metadata: dict[str, Any]) -> None:
    scaffolds = metadata["archive_fixture_scaffolds"]
    for key in ("v1_inventory", "v2_inventory"):
        inventory = (FIXTURES / str(scaffolds[key])).read_text(encoding="ascii")
        if "C:" in inventory or "Users" in inventory or "http" in inventory:
            raise SyntheticFixtureValidationError(f"{key}: inventory is not sanitized")
        if "results.tsv.gz" not in inventory:
            raise SyntheticFixtureValidationError(f"{key}: inventory lacks results member")
    if "archive_manifest.json" not in (FIXTURES / str(scaffolds["v2_inventory"])).read_text(encoding="ascii"):
        raise SyntheticFixtureValidationError("v2 inventory lacks manifest scaffold")


def _validate_fixture(metadata: dict[str, Any]) -> None:
    reference_sequences = _validate_schema(metadata)
    _validate_calls(metadata, reference_sequences)
    _validate_archive_scaffolds(metadata)


def test_synthetic_fixture_validates_from_metadata_source_of_truth() -> None:
    # Given: the checked-in synthetic fixture metadata.
    metadata = _read_metadata()

    # When / Then: schema, alleles, genomes, hashes and archive scaffolds validate offline.
    _validate_fixture(metadata)


def test_corrupted_fixture_hash_fails_validation() -> None:
    # Given: fixture metadata with one golden allele hash intentionally corrupted.
    metadata = deepcopy(_read_metadata())
    metadata["schema"]["loci"][0]["sha256"] = "0" * 64

    # When / Then: independent validation rejects the changed hash.
    with pytest.raises(SyntheticFixtureValidationError, match="digest mismatch"):
        _validate_fixture(metadata)


def test_synthetic_fixture_size_budget_and_ascii_sanitization() -> None:
    # Given: the synthetic fixture tree.
    metadata = _read_metadata()
    fixture_files = tuple(path for path in FIXTURES.rglob("*") if path.is_file())

    # When: bytes and text are inspected without network or runtime dependencies.
    total_bytes = sum(path.stat().st_size for path in fixture_files)

    # Then: the fixture remains small, ASCII-only, and sanitized.
    assert total_bytes <= int(metadata["size_budget_bytes"])
    for path in fixture_files:
        text = path.read_text(encoding="ascii")
        assert "C:\\Users" not in text
        assert "http://" not in text
        assert "https://" not in text
