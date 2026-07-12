from __future__ import annotations

import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from novel_overlay_merge import MergeConfig, MergeError, MergeSummary, merge_novel_overlays


@dataclass(frozen=True, slots=True)
class ArchiveMergeConfig:
    archives: tuple[Path, ...]
    archives_dir: Path | None
    work_dir: Path
    alleles_dir: Path
    ref_loci: Path | None
    out_dir: Path


def merge_archived_runs(config: ArchiveMergeConfig) -> MergeSummary:
    archives = _archive_paths(config)
    extracted_root = _prepare_extracted_root(config.work_dir)
    extracted_dirs = tuple(_extract_archive(path, extracted_root / path.stem) for path in archives)
    run_dirs = _find_run_dirs(extracted_dirs)
    merge_config = _merge_config_from_runs(config, run_dirs)
    summary = merge_novel_overlays(merge_config)
    if config.ref_loci is not None:
        _write_final_matrix(config.out_dir / "results.tsv.gz", config.ref_loci, config.out_dir / "allele_profile_matrix.tsv.gz")
    return summary


def _archive_paths(config: ArchiveMergeConfig) -> tuple[Path, ...]:
    found: dict[str, Path] = {}
    for archive in config.archives:
        found[str(archive.resolve())] = archive
    if config.archives_dir is not None:
        if not config.archives_dir.is_dir():
            raise MergeError(f"Archive directory not found: {config.archives_dir}")
        for path in sorted(config.archives_dir.iterdir()):
            if path.is_file() and _is_supported_archive(path):
                found[str(path.resolve())] = path
    if not found:
        raise MergeError("No run archives provided")
    return tuple(found[key] for key in sorted(found))


def _is_supported_archive(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith(".zip") or name.endswith(".tar") or name.endswith(".tar.gz") or name.endswith(".tgz")


def _prepare_extracted_root(work_dir: Path) -> Path:
    if work_dir.exists() and any(work_dir.iterdir()):
        raise MergeError(f"Work directory is not empty: {work_dir}")
    work_dir.mkdir(parents=True, exist_ok=True)
    extracted_root = work_dir / "extracted"
    extracted_root.mkdir(parents=True, exist_ok=True)
    return extracted_root


def _extract_archive(archive: Path, dest: Path) -> Path:
    if not archive.is_file():
        raise MergeError(f"Archive not found: {archive}")
    dest.mkdir(parents=True, exist_ok=True)
    name = archive.name.lower()
    if name.endswith(".zip"):
        _extract_zip(archive, dest)
        return dest
    if name.endswith(".tar") or name.endswith(".tar.gz") or name.endswith(".tgz"):
        _extract_tar(archive, dest)
        return dest
    raise MergeError(f"Unsupported archive type: {archive}")


def _safe_target(dest: Path, member_name: str) -> Path:
    target = (dest / member_name).resolve()
    try:
        target.relative_to(dest.resolve())
    except ValueError as exc:
        raise MergeError(f"Archive member escapes extraction dir: {member_name}") from exc
    return target


def _extract_zip(archive: Path, dest: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as zf:
            for member in zf.infolist():
                _safe_target(dest, member.filename)
                zf.extract(member, dest)
    except zipfile.BadZipFile as exc:
        raise MergeError(f"Invalid zip archive: {archive}") from exc


def _extract_tar(archive: Path, dest: Path) -> None:
    try:
        with tarfile.open(archive) as tf:
            for member in tf.getmembers():
                _safe_target(dest, member.name)
                tf.extract(member, dest)
    except tarfile.TarError as exc:
        raise MergeError(f"Invalid tar archive: {archive}") from exc


def _find_run_dirs(roots: tuple[Path, ...]) -> tuple[Path, ...]:
    run_dirs: dict[str, Path] = {}
    for root in roots:
        for overlay in root.rglob("novel_overlay"):
            parent = overlay.parent
            if overlay.is_dir() and (parent / "results.tsv.gz").is_file():
                run_dirs[str(parent.resolve())] = parent
    if not run_dirs:
        raise MergeError("No archived runs with novel_overlay and results.tsv.gz found")
    return tuple(run_dirs[key] for key in sorted(run_dirs))


def _merge_config_from_runs(config: ArchiveMergeConfig, run_dirs: tuple[Path, ...]) -> MergeConfig:
    config.out_dir.mkdir(parents=True, exist_ok=True)
    return MergeConfig(
        alleles_dir=config.alleles_dir,
        overlays=tuple(run_dir / "novel_overlay" for run_dir in run_dirs),
        out_overlay=config.out_dir / "novel_overlay_global",
        mapping_out=config.out_dir / "novel_global_mapping.tsv",
        registry_out=config.out_dir / "novel_global_registry.tsv",
        results=tuple(run_dir / "results.tsv.gz" for run_dir in run_dirs),
        remapped_results_dir=config.out_dir / "remapped_results",
        combined_results=config.out_dir / "results.tsv.gz",
        conflicts_out=config.out_dir / "results_conflicts.tsv",
    )


def _write_final_matrix(results: Path, ref_loci: Path, matrix_out: Path) -> None:
    from cgmlst_run import stage_profile_matrix

    stage_profile_matrix(results, ref_loci, matrix_out)
