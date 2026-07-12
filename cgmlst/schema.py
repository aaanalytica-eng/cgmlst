"""Schema policy, fingerprinting and preflight checks."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from enum import StrEnum, unique
from pathlib import Path
from typing import Final, Literal, TypeAlias

TRANSLATION_TABLE_DEFAULT: Final = 11
POLICY_VERSION: Final = 1

TargetType = Literal["cds", "fragment"]
PolicyJsonScalar: TypeAlias = str | int
PolicyJsonValue: TypeAlias = (
    PolicyJsonScalar | dict[str, PolicyJsonScalar] | list[dict[str, PolicyJsonScalar]]
)


@dataclass(frozen=True, slots=True)
class LocusPolicy:
    """Per-locus reference policy used by strict QC."""

    locus: str
    allele_fasta: str
    reference_length: int
    target_type: TargetType


@dataclass(frozen=True, slots=True)
class SchemaPolicy:
    """Versioned schema identity and strict calling policy."""

    version: int
    schema_code: str
    schema_name: str
    translation_table: int
    loci: tuple[LocusPolicy, ...]
    fingerprint: str


@unique
class _SchemaPolicyIssue(StrEnum):
    PASS1_MISSING_LOCUS = "pass1 reference missing locus"
    ALLELE_FASTA_MISSING = "allele FASTA missing"
    PASS1_EXTRA_LOCUS = "pass1 reference has extra locus"
    POLICY_LOCI_MISMATCH = "schema policy loci do not match ref_loci.csv order"
    PASS1_LOCI_MISMATCH = "pass1 loci do not match ref_loci.csv order"
    REF_LOCI_MISSING_ALLELES = "ref_loci.csv has no Alleles column"
    REF_LOCI_INVALID_FASTA = "ref_loci.csv contains invalid allele FASTA name"
    REF_LOCI_DUPLICATE = "duplicate locus in ref_loci.csv"
    REF_LOCI_EMPTY = "ref_loci.csv has no loci"
    FASTA_EMPTY = "FASTA has no records"


@dataclass(frozen=True, slots=True)
class SchemaPolicyError(RuntimeError):
    """Raised when schema resources are internally inconsistent."""

    issue: _SchemaPolicyIssue
    subject: str = ""

    def __str__(self) -> str:
        """Render the stable schema-policy diagnostic."""
        if self.subject:
            return f"{self.issue.value}: {self.subject}"
        return self.issue.value


def _schema_error(issue: _SchemaPolicyIssue, subject: str = "") -> SchemaPolicyError:
    return SchemaPolicyError(issue=issue, subject=subject)


def build_schema_policy(
    schema_code: str,
    schema_name: str,
    ref_loci_path: Path,
    pass1_fasta_path: Path,
    alleles_dir: Path,
) -> SchemaPolicy:
    """Build a deterministic policy from prepared schema resources."""
    ordered = _ordered_loci(ref_loci_path)
    pass1_sequences = _read_fasta(pass1_fasta_path)
    loci: list[LocusPolicy] = []
    for locus, allele_fasta in ordered:
        sequence = pass1_sequences.get(locus)
        if sequence is None:
            raise _schema_error(_SchemaPolicyIssue.PASS1_MISSING_LOCUS, locus)
        allele_path = alleles_dir / allele_fasta
        if not allele_path.is_file():
            subject = f"{locus}: {allele_fasta}"
            raise _schema_error(_SchemaPolicyIssue.ALLELE_FASTA_MISSING, subject)
        loci.append(
            LocusPolicy(
                locus=locus,
                allele_fasta=allele_fasta,
                reference_length=len(sequence),
                target_type=_target_type(sequence),
            ),
        )
    extra_pass1 = set(pass1_sequences) - {locus for locus, _filename in ordered}
    if extra_pass1:
        first_extra = sorted(extra_pass1)[0]
        raise _schema_error(_SchemaPolicyIssue.PASS1_EXTRA_LOCUS, first_extra)

    base_policy = SchemaPolicy(
        version=POLICY_VERSION,
        schema_code=schema_code,
        schema_name=schema_name,
        translation_table=TRANSLATION_TABLE_DEFAULT,
        loci=tuple(loci),
        fingerprint="",
    )
    fingerprint = schema_fingerprint(base_policy, ref_loci_path, pass1_fasta_path, alleles_dir)
    return SchemaPolicy(
        version=base_policy.version,
        schema_code=base_policy.schema_code,
        schema_name=base_policy.schema_name,
        translation_table=base_policy.translation_table,
        loci=base_policy.loci,
        fingerprint=fingerprint,
    )


def write_schema_policy(policy: SchemaPolicy, output_path: Path) -> None:
    """Write schema_policy.json atomically."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(f".{output_path.name}.tmp")
    _ = tmp_path.write_text(
        json.dumps(policy_to_json(policy), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _ = tmp_path.replace(output_path)


def policy_to_json(policy: SchemaPolicy) -> dict[str, PolicyJsonValue]:
    """Convert policy dataclasses to a stable JSON-compatible object."""
    return {
        "version": policy.version,
        "schema_code": policy.schema_code,
        "schema_name": policy.schema_name,
        "translation_table": policy.translation_table,
        "schema_fingerprint": policy.fingerprint,
        "strict_thresholds": {
            "min_identity": "90.0",
            "query_coverage": "100.0",
            "length_tolerance_bp": 9,
        },
        "loci": [
            {
                "locus": locus.locus,
                "allele_fasta": locus.allele_fasta,
                "reference_length": locus.reference_length,
                "target_type": locus.target_type,
            }
            for locus in policy.loci
        ],
    }


def schema_fingerprint(
    policy: SchemaPolicy,
    ref_loci_path: Path,
    pass1_fasta_path: Path,
    alleles_dir: Path,
) -> str:
    """Hash ordered schema sources and call-changing policy content."""
    hasher = hashlib.sha256()
    policy_json = policy_to_json(
        SchemaPolicy(
            version=policy.version,
            schema_code=policy.schema_code,
            schema_name=policy.schema_name,
            translation_table=policy.translation_table,
            loci=policy.loci,
            fingerprint="",
        ),
    )
    hasher.update(json.dumps(policy_json, sort_keys=True).encode("utf-8"))
    for path in _fingerprinted_paths(policy, ref_loci_path, pass1_fasta_path, alleles_dir):
        rel_path = _relative_fingerprint_path(path, ref_loci_path, pass1_fasta_path, alleles_dir)
        stat = path.stat()
        hasher.update(rel_path.encode("utf-8"))
        hasher.update(str(stat.st_size).encode("ascii"))
        hasher.update(_sha256(path).encode("ascii"))
    return hasher.hexdigest()


def schema_doctor(policy: SchemaPolicy, ref_loci_path: Path, pass1_fasta_path: Path) -> None:
    """Reject locus-set mismatches before any typing work starts."""
    ref_loci = tuple(locus for locus, _filename in _ordered_loci(ref_loci_path))
    pass1_loci = tuple(_read_fasta(pass1_fasta_path))
    policy_loci = tuple(locus.locus for locus in policy.loci)
    if ref_loci != policy_loci:
        raise _schema_error(_SchemaPolicyIssue.POLICY_LOCI_MISMATCH)
    if ref_loci != pass1_loci:
        raise _schema_error(_SchemaPolicyIssue.PASS1_LOCI_MISMATCH)


def _ordered_loci(ref_loci_path: Path) -> tuple[tuple[str, str], ...]:
    with ref_loci_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None or "Alleles" not in reader.fieldnames:
            raise _schema_error(_SchemaPolicyIssue.REF_LOCI_MISSING_ALLELES)
        loci: list[tuple[str, str]] = []
        seen: set[str] = set()
        for row in reader:
            allele_fasta = Path(row["Alleles"]).name
            locus = Path(allele_fasta).stem
            if not locus or not allele_fasta.endswith(".fasta"):
                raise _schema_error(_SchemaPolicyIssue.REF_LOCI_INVALID_FASTA)
            if locus in seen:
                raise _schema_error(_SchemaPolicyIssue.REF_LOCI_DUPLICATE, locus)
            seen.add(locus)
            loci.append((locus, allele_fasta))
    if not loci:
        raise _schema_error(_SchemaPolicyIssue.REF_LOCI_EMPTY)
    return tuple(loci)


def _read_fasta(path: Path) -> dict[str, str]:
    sequences: dict[str, str] = {}
    current_id = ""
    parts: list[str] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current_id:
                    sequences[current_id] = "".join(parts).upper()
                current_id = line[1:].split(maxsplit=1)[0]
                parts = []
            else:
                parts.append(line)
    if current_id:
        sequences[current_id] = "".join(parts).upper()
    if not sequences:
        raise _schema_error(_SchemaPolicyIssue.FASTA_EMPTY, str(path))
    return sequences


def _target_type(sequence: str) -> TargetType:
    stop_codons = {"TAA", "TAG", "TGA"}
    if len(sequence) % 3 == 0 and sequence.startswith("ATG") and sequence[-3:] in stop_codons:
        return "cds"
    return "fragment"


def _fingerprinted_paths(
    policy: SchemaPolicy,
    ref_loci_path: Path,
    pass1_fasta_path: Path,
    alleles_dir: Path,
) -> tuple[Path, ...]:
    allele_paths = tuple(alleles_dir / locus.allele_fasta for locus in policy.loci)
    return (ref_loci_path, pass1_fasta_path, *allele_paths)


def _relative_fingerprint_path(
    path: Path,
    ref_loci_path: Path,
    pass1_fasta_path: Path,
    alleles_dir: Path,
) -> str:
    if path == ref_loci_path:
        return "ref_loci.csv"
    if path == pass1_fasta_path:
        return "pass1_reference.fasta"
    return f"alleles/{path.relative_to(alleles_dir).as_posix()}"


def _sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()
