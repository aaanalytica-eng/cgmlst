from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final, Mapping


class Pass1ReferenceBuildError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Pass1ReferenceBuildRequest:
    ref_loci_path: Path
    alleles_dir: Path
    output_path: Path
    schema_name: str


@dataclass(frozen=True, slots=True)
class GeneratedPass1Reference:
    path: Path
    locus_count: int
    first_allele_count: int
    rule_allele_count: int
    literal_override_count: int


ECOLI_REFERENCE_ALLELE_IDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "AEJV01_03887": "2",
        "b2935": "27",
        "C_RS24035": "3",
        "C_RS24040": "2",
        "EAKF1_RS07940": "3",
        "EFER_RS06010": "369",
        "EFER_RS09440": "42",
        "NCTC12129_00311": "2577",
        "NCTC12129_01305": "277",
        "NCTC12129_03460": "403",
        "NCTC12129_03503": "3",
    }
)

ECOLI_LITERAL_REFERENCE_OVERRIDES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "NCTC12130_00627": (
            "ATGGCTGTTATTCAAGAAATTATCGCTGCGCTCTGGCAACACGATTTCGCAGCGTTAGCGAATCCACATGTTGTTGGCGTTGTTTACCTGGTTATGTTTGCAACGCTGTTTTTGGAAAATGGACTGCTTCCTGCCTCGTTCTTACCCGGCGACAGCCTGCTGCTGCTCACCGGGGCGCTGATCGCTCGCGGCGTGATGGACTTTGTCCCGGCGCTGGTGATCCTGACGACTGCCGCCAGCCTTGGCTGCTGGCTGAGCTATATCCAGGGCCGCTGGCTCGGCAATACGCGGGTAGTCAAAGGCTGGCTGGCACAGCTGCCAGCTAAGTATCACCAACGTGCCACCTGCATGTTTGACAGGCATGGTCTGCTGGCACTGCTGGCCGGGCGCTTCCTCGCCTTTGTGCGCACCCTGCTGCCGACCATGGCCGGTATCTCCGGGCTGTCGAACCGCCGCTTCCAGCTCTTTAACTGGCTGAGCGCCCTGCTGTGGGTAGGCGTGGTCACCGGCCTCGGCTATGCCCTGAGCATGATCCCCTTCGTGAAGCGTCATGAAGATCAGGTCATGACCTTCCTGATGATCCTGCCGGTGTTCCTGCTGGTCGCCGGGCTGCTGGGTACGCTGGTAGTGGTGATTAAGAAGAAGTACTGCAACGCCTGA"
        )
    }
)


def pass1_reference_filename(schema_name: str) -> str:
    safe_name = schema_name.replace(" ", "_").replace("/", "_").replace("\\", "_").split(".")[0]
    return f"{safe_name}_ref_downloaded_pass1.fasta"


def _allele_filename_from_row(row: dict[str | None, str | list[str]], row_number: int) -> str:
    direct = row.get("Alleles")
    if isinstance(direct, str) and direct.strip().lower().endswith(".fasta"):
        return direct.strip()
    candidates = [
        value.strip()
        for value in row.values()
        if isinstance(value, str) and value.strip().lower().endswith(".fasta")
    ]
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise Pass1ReferenceBuildError(
            f"Missing allele FASTA filename in ref_loci.csv row {row_number}"
        )
    raise Pass1ReferenceBuildError(
        f"Ambiguous allele FASTA filenames in ref_loci.csv row {row_number}: {candidates}"
    )


def _ordered_locus_filenames(ref_loci_path: Path) -> list[tuple[str, str]]:
    try:
        handle = ref_loci_path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise Pass1ReferenceBuildError(f"Cannot read ref_loci.csv: {ref_loci_path}") from exc
    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None or "Alleles" not in reader.fieldnames:
            raise Pass1ReferenceBuildError(
                f"ref_loci.csv has no required 'Alleles' column: {ref_loci_path}"
            )
        ordered: list[tuple[str, str]] = []
        seen_loci: set[str] = set()
        for row_number, row in enumerate(reader, start=2):
            allele_filename = _allele_filename_from_row(row, row_number)
            filename = Path(allele_filename).name
            locus = Path(filename).stem
            if not locus:
                raise Pass1ReferenceBuildError(
                    f"Invalid allele FASTA filename in ref_loci.csv row {row_number}: {allele_filename!r}"
                )
            if locus in seen_loci:
                raise Pass1ReferenceBuildError(f"Duplicate locus in ref_loci.csv: {locus}")
            seen_loci.add(locus)
            ordered.append((locus, filename))
    if not ordered:
        raise Pass1ReferenceBuildError(f"ref_loci.csv has no loci: {ref_loci_path}")
    return ordered


def _read_allele_sequence(fasta_path: Path, target_id: str | None) -> str:
    try:
        handle = fasta_path.open("r", encoding="utf-8")
    except OSError as exc:
        raise Pass1ReferenceBuildError(f"Missing allele FASTA: {fasta_path}") from exc
    with handle:
        current_id: str | None = None
        sequence_parts: list[str] = []
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if current_id is not None and (target_id is None or current_id == target_id):
                    break
                current_id = line[1:].split(maxsplit=1)[0]
                sequence_parts = []
                continue
            if current_id is not None:
                sequence_parts.append(line)
        if current_id is not None and (target_id is None or current_id == target_id):
            sequence = "".join(sequence_parts).upper()
            if sequence:
                return sequence
    target_label = target_id if target_id is not None else "first"
    raise Pass1ReferenceBuildError(f"Missing {target_label} allele sequence in {fasta_path}")


def _is_ecoli(schema_name: str) -> bool:
    normalized = "".join(character for character in schema_name.lower() if character.isalnum())
    return normalized in {"ecoli", "escherichiacoli"}


def _write_fasta_record(handle, locus: str, sequence: str) -> None:
    handle.write(f">{locus}\n")
    for offset in range(0, len(sequence), 80):
        handle.write(sequence[offset : offset + 80] + "\n")


def build_pass1_reference_from_alleles(
    request: Pass1ReferenceBuildRequest,
) -> GeneratedPass1Reference:
    ordered_loci = _ordered_locus_filenames(request.ref_loci_path)
    is_ecoli = _is_ecoli(request.schema_name)
    records: list[tuple[str, str]] = []
    first_allele_count = 0
    rule_allele_count = 0
    literal_override_count = 0
    for locus, filename in ordered_loci:
        fasta_path = request.alleles_dir / filename
        literal_sequence = ECOLI_LITERAL_REFERENCE_OVERRIDES.get(locus) if is_ecoli else None
        if literal_sequence is not None:
            _read_allele_sequence(fasta_path, None)
            sequence = literal_sequence
            literal_override_count += 1
        else:
            target_id = ECOLI_REFERENCE_ALLELE_IDS.get(locus) if is_ecoli else None
            sequence = _read_allele_sequence(fasta_path, target_id)
            if target_id is None:
                first_allele_count += 1
            else:
                rule_allele_count += 1
        records.append((locus, sequence))
    request.output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = request.output_path.with_name(f".{request.output_path.name}.tmp")
    try:
        with temporary_path.open("w", encoding="utf-8", newline="\n") as handle:
            for locus, sequence in records:
                _write_fasta_record(handle, locus, sequence)
        temporary_path.replace(request.output_path)
    except OSError as exc:
        temporary_path.unlink(missing_ok=True)
        raise Pass1ReferenceBuildError(
            f"Cannot write generated Pass1 FASTA: {request.output_path}"
        ) from exc
    return GeneratedPass1Reference(
        path=request.output_path,
        locus_count=len(records),
        first_allele_count=first_allele_count,
        rule_allele_count=rule_allele_count,
        literal_override_count=literal_override_count,
    )
