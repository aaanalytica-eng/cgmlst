from __future__ import annotations

import csv
from pathlib import Path
from typing import Final, TextIO

from novel_overlay_merge import AlleleKey, MergeConfig, MergeError, _open_text


REMAPPABLE_STATUSES: Final = frozenset({"registered", "novel_candidate"})


def _global_result_path(path: Path, out_dir: Path) -> Path:
    name = path.name
    stem_prefix = f"{path.parent.name}." if name in {"results.tsv.gz", "results.tsv"} else ""
    if name.endswith(".tsv.gz"):
        return out_dir / f"{stem_prefix}{name[:-7]}.global.tsv.gz"
    if name.endswith(".tsv"):
        return out_dir / f"{stem_prefix}{name[:-4]}.global.tsv"
    return out_dir / f"{stem_prefix}{name}.global.tsv"


def _remap_row(row: dict[str, str], ids: dict[AlleleKey, int]) -> bool:
    key = (row.get("locus", ""), row.get("md5", ""))
    allele_id = ids.get(key)
    if allele_id is None or row.get("status", "") not in REMAPPABLE_STATUSES:
        return False
    row["allele_id"] = str(allele_id)
    row["status"] = "registered"
    return True


def remap_results(config: MergeConfig, ids: dict[AlleleKey, int]) -> tuple[list[Path], int]:
    if not config.results:
        return [], 0
    out_dir = config.remapped_results_dir or (Path.cwd() / "remapped_results")
    out_dir.mkdir(parents=True, exist_ok=True)
    remapped_paths: list[Path] = []
    remapped_rows = 0
    for result_path in config.results:
        out_path = _global_result_path(result_path, out_dir)
        with _open_text(result_path, "rt") as src:
            reader = csv.DictReader(src, delimiter="\t")
            if not reader.fieldnames:
                raise MergeError(f"Missing TSV header: {result_path}")
            with _open_text(out_path, "wt") as dst:
                writer = csv.DictWriter(dst, delimiter="\t", fieldnames=reader.fieldnames)
                writer.writeheader()
                for row in reader:
                    if _remap_row(row, ids):
                        remapped_rows += 1
                    writer.writerow(row)
        remapped_paths.append(out_path)
    return remapped_paths, remapped_rows


def _rows_match(left: dict[str, str], right: dict[str, str]) -> bool:
    keys = set(left) | set(right)
    return all(left.get(key, "") == right.get(key, "") for key in keys)


def _result_row_key(row: dict[str, str]) -> tuple[int, int, float, float]:
    status_rank = {
        "known": 0,
        "registered": 0,
        "novel_candidate": 1,
        "invalid": 2,
        "low_identity": 3,
        "genome_not_found": 4,
        "paralog": 5,
    }
    try:
        pident = float(row.get("pident", "") or 0.0)
    except ValueError:
        pident = 0.0
    try:
        qcov = float(row.get("qcov", "") or 0.0)
    except ValueError:
        qcov = 0.0
    allele_id_empty = 1 if not row.get("allele_id", "").strip() else 0
    return (status_rank.get(row.get("status", ""), 6), allele_id_empty, -pident, -qcov)


def write_combined_results(config: MergeConfig, remapped_paths: list[Path]) -> tuple[int, int]:
    if config.combined_results is None:
        return 0, 0
    if not remapped_paths:
        raise MergeError("--combined-results requires at least one --results file")
    seen: dict[tuple[str, str], dict[str, str]] = {}
    seen_source: dict[tuple[str, str], Path] = {}
    order: list[tuple[str, str]] = []
    conflict_rows: list[tuple[dict[str, str], dict[str, str], Path]] = []
    config.combined_results.parent.mkdir(parents=True, exist_ok=True)
    conflict_path = config.conflicts_out or config.combined_results.with_suffix(".conflicts.tsv")
    fieldnames: list[str] | None = None
    for path in remapped_paths:
        with _open_text(path, "rt") as src:
            reader = csv.DictReader(src, delimiter="\t")
            if not reader.fieldnames:
                raise MergeError(f"Missing TSV header: {path}")
            if fieldnames is None:
                fieldnames = list(reader.fieldnames)
            _collect_unique_rows(reader, seen, seen_source, order, path, conflict_rows)
    if fieldnames is None:
        raise MergeError("No readable remapped results")
    with _open_text(config.combined_results, "wt") as dst:
        writer = csv.DictWriter(dst, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for key in order:
            writer.writerow(seen[key])
    if conflict_rows:
        with open(conflict_path, "w", encoding="utf-8", newline="") as conflict_handle:
            conflict_writer = csv.DictWriter(
                conflict_handle,
                delimiter="\t",
                fieldnames=[*fieldnames, "conflict_source"],
            )
            conflict_writer.writeheader()
            for kept, dropped, dropped_source in conflict_rows:
                conflict_writer.writerow({**kept, "conflict_source": "kept"})
                conflict_writer.writerow({**dropped, "conflict_source": str(dropped_source)})
    return len(seen), len(conflict_rows)


def _collect_unique_rows(
    reader: csv.DictReader[str],
    seen: dict[tuple[str, str], dict[str, str]],
    seen_source: dict[tuple[str, str], Path],
    order: list[tuple[str, str]],
    path: Path,
    conflict_rows: list[tuple[dict[str, str], dict[str, str], Path]],
) -> None:
    for row in reader:
        key = (row.get("genome", ""), row.get("locus", ""))
        previous = seen.get(key)
        if previous is None:
            seen[key] = dict(row)
            seen_source[key] = path
            order.append(key)
            continue
        if _rows_match(previous, row):
            continue
        if _result_row_key(row) < _result_row_key(previous):
            previous_source = seen_source[key]
            seen[key] = dict(row)
            seen_source[key] = path
            conflict_rows.append((dict(row), previous, previous_source))
            continue
        conflict_rows.append((previous, dict(row), path))
