#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["lmdb"]
# ///
# How to run:
# python merge_novel_overlays.py --alleles-dir ./cgmlst_prep_dbs_alleles --archives-dir ./archives --work-dir ./archive_work --out-dir ./global --ref-loci ./ref_loci.csv
from __future__ import annotations

import argparse
from pathlib import Path

from archive_merge import ArchiveMergeConfig, merge_archived_runs
from novel_overlay_merge import MergeConfig, MergeError, MergeSummary, merge_novel_overlays

__all__ = ["ArchiveMergeConfig", "MergeConfig", "MergeError", "merge_archived_runs", "merge_novel_overlays"]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Merge independent cgMLST novel overlays or exported run archives.",
    )
    parser.add_argument("--alleles-dir", required=True, type=Path)
    parser.add_argument("--overlay", action="append", default=[], type=Path)
    parser.add_argument("--results", action="append", default=[], type=Path)
    parser.add_argument("--out-overlay", type=Path)
    parser.add_argument("--mapping-out", default=Path("novel_global_mapping.tsv"), type=Path)
    parser.add_argument("--registry-out", type=Path)
    parser.add_argument("--remapped-results-dir", type=Path)
    parser.add_argument("--combined-results", type=Path)
    parser.add_argument("--conflicts-out", type=Path)
    parser.add_argument("--archive", action="append", default=[], type=Path)
    parser.add_argument("--archives-dir", type=Path)
    parser.add_argument("--work-dir", default=Path("archive_merge_work"), type=Path)
    parser.add_argument("--out-dir", default=Path("global_merge"), type=Path)
    parser.add_argument("--ref-loci", type=Path)
    return parser


def _archive_mode(args: argparse.Namespace) -> bool:
    return bool(args.archive) or args.archives_dir is not None


def _archive_config(args: argparse.Namespace) -> ArchiveMergeConfig:
    return ArchiveMergeConfig(
        archives=tuple(args.archive),
        archives_dir=args.archives_dir,
        work_dir=args.work_dir,
        alleles_dir=args.alleles_dir,
        ref_loci=args.ref_loci,
        out_dir=args.out_dir,
    )


def _folder_config(args: argparse.Namespace) -> MergeConfig:
    if not args.overlay:
        raise MergeError("At least one --overlay is required outside archive mode")
    if args.out_overlay is None:
        raise MergeError("--out-overlay is required outside archive mode")
    return MergeConfig(
        alleles_dir=args.alleles_dir,
        overlays=tuple(args.overlay),
        out_overlay=args.out_overlay,
        mapping_out=args.mapping_out,
        registry_out=args.registry_out,
        results=tuple(args.results),
        remapped_results_dir=args.remapped_results_dir,
        combined_results=args.combined_results,
        conflicts_out=args.conflicts_out,
    )


def _run(args: argparse.Namespace) -> MergeSummary:
    if _archive_mode(args):
        return merge_archived_runs(_archive_config(args))
    return merge_novel_overlays(_folder_config(args))


def main() -> int:
    try:
        summary = _run(_parser().parse_args())
    except MergeError as exc:
        print(f"ERROR: {exc}")
        return 2
    print(
        "Merged "
        f"{summary.unique_alleles} unique novel alleles; "
        f"remapped {summary.remapped_rows} result rows; "
        f"combined rows={summary.combined_rows}; "
        f"conflicts={summary.conflicts}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
