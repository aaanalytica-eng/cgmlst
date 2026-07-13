#!/usr/bin/env python3
"""cgmlst_run.py - cgMLST typing pipeline using LexicMap (BLAST-free).

Stages (run by default with `--stage all`):
  1. merge     - filter contigs <200bp, merge into pseudogenomes with N-spacers
  2. index     - lexicmap index on merged genomes
  3. search    - lexicmap search (Pass1 reference vs genome index)
  4. type      - extract alleles by coordinates, QC, md5->LMDB, novel->overlay
  5. pass2     - multi-allele search for loci with NO HSP in Pass1
  6. pass3     - multi-allele rescue for low_identity loci
  7. qc_rescue - Parasail NW+SW re-alignment for frameshift recovery
  Utilities (run as part of `all` after the 7 stages above):
  - profile   - build allele profile matrix (genomes Ã— loci -> allele_id)
  - manifest  - write structured run manifest (JSON) with sha256 of I/O

Optional stage (NOT in `all` - `type` extracts sequences directly):
  - subseq    - lexicmap utils subseq (standalone extracted FASTA for inspection)

Novel alleles (with --register-novel) go to a separate overlay directory
(--novel-overlay-dir, default ./novel_overlay) so the canonical cgmlst.org
schema is never mutated. Re-runs on the same genomes are idempotent.

Full pipeline:

    python cgmlst_run.py --genomes-dir ./genomes --register-novel

Prepare databases (one time per species):

    python cgmlst_run.py --prepare-cgmlst --schema "Staphylococcus aureus" \\
       

Run a single stage:

    python cgmlst_run.py --stage merge
    python cgmlst_run.py --stage type --register-novel
    python cgmlst_run.py --stage profile
    python cgmlst_run.py --stage manifest
    ...
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import itertools
import json
import logging
import os
import random
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, NamedTuple, NotRequired, TypedDict

from blastn_fallback import (
    BlastnHit,
    BlastnOptions,
    get_blastn_version,
    load_reference_sequences,
    prepare_blastn_candidate_calls,
    run_blastn_fallback_search,
)
from blastn_pairs import collect_blastn_pairs
from candidate_audit import CandidateAuditContext, write_result_rows_audit
from candidate_sequences import write_result_rows_candidate_fasta
from cgmlst.alleles import get_global_allele_id, load_canonical_fasta, load_overlay_fasta
from cgmlst.alleles import register_novel_allele as portable_register_novel_allele
from cgmlst.contigs import (
    ContigId,
    GenomeId,
    StagedGenome,
    StagedInterval,
)
from cgmlst.engines.lexicmap import (
    LexicMapMultiSearchRequest,
    LexicMapMultiSearchThresholds,
    LexicMapPass1Context,
    candidate_call_from_subseq_evidence as _candidate_call_from_subseq_evidence,
    load_subseq_pair_stats as _load_subseq_pair_stats_engine,
    produce_pass1_candidates,
    run_multi_allele_search,
)
from cgmlst.engines.multi_allele import (
    MultiAlleleCandidateLedgerTarget,
    MultiAlleleReferenceRound as EngineMultiAlleleReferenceRound,
    combine_multi_allele_candidate_rounds,
    plan_multi_allele_rounds,
    write_multi_allele_candidate_ledger,
)
from cgmlst.engines.multi_allele import (
    MultiAlleleReferenceOptions as EngineMultiAlleleReferenceOptions,
)
from cgmlst.models import (
    Acceptance,
    BatchId,
    BatchIdentity,
    CandidateCall,
    FailureReason,
    FinalCall,
    FinalStatus,
    QcResult,
    RunId,
    SchemaIdentity,
    SequenceDigest,
)
from cgmlst.alignment import align_global
from cgmlst.qc import evaluate_target_qc
from cgmlst.resolver import resolve_candidates
from tool_resolver import ToolSearchRequest, resolve_tool


class CgmlstError(Exception):
    """Pipeline error indicating a validation or execution failure."""


AlleleStatus = Literal[
    "known",
    "registered",
    "novel_candidate",
    "invalid",
    "low_identity",
    "genome_not_found",
    "paralog",
]
MultiAlleleReferenceMode = Literal["all", "representatives", "representatives-then-full"]


@dataclass(frozen=True, slots=True)
class MultiAlleleReferenceOptions:
    mode: MultiAlleleReferenceMode = "all"
    max_alleles_per_locus: int = 200
    reps_per_length: int = 2


class HitRow(TypedDict, total=False):
    sgenome: str
    query: str
    allele_id: str
    status: AlleleStatus
    qlen: str
    pident: str
    qcovHSP: str
    genome_start: str
    genome_end: str
    sstrand: str
    mod_seq_md5: str
    qc_overall: str
    qc_query_covered: str
    qc_len_ok: str
    qc_no_ambig: str
    qc_in_frame: str
    qc_start_codon: str
    qc_stop_codon: str
    qc_no_internal_stop: str
    qc_notes: str


class SubseqCandidateEvidence(TypedDict):
    genome: str
    locus: str
    allele_id: str
    query_id: str
    raw_subject: str
    pseudogenome_start: str
    pseudogenome_end: str
    contig: str
    contig_start: str
    contig_end: str
    strand: str
    alignment_cigar: str
    alignment_score: str
    sequence_md5: str
    sequence_sha256: str
    input_sha256: NotRequired[str]
    qc_overall: str
    qc_query_covered: str
    qc_len_ok: str
    qc_no_ambig: str
    qc_in_frame: str
    qc_start_codon: str
    qc_stop_codon: str
    qc_no_internal_stop: str
    decision_reason: str


@dataclass(frozen=True)
class PseudogenomeInterval:
    """Closed 1-based mapping from a merged pseudogenome back to a source contig."""

    genome: str
    contig: str
    pseudo_start: int
    pseudo_end: int
    contig_start: int
    contig_end: int


def _contig_interval_map_path(merged_dir: Path) -> Path:
    return merged_dir / "contig_intervals.tsv"


def _write_contig_interval_map(merged_dir: Path, intervals: list[PseudogenomeInterval]) -> None:
    """Persist deterministic pseudogenome->source-contig intervals for later candidate evidence."""
    map_path = _contig_interval_map_path(merged_dir)
    with map_path.open("w", encoding="ascii", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(
            (
                "genome",
                "contig",
                "pseudo_start",
                "pseudo_end",
                "contig_start",
                "contig_end",
            )
        )
        for interval in sorted(intervals, key=lambda iv: (iv.genome, iv.pseudo_start, iv.contig)):
            writer.writerow(
                (
                    interval.genome,
                    interval.contig,
                    interval.pseudo_start,
                    interval.pseudo_end,
                    interval.contig_start,
                    interval.contig_end,
                )
            )


def _load_contig_interval_map(
    merged_dir: Path | None,
) -> dict[str, tuple[PseudogenomeInterval, ...]]:
    """Load a merge-stage interval sidecar, returning an empty map when unavailable."""
    if merged_dir is None:
        return {}
    map_path = _contig_interval_map_path(merged_dir)
    if not map_path.is_file():
        return {}
    by_genome: dict[str, list[PseudogenomeInterval]] = {}
    with map_path.open(encoding="ascii", newline="") as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            try:
                interval = PseudogenomeInterval(
                    genome=row["genome"],
                    contig=row["contig"],
                    pseudo_start=int(row["pseudo_start"]),
                    pseudo_end=int(row["pseudo_end"]),
                    contig_start=int(row["contig_start"]),
                    contig_end=int(row["contig_end"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
            by_genome.setdefault(interval.genome, []).append(interval)
    return {
        genome: tuple(sorted(intervals, key=lambda iv: (iv.pseudo_start, iv.pseudo_end, iv.contig)))
        for genome, intervals in by_genome.items()
    }


def _map_pseudogenome_to_contig(
    interval_map: dict[str, tuple[PseudogenomeInterval, ...]],
    genome: str,
    pseudo_start: int,
    pseudo_end: int,
) -> tuple[str, int, int] | None:
    """Map a pseudogenome interval to exactly one original contig, or reject it."""
    if pseudo_start <= 0 or pseudo_end <= 0 or pseudo_start > pseudo_end:
        return None
    matches = tuple(
        iv
        for iv in interval_map.get(genome, ())
        if pseudo_start >= iv.pseudo_start and pseudo_end <= iv.pseudo_end
    )
    if len(matches) != 1:
        return None
    interval = matches[0]
    offset_start = pseudo_start - interval.pseudo_start
    offset_end = pseudo_end - interval.pseudo_start
    return (
        interval.contig,
        interval.contig_start + offset_start,
        interval.contig_start + offset_end,
    )


def _contig_fields_for_pseudogenome_hit(
    interval_map: dict[str, tuple[PseudogenomeInterval, ...]],
    genome: str,
    pseudo_start: int,
    pseudo_end: int,
) -> tuple[str, int, int]:
    """Return source-contig fields; fail closed when an available map rejects the hit."""
    if not interval_map:
        return genome, pseudo_start, pseudo_end
    mapped = _map_pseudogenome_to_contig(interval_map, genome, pseudo_start, pseudo_end)
    if mapped is None:
        return "", 0, 0
    return mapped


class SubseqResolutionResult:
    def __init__(
        self,
        found: dict[tuple[str, str], str],
        novel_candidates: list[dict],
        pair_md5: dict[tuple[str, str], str],
        candidate_evidence: list[SubseqCandidateEvidence],
    ) -> None:
        self.found = found
        self.novel_candidates = novel_candidates
        self.pair_md5 = pair_md5
        self.candidate_evidence = candidate_evidence
        self.typed_candidates: tuple[CandidateCall, ...] = ()

    def __iter__(self) -> Iterator[dict[tuple[str, str], str] | list[dict]]:
        yield self.found
        yield self.novel_candidates
        yield self.pair_md5


# _candidate_call_from_subseq_evidence moved to cgmlst.engines.lexicmap (C2: LexicMap engine layer)
# Re-exported for internal/compat use; now central source of CandidateCall for multi hits.
from Bio import SeqIO

try:
    import parasail  # type: ignore
except ImportError:
    parasail = None

# â”€â”€ Windows UTF-8 fix â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
if sys.stdout.encoding and sys.stdout.encoding.upper() not in ("UTF-8", "UTF8"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("cgmlst_run")


def _ensure_portable_overlay(overlay_dir: Path | None) -> None:
    """C5 thin helper (per reviewer-general-3 cleanliness/minimalism note).

    Dedups the repeated "if overlay_dir: try: load_overlay_fasta except: pass"
    blocks. Still best-effort + swallow. Placed post-imports for cleanliness.
    """
    if overlay_dir:
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:
            pass


# â”€â”€ constants â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
SCRIPT_DIR = Path(__file__).parent.resolve()
PIPELINE_VERSION = "2026.06.29"
LEXICMAP = resolve_tool(
    ToolSearchRequest(
        name="lexicmap",
        script_dir=SCRIPT_DIR,
        explicit=None,
        tools_dir=None,
        env_var="CGMLST_LEXICMAP",
    ),
) or (SCRIPT_DIR / "lexicmap")
LEXICMAP_TIMEOUT_SECONDS: int | None = None
RC_MAP = {"A": "T", "T": "A", "G": "C", "C": "G", "N": "N"}
START_CODONS = {"ATG", "GTG", "TTG"}
STOP_CODONS = {"TAA", "TAG", "TGA"}


class LocusInfo(NamedTuple):
    starts: set[str]
    stops: set[str]
    is_full_cds: bool
    allele_lengths: set[int]
    valid_lengths: set[int]
    # QC check names that at least one cataloged allele FAILs. Novel alleles
    # with these same defects are accepted (catalog is the authority). Empty
    # when --no-novel-trust-catalog-qc or when the catalog is clean.
    # See qc_extracted() for how these names map to checks.
    catalog_relaxed_checks: frozenset[str] = frozenset()
    ref_length: int = 0


class QueryProjection(NamedTuple):
    sequence: str
    had_ref_deletion: bool
    first_query_pos: int
    last_query_pos: int


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Helpers
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def rc(seq: str) -> str:
    return "".join(RC_MAP.get(c, c) for c in reversed(seq))


def md5_seq(seq: str) -> str:
    return hashlib.md5(seq.upper().encode("ascii")).hexdigest()


# â”€â”€ Genome input file handling (assembled FASTA, plain or gzipped) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# Accept assembled-genome FASTA in any common extension, optionally gzip'd.
# FASTQ (raw reads) is intentionally NOT accepted: this pipeline types
# assembled genomes, and feeding reads here would be a silent user error.
GENOME_FASTA_EXTENSIONS = (".fna", ".fasta", ".fa", ".fsa")
_FASTQ_EXTENSIONS = (".fastq", ".fq")


def _is_fastq_name(name: str) -> bool:
    """True if a filename looks like FASTQ (.fastq/.fq, optionally .gz)."""
    low = name.lower()
    # Strip a trailing compression extension (.gz/.xz/.bz2) before the FASTQ
    # check, so compressed reads (.fastq.xz / .fastq.bz2) are still rejected
    # instead of being mistaken for genome FASTA (review #8).
    for _ext in (".gz", ".xz", ".bz2"):
        if low.endswith(_ext):
            low = low[: -len(_ext)]
            break
    return any(low.endswith(ext) for ext in _FASTQ_EXTENSIONS)


def _is_genome_fasta_name(name: str) -> bool:
    """True if a filename is an accepted assembled-genome FASTA (plain or .gz/.xz/.bz2).

    FASTQ is rejected even if its stem ends in an accepted token.
    """
    if _is_fastq_name(name):
        return False
    low = name.lower()
    for ext in (".gz", ".xz", ".bz2"):
        if low.endswith(ext):
            low = low[: -len(ext)]
            break
    return any(low.endswith(ext) for ext in GENOME_FASTA_EXTENSIONS)


def genome_stem(path: Path) -> str:
    """Genome name from a FASTA path (handling compression extensions).

    Strips a trailing compression extension then the FASTA extension.
    """
    name = path.name
    low = name.lower()
    for ext in (".gz", ".xz", ".bz2"):
        if low.endswith(ext):
            name = name[: -len(ext)]
            break
    stem = Path(name).stem
    return stem


def iter_genome_files(genomes_dir: Path, recursive: bool = False, pattern: str = "*") -> list[Path]:
    """Sorted list of accepted genome FASTA files (plain or gzipped) in a dir.

    Excludes FASTQ. Deterministic order for reproducible runs.
    """
    if not genomes_dir.is_dir():
        return []
    iterator = genomes_dir.rglob(pattern) if recursive else genomes_dir.glob(pattern)
    files = [p for p in iterator if p.is_file() and _is_genome_fasta_name(p.name)]
    return sorted(files)


def open_maybe_gzip(path: Path):
    """Open a text handle for a FASTA file, transparently decompressing .gz, .xz, or .bz2.

    Returns a text-mode file object (utf-8). Caller is responsible for closing
    (use as a context manager).
    """
    name_low = path.name.lower()
    if name_low.endswith(".gz"):
        import gzip

        return gzip.open(path, "rt", encoding="utf-8")
    if name_low.endswith(".xz"):
        import lzma

        return lzma.open(path, "rt", encoding="utf-8")
    if name_low.endswith(".bz2"):
        import bz2

        return bz2.open(path, "rt", encoding="utf-8")
    return open(path, encoding="utf-8")


def open_write(path: Path, mode: str = "w"):
    """Open a text handle for writing, compressing .gz/.xz/.bz2 transparently.

    Mirrors open_maybe_gzip on the read side so a compressed --output/--untyped
    path round-trips correctly: without this, stages would write plain text into
    a .gz file and the next open_maybe_gzip read would fail to decompress it.
    `newline=""` is set on all branches so csv.writer controls line endings
    uniformly. Supports mode "w" (truncate) and "a" (append).
    """
    low = path.name.lower()
    text_mode = mode + "t"
    if low.endswith(".gz"):
        import gzip

        return gzip.open(path, text_mode, encoding="utf-8", newline="")
    if low.endswith(".xz"):
        import lzma

        return lzma.open(path, text_mode, encoding="utf-8", newline="")
    if low.endswith(".bz2"):
        import bz2

        return bz2.open(path, text_mode, encoding="utf-8", newline="")
    return open(path, mode, encoding="utf-8", newline="")


# Allele query-ids in pass2/pass3 reference FASTAs are emitted as
# f"{locus}_a{count}". Locus names are scheme-specific (SACOL..., ridom...,
# SAOUHSC_..., etc.) and may themselves contain "_a<digits>" segments, so we
# can't hard-code a prefix. We strip exactly one trailing "_a<int>" suffix from
# the right; the remainder is the locus name. Returns None if the id isn't in
# the expected {locus}_a{n} shape (review #20 - generalize beyond S. aureus).
# Query-id separator for multi-allele reference FASTAs. Must (a) survive a
# lexicmap search/subseq round-trip unchanged and (b) never occur inside a
# cgmlst.org locus name. '|' fails (a) (FASTA seqid field separator, may be
# truncated); a bare '_a' fails (b) (locus names like SAOUHSC_a0001). The
# token '__allele__' uses only FASTA-safe characters and is not a substring of
# any locus name (which carry single underscores at most), so the locus/allele
# split is unambiguous across schemes.
ALLELE_QUERY_SEP = "__allele__"
# Legacy '_a' form is still parsed (right-most split) for backward compatibility
# with reference FASTAs produced by older runs.
_QUERY_ALLELE_RE = re.compile(r"^(.+)__allele__(\d+)$")
_QUERY_ALLELE_RE_LEGACY = re.compile(r"^(.+)_a(\d+)$")


def allele_query_id(locus: str, count: int) -> str:
    """Build the multi-allele query-id for a locus/allele-count pair.

    Single source of truth for the emitter side, paired with
    parse_allele_query on the read side.
    """
    return f"{locus}{ALLELE_QUERY_SEP}{count}"


def parse_allele_query(qid: str) -> str | None:
    """Extract locus name from a '{locus}|a{count}' query-id.

    Mirrors allele_query_id(). The '|' delimiter cannot appear in cgmlst.org
    locus names, so the split is unambiguous. Falls back to the legacy '_a'
    form (right-most split) for reference FASTAs produced by older runs.
    """
    m = _QUERY_ALLELE_RE.match(qid)
    if not m:
        m = _QUERY_ALLELE_RE_LEGACY.match(qid)
    return m.group(1) if m and m.group(1) else None


def _load_subseq_pair_stats(search_tsv: Path) -> dict[tuple[str, str], tuple[float, float]]:
    """Parse a pass2/pass3 search TSV into {(genome, locus): (pident, qcov)}.

    Delegates to LexicMap engine layer (C2: runtime search/parsing moved into engine).
    """
    return _load_subseq_pair_stats_engine(search_tsv)


def _resolve_subseq_hits(
    subseq_fasta: Path,
    target_pairs: set[tuple[str, str]],
    locus_md5s: dict[str, LmdbLookup],
    overlay_dir: Path | None,
    register_novel: bool,
    locus_infos: dict[str, LocusInfo],
    pair_stats: dict[tuple[str, str], tuple[float, float]],
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    input_sha256_by_genome: dict[str, SequenceDigest] | None = None,
    interval_map: dict[str, tuple[PseudogenomeInterval, ...]] | None = None,
    compatibility_resolve: bool = True,
) -> SubseqResolutionResult:
    """Parse an extracted_*.fasta and resolve each record to an allele id.

    Single source of truth for the FASTA-parse + md5-lookup + QC-gate + dedup
    logic that was duplicated verbatim between stage_pass2 and stage_pass3
    (review #11). `target_pairs` is the stage-specific eligibility set
    (no_hsp_pairs for pass2, low_id_pairs for pass3).

    Lookup order per record: canonical LMDB md5(fwd) -> md5(rc) -> overlay LMDB
    md5(fwd) -> md5(rc) (review #3). A resolved hit lands in `found`. An
    unresolved record is either dropped (register_novel False) or, when it
    passes the qc_extracted gate (catalog-relaxed checks per locus), collected
    as a novel candidate.

    Returns (found, novel_candidates, pair_md5):
      * found: {(genome, locus): allele_id} for resolved known/overlay hits;
      * novel_candidates: list of dicts (locus/seq/md5/genome/pident/qcov),
        deduplicated by (locus, md5) so the same sequence across genomes is
        registered once;
      * pair_md5: {(genome, locus): md5} for every pair that produced a novel
        candidate, so the caller's write-back can resolve each pair's
        registered allele_id.

    The stage-specific write-back (pass2 appends new rows vs pass3 rewrites
    low_identity rows in place) is intentionally left to the callers - this
    helper resolves sequences only and never touches results.tsv.
    """
    found: dict[tuple[str, str], str] = {}
    found_hit_counts: dict[tuple[str, str], int] = {}
    candidate_evidence: list[SubseqCandidateEvidence] = []
    novel_candidates: list[dict] = []
    # Dedup by (locus, md5): once a sequence is a novel candidate, additional
    # genomes with the same md5 are simply marked 'registered' after the first
    # registration succeeds (idempotence, review #3).
    seen_novel_keys: set[tuple[str, str]] = set()
    pair_md5: dict[tuple[str, str], str] = {}

    with open_maybe_gzip(subseq_fasta) as fa:
        header = ""
        seq_lines: list[str] = []
        for line in fa:
            line = line.strip()
            if line.startswith(">"):
                if header and seq_lines:
                    _resolve_one_subseq_record(
                        header,
                        seq_lines,
                        target_pairs,
                        locus_md5s,
                        overlay_dir,
                        register_novel,
                        locus_infos,
                        pair_stats,
                        found,
                        found_hit_counts,
                        novel_candidates,
                        seen_novel_keys,
                        pair_md5,
                        candidate_evidence,
                        input_sha256_by_genome or {},
                        interval_map or {},
                        compatibility_resolve,
                    )
                header = line[1:]
                seq_lines = []
            else:
                seq_lines.append(line)
        # Trailing record: the lexicmap subseq FASTA has no sentinel '>' after
        # the last sequence, so the loop above only flushes a record when the
        # NEXT header arrives. Without this flush the final record (and, for a
        # single-record file, the only record) would be silently dropped.
        if header and seq_lines:
            _resolve_one_subseq_record(
                header,
                seq_lines,
                target_pairs,
                locus_md5s,
                overlay_dir,
                register_novel,
                locus_infos,
                pair_stats,
                found,
                found_hit_counts,
                novel_candidates,
                seen_novel_keys,
                pair_md5,
                candidate_evidence,
                input_sha256_by_genome or {},
                interval_map or {},
                compatibility_resolve,
            )

    schema = schema or SchemaIdentity(
        schema_fingerprint=SequenceDigest("unknown"), schema_code="unknown"
    )
    batch = batch or BatchIdentity(run_id=RunId(""), batch_id=BatchId(""), ordinal=0)
    result = SubseqResolutionResult(found, novel_candidates, pair_md5, candidate_evidence)
    result.typed_candidates = tuple(
        _candidate_call_from_subseq_evidence(ev, schema=schema, batch=batch)
        for ev in candidate_evidence
    )
    return result


def _resolve_one_subseq_record(
    header: str,
    seq_lines: list[str],
    target_pairs: set[tuple[str, str]],
    locus_md5s: dict[str, LmdbLookup],
    overlay_dir: Path | None,
    register_novel: bool,
    locus_infos: dict[str, LocusInfo],
    pair_stats: dict[tuple[str, str], tuple[float, float]],
    found: dict[tuple[str, str], str],
    found_hit_counts: dict[tuple[str, str], int],
    novel_candidates: list[dict],
    seen_novel_keys: set[tuple[str, str]],
    pair_md5: dict[tuple[str, str], str],
    candidate_evidence: list[SubseqCandidateEvidence],
    input_sha256_by_genome: dict[str, SequenceDigest],
    interval_map: dict[str, tuple[PseudogenomeInterval, ...]],
    compatibility_resolve: bool,
) -> None:
    """Resolve one subseq FASTA record, mutating the caller's accumulators.

    Header shape (lexicmap utils subseq, `-a`):
        {genome}:{sstart}-{send} query={locus}__allele__{n} ...
    The genome id is everything before the last ":N-M" coordinate suffix.
    Records whose (genome, locus) is not in `target_pairs`, or whose locus has
    no open LMDB env, are skipped - mirroring the inline guard in both stages.

    This is split out of _resolve_subseq_hits so the loop body and the
    trailing-record flush share one implementation (no second copy to drift).
    """
    # C5: use shared helper (cleanliness per reviewer-general-3).
    # C2 (first binding slice): the pure lossless producer path
    # (compatibility_resolve=False) must not invoke any canonical/overlay/global
    # resolution machinery - overlay materialization only matters for the
    # compatibility lookup path below. Deferred to the C4 resolver otherwise.
    if compatibility_resolve:
        _ensure_portable_overlay(overlay_dir)
    hparts = header.split()
    raw_subject = hparts[0]
    subject_parts = raw_subject.rsplit(":", 1)
    if len(subject_parts) != 2 or "-" not in subject_parts[1]:
        return
    genome = subject_parts[0]
    try:
        raw_start, raw_end = subject_parts[1].split("-", 1)
        subject_start = int(raw_start)
        subject_end = int(raw_end)
    except ValueError:
        return
    strand = "+" if subject_start <= subject_end else "-"
    interval_start = min(subject_start, subject_end)
    interval_end = max(subject_start, subject_end)
    contig_name, contig_start, contig_end = _contig_fields_for_pseudogenome_hit(
        interval_map,
        genome,
        interval_start,
        interval_end,
    )
    query_id = ""
    for p in hparts[1:]:
        if p.startswith("query="):
            query_id = p.split("=", 1)[1]
            break
    locus = parse_allele_query(query_id)
    if not locus or (genome, locus) not in target_pairs:
        return
    seq = "".join(seq_lines).upper()
    info = locus_infos.get(locus)
    if info is None:
        return
    ref_len = info.ref_length or len(seq)
    qc = qc_extracted(
        seq,
        ref_len,
        1,
        ref_len,
        info.starts,
        info.stops,
        info.is_full_cds,
        valid_lengths=info.valid_lengths,
        relaxed_checks=info.catalog_relaxed_checks,
    )
    md5_val = hashlib.md5(seq.encode()).hexdigest()
    md5_rc = hashlib.md5(rc(seq).encode()).hexdigest()
    # C2: pure producer path emits ALL reconstructed candidates regardless of
    # QC outcome. QC data is attached so the C4 resolver can decide acceptance;
    # the producer never drops evidence. QC-failing candidates get REJECTED
    # acceptance with FailureReason.QC_FAILED via candidate_call_from_subseq_evidence.
    if not compatibility_resolve:
        # Contig boundary rejection still applies (structural invalidity, not QC).
        if interval_map and not contig_name:
            candidate_evidence.append(
                _subseq_candidate_evidence(
                    genome=genome,
                    locus=locus,
                    allele_id="",
                    query_id=query_id,
                    raw_subject=raw_subject,
                    interval_start=interval_start,
                    interval_end=interval_end,
                    contig=contig_name,
                    contig_start=contig_start,
                    contig_end=contig_end,
                    strand=strand,
                    seq=seq,
                    md5_val=md5_val,
                    qc=qc,
                    decision_reason="rejected_contig_boundary",
                    input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
                )
            )
            return
        candidate_evidence.append(
            _subseq_candidate_evidence(
                genome=genome,
                locus=locus,
                allele_id="",
                query_id=query_id,
                raw_subject=raw_subject,
                interval_start=interval_start,
                interval_end=interval_end,
                contig=contig_name,
                contig_start=contig_start,
                contig_end=contig_end,
                strand=strand,
                seq=seq,
                md5_val=md5_val,
                qc=qc,
                decision_reason="candidate_reconstructed",
                input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
            )
        )
        return
    # Legacy compatibility path: QC gate filters before resolution.
    if qc["qc_overall"] != "PASS":
        return
    if interval_map and not contig_name:
        candidate_evidence.append(
            _subseq_candidate_evidence(
                genome=genome,
                locus=locus,
                allele_id="",
                query_id=query_id,
                raw_subject=raw_subject,
                interval_start=interval_start,
                interval_end=interval_end,
                contig=contig_name,
                contig_start=contig_start,
                contig_end=contig_end,
                strand=strand,
                seq=seq,
                md5_val=md5_val,
                qc=qc,
                decision_reason="rejected_contig_boundary",
                input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
            )
        )
        return
    lmdb_lookup = locus_md5s.get(locus)
    aid = ""
    if lmdb_lookup is not None:
        aid = lmdb_lookup.get(md5_val) or lmdb_lookup.get(md5_rc)
    # Overlay fallback (review #3)
    if not aid and overlay_dir is not None:
        aid = overlay_lookup(overlay_dir, locus, md5_val) or overlay_lookup(
            overlay_dir, locus, md5_rc
        )
    # C5: after overlay, try portable get (SHA + both-orients via seq) and prefer if resolves (start using for registered novels)
    try:
        sha = hashlib.sha256(seq.encode("ascii")).hexdigest()
        paid = get_global_allele_id(locus, sha, seq)
        if paid:
            aid = paid
    except Exception:
        pass
    if aid:
        pair = (genome, locus)
        candidate_evidence.append(
            _subseq_candidate_evidence(
                genome=genome,
                locus=locus,
                allele_id=aid,
                query_id=query_id,
                raw_subject=raw_subject,
                interval_start=interval_start,
                interval_end=interval_end,
                contig=contig_name,
                contig_start=contig_start,
                contig_end=contig_end,
                strand=strand,
                seq=seq,
                md5_val=md5_val,
                qc=qc,
                decision_reason="exact_known",
                input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
            )
        )
        found_hit_counts[pair] = found_hit_counts.get(pair, 0) + 1
        if found_hit_counts[pair] == 1:
            found[pair] = aid
        else:
            found.pop(pair, None)
            pair_md5.pop(pair, None)
        return
    if not register_novel:
        candidate_evidence.append(
            _subseq_candidate_evidence(
                genome=genome,
                locus=locus,
                allele_id="",
                query_id=query_id,
                raw_subject=raw_subject,
                interval_start=interval_start,
                interval_end=interval_end,
                contig=contig_name,
                contig_start=contig_start,
                contig_end=contig_end,
                strand=strand,
                seq=seq,
                md5_val=md5_val,
                qc=qc,
                decision_reason="unresolved",
                input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
            )
        )
        return
    # Novel candidate: register after the parse.
    # Dedup by (locus, md5) - the same sequence seen in multiple genomes is
    # registered once.
    nkey = (locus, md5_val)
    if nkey not in seen_novel_keys:
        seen_novel_keys.add(nkey)
        pident, qcov = pair_stats.get((genome, locus), (0.0, 0.0))
        novel_candidates.append(
            {
                "locus": locus,
                "seq": seq,
                "md5": md5_val,
                "genome": genome,
                "pident": pident,
                "qcov": qcov,
            }
        )
    # Every pair with this seq gets the md5 so write-back can resolve its id.
    pair = (genome, locus)
    candidate_evidence.append(
        _subseq_candidate_evidence(
            genome=genome,
            locus=locus,
            allele_id="",
            query_id=query_id,
            raw_subject=raw_subject,
            interval_start=interval_start,
            interval_end=interval_end,
            contig=contig_name,
            contig_start=contig_start,
            contig_end=contig_end,
            strand=strand,
            seq=seq,
            md5_val=md5_val,
            qc=qc,
            decision_reason="novel_candidate",
            input_sha256=input_sha256_by_genome.get(genome, SequenceDigest("")),
        )
    )
    found_hit_counts[pair] = found_hit_counts.get(pair, 0) + 1
    if found_hit_counts[pair] == 1:
        pair_md5[pair] = md5_val
    else:
        found.pop(pair, None)
        pair_md5.pop(pair, None)


def _subseq_candidate_evidence(
    *,
    genome: str,
    locus: str,
    allele_id: str,
    query_id: str,
    raw_subject: str,
    interval_start: int,
    interval_end: int,
    contig: str,
    contig_start: int,
    contig_end: int,
    strand: str,
    seq: str,
    md5_val: str,
    qc: dict,
    decision_reason: str,
    input_sha256: SequenceDigest = SequenceDigest(""),
) -> SubseqCandidateEvidence:
    evidence: SubseqCandidateEvidence = {
        "genome": genome,
        "locus": locus,
        "allele_id": allele_id,
        "query_id": query_id,
        "raw_subject": raw_subject,
        "pseudogenome_start": str(interval_start),
        "pseudogenome_end": str(interval_end),
        "contig": contig,
        "contig_start": str(contig_start),
        "contig_end": str(contig_end),
        "strand": strand,
        "alignment_cigar": f"{len(seq)}M",
        "alignment_score": str(len(seq)),
        "sequence_md5": md5_val,
        "sequence_sha256": hashlib.sha256(seq.encode("ascii")).hexdigest(),
        "qc_overall": qc["qc_overall"],
        "qc_query_covered": qc["qc_query_covered"],
        "qc_len_ok": qc["qc_len_ok"],
        "qc_no_ambig": qc["qc_no_ambig"],
        "qc_in_frame": qc["qc_in_frame"],
        "qc_start_codon": qc["qc_start_codon"],
        "qc_stop_codon": qc["qc_stop_codon"],
        "qc_no_internal_stop": qc["qc_no_internal_stop"],
        "decision_reason": decision_reason,
    }
    if input_sha256:
        evidence["input_sha256"] = str(input_sha256)
    return evidence


def _single_subseq_evidence_by_pair(
    evidence: list[SubseqCandidateEvidence],
) -> dict[tuple[str, str], SubseqCandidateEvidence]:
    """DEPRECATED for C2: pair-dict retained only for thin v1-compat row emission.

    Does not overwrite multiple hits (explicit count after loop); multiples get
    no legacy row entry (left to resolver for PARALOG from full candidate list).
    All hits always reach combine/ledger via ev list. Use candidate ledger as truth.
    """
    import warnings

    warnings.warn(
        "_single_subseq_evidence_by_pair is deprecated (C2); emission should use full candidate list",
        DeprecationWarning,
        stacklevel=2,
    )
    counts: dict[tuple[str, str], int] = {}
    by_pair: dict[tuple[str, str], SubseqCandidateEvidence] = {}
    for hit in evidence:
        pair = (hit["genome"], hit["locus"])
        counts[pair] = counts.get(pair, 0) + 1
        if counts[pair] == 1:
            by_pair[pair] = hit
    # post-filter: do not emit legacy row for pairs with >1 hit (no overwrite during)
    for pair, cnt in counts.items():
        if cnt > 1:
            by_pair.pop(pair, None)
    return by_pair


def _apply_subseq_evidence_to_result_row(
    row: dict,
    evidence: SubseqCandidateEvidence,
) -> None:
    row["length"] = evidence["alignment_score"]
    row["strand"] = evidence["strand"]
    row["genome_start"] = evidence["pseudogenome_start"]
    row["genome_end"] = evidence["pseudogenome_end"]
    row["md5"] = evidence["sequence_md5"]
    row["qc_overall"] = evidence["qc_overall"]
    row["qc_query_covered"] = evidence["qc_query_covered"]
    row["qc_len_ok"] = evidence["qc_len_ok"]
    row["qc_no_ambig"] = evidence["qc_no_ambig"]
    row["qc_in_frame"] = evidence["qc_in_frame"]
    row["qc_start_codon"] = evidence["qc_start_codon"]
    row["qc_stop_codon"] = evidence["qc_stop_codon"]
    row["qc_no_internal_stop"] = evidence["qc_no_internal_stop"]


def fmt_bp(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return str(n)


def run_lexicmap(cmd_args: list[str], desc: str, log: bool = True) -> None:
    """Run lexicmap.exe with args; exit on failure."""
    full_cmd = [str(LEXICMAP)] + cmd_args
    if log:
        logger.info(">>> lexicmap %s", " ".join(cmd_args[:4]))
    t0 = time.time()
    try:
        proc = subprocess.run(
            full_cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=LEXICMAP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        logger.error("lexicmap '%s' timed out after %ss", desc, exc.timeout)
        raise CgmlstError(f"TimeoutExpired: {desc}")
    except OSError as exc:
        logger.error(
            "Cannot run lexicmap for %s: %s. Use --lexicmap-bin, --tools-dir, or CGMLST_LEXICMAP.",
            desc,
            exc,
        )
        raise CgmlstError(f"Lexicmap executable error: {desc}") from exc
    dt = time.time() - t0
    if proc.stdout:
        for line in proc.stdout.splitlines():
            if "error" in line.lower():
                logger.warning("  %s", line.strip())
    if proc.returncode != 0:
        logger.error("lexicmap %s failed (exit %d): %s", desc, proc.returncode, proc.stderr[:500])
        raise CgmlstError(f"Lexicmap {desc} failed")
    if log:
        logger.info("  done in %.1fs", dt)


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 1 - merge
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def stage_merge(
    genome_files: list[Path],
    merged_dir: Path,
    min_contig: int = 200,
    spacer: str = "N" * 10,
    force: bool = False,
) -> None:
    logger.info("=== Stage 1: merge genomes ===")
    merged_dir.mkdir(parents=True, exist_ok=True)

    files = genome_files
    if not files:
        logger.error("No genome FASTA files provided to stage_merge")
        raise CgmlstError("Fatal error (see log above)")
    logger.info("Found %d genomes", len(files))

    ok = 0
    interval_rows: list[PseudogenomeInterval] = []
    for fpath in files:
        with open_maybe_gzip(fpath) as _fh:
            records = list(SeqIO.parse(_fh, "fasta"))
        if not records:
            logger.warning("Empty: %s", fpath.name)
            continue

        kept = [r for r in records if len(r.seq) >= min_contig]
        if not kept:
            logger.warning("All contigs < %dbp: %s", min_contig, fpath.name)
            continue

        merged_names: list[str] = []
        seq_parts: list[str] = []
        genome_name = genome_stem(fpath)
        pseudo_pos = 1
        file_intervals: list[PseudogenomeInterval] = []
        for index, r in enumerate(kept):
            if index > 0:
                seq_parts.append(spacer)
                pseudo_pos += len(spacer)
            seq = str(r.seq)
            seq_parts.append(seq)
            merged_names.append(r.id)
            pseudo_start = pseudo_pos
            pseudo_end = pseudo_start + len(seq) - 1
            file_intervals.append(
                PseudogenomeInterval(
                    genome=genome_name,
                    contig=str(r.id),
                    pseudo_start=pseudo_start,
                    pseudo_end=pseudo_end,
                    contig_start=1,
                    contig_end=len(seq),
                )
            )
            pseudo_pos = pseudo_end + 1

        desc = f"[merged: {'+'.join(merged_names)}]"
        filtered = len(records) - len(kept)
        if filtered:
            desc += f" [filtered {filtered} contigs <{min_contig}bp]"

        out_path = merged_dir / f"{genome_name}.fna"
        if out_path.exists() and not force:
            logger.warning("Exists (use --force): %s", out_path)
            continue
        interval_rows.extend(file_intervals)
        # Stream the merged sequence to disk in O(n): join once (vs O(nÂ²)
        # Seq += realloc per contig) and write 80-col lines directly instead
        # of building a list of ~len/80 strings in RAM.
        seq_str = "".join(seq_parts)
        with open(out_path, "w", encoding="ascii") as f:
            f.write(f">{genome_name} {desc}\n")
            for i in range(0, len(seq_str), 80):
                f.write(seq_str[i : i + 80])
                f.write("\n")

        logger.info(
            "  %s: %d->%d contigs, %s->%s bp%s",
            genome_name,
            len(records),
            len(kept),
            fmt_bp(sum(len(r.seq) for r in records)),
            fmt_bp(len(seq_str)),
            f", filtered={filtered}" if filtered else "",
        )
        ok += 1
    if interval_rows:
        _write_contig_interval_map(merged_dir, interval_rows)
    logger.info("  Merged: %d/%d", ok, len(files))


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 2 - index
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•

# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 2b - pass2 search (multi-allele, sensitive params, for untyped only)
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def _locus_fasta_path(alleles_dir: Path, locus: str) -> Path | None:
    fasta_path = alleles_dir / f"{locus}.fasta"
    if fasta_path.exists():
        return fasta_path
    fallback_path = alleles_dir / f"{locus}_cds.fasta"
    return fallback_path if fallback_path.exists() else None


def _iter_locus_alleles(fasta_path: Path) -> Iterator[tuple[int, str]]:
    with open(fasta_path, encoding="utf-8") as handle:
        for index, record in enumerate(SeqIO.parse(handle, "fasta"), start=1):
            yield index, str(record.seq).upper()


def _pick_hashed_representatives(
    records: list[tuple[int, str]],
    limit: int,
) -> list[tuple[int, str]]:
    if limit <= 0:
        return []
    if len(records) <= limit:
        return sorted(records, key=lambda item: item[0])
    ordered = sorted(records, key=lambda item: (md5_seq(item[1]), item[0]))
    if limit == 1:
        return [ordered[0]]
    last_index = len(ordered) - 1
    indexes = {round(step * last_index / (limit - 1)) for step in range(limit)}
    return [ordered[index] for index in sorted(indexes)]


def _representative_locus_alleles(
    fasta_path: Path,
    options: MultiAlleleReferenceOptions,
) -> list[tuple[int, str]]:
    records = list(_iter_locus_alleles(fasta_path))
    if not records or options.max_alleles_per_locus <= 0:
        return []
    ref_index, ref_seq = records[0]
    ref_len = len(ref_seq)
    selected: dict[int, tuple[int, str]] = {ref_index: (ref_index, ref_seq)}
    selected_by_length: dict[int, int] = {ref_len: 1}
    by_length: dict[int, list[tuple[int, str]]] = {}
    for index, seq in records:
        if abs(len(seq) - ref_len) <= 9:
            by_length.setdefault(len(seq), []).append((index, seq))

    per_length = max(1, options.reps_per_length)
    for length in sorted(by_length):
        slots = per_length - selected_by_length.get(length, 0)
        if slots <= 0:
            continue
        candidates = [record for record in by_length[length] if record[0] not in selected]
        for index, seq in _pick_hashed_representatives(candidates, slots):
            selected[index] = (index, seq)
            selected_by_length[length] = selected_by_length.get(length, 0) + 1

    ref_record = [selected[ref_index]]
    rest = sorted(
        (record for index, record in selected.items() if index != ref_index),
        key=lambda item: (len(item[1]), md5_seq(item[1]), item[0]),
    )
    return (ref_record + rest)[: options.max_alleles_per_locus]


def build_multi_allele_reference(
    out_fa, alleles_dir: Path, loci: list[str], options: MultiAlleleReferenceOptions
) -> int:
    """Write a multi-allele reference FASTA for `loci` (review #12: shared by
    pass2 and pass3).

    For each locus the canonical `{locus}.fasta` is preferred, falling back to
    `{locus}_cds.fasta`. The options choose either all alleles up to the cap or
    representatives grouped by allele length. Records are emitted as
    `>{locus}__allele__{n}` where n is the original allele index.
    """
    seq_count = 0
    for locus in loci:
        fasta_path = _locus_fasta_path(alleles_dir, locus)
        if fasta_path is None:
            continue
        if options.mode == "all":
            records = []
            for index, seq in _iter_locus_alleles(fasta_path):
                if index > options.max_alleles_per_locus:
                    break
                records.append((index, seq))
        else:
            records = _representative_locus_alleles(fasta_path, options)
        for index, seq in records:
            out_fa.write(f">{allele_query_id(locus, index)}\n{seq}\n")
            seq_count += 1
    return seq_count


def _planned_multi_allele_reference_rounds(
    alleles_dir: Path,
    loci: list[str],
    ref_mode: MultiAlleleReferenceMode,
    options: MultiAlleleReferenceOptions,
) -> tuple[EngineMultiAlleleReferenceRound, ...]:
    """Compatibility adapter for callers that inspect engine search planning."""
    return plan_multi_allele_rounds(
        alleles_dir,
        tuple(loci),
        EngineMultiAlleleReferenceOptions(
            mode=ref_mode,
            reps_per_length=options.reps_per_length,
            exhaustive_chunk_size=max(1, options.max_alleles_per_locus),
        ),
    )


def stage_pass2(
    untyped: Path,
    index_dir: Path,
    alleles_dir: Path,
    output: Path,
    overlay_dir: Path | None = None,
    novel_registry: Path | None = None,
    register_novel: bool = False,
    novel_lmdb: bool = True,
    novel_trust_catalog_qc: bool = True,
    novel_warn_identity: float = 70.0,
    reference_options: MultiAlleleReferenceOptions | None = None,
    merged_dir: Path | None = None,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    input_sha256_by_genome: dict[str, SequenceDigest] | None = None,
) -> int:
    """Run multi-allele Pass2 search for loci with NO HSP in Pass1.
    Only runs on pairs truly missing from results.tsv (not QC-fails).
    Lookup order: canonical LMDB -> overlay LMDB (review #3).

    When `register_novel` is True, pairs whose extracted sequence is not in the
    canonical nor overlay LMDB are registered as novel alleles instead of being
    silently discarded (review #19, symmetric with stage_pass3 / stage_type).

    `novel_trust_catalog_qc` and `novel_warn_identity` mirror stage_type /
    qc_rescue: novel candidates must pass `qc_extracted` (with catalog-relaxed
    checks when enabled) before registration - symmetric with stage_type. The
    divergence warning threshold is forwarded to register_novel_allele.

    Returns number of newly typed pairs (known + registered).
    """
    logger.info("=== Stage 5: pass2 - multi-allele search ===")
    if reference_options is None:
        ref_options = MultiAlleleReferenceOptions(
            mode="representatives-then-full",
            max_alleles_per_locus=200,
        )
    else:
        ref_options = reference_options

    if schema is None:
        schema = SchemaIdentity(schema_fingerprint=SequenceDigest("c2-compat"), schema_code="c2")
    if batch is None:
        batch = BatchIdentity(run_id=RunId("c2-compat"), batch_id=BatchId("batch_0"), ordinal=0)

    # C2/Todo10: pass2 is a pure candidate producer. It performs no canonical,
    # overlay, or global allele resolution, so the legacy overlay materialization
    # (load_overlay_fasta) is intentionally NOT run here - overlay/global lookup
    # is deferred to the C4 resolver / C5 store after centralized resolution.

    # Load all pairs present in results.tsv
    found_pairs: set[tuple[str, str]] = set()
    if output.is_file():
        with open_maybe_gzip(output) as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                found_pairs.add((row["genome"], row["locus"]))
    logger.info("  Pairs in results: %d", len(found_pairs))

    # Load untyped pairs
    all_untyped: set[tuple[str, str]] = set()
    with open_maybe_gzip(untyped) as f:
        next(f, None)  # skip header; safe if file is empty/header-only
        for line in f:
            line = line.strip()
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                all_untyped.add((parts[0], parts[1]))
    logger.info("  Untyped pairs: %d", len(all_untyped))

    # Only keep pairs with NO hit at all (excluding QC-fails)
    no_hsp_pairs = {(g, l) for g, l in all_untyped if (g, l) not in found_pairs}
    if not no_hsp_pairs:
        logger.info("  All untyped have HSPs (QC-fail only) - skipping pass2")
        return 0
    logger.info("  True no-HSP pairs: %d", len(no_hsp_pairs))

    # Unique loci for Pass2
    pass2_loci = sorted(set(l for _, l in no_hsp_pairs))
    logger.info("  Unique loci: %d", len(pass2_loci))

    # LMDB match for newly found pairs - mmap-backed point-lookup (review #5),
    # no full cursor scan into a dict.
    locus_md5s: dict[str, LmdbLookup] = {}
    for locus in pass2_loci:
        lmdb_dir = alleles_dir / f"{locus}.lmdb"
        if lmdb_dir.is_dir():
            try:
                locus_md5s[locus] = LmdbLookup(lmdb_dir)
            except Exception:
                pass

    # Locus info for QC of novel candidates (symmetric with stage_type review #19):
    # only register novel alleles that pass qc_extracted, with catalog-relaxed
    # checks when enabled. Loaded once per locus, reused across all pairs.
    # Loaded UNCONDITIONALLY: pass2_loci_full below needs is_full_cds for every
    # pass2 locus (to emit correct PASS/SKIP:fragment codon QC) even when
    # register_novel is False - otherwise it would KeyError on locus_infos[loc].
    locus_infos: dict[str, LocusInfo] = {}
    for locus in pass2_loci:
        locus_infos[locus] = load_locus_info(
            alleles_dir, locus, novel_trust_catalog_qc=novel_trust_catalog_qc
        )

    def _run_pass2_reference(
        pairs: set[tuple[str, str]],
        label: str,
        ref_mode: MultiAlleleReferenceMode,
        schema: SchemaIdentity | None = None,
        batch: BatchIdentity | None = None,
    ) -> tuple[tuple[CandidateCall, ...], ...]:
        """Produce one immutable candidate collection per multi-allele search round.

        Do not aggregate by ``(genome, locus)`` here: one pair can have several
        physical hits from representative and exhaustive reference rounds.  The
        caller combines these collections only by content-addressed candidate ID
        immediately before writing the immutable ledger.
        """
        round_loci = sorted({l for _, l in pairs})
        if not round_loci:
            return ()
        candidate_rounds: list[tuple[CandidateCall, ...]] = []
        search_result = run_multi_allele_search(
            LexicMapMultiSearchRequest(
                stage="pass2",
                index_dir=index_dir,
                alleles_dir=alleles_dir,
                output_dir=output.parent,
                loci=tuple(round_loci),
                reference_options=EngineMultiAlleleReferenceOptions(
                    mode=ref_mode,
                    reps_per_length=ref_options.reps_per_length,
                    exhaustive_chunk_size=max(1, ref_options.max_alleles_per_locus),
                ),
                thresholds=LexicMapMultiSearchThresholds(min_qcov=70, min_identity=70),
                label_prefix=label,
            ),
            run_lexicmap,
        )
        for round_result in search_result.rounds:
            resolution = _resolve_subseq_hits(
                round_result.subseq_fasta,
                pairs,
                locus_md5s,
                overlay_dir,
                register_novel,
                locus_infos,
                round_result.pair_stats,
                schema=schema,
                batch=batch,
                input_sha256_by_genome=input_sha256_by_genome or {},
                interval_map=_load_contig_interval_map(merged_dir),
                compatibility_resolve=False,
            )
            # C2: append the complete round collection before any pair-level
            # operation.  This preserves every distinct call for the ledger.
            candidate_rounds.append(tuple(resolution.typed_candidates))
        return tuple(candidate_rounds)

    # Resolve extracted subseq records -> known allele ids / novel candidates.
    # Shared with stage_pass3 (review #11). Wrapped in try/finally so a crash
    # in resolve/register/write still frees the open canonical LMDB mmap handles
    # (review #1, mirrors stage_pass3 line ~1066).
    try:
        first_mode: MultiAlleleReferenceMode = ref_options.mode
        first_label = "" if first_mode == "all" else "representatives"
        pass2_candidate_rounds = _run_pass2_reference(
            no_hsp_pairs, first_label, first_mode, schema=schema, batch=batch
        )

        # C2/Todo10: pass2 is now a pure candidate producer. Do not register
        # novel alleles or assign allele IDs in this stage; C5/C6 will perform
        # registration after centralized resolution/state commits.
        pass2_candidate_calls = combine_multi_allele_candidate_rounds(pass2_candidate_rounds)
        if pass2_candidate_calls:
            ledger = write_multi_allele_candidate_ledger(
                pass2_candidate_calls,
                MultiAlleleCandidateLedgerTarget(
                    directory=output.parent,
                    stem="pass2_candidates",
                ),
            )
            logger.info(
                "  Pass2 candidate ledger: %s (%d candidates)",
                ledger.path.name,
                ledger.candidate_count,
            )

        logger.info("  C2 candidate emission complete; legacy pass2 write-back deferred")
        return 0

    finally:
        # Close open canonical LMDB envs (review #1/#5: free mmap handles
        # even when resolve/register/write raised).
        for lk in locus_md5s.values():
            if lk is not None:
                lk.close()


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 6a - pass3 (multi-allele rescue for low_identity loci)
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def stage_pass3(
    results: Path,
    index_dir: Path,
    alleles_dir: Path,
    output: Path,
    untyped: Path,
    merged_dir: Path,
    search_out: Path,
    max_alleles_per_locus: int = 500,
    overlay_dir: Path | None = None,
    novel_registry: Path | None = None,
    register_novel: bool = False,
    novel_lmdb: bool = True,
    novel_trust_catalog_qc: bool = True,
    novel_warn_identity: float = 70.0,
    pass3_mode: str = "auto",
    pass3_fast_threshold: int = 50,
    reference_options: MultiAlleleReferenceOptions | None = None,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    input_sha256_by_genome: dict[str, SequenceDigest] | None = None,
) -> int:
    """Adaptive Multi-allele rescue for low_identity pairs."""
    logger.info("=== Stage 6: pass3 - multi-allele low_identity rescue ===")
    if reference_options is None:
        ref_options = MultiAlleleReferenceOptions(
            mode="representatives-then-full",
            max_alleles_per_locus=max_alleles_per_locus,
        )
    else:
        ref_options = reference_options

    if schema is None:
        schema = SchemaIdentity(schema_fingerprint=SequenceDigest("c2-compat"), schema_code="c2")
    if batch is None:
        batch = BatchIdentity(run_id=RunId("c2-compat"), batch_id=BatchId("batch_0"), ordinal=0)

    # C2/Todo10: pass3 is a pure candidate producer. Fast (parasail) and full
    # (LexicMap) paths only reconstruct + QC candidates; they perform no overlay,
    # canonical, or global allele resolution, so the legacy overlay
    # materialization (load_overlay_fasta) is intentionally NOT run here.
    # Overlay/global lookup is deferred to the C4 resolver / C5 store.

    low_id_loci = set()
    low_id_pairs = set()
    with open_maybe_gzip(results) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row["status"] == "low_identity":
                low_id_loci.add(row["locus"])
                low_id_pairs.add((row["genome"], row["locus"]))

    if not low_id_pairs or pass3_mode == "off":
        if pass3_mode == "off":
            logger.info("  Skipping pass3 (mode=off)")
        else:
            logger.info("  No low_identity pairs - skipping")
        return 0

    logger.info("  Mode: %s, Low_identity pairs: %d", pass3_mode, len(low_id_pairs))

    run_fast = pass3_mode == "fast" or (
        pass3_mode == "auto" and len(low_id_pairs) < pass3_fast_threshold
    )
    run_full = pass3_mode == "full" or (
        pass3_mode == "auto" and len(low_id_pairs) >= pass3_fast_threshold
    )

    pass3_interval_map = _load_contig_interval_map(merged_dir)
    fast_evidence_list: list[SubseqCandidateEvidence] = []
    pass3_candidate_rounds: list[tuple[CandidateCall, ...]] = []

    # Fast path layer
    if run_fast:
        logger.info("  Running fast-path (md5+parasail)...")
        hits_by_pair = {}
        with open_maybe_gzip(search_out) as f:
            for row in csv.DictReader(f, delimiter="\t"):
                gid = row.get("sgenome", "")
                # query may be a clean locus name (pass1 ref) or a multi-allele
                # id (locus__allele__N); parse to extract the locus.
                loc = parse_allele_query(row.get("query", "")) or row.get("query", "")
                if (gid, loc) in low_id_pairs:
                    hits_by_pair.setdefault((gid, loc), []).append(row)

        locus_infos = {}
        for locus in low_id_loci:
            locus_infos[locus] = load_locus_info(
                alleles_dir, locus, novel_trust_catalog_qc=novel_trust_catalog_qc
            )

        from Bio import SeqIO

        for gid in {p[0] for p in low_id_pairs}:
            # Support both gz and raw fna via open_maybe_gzip (avoids a bare
            # gzip reference that is not imported at module scope).
            gseq = ""
            for ext in (".fna.gz", ".fna"):
                gpath = merged_dir / f"{gid}{ext}"
                if gpath.is_file():
                    with open_maybe_gzip(gpath) as fh:
                        for rec in SeqIO.parse(fh, "fasta"):
                            gseq = str(rec.seq).upper()
                            break
                    break

            if not gseq:
                continue

            pairs_for_genome = [p for p in low_id_pairs if p[0] == gid]
            for pair in pairs_for_genome:
                loc = pair[1]
                hits = hits_by_pair.get(pair, [])
                if not hits:
                    continue
                info = locus_infos.get(loc)
                if not info:
                    continue

                lmdb_dir = alleles_dir / f"{loc}.lmdb"
                lmdb_lk = None
                if lmdb_dir.is_dir():
                    try:
                        lmdb_lk = LmdbLookup(lmdb_dir)
                    except Exception:
                        pass

                for row in hits:
                    try:
                        pident = float(row["pident"])
                        qcov = float(row["qcovHSP"])
                        sstr = row.get("sstr", "")
                        sstart = int(row["sstart"])
                        send = int(row["send"])
                        qlen = int(row["qlen"])
                        qstart = int(row["qstart"])
                        qend = int(row["qend"])
                    except (KeyError, ValueError, TypeError):
                        continue

                    raw_seq = gseq[sstart - 1 : send]
                    if sstr == "-":
                        raw_seq = rc(raw_seq)

                    rescue_result = None
                    if parasail:
                        rescue_result = _try_inline_rescue(
                            raw_seq,
                            _load_edge_reference_allele(alleles_dir, loc, qlen),
                            info,
                            lmdb_lk,
                            overlay_dir,
                        )

                    if rescue_result:
                        rebuilt, md5_f, qc_dict = rescue_result
                        # C2: fast rescue is evidence production only. Exact lookup,
                        # allele assignment, and novel registration belong downstream.
                        fstart = min(sstart, send)
                        fend = max(sstart, send)
                        fcontig, fcstart, fcend = _contig_fields_for_pseudogenome_hit(
                            pass3_interval_map, gid, fstart, fend
                        )
                        fstrand = sstr or ("+" if sstart <= send else "-")
                        fsha = hashlib.sha256(rebuilt.encode("ascii")).hexdigest()
                        fast_evidence_list.append(
                            {
                                "genome": gid,
                                "locus": loc,
                                "allele_id": "",
                                "query_id": row.get("query", ""),
                                "raw_subject": f"{gid}:{fstart}-{fend}",
                                "pseudogenome_start": str(fstart),
                                "pseudogenome_end": str(fend),
                                "contig": fcontig,
                                "contig_start": str(fcstart),
                                "contig_end": str(fcend),
                                "strand": fstrand,
                                "alignment_cigar": f"{len(rebuilt)}M",
                                "alignment_score": str(len(rebuilt)),
                                "sequence_md5": md5_f,
                                "sequence_sha256": fsha,
                                "input_sha256": str(
                                    (input_sha256_by_genome or {}).get(gid, SequenceDigest(""))
                                ),
                                "qc_overall": qc_dict.get("qc_overall", "FAIL"),
                                "qc_query_covered": qc_dict.get("qc_query_covered", "FAIL"),
                                "qc_len_ok": qc_dict.get("qc_len_ok", "FAIL"),
                                "qc_no_ambig": qc_dict.get("qc_no_ambig", "FAIL"),
                                "qc_in_frame": qc_dict.get("qc_in_frame", "FAIL"),
                                "qc_start_codon": qc_dict.get("qc_start_codon", "FAIL"),
                                "qc_stop_codon": qc_dict.get("qc_stop_codon", "FAIL"),
                                "qc_no_internal_stop": qc_dict.get("qc_no_internal_stop", "FAIL"),
                                "decision_reason": "candidate_reconstructed",
                            }
                        )

                if lmdb_lk:
                    lmdb_lk.close()

    # Finder evidence never resolves a pair; full search remains eligible for all pairs.
    unrescued_pairs = set(low_id_pairs)

    if run_fast and not run_full and unrescued_pairs:
        run_full = pass3_mode == "auto"

    found_full = {}
    pair_md5_full = {}
    novel_candidates_full = []

    if run_full and unrescued_pairs:
        logger.info("  Running full-path (LexicMap)...")
        unrescued_loci = {p[1] for p in unrescued_pairs}
        locus_md5s = {}
        for locus in sorted(unrescued_loci):
            lmdb_dir = alleles_dir / f"{locus}.lmdb"
            if lmdb_dir.is_dir():
                try:
                    locus_md5s[locus] = LmdbLookup(lmdb_dir)
                except Exception:
                    pass

        locus_infos = {}
        for locus in sorted(unrescued_loci):
            locus_infos[locus] = load_locus_info(
                alleles_dir, locus, novel_trust_catalog_qc=novel_trust_catalog_qc
            )

        def _run_pass3_reference(
            pairs: set[tuple[str, str]],
            label: str,
            ref_mode: MultiAlleleReferenceMode,
            schema: SchemaIdentity | None = None,
            batch: BatchIdentity | None = None,
        ) -> tuple[
            dict[tuple[str, str], str],
            list[dict],
            dict[tuple[str, str], str],
            list[tuple[CandidateCall, ...]],
        ]:
            round_loci = sorted({l for _, l in pairs})
            if not round_loci:
                return {}, [], {}, []
            typed_all: dict[tuple[str, str], str] = {}
            novel_all: list[dict] = []
            pair_md5_all: dict[tuple[str, str], str] = {}
            candidate_rounds: list[tuple[CandidateCall, ...]] = []
            search_result = run_multi_allele_search(
                LexicMapMultiSearchRequest(
                    stage="pass3",
                    index_dir=index_dir,
                    alleles_dir=alleles_dir,
                    output_dir=output.parent,
                    loci=tuple(round_loci),
                    reference_options=EngineMultiAlleleReferenceOptions(
                        mode=ref_mode,
                        reps_per_length=ref_options.reps_per_length,
                        exhaustive_chunk_size=max(1, ref_options.max_alleles_per_locus),
                    ),
                    thresholds=LexicMapMultiSearchThresholds(
                        min_qcov=60,
                        min_identity=80,
                    ),
                    label_prefix=label,
                ),
                run_lexicmap,
            )
            for round_result in search_result.rounds:
                resolution = _resolve_subseq_hits(
                    round_result.subseq_fasta,
                    pairs,
                    locus_md5s,
                    overlay_dir,
                    register_novel,
                    locus_infos,
                    round_result.pair_stats,
                    schema=schema,
                    batch=batch,
                    input_sha256_by_genome=input_sha256_by_genome or {},
                    interval_map=_load_contig_interval_map(merged_dir),
                    compatibility_resolve=False,
                )
                # C2: candidates sole source; legacy found only fallback
                typed = resolution.found
                novel = resolution.novel_candidates
                pair_md5 = resolution.pair_md5
                typed_all.update(typed)
                novel_all.extend(novel)
                pair_md5_all.update(pair_md5)
                candidate_rounds.append(tuple(resolution.typed_candidates))
            return typed_all, novel_all, pair_md5_all, candidate_rounds

        try:
            first_mode: MultiAlleleReferenceMode = ref_options.mode
            first_label = "" if first_mode == "all" else "representatives"
            (
                found_full,
                novel_candidates_full,
                pair_md5_full,
                pass3_candidate_rounds,
            ) = _run_pass3_reference(
                unrescued_pairs, first_label, first_mode, schema=schema, batch=batch
            )
        except CgmlstError as e:
            logger.warning("  pass3 full-path lexicmap failed, skipping: %s", e)
        finally:
            for lk in locus_md5s.values():
                if lk:
                    lk.close()

    logger.info(
        "  Candidate evidence produced: fast=%d, full=%d",
        len(fast_evidence_list),
        sum(len(round_calls) for round_calls in pass3_candidate_rounds),
    )

    pass3_candidate_calls = combine_multi_allele_candidate_rounds(
        (
            tuple(
                _candidate_call_from_subseq_evidence(ev, schema=schema, batch=batch)
                for ev in fast_evidence_list
            ),
            *tuple(pass3_candidate_rounds),
        ),
    )
    if pass3_candidate_calls:
        ledger = write_multi_allele_candidate_ledger(
            pass3_candidate_calls,
            MultiAlleleCandidateLedgerTarget(
                directory=output.parent,
                stem="pass3_candidates",
            ),
        )
        logger.info(
            "  Pass3 candidate ledger: %s (%d candidates)",
            ledger.path.name,
            ledger.candidate_count,
        )

    with open_maybe_gzip(results) as f:
        rows_for_untyped = list(csv.DictReader(f, delimiter="\t"))
    with open_write(untyped, "w") as f:
        f.write("genome\tlocus\n")
        for row in rows_for_untyped:
            if row.get("status", "") in ("invalid", "low_identity", "genome_not_found"):
                f.write(f"{row['genome']}\t{row['locus']}\n")
    logger.info("  C2 candidate emission complete; legacy pass3 write-back deferred")
    return 0


def _cigar_str(trace) -> str:
    """Extract a CIGAR string from a parasail trace result, robust across
    parasail versions. `trace.cigar` may expose `.decode` as a bound method
    (call it), as a property returning str/bytes, or be bytes/str directly.
    The previous `trace.cigar.decode if hasattr(...) else str(...)` idiom left
    a bound-method object (not a str) when `.decode` is a method, which then
    crashed re.findall with TypeError. Returns '' on any unexpected type.
    """
    cigar = getattr(trace, "cigar", None)
    if cigar is None:
        return ""
    dec = getattr(cigar, "decode", None)
    if callable(dec):
        result = dec()
    else:
        result = dec if dec is not None else cigar
    if isinstance(result, bytes):
        return result.decode()
    return result if isinstance(result, str) else str(result)


def rebuild_seq(seq: str, cigar_str: str) -> str:
    """Rebuild query sequence from Parasail CIGAR (strip insertions)."""
    ops = re.findall(r"(\d+)([MIDSHP=X])", cigar_str)
    parts = []
    qpos = 0
    for count, op in ops:
        count = int(count)
        if op in ("M", "=", "X"):
            parts.append(seq[qpos : qpos + count])
            qpos += count
        elif op == "I" or op == "S":
            qpos += count
    return "".join(parts)


def _project_query_to_reference(query_seq: str, cigar_str: str) -> QueryProjection:
    ops = re.findall(r"(\d+)([MIDSHP=X])", cigar_str)
    parts: list[str] = []
    qpos = 0
    first_query_pos = -1
    last_query_pos = -1
    had_ref_deletion = False
    seen_ref = False
    remaining_ref_ops = sum(1 for _n, op in ops if op in ("M", "=", "X", "D"))

    for count_s, op in ops:
        count = int(count_s)
        if op in ("M", "=", "X"):
            seen_ref = True
            remaining_ref_ops -= 1
            if first_query_pos < 0:
                first_query_pos = qpos
            last_query_pos = qpos + count - 1
            parts.append(query_seq[qpos : qpos + count])
            qpos += count
        elif op == "I":
            if seen_ref and remaining_ref_ops > 0:
                parts.append(query_seq[qpos : qpos + count])
                last_query_pos = qpos + count - 1
            qpos += count
        elif op == "D":
            seen_ref = True
            remaining_ref_ops -= 1
            parts.append("N" * count)
            had_ref_deletion = True
        elif op == "S":
            qpos += count

    return QueryProjection("".join(parts), had_ref_deletion, first_query_pos, last_query_pos)


def _projected_genome_bounds(
    window_start: int, window_end: int, strand: str, first_query_pos: int, last_query_pos: int
) -> tuple[int, int]:
    if strand == "-":
        return window_end - last_query_pos, window_end - first_query_pos
    return window_start + first_query_pos, window_start + last_query_pos


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 6b - qc_rescue (Parasail re-alignment for QC-failed mod=2 loci)
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•

PARASAIL_MATRIX = None
PARASAIL_GAP_OPEN = 5
PARASAIL_GAP_EXTEND = 1
NW_EDGE_THRESHOLD = 16
NW_EDGE_FLANK_MARGIN = 16

INLINE_RESCUE_MIN_PIDENT = 90.0
INLINE_RESCUE_MIN_QCOV = 90.0


def _try_inline_rescue(
    seq: str,
    ref_seq: str,
    locus_info: LocusInfo,
    lmdb_lookup: LmdbLookup | None,
    overlay_dir: Path | None = None,
) -> tuple[str, str, dict] | None:
    """NW re-alignment rescue for high-confidence frame/length failures.

    Returns (rebuilt_seq, md5, qc_dict) if QC PASS after rebuild, else None.
    Does NOT register novel alleles - caller handles that.
    """
    if parasail is None:
        return None

    if abs(len(seq) - len(ref_seq)) > 15:
        return None

    global PARASAIL_MATRIX
    if PARASAIL_MATRIX is None:
        PARASAIL_MATRIX = parasail.dnafull  # type: ignore

    trace = parasail.nw_trace(  # type: ignore
        seq,
        ref_seq,
        PARASAIL_GAP_OPEN,
        PARASAIL_GAP_EXTEND,
        PARASAIL_MATRIX,
    )
    cigar = _cigar_str(trace)
    rebuilt = rebuild_seq(seq, cigar)
    if not rebuilt or len(rebuilt) < 3:
        return None
    if rebuilt.upper() != seq.upper():
        return None

    qc = qc_extracted(
        rebuilt,
        len(ref_seq),
        1,
        len(ref_seq),
        locus_info.starts,
        locus_info.stops,
        locus_info.is_full_cds,
        locus_info.valid_lengths,
        locus_info.catalog_relaxed_checks,
    )
    if qc["qc_overall"] != "PASS":
        return None

    md5_f = md5_seq(rebuilt)
    return (rebuilt, md5_f, qc)


def _do_rescue(
    seq: str,
    ref_seq: str,
    align_mode: str,
    note_tag: str,
    locus: str,
    gid: str,
    pident: float,
    qcov: float,
    lmdb_cache: dict,
    locus_info_cache: dict,
    alleles_dir: Path,
    novel_registry: Path | None,
    register_novel: bool,
    overlay_dir: Path | None = None,
    novel_warn_identity: float = 70.0,
    novel_lmdb: bool = True,
):
    """Run NW or SW re-alignment, rebuild query, re-run QC.

    All dependencies are passed explicitly (no closure over the callers locals).
    Lookup order for the rebuilt allele: canonical LMDB -> overlay LMDB (review #3).

    Returns a tuple whose first 6 elements match the original contract plus the
    full `qc` dict as the seventh element, so the caller can preserve the real
    per-check values (including "PASS:catalog_relaxed") instead of overwriting
    them with a hard-coded 'PASS'. Returns None if the rebuilt allele fails QC.

    Returns (rebuilt, md5_f, allele_id, status, qc_overall, note, qc_dict) | None.
    """
    # C5: use shared helper (cleanliness)
    _ensure_portable_overlay(overlay_dir)
    if align_mode == "nw":
        trace = parasail.nw_trace(
            seq, ref_seq, PARASAIL_GAP_OPEN, PARASAIL_GAP_EXTEND, PARASAIL_MATRIX
        )  # type: ignore
    else:
        trace = parasail.sw_trace(
            seq, ref_seq, PARASAIL_GAP_OPEN, PARASAIL_GAP_EXTEND, PARASAIL_MATRIX
        )  # type: ignore

    cigar = _cigar_str(trace)
    rebuilt = rebuild_seq(seq, cigar)
    if not rebuilt or len(rebuilt) < 3:
        return None
    if rebuilt.upper() != seq.upper():
        return None

    info = locus_info_cache[locus]
    starts, stops, is_full = info.starts, info.stops, info.is_full_cds

    q_start, q_end = 1, len(ref_seq)
    qc = qc_extracted(
        rebuilt,
        len(ref_seq),
        q_start,
        q_end,
        starts,
        stops,
        is_full,
        info.valid_lengths,
        info.catalog_relaxed_checks,
    )

    if qc["qc_overall"] != "PASS":
        return None

    md5_f = md5_seq(rebuilt)
    md5_r = md5_seq(rc(rebuilt))
    lmdb = lmdb_cache[locus]
    allele_id = ""
    if lmdb:
        allele_id = lmdb.get(md5_f, "") or lmdb.get(md5_r, "")
    if not allele_id and overlay_dir is not None:
        allele_id = overlay_lookup(overlay_dir, locus, md5_f) or overlay_lookup(
            overlay_dir, locus, md5_r
        )

    new_aid = allele_id
    status = "known" if allele_id else "novel_candidate"
    note = note_tag

    if not allele_id and register_novel:
        new_aid, reg_warn = register_novel_allele(
            alleles_dir,
            locus,
            rebuilt,
            md5_f,
            gid,
            pident,
            qcov,
            novel_registry=novel_registry,
            overlay_dir=overlay_dir,
            min_divergence_warn=novel_warn_identity,
            write_lmdb=novel_lmdb,
        )
        if new_aid:
            status = "registered"
            note += ";registered"
            if reg_warn:
                note += f";{reg_warn}"

    return (rebuilt, md5_f, str(new_aid), status, qc["qc_overall"], note, qc)


def stage_qc_rescue(
    results: Path,
    merged_dir: Path,
    alleles_dir: Path,
    ref_fasta: Path,
    output: Path,
    untyped: Path,
    novel_registry: Path | None = None,
    register_novel: bool = False,
    max_rescue: int = 0,
    overlay_dir: Path | None = None,
    novel_trust_catalog_qc: bool = True,
    novel_warn_identity: float = 70.0,
    novel_lmdb: bool = True,
) -> int:
    """Re-align QC-failed loci with Parasail NW + SW.
    Pass 1: NW global for mod=2 (frameshift correction).
    Pass 2: SW local for length/codon failures (truncation / large indels).
    Returns total number of rescued loci.
    """
    if parasail is None:
        logger.warning("=== Stage 7: qc_rescue - SKIPPED (parasail not installed) ===")
        return 0

    global PARASAIL_MATRIX
    if PARASAIL_MATRIX is None:
        PARASAIL_MATRIX = parasail.dnafull  # type: ignore

    logger.info("=== Stage 7: qc_rescue - Parasail NW re-alignment ===")

    # C5 wiring: load overlay for portable get_global in qc_rescue novel paths.
    if overlay_dir:
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:
            pass

    # Load ref alleles
    ref_seqs: dict[str, str] = {}
    for rec in SeqIO.parse(str(ref_fasta), "fasta"):
        ref_seqs[rec.id] = str(rec.seq).upper()

    # Load all results
    rows = []
    with open_maybe_gzip(results) as f:
        reader = csv.DictReader(f, delimiter="\t")
        fieldnames = reader.fieldnames
        for row in reader:
            rows.append(row)

    # Find QC-failed mod=2 / not-in-frame loci
    rescue_queue = []
    for row in rows:
        if row.get("status", "") in ("low_identity", "genome_not_found"):
            continue
        qc_in_frame = row.get("qc_in_frame", "")
        if not qc_in_frame.startswith("FAIL"):
            continue
        if "mod=2" not in qc_in_frame and "mod=1" not in qc_in_frame:
            continue
        locus = row["locus"]
        if locus not in ref_seqs:
            continue
        rescue_queue.append(row)
        if max_rescue and len(rescue_queue) >= max_rescue:
            break

    logger.info("  QC-fail mod=1/2 candidates: %d", len(rescue_queue))
    if not rescue_queue:
        return 0

    # Load genomes only for the candidates that actually need rescue
    need = {r["genome"] for r in rescue_queue}
    genomes = _load_genome_sequences_for(merged_dir, need)
    logger.info("  Genomes loaded for rescue: %d", len(genomes))
    rescue_queue = [r for r in rescue_queue if r["genome"] in genomes]
    if not rescue_queue:
        return 0

    # Load LMDB + locus info (pre-cache for speed)
    loci_set = set(r["locus"] for r in rescue_queue)
    lmdb_cache: dict[str, LmdbLookup | None] = {}
    locus_info_cache: dict[str, LocusInfo] = {}
    for loc in loci_set:
        lmdb_cache[loc] = load_allele_lmdb(alleles_dir, loc)
        locus_info_cache[loc] = load_locus_info(
            alleles_dir, loc, novel_trust_catalog_qc=novel_trust_catalog_qc
        )

    rescued = 0
    # Each entry: (orig_row, rebuilt_seq, md5_f, allele_id, status,
    #              qc_overall, note, qc_dict)
    rescued_seqs: list[tuple] = []

    try:
        for row in rescue_queue:
            gid = row["genome"]
            locus = row["locus"]
            try:
                sstart = int(row["genome_start"])
                send = int(row["genome_end"])
                sstr = row["strand"]
                pident = float(row["pident"])
                qcov = float(row["qcov"])
            except (ValueError, KeyError, TypeError):
                logger.debug("  skip unparseable coords for %s/%s", gid, locus)
                continue
            if sstart <= 0 or send < sstart:
                continue
            gseq = genomes[gid]
            ref_seq = ref_seqs[locus]
            seq = gseq[sstart - 1 : send]
            if sstr == "-":
                seq = rc(seq)

            # Pass A: NW (global) - corrects frameshifts
            result = _do_rescue(
                seq,
                ref_seq,
                "nw",
                "qc_rescued_nw",
                locus,
                gid,
                pident,
                qcov,
                lmdb_cache,
                locus_info_cache,
                alleles_dir,
                novel_registry,
                register_novel,
                overlay_dir=overlay_dir,
                novel_warn_identity=novel_warn_identity,
                novel_lmdb=novel_lmdb,
            )
            if result is None:
                # Pass B: SW (local) - handles truncation / large indels
                result = _do_rescue(
                    seq,
                    ref_seq,
                    "sw",
                    "qc_rescued_sw",
                    locus,
                    gid,
                    pident,
                    qcov,
                    lmdb_cache,
                    locus_info_cache,
                    alleles_dir,
                    novel_registry,
                    register_novel,
                    overlay_dir=overlay_dir,
                    novel_warn_identity=novel_warn_identity,
                    novel_lmdb=novel_lmdb,
                )

            if result is not None:
                rebuilt, md5_f, new_aid, status, qc_str, note, qc_dict = result
                rescued_seqs.append((row, rebuilt, md5_f, new_aid, status, qc_str, note, qc_dict))
                rescued += 1

        # Update results in place - preserve the real per-check QC values from the
        # rebuilt allele (including "PASS:catalog_relaxed" when the catalog tolerates
        # the same defect), instead of overwriting with a hard-coded 'PASS'.
        row_keys = {(r["genome"], r["locus"]): i for i, r in enumerate(rows)}
        for row, new_seq, md5_f, new_aid, status, qc_str, note, qc_dict in rescued_seqs:
            key = (row["genome"], row["locus"])
            idx = row_keys.get(key)
            if idx is not None:
                rows[idx]["allele_id"] = new_aid
                rows[idx]["status"] = status
                rows[idx]["length"] = str(len(new_seq))
                rows[idx]["md5"] = md5_f
                rows[idx]["qc_overall"] = qc_dict.get("qc_overall", "PASS")
                rows[idx]["qc_query_covered"] = qc_dict.get("qc_query_covered", "PASS")
                rows[idx]["qc_len_ok"] = qc_dict.get("qc_len_ok", "PASS")
                rows[idx]["qc_no_ambig"] = qc_dict.get("qc_no_ambig", "PASS")
                rows[idx]["qc_in_frame"] = qc_dict.get("qc_in_frame", "PASS")
                rows[idx]["qc_start_codon"] = qc_dict.get("qc_start_codon", "PASS")
                rows[idx]["qc_stop_codon"] = qc_dict.get("qc_stop_codon", "PASS")
                rows[idx]["qc_no_internal_stop"] = qc_dict.get("qc_no_internal_stop", "PASS")
                rows[idx]["note"] = note

        # Rewrite output
        with open_write(output, "w") as out:
            if fieldnames:
                w = csv.DictWriter(out, delimiter="\t", fieldnames=fieldnames)
                w.writeheader()
                w.writerows(rows)

        # Rebuild untyped
        untyped_set = set()
        for row in rows:
            status = row.get("status", "")
            if status in ("invalid", "low_identity", "genome_not_found"):
                untyped_set.add((row["genome"], row["locus"]))
        with open_write(untyped, "w") as f:
            f.write("genome\tlocus\n")
            for g, l in sorted(untyped_set):
                f.write(f"{g}\t{l}\n")

        logger.info(
            "  Rescued: %d/%d (%.1f%%)",
            rescued,
            len(rescue_queue),
            rescued / max(len(rescue_queue), 1) * 100,
        )
    finally:
        # Close open canonical LMDB envs (review #5: free mmap handles).
        # In finally so envs are freed even if the rescue loop raised.
        for lk in lmdb_cache.values():
            if lk is not None:
                lk.close()
    return rescued


def _load_reference_locus_names(ref_fasta: Path) -> set[str]:
    loci: set[str] = set()
    with open_maybe_gzip(ref_fasta) as handle:
        for line in handle:
            if line.startswith(">"):
                name = line[1:].split()[0]
                if name:
                    loci.add(name)
    return loci


def _missing_reference_pairs(
    genome_ids: set[str],
    ref_loci: set[str],
    present_pairs: set[tuple[str, str]],
) -> set[tuple[str, str]]:
    return {
        (genome, locus)
        for genome in genome_ids
        for locus in ref_loci
        if (genome, locus) not in present_pairs
    }


def _read_result_dicts(results: Path) -> tuple[list[dict], list[str]]:
    if not results.is_file():
        return [], RESULTS_HEADER
    with open_maybe_gzip(results) as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        return list(reader), (reader.fieldnames or RESULTS_HEADER)


def _write_result_dicts(results: Path, rows: list[dict], fieldnames: list[str]) -> None:
    tmp = results.with_name(f"{results.stem}.blastn_tmp{''.join(results.suffixes[-1:])}")
    with open_write(tmp, "w") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
    tmp.replace(results)


def stage_blastn_fallback(
    results: Path,
    untyped: Path,
    batch_files: list[Path],
    merged_dir: Path,
    alleles_dir: Path,
    ref_fasta: Path,
    work_dir: Path,
    *,
    options: BlastnOptions,
    min_identity: float,
    overlay_dir: Path | None,
    novel_registry: Path | None,
    register_novel: bool,
    novel_lmdb: bool,
    novel_trust_catalog_qc: bool,
    novel_warn_identity: float,
) -> int:
    logger.info("=== Stage 7b: BLASTN fallback ===")
    genome_ids = {genome_stem(path) for path in batch_files}
    ref_loci = _load_reference_locus_names(ref_fasta)
    pairs = collect_blastn_pairs(results, untyped, genome_ids, ref_loci, options.scope)
    if not pairs:
        logger.info("  No unresolved pairs for BLASTN fallback")
        return 0
    logger.info("  Candidate pairs: %d", len(pairs))
    # C3: resolve bin early for version + explicit
    blastn_bin = resolve_tool(
        ToolSearchRequest(
            name="blastn",
            script_dir=Path(__file__).parent.resolve(),
            explicit=options.blastn_bin,
            tools_dir=options.tools_dir,
            env_var="CGMLST_BLASTN",
        ),
    )
    blastn_version = get_blastn_version(blastn_bin)
    hits_by_pair = run_blastn_fallback_search(
        pairs,
        merged_dir,
        ref_fasta,
        work_dir,
        options,
        logger,
        explicit_blastn=blastn_bin,
    )
    if not hits_by_pair:
        return 0

    # C3 complete: load seqs early; pass to producer for reconstruct + common QC run
    genomes = _load_genome_sequences_for(merged_dir, {genome for genome, _ in hits_by_pair})
    loci = {locus for _, locus in hits_by_pair}
    refs = load_reference_sequences(ref_fasta, loci)
    # command + version recorded
    command = f"{blastn_bin} (version: {blastn_version})" if blastn_bin else "blastn"
    blastn_calls = prepare_blastn_candidate_calls(
        hits_by_pair,
        command=command,
        genome_sequences=genomes,
        reference_sequences=refs,
    )
    logger.info(
        "  BLASTN fallback emitted %d typed candidate calls (all regions; seq reconstructed; common QC)",
        len(blastn_calls),
    )
    if blastn_calls:
        ledger = write_multi_allele_candidate_ledger(
            tuple(blastn_calls),
            MultiAlleleCandidateLedgerTarget(
                directory=results.parent,
                stem="blastn_candidates",
            ),
        )
        logger.info(
            "  BLASTN candidate ledger: %s (%d candidates)",
            ledger.path.name,
            ledger.candidate_count,
        )

    # resolver for paralog (two regions) and updates (adapter never chooses/mutates)
    blastn_resolved = resolve_candidates(list(blastn_calls))
    blastn_updates_from_resolved: dict[tuple[str, str], dict] = {}
    for fc in blastn_resolved:
        g = str(fc.genome.genome)
        l = str(fc.locus)
        key = (g, l)
        rowd = {
            "genome": g,
            "locus": l,
            "allele_id": fc.allele_id,
            "status": getattr(fc.status, "value", str(fc.status)),
            "length": str(fc.length or ""),
            "pident": fc.pident or "",
            "qcov": fc.qcov or "",
            "extended": "",
            "strand": fc.strand or "",
            "genome_start": str(fc.genome_start or ""),
            "genome_end": str(fc.genome_end or ""),
            "md5": fc.md5 or "",
            "note": fc.note or "blastn_fallback_resolved",
        }
        blastn_updates_from_resolved[key] = rowd

    updates = {
        pair: blastn_updates_from_resolved[pair]
        for pair in sorted(hits_by_pair)
        if pair in blastn_updates_from_resolved
    }
    if not updates:
        logger.info("  BLASTN fallback produced no accepted updates")
        return 0

    rows, fieldnames = _read_result_dicts(results)
    row_index = {(row.get("genome", ""), row.get("locus", "")): idx for idx, row in enumerate(rows)}
    for pair, row in updates.items():
        idx = row_index.get(pair)
        if idx is None:
            rows.append(row)
        else:
            rows[idx] = row
    _write_result_dicts(results, rows, fieldnames)
    _rebuild_untyped(untyped, rows)
    typed = sum(1 for row in updates.values() if row.get("status") in {"known", "registered"})
    logger.info("  BLASTN fallback updates: %d, accepted typed: %d", len(updates), typed)
    return typed


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 7 - validate (selective allele-call validation via parasail)
#  Design ref: docs/superpowers/specs/2026-06-23-allele-validation-design.md
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


class _ValidateParams:
    """Bundle of validation thresholds + parasail alignment knobs.

    A plain container (not argparse.Namespace) so the helpers can be unit-tested
    without spinning up the CLI.
    """

    __slots__ = ("coverage", "gap_extend", "gap_open", "identity", "matrix", "window")

    def __init__(
        self, identity: float, coverage: float, window: int, gap_open: int, gap_extend: int, matrix
    ):
        self.identity = identity
        self.coverage = coverage
        self.window = window
        self.gap_open = gap_open
        self.gap_extend = gap_extend
        self.matrix = matrix


def _ensure_parasail_matrix():
    """Lazy-init the global PARASAIL_MATRIX, mirroring stage_qc_rescue."""
    global PARASAIL_MATRIX
    if PARASAIL_MATRIX is None and parasail is not None:
        PARASAIL_MATRIX = parasail.dnafull  # type: ignore
    return PARASAIL_MATRIX


def _load_edge_reference_allele(alleles_dir: Path, locus: str, expected_len: int) -> str:
    # Catalog allele 1 (the reference) is loaded via the lru_cache-backed
    # _load_catalog_allele, so repeated calls for the same locus are free.
    # Callers pass an already-resolved alleles_dir (run_batch_pipeline does
    # .resolve(); _type_chunk receives a resolved str) so the cache key is
    # stable without an extra .resolve() stat here.
    seq = _load_catalog_allele(alleles_dir, locus, "1")
    if len(seq) != expected_len:
        return ""
    return seq


def _validate_sw_metrics(trace, ref_seq: str, exact_matches: int = -1):
    """Extract metrics from parasail trace (simplified doc to avoid parse issues)."""
    cstr = _cigar_str(trace)
    ops = [(int(n), op) for n, op in re.findall(r"(\d+)([MIDSHP=X])", cstr)]
    if exact_matches >= 0:
        matches = exact_matches
    else:
        matches = sum(n for n, op in ops if op == "=")
    qspan = sum(n for n, op in ops if op in ("M", "I", "X", "="))
    identity = (matches / qspan * 100.0) if qspan else 0.0
    coverage = (qspan / len(ref_seq) * 100.0) if ref_seq else 0.0
    hend = trace.end_ref  # last target column consumed (0-indexed)
    target_span = sum(n for n, op in ops if op in ("M", "D", "X", "="))
    leading_d = 0
    for n, op in ops:  # leading deletions precede first match
        if op == "D":
            leading_d += n
        else:
            break
    hstart = hend - (target_span - leading_d) + 1
    hstart = max(hstart, 0)
    return identity, coverage, hstart, hend


def _validate_extract_window(genome_seq: str, gs: int, ge: int, strand: str, window: int):
    """Slice genome[max(0,gs-W):min(L,ge+W)], reverse-complement if strand == '-'.

    Returns (window_seq, offset, strand) where `offset` lets the caller map a
    relative hit coordinate `rel` back to the absolute forward-strand coordinate
    of the hit start via the SAME formula `abs = offset + rel` on both strands.

        forward:  window[i]        == genome[lo+i]            -> offset = lo
        reverse:  rc_window[i]     == genome_complement[hi-1-i],
                  i.e. rc_window[i] pairs with forward pos (hi-1-i).
                  A hit starting at forward pos `gs` therefore appears at
                  rel = hi-1-ge inside rc_window, so to recover abs == gs we
                  set offset = gs + ge + 1 - hi (so offset + (hi-1-ge) == gs).

    `hi` is the (exclusive) upper slice bound; both branches report the SAME
    strand the caller passed in, so the caller can decide whether to RC its own
    query before aligning.
    """
    lo = max(0, gs - window)
    hi = min(len(genome_seq), ge + window)
    raw = genome_seq[lo:hi]
    if strand == "-":
        return rc(raw), (gs + ge + 1 - hi), "-"
    return raw, lo, "+"


@lru_cache(maxsize=4096)
def _load_catalog_allele(alleles_dir: Path, locus: str, allele_id: str):
    """Load the sequence of a catalog allele by id from {locus}.fasta or the
    {locus}_cds.fasta fallback. Returns the sequence (upper) or '' if not found.

    Cached via functools.lru_cache (bounded, LRU eviction - replaces the old
    unbounded _EDGE_REF_CACHE dict). Callers should pass a resolved alleles_dir
    so the cache key is stable. Immutability: the canonical schema is immutable;
    novel alleles go to the overlay layer and never mutate {locus}.fasta, so a
    cached catalog allele stays valid for the whole process lifetime.
    """
    for cand in (alleles_dir / f"{locus}.fasta", alleles_dir / f"{locus}_cds.fasta"):
        if not cand.exists():
            continue
        try:
            with open(cand, encoding="utf-8") as fh:
                for rec in SeqIO.parse(fh, "fasta"):
                    # allele_id is the first token of the record header.
                    if rec.id.split()[0] == allele_id:
                        return str(rec.seq).upper()
        except Exception:
            continue
    return ""


def _load_overlay_allele(overlay_dir: Path, locus: str, allele_id: str):
    """Load a registered (overlay) allele sequence by id. Overlay layout:
    overlay_dir/{locus}.fasta with headers `>{id} [novel from ...]`. Returns '' if
    the file or allele is absent.
    """
    fa = overlay_dir / f"{locus}.fasta"
    if not fa.exists():
        return ""
    try:
        with open(fa, encoding="utf-8") as fh:
            for rec in SeqIO.parse(fh, "fasta"):
                if rec.id.split()[0] == allele_id:
                    return str(rec.seq).upper()
    except Exception:
        return ""
    return ""


def _validate_row(
    row: HitRow, genome_seq: str | None, alleles_dir: Path, overlay_dir, params: _ValidateParams
) -> dict:
    """Validate a single results.tsv row: step1 (catalog allele -> genome) +
    step2 (reconstructed allele from coords -> catalog allele, by alignment).
    Returns a report record dict.

    `genome_seq` may be None (genome absent from merged_dir) -> verdict=ERROR.
    """
    rec = {
        "genome": row.get("genome", ""),
        "locus": row.get("locus", ""),
        "allele_id": row.get("allele_id", ""),
        "status": row.get("status", ""),
        "ref_len": "",
        "step1_level": "skipped",
        "step1_identity": "",
        "step1_coverage": "",
        "step1_coord_overlap": "",
        "step1_pass": "-",
        "step2_method": "skipped",
        "step2_identity": "",
        "step2_pass": "-",
        "verdict": "PASS",
        "detail": "",
    }

    if genome_seq is None:
        rec["verdict"] = "ERROR"
        rec["detail"] = "genome not found in merged_dir"
        return rec

    locus = rec["locus"]
    allele_id = rec["allele_id"]
    status = rec["status"]

    # â”€â”€ resolve reference allele sequence â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if status == "registered" and overlay_dir is not None:
        ref_seq = _load_overlay_allele(overlay_dir, locus, allele_id)
    else:
        ref_seq = _load_catalog_allele(alleles_dir, locus, allele_id)
    if not ref_seq:
        rec["verdict"] = "FAIL"
        rec["detail"] = f"reference allele '{allele_id}' not found"
        return rec
    rec["ref_len"] = str(len(ref_seq))

    try:
        gs = int(row.get("genome_start", "0") or 0)
        ge = int(row.get("genome_end", "0") or 0)
    except ValueError:
        gs = ge = 0
    strand = row.get("strand", "+") or "+"

    # â”€â”€ STEP 1: catalog allele -> genome (window, escalate to full on FAIL) â”€â”€
    def _sw_on(target: str):
        stats = parasail.sw_stats(
            ref_seq, target, params.gap_open, params.gap_extend, params.matrix
        )
        trace = parasail.sw_trace(
            ref_seq, target, params.gap_open, params.gap_extend, params.matrix
        )  # type: ignore[misc]
        return _validate_sw_metrics(trace, ref_seq, stats.matches)

    def _coord_overlap(hstart_abs: int, hend_abs: int) -> float:
        """IoU of hit interval with declared [gs, ge]."""
        if hend_abs < gs or hstart_abs > ge:
            return 0.0
        inter = min(hend_abs, ge) - max(hstart_abs, gs) + 1
        union = max(hend_abs, ge) - min(hstart_abs, gs) + 1
        return (inter / union * 100.0) if union > 0 else 0.0

    def _run_step1_on(target: str, offset: int, target_strand: str):
        ident, cov, hrel_s, hrel_e = _sw_on(target)
        hstart_abs = offset + hrel_s
        hend_abs = offset + hrel_e
        overlap = _coord_overlap(hstart_abs, hend_abs)
        passed = ident >= params.identity and cov >= params.coverage and overlap >= 50.0
        return ident, cov, overlap, passed

    # Level: window
    wseq, woff, _wstrand = _validate_extract_window(genome_seq, gs, ge, strand, params.window)
    ident, cov, overlap, passed = _run_step1_on(wseq, woff, strand)
    level = "window"
    if not passed:
        # Escalate to full genome (forward strand; RC handled by parasail? No -
        # sw_trace aligns ref against forward target; the genome embeds the RC
        # already, and a '-' allele's RC is its forward embedding, so we align
        # ref_seq against the full forward genome which contains the RC strand
        # representation. To catch the allele on either strand we align against
        # the forward genome AND its RC and keep the better hit.)
        ident_f, cov_f, ov_f, pass_f = _run_step1_on(genome_seq, 0, "+")
        rc_genome = rc(genome_seq)
        ident_r, cov_r, ov_r, pass_r = _run_step1_on(rc_genome, 0, "-")
        if not pass_f and not pass_r:
            # take whichever scored better by (identity, coverage) to report
            if (ident_r, cov_r) > (ident_f, cov_f):
                ident, cov, overlap, passed = ident_r, cov_r, ov_r, pass_r
            else:
                ident, cov, overlap, passed = ident_f, cov_f, ov_f, pass_f
            level = "full"
        else:
            ident, cov, overlap, passed = (
                (ident_r, cov_r, ov_r, pass_r)
                if (ident_r, cov_r) >= (ident_f, cov_f)
                else (ident_f, cov_f, ov_f, pass_f)
            )
            level = "full"

    rec["step1_level"] = level
    rec["step1_identity"] = f"{ident:.1f}"
    rec["step1_coverage"] = f"{cov:.1f}"
    rec["step1_coord_overlap"] = f"{overlap:.1f}"
    rec["step1_pass"] = 1 if passed else 0
    step1_ok = passed

    # â”€â”€ STEP 2: reconstructed allele -> catalog allele â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # The typed allele is NOT stored verbatim in results.tsv (the `extended`
    # column is a BOOLEAN flag, not a sequence; the sequence digest lives in
    # `md5`). But it IS recoverable from the genome + declared coordinates:
    #     seq = genome[genome_start-1 : genome_end]   (+ RC when strand == '-')
    # This is exactly what stage_type does when typing, and reproduces the
    # stored md5 on real data (verified: 59/60 rows exact; the 1 diff is an
    # extended-boundary row whose reported coords are the pre-extension HSP).
    # sseq from res_merged.tsv (the lexicmap `-a` flag) is the *pre-typing* HSP
    # and does NOT match the typed allele (results.length != alenHSP), so we
    # reconstruct from coordinates instead.
    #
    # Then confirm homology of the reconstructed allele to the catalog allele:
    #   - md5 shortcut: reconstructed == ref (or ref RC)  -> 100%, no alignment
    #   - otherwise SW (local) + NW (global), keep the better identity.
    if gs <= 0 or ge < gs or ge > len(genome_seq):
        rec["step2_method"] = "reconstruct"
        rec["step2_identity"] = ""
        rec["step2_pass"] = 0
        step2_ok = False
        rec["detail"] = (
            f"invalid coordinates for reconstruction: gs={gs} ge={ge} genome_len={len(genome_seq)}"
        )
    else:
        rseq = genome_seq[gs - 1 : ge]
        if strand == "-":
            rseq = rc(rseq)
        rseq = rseq.upper()
        if md5_seq(rseq) == md5_seq(ref_seq) or md5_seq(rseq) == md5_seq(rc(ref_seq)):
            rec["step2_method"] = "md5_shortcut"
            rec["step2_identity"] = "100.0"
            rec["step2_pass"] = 1
            step2_ok = True
        else:
            # Local (catches partial/embedded homology) + global (end-to-end).
            sw_stats = parasail.sw_stats(
                rseq, ref_seq, params.gap_open, params.gap_extend, params.matrix
            )
            sw_id, _c, _hs, _he = _validate_sw_metrics(
                parasail.sw_trace(rseq, ref_seq, params.gap_open, params.gap_extend, params.matrix),  # type: ignore[misc]
                rseq,
                sw_stats.matches,
            )

            nw_stats = parasail.nw_stats(
                rseq, ref_seq, params.gap_open, params.gap_extend, params.matrix
            )
            nw_id, _c, _hs, _he = _validate_sw_metrics(
                parasail.nw_trace(rseq, ref_seq, params.gap_open, params.gap_extend, params.matrix),  # type: ignore[misc]
                rseq,
                nw_stats.matches,
            )
            ident2 = max(sw_id, nw_id)
            rec["step2_method"] = "sw_nw"
            rec["step2_identity"] = f"{ident2:.1f}"
            step2_ok = ident2 >= params.identity
            rec["step2_pass"] = 1 if step2_ok else 0

    if not step1_ok or not step2_ok:
        rec["verdict"] = "FAIL"
        if not rec["detail"]:
            fails = []
            if not step1_ok:
                fails.append(f"step1(id={ident:.1f},cov={cov:.1f},ov={overlap:.1f})")
            if not step2_ok:
                fails.append("step2(reconstruct)")
            rec["detail"] = ";".join(fails)
    return rec


VALIDATE_REPORT_HEADER = [
    "genome",
    "locus",
    "allele_id",
    "status",
    "ref_len",
    "step1_level",
    "step1_identity",
    "step1_coverage",
    "step1_coord_overlap",
    "step1_pass",
    "step2_method",
    "step2_identity",
    "step2_pass",
    "verdict",
    "detail",
]


def stage_validate(
    results: Path,
    merged_dir: Path,
    alleles_dir: Path,
    output_report: Path,
    *,
    n: int = 200,
    seed: int = 42,
    identity: float = 95.0,
    coverage: float = 90.0,
    window: int = 5000,
    overlay_dir: Path | None = None,
) -> int:
    """Selective validation of allele calls via parasail local alignment.

    Samples `n` rows (deterministic `seed`) from `results.tsv`, restricted to
    statuses that carry a real assigned allele (known/registered with non-empty
    allele_id). For each, validates step1 (catalog allele -> genome) and step2
    (extended -> catalog allele). Writes `output_report` and returns the FAIL
    count. See the design ref for full semantics.
    """
    logger.info("=== Stage 9: validate - selective allele validation (parasail) ===")
    t_start = time.time()
    if parasail is None:
        logger.warning("=== Stage 9: validate - SKIPPED (parasail not installed) ===")
        return 0
    matrix = _ensure_parasail_matrix()
    params = _ValidateParams(
        identity, coverage, window, PARASAIL_GAP_OPEN, PARASAIL_GAP_EXTEND, matrix
    )

    # â”€â”€ build candidate pool â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    pool: list[dict] = []
    with open_maybe_gzip(results) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            status = row.get("status", "")
            aid = row.get("allele_id", "")
            if status in ("low_identity", "genome_not_found"):
                continue
            if status == "novel_candidate":
                continue
            if not aid:
                continue
            # pass2/pass3 recovered rows are matched by md5 lookup, not by
            # coordinate extraction, so they carry empty genome_start/end. The
            # validator reconstructs the allele from coordinates; without them
            # it would always FAIL spuriously. Skip such rows (nothing to
            # coordinate-validate) rather than penalise a correct recovery.
            gs_raw = (row.get("genome_start", "") or "").strip()
            ge_raw = (row.get("genome_end", "") or "").strip()
            if not gs_raw or not ge_raw:
                continue
            pool.append(row)

    if not pool:
        logger.warning("  No candidate rows for validation (pool empty)")
        with open_write(output_report, "w") as out:
            csv.writer(out, delimiter="\t").writerow(VALIDATE_REPORT_HEADER)
        return 0

    sample_n = len(pool) if n == 0 else min(n, len(pool))
    rng = random.Random(seed)
    chosen = rng.sample(pool, sample_n) if sample_n < len(pool) else list(pool)
    chosen.sort(key=lambda r: (r.get("genome", ""), r.get("locus", "")))
    logger.info("  Pool: %d candidate rows, sampled %d (seed=%d)", len(pool), len(chosen), seed)

    # â”€â”€ lazy-load only the genomes we need â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    genome_ids = {r.get("genome", "") for r in chosen}
    genome_seqs = _load_genome_sequences_for(merged_dir, genome_ids)

    # â”€â”€ validate each row â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    rows_out: list[dict] = []
    n_pass = n_fail = n_err = n_escal = 0
    for row in chosen:
        gid = row.get("genome", "")
        gseq = genome_seqs.get(gid)
        try:
            rec = _validate_row(row, gseq, alleles_dir, overlay_dir, params)
        except Exception as e:
            rec = {
                "genome": gid,
                "locus": row.get("locus", ""),
                "allele_id": row.get("allele_id", ""),
                "status": row.get("status", ""),
                "ref_len": "",
                "step1_level": "skipped",
                "step1_identity": "",
                "step1_coverage": "",
                "step1_coord_overlap": "",
                "step1_pass": "-",
                "step2_method": "skipped",
                "step2_identity": "",
                "step2_pass": "-",
                "verdict": "ERROR",
                "detail": f"{type(e).__name__}: {e}",
            }
        if rec["step1_level"] == "full":
            n_escal += 1
        if rec["verdict"] == "PASS":
            n_pass += 1
        elif rec["verdict"] == "ERROR":
            n_err += 1
        else:
            n_fail += 1
        rows_out.append(rec)

    with open_write(output_report, "w") as out:
        w = csv.DictWriter(out, delimiter="\t", fieldnames=VALIDATE_REPORT_HEADER)
        w.writeheader()
        for rec in rows_out:
            w.writerow({k: rec.get(k, "") for k in VALIDATE_REPORT_HEADER})

    elapsed = time.time() - t_start
    logger.info(
        "  Results: PASS=%d, FAIL=%d, ERROR=%d, escalations=%d", n_pass, n_fail, n_err, n_escal
    )
    logger.info("  Elapsed: %.1fs", elapsed)
    logger.info("  Report: %s", output_report)
    if n_fail or n_err:
        bad = [
            (r["genome"], r["locus"], r["verdict"])
            for r in rows_out
            if r["verdict"] in ("FAIL", "ERROR")
        ]
        logger.warning(
            "  Validation problems (%d): %s",
            len(bad),
            "; ".join(f"{g}/{l}={v}" for g, l, v in bad[:20]),
        )
    return n_fail


def short_name(g: str) -> str:
    return g.replace("_genomic", "").replace(".1_", "_").replace(".2_", "_")[:35]


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Paralog detection - SeqSphere cgMLST rule: "1 hit OK, >1 -> not found"
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
# A locus is a *paralog* in a genome when there are >=2 *independent competing*
# hits in *distinct* genomic coordinates (IoU < overlap_iou) for the same
# (genome, locus). Competing = {known, registered, novel_candidate} (invalid is
# excluded by default; opt-in via include_invalid). Overlapping HSPs (IoU >=
# overlap_iou) collapse to one physical locus -> NOT a paralog. A paralog pair is
# reduced to ONE representative row (status='paralog', allele_id='') so
# results.tsv carries at most one row per (genome, locus). The function is
# idempotent: 'paralog' is not a competing status, so a second pass is a no-op.

# Statuses that represent a real, confident allele call and therefore "compete"
# for a single locus slot. invalid/low_identity/genome_not_found are excluded:
# they are not confident calls and must NOT be promoted to paralog (Ð¿Ñ€Ð°Ð²ÐºÐ° #1/#2).
COMPETING_STATUSES: frozenset[str] = frozenset({"known", "registered", "novel_candidate"})
# Statuses that mean "no allele assigned" -> empty matrix cell + untyped entry.
# 'paralog' is included so a paralog locus is reported as not-found downstream.
UNTYPEABLE_STATUSES: frozenset[str] = frozenset(
    {"invalid", "low_identity", "genome_not_found", "paralog"}
)


def _valid_coords(row: dict) -> bool:
    """True if genome_start/genome_end parse to a sane inclusive interval."""
    try:
        s = int(row["genome_start"])
        e = int(row["genome_end"])
    except (ValueError, KeyError, TypeError):
        return False
    return s > 0 and e >= s


def _coords(row: dict) -> tuple[int, int]:
    return (int(row["genome_start"]), int(row["genome_end"]))


def _iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    """Intersection-over-union of two inclusive intervals."""
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]) + 1)
    union = (a[1] - a[0] + 1) + (b[1] - b[0] + 1) - inter
    if union <= 0:
        return 0.0
    return inter / union


def _best_hit(rows: list[dict]) -> dict:
    status_rank = {
        "known": 0,
        "registered": 0,
        "novel_candidate": 1,
        "invalid": 2,
        "low_identity": 3,
        "genome_not_found": 4,
        "paralog": 5,
    }

    def _key(r: dict) -> tuple:
        try:
            pi = float(r.get("pident", "") or 0.0)
        except ValueError:
            pi = 0.0
        try:
            qc = float(r.get("qcov", "") or 0.0)
        except ValueError:
            qc = 0.0
        aid_empty = 1 if not (r.get("allele_id", "") or "").strip() else 0
        rank = status_rank.get(r.get("status", ""), 6)
        return (rank, aid_empty, -pi, -qc)

    # min() is stable -> ties keep file order (first occurrence wins).
    return min(rows, key=_key)


def _cluster_by_iou(rows: list[dict], threshold: float) -> list[list[dict]]:
    """Union-find clustering: two rows join a cluster when their IoU >=
    threshold. Transitive (A~B, B~C => A,B,C one cluster) models one physical
    locus assembled from several overlapping HSPs.
    """
    n = len(rows)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    coords = [_coords(r) for r in rows]
    for i in range(n):
        for j in range(i + 1, n):
            if _iou(coords[i], coords[j]) >= threshold:
                union(i, j)
    buckets: dict[int, list[dict]] = {}
    for i in range(n):
        buckets.setdefault(find(i), []).append(rows[i])
    return list(buckets.values())


def _filter_paralogs(
    rows: list[dict], *, overlap_iou: float = 0.5, include_invalid: bool = False
) -> tuple[list[dict], dict]:
    """Collapse paralog/duplicate hits to one row per (genome, locus).

    Returns (filtered_rows, stats) where stats has keys 'paralog_pairs' and
    'collapsed_dups'. Idempotent: 'paralog' is not a competing status, so a
    second pass over already-filtered rows changes nothing.

    Rules per (genome, locus) group:
      * 1 row                       -> unchanged.
      * >=2 competing+coord rows    -> cluster by IoU.
          - >=2 clusters (distinct loci) -> PARALOG: one representative row,
            status='paralog', allele_id='', note='paralog:N_distinct_hits@...'.
          - 1 cluster (overlapping)      -> keep best, drop the rest (collapsed dup).
      * exactly 1 competing+coord   -> keep it; non-competing/coordless rows
                                       in the group are dropped (Ð¿Ñ€Ð°Ð²ÐºÐ° #1/#4).
      * 0 competing+coord           -> group unchanged (e.g. only low_identity).
    """
    competing = set(COMPETING_STATUSES)
    if include_invalid:
        competing = competing | {"invalid"}

    # Group by (genome, locus), preserving first-seen order for determinism.
    groups: dict[tuple[str, str], list[dict]] = {}
    order: list[tuple[str, str]] = []
    for r in rows:
        key = (r.get("genome", ""), r.get("locus", ""))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)

    out: list[dict] = []
    stats = {"paralog_pairs": 0, "collapsed_dups": 0}

    for key in order:
        group = groups[key]
        if len(group) == 1:
            out.append(group[0])
            continue

        clusterable = [r for r in group if r.get("status", "") in competing and _valid_coords(r)]

        if len(clusterable) >= 2:
            clusters = _cluster_by_iou(clusterable, overlap_iou)
            if len(clusters) >= 2:
                # Distinct genomic loci -> paralog. One representative row.
                stats["paralog_pairs"] += 1
                rep = dict(_best_hit(clusterable))
                rep["status"] = "paralog"
                rep["allele_id"] = ""
                coords_str = ",".join(
                    f"{_best_hit(c)['genome_start']}-{_best_hit(c)['genome_end']}" for c in clusters
                )
                rep["note"] = f"paralog:{len(clusters)}_distinct_hits@{coords_str}"
                out.append(rep)
            else:
                # One physical locus from overlapping HSPs -> keep best.
                best = _best_hit(clusterable)
                out.append(best)
                stats["collapsed_dups"] += len(clusterable) - 1
                # Non-competing / coordless rows in this group are dropped.
        elif len(clusterable) == 1:
            # A single confident call wins; weaker/coordless rows are dropped.
            out.append(clusterable[0])
            stats["collapsed_dups"] += len(group) - 1
        else:
            out.append(_best_hit(group))
            stats["collapsed_dups"] += len(group) - 1

    return out, stats


def _row_list_to_dict(row_list: list) -> dict:
    """Map a RESULTS_HEADER-ordered list to a dict (lossless round-trip)."""
    return dict(zip(RESULTS_HEADER, row_list))


def _row_dict_to_list(row_dict: dict) -> list:
    """Map a dict back to a RESULTS_HEADER-ordered list."""
    return [row_dict.get(k, "") for k in RESULTS_HEADER]


def _rebuild_untyped(untyped: Path, rows: list[dict]) -> None:
    """Rebuild untyped.txt as a sorted, de-duplicated set of (genome, locus)
    pairs whose status is untypeable. Set-based -> no duplicates even after
    repeated stages (Ð¿Ñ€Ð°Ð²ÐºÐ° #6).
    """
    pairs: set[tuple[str, str]] = set()
    for r in rows:
        if r.get("status", "") in UNTYPEABLE_STATUSES:
            pairs.add((r.get("genome", ""), r.get("locus", "")))
    with open_write(untyped, "w") as f:
        f.write("genome\tlocus\n")
        for g, l in sorted(pairs):
            f.write(f"{g}\t{l}\n")


def stage_paralog_filter(
    results: Path, *, untyped: Path, overlap_iou: float = 0.5, include_invalid: bool = False
) -> dict:
    """In-place paralog filter on an existing results.tsv.

    Reads results.tsv, applies `_filter_paralogs`, rewrites results.tsv (so it
    carries at most one row per (genome, locus)), and rebuilds untyped.txt from
    the filtered rows. Returns the filter stats dict.
    """
    logger.info("=== Stage 8: paralog filter ===")
    with open_maybe_gzip(results) as f:
        reader = csv.DictReader(f, delimiter="\t")
        fieldnames = reader.fieldnames or RESULTS_HEADER
        rows = list(reader)
    logger.info("  Input rows: %d", len(rows))

    out, stats = _filter_paralogs(rows, overlap_iou=overlap_iou, include_invalid=include_invalid)

    # Keep the .gz suffix on the temp file when results is gzipped, so
    # open_write() compresses it; otherwise the atomic rename would land plain
    # text inside a .gz-named results file.
    _name_low = results.name.lower()
    gz = ""
    for _ext in (".gz", ".xz", ".bz2"):
        if _name_low.endswith(_ext):
            gz = _ext
            break
    tmp = results.with_name(results.stem + ".tmp" + gz)
    with open_write(tmp, "w") as f:
        w = csv.DictWriter(f, delimiter="\t", fieldnames=fieldnames)
        w.writeheader()
        for r in out:
            w.writerow({k: r.get(k, "") for k in fieldnames})
    tmp.replace(results)

    logger.info(
        "  Paralog pairs: %d, collapsed dups: %d", stats["paralog_pairs"], stats["collapsed_dups"]
    )
    logger.info("  Output rows: %d", len(out))

    _rebuild_untyped(untyped, out)
    return stats


def stage_profile_matrix(
    results: Path, ref_loci_csv: Path, matrix_out: Path, append_mode: bool = False
) -> None:
    """Build allele profile matrix: genomes x loci -> allele_id."""
    logger.info("=== Build allele profile matrix ===")
    results_path = results.resolve()

    loci_order: list[str] = []
    with open(ref_loci_csv, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("Locus"):
                continue
            vals = line.split("\t")
            if len(vals) > 1 and vals[1]:
                loci_order.append(vals[1])
    logger.info("  Schema loci: %d", len(loci_order))

    profile: dict[tuple[str, str], str] = {}
    genomes = set()
    with open_maybe_gzip(results_path) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            g = row["genome"].strip()
            l = row["locus"].strip()
            st = row["status"].strip()
            aid = row["allele_id"].strip()
            if st not in ("known", "registered") or not aid:
                continue
            profile[(g, l)] = aid
            genomes.add(g)

    logger.info("  Genomes to add: %d, typed pairs: %d", len(genomes), len(profile))

    genome_names = sorted(genomes)

    matrix_out.parent.mkdir(parents=True, exist_ok=True)

    file_exists = matrix_out.is_file() and matrix_out.stat().st_size > 0
    write_mode = "a" if append_mode else "w"

    with open_write(matrix_out, write_mode) as f:
        w = csv.DictWriter(f, delimiter="\t", fieldnames=["genome"] + loci_order)
        if not (append_mode and file_exists):
            w.writeheader()

        for g in genome_names:
            row = {"genome": g}
            for l in loci_order:
                row[l] = profile.get((g, l), "")
            w.writerow(row)


def _sha256_file(path: Path) -> str | None:
    """SHA-256 of a file, or None if unreadable/missing."""
    try:
        import hashlib

        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _input_sha256_by_genome(genome_files: list[Path]) -> dict[str, SequenceDigest]:
    """Return input FASTA SHA-256 keyed by staged genome name for candidate identity."""
    mapping: dict[str, SequenceDigest] = {}
    for path in genome_files:
        digest = _sha256_file(path)
        if digest:
            mapping[genome_stem(path)] = SequenceDigest(digest)
    return mapping


def _discover_resource_schema(ref_fasta: Path) -> dict[str, str]:
    required_fields = ("schema_code", "schema_name", "schema_fingerprint")
    for directory in (ref_fasta.parent, *ref_fasta.parent.parents):
        manifest_path = directory / "resource_manifest.json"
        if not manifest_path.is_file():
            continue

        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            message = f"invalid resource manifest {manifest_path}: {exc}"
            raise CgmlstError(message) from exc

        if not isinstance(raw_manifest, dict):
            message = f"resource manifest {manifest_path} must be a JSON object"
            raise CgmlstError(message)

        identity: dict[str, str] = {}
        for field in required_fields:
            value = raw_manifest.get(field)
            if not isinstance(value, str) or not value.strip():
                message = f"resource manifest {manifest_path} requires nonempty string {field}"
                raise CgmlstError(message)
            identity[field] = value
        identity["resource_manifest"] = str(manifest_path)
        return identity

    message = f"resource manifest is required near reference FASTA: {ref_fasta}"
    raise CgmlstError(message)


def _validation_metadata(run_params: dict) -> dict:
    final_validation = run_params.get("final_validation", "off")
    if final_validation not in ("off", "sample", "all"):
        message = (
            f"invalid final validation mode: {final_validation!r}; "
            "expected off, sample, or all"
        )
        raise CgmlstError(message)

    validation = {"mode": final_validation}
    if final_validation in ("sample", "all"):
        report_value = run_params.get("final_validation_report")
        if not report_value:
            message = "final validation report is required for sample/all validation"
            raise CgmlstError(message)
        try:
            report_path = Path(report_value)
        except TypeError as exc:
            message = "final validation report path is invalid"
            raise CgmlstError(message) from exc
        try:
            report_meta = _file_meta(report_path)
        except OSError as exc:
            message = f"final validation report is not readable: {report_path}"
            raise CgmlstError(message) from exc
        if (
            report_meta is None
            or report_meta["size_bytes"] <= 0
            or not report_meta.get("sha256")
        ):
            message = (
                "final validation report must be an existing nonempty hashable file: "
                f"{report_path}"
            )
            raise CgmlstError(message)
        validation["report"] = report_meta

    return validation


def _file_meta(path: Path) -> dict | None:
    """Size + sha256 + mtime_iso for a file (None if missing)."""
    if not path.is_file():
        return None
    from datetime import datetime

    st = path.stat()
    return {
        "path": str(path),
        "size_bytes": st.st_size,
        "mtime": datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(),
        "sha256": _sha256_file(path),
    }


def _results_summary(results: Path) -> dict | None:
    """Aggregate status counts from results.tsv."""
    if not results.is_file():
        return None
    from collections import Counter

    counts: Counter = Counter()
    genomes: set[str] = set()
    typed = 0

    try:
        with open_maybe_gzip(results) as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                st = row.get("status", "")
                counts[st] += 1
                genomes.add(row.get("genome", ""))
                if st in {"known", "registered"}:
                    typed += 1
    except Exception as e:
        logger.debug(f"Failed to read results for summary, returning None: {e}")
        return None

    total = sum(counts.values())
    return {
        "total_rows": total,
        "typed": typed,
        "typing_pct": round(typed / total * 100, 2) if total else 0.0,
        "genomes": len(genomes),
        "status_counts": dict(counts),
    }


def stage_manifest(
    results: Path,
    genome_files: list[Path],
    alleles_dir: Path,
    ref_fasta: Path,
    output_paths: dict[str, Path],
    manifest_out: Path,
    schema: str,
    run_params: dict,
) -> None:
    """Write a structured run manifest JSON (review #18).

    Captures pipeline version, run parameters, schema, sha256 of inputs
    (genomes, ref fasta, schema dir) and outputs (results, matrix, registry),
    typing summary derived from results.tsv, and per-stage file timings
    (best-effort, from file mtimes).
    """
    logger.info("=== Write run manifest ===")
    schema_identity = _discover_resource_schema(ref_fasta)
    if schema not in (
        schema_identity["schema_code"],
        schema_identity["schema_name"],
    ):
        message = (
            "schema identity conflict: "
            f"{schema!r} does not match {schema_identity['resource_manifest']}"
        )
        raise CgmlstError(message)

    validation = _validation_metadata(run_params)

    inputs = {
        "genomes": [{"path": str(p), "sha256": _sha256_file(p)} for p in genome_files],
        "ref_fasta": _file_meta(ref_fasta),
        "alleles_dir": {
            "path": str(alleles_dir),
            "fasta_count": len(list(alleles_dir.glob("*.fasta"))) if alleles_dir.is_dir() else 0,
        },
    }

    # Outputs (best-effort: only existing files)
    outputs: dict[str, dict | None] = {}
    for label, p in output_paths.items():
        outputs[label] = _file_meta(p) if p else None

    summary = _results_summary(results)

    manifest = {
        "pipeline": "cgmlst_run (LexicMap-based cgMLST)",
        "pipeline_version": PIPELINE_VERSION,
        "created_utc": datetime.now(UTC).isoformat(),
        "schema": schema,
        "run_params": run_params,
        "validation": validation,
        "inputs": inputs,
        "outputs": outputs,
        "results_summary": summary,
    }
    manifest["schema_identity"] = schema_identity

    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    with manifest_out.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    logger.info("  Manifest: %s", manifest_out)
    if summary:
        logger.info(
            "  Typing: %s typed / %s (%.2f%%), %d genomes",
            summary["typed"],
            summary["total_rows"],
            summary["typing_pct"],
            summary["genomes"],
        )


def stage_index(merged_dir: Path, index_dir: Path) -> None:
    logger.info("=== Stage 2: lexicmap index ===")
    run_lexicmap(["index", "-I", str(merged_dir), "-O", str(index_dir)], "index")


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 3 - search
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def stage_search(
    index_dir: Path,
    ref_fasta: Path,
    search_out: Path,
    min_identity: float = 90.0,
    min_qcov: float = 90.0,
    lexicmap_min_pident: float | None = None,
) -> None:
    logger.info("=== Stage 3: lexicmap search ===")

    # We apply a safety buffer to LexicMap bounds because LexicMap's fast pseudo-alignment
    # might slightly underestimate identity/coverage compared to our strict NW rescue later.
    lm_pident_source = (
        lexicmap_min_pident if lexicmap_min_pident is not None else min_identity - 5.0
    )
    lm_pident = max(0.0, lm_pident_source)
    lm_qcov = max(0.0, min_qcov - 10.0)
    logger.info(
        "  LexicMap thresholds: pident>=%.1f qcov>=%.1f; acceptance min_identity=%.1f",
        lm_pident,
        lm_qcov,
        min_identity,
    )

    run_lexicmap(
        [
            "search",
            "-d",
            str(index_dir),
            str(ref_fasta),
            "-o",
            str(search_out),
            "--min-qcov-per-hsp",
            f"{lm_qcov:.1f}",
            "--align-min-match-pident",
            f"{lm_pident:.1f}",
            "-a",
        ],
        "search",
    )


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 4 - subseq
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def stage_subseq(index_dir: Path, search_out: Path, subseq_out: Path) -> None:
    logger.info("=== Stage (optional): lexicmap utils subseq ===")
    run_lexicmap(
        [
            "utils",
            "subseq",
            "-d",
            str(index_dir),
            "-f",
            str(search_out),
            "-o",
            str(subseq_out),
        ],
        "subseq",
    )


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 5 - type
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def load_allele_lmdb(alleles_dir: Path, locus: str) -> LmdbLookup | None:
    """Open the canonical LMDB for a locus as an mmap-backed point-lookup
    (review #5). Returns an LmdbLookup (with a dict-like `.get(md5, default)`)
    or None if the LMDB is missing/unreadable.

    Previously this read the WHOLE cursor into a Python dict (~3.6M entries
    across 1861 loci, hundreds of MB in RAM). The whole point of LMDB is O(1)
    point-lookup via mmap without loading - so we now keep the env open and
    query point-wise. Memory footprint drops from hundreds of MB to mmap
    pages that the OS evicts on demand.
    """
    db_dir = alleles_dir / f"{locus}.lmdb"
    if not db_dir.is_dir():
        return None
    try:
        return LmdbLookup(db_dir)
    except Exception as e:
        logger.debug(f"Failed to open LMDB lookup for locus, returning None: {e}")
        return None


class LmdbLookup:
    """Thin wrapper over an open read-only LMDB env that mimics the
    `dict.get(key, default)` interface used throughout the pipeline.

    Point-lookup via mmap - no full cursor scan. Safe to share across many
    `txn.get()` calls. Call `.close()` when done (or rely on GC/__del__).
    """

    def __init__(self, db_dir: Path, readonly: bool = True):
        import lmdb

        self._env = lmdb.open(
            str(db_dir), readonly=readonly, lock=False, max_readers=512, readahead=False
        )

    def get(self, key: str, default=None):
        """Return allele_id for md5_hex `key`, or `default` if absent.

        A new short-lived read txn is opened per call - LMDB read txns are
        cheap and thread-safe under readers=true. Internal `__` keys
        (metadata like __COUNT__) are not exposed as allele ids.
        """
        if key.startswith("__"):
            return default
        with self._env.begin() as txn:
            val = txn.get(key.encode("ascii"))
            if val is None:
                return default
            return val.decode("ascii")

    def close(self) -> None:
        env = getattr(self, "_env", None)
        if env is None:
            return
        try:
            env.close()
        except Exception:
            pass

    def __del__(self):
        # Guard against exceptions during interpreter teardown: module globals
        # (e.g. the lmdb module) may already be gone, and __init__ may not have
        # assigned _env if construction failed. Silence everything here - a
        # noisy traceback from __del__ on shutdown is worse than a leaked fd.
        try:
            self.close()
        except Exception:
            pass


# â”€â”€ Novel-allele overlay layer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# The canonical schema downloaded from cgmlst.org (alleles_dir/*.fasta + *.lmdb)
# is treated as IMMUTABLE. Novel alleles discovered by --register-novel are
# written into a separate overlay directory instead, so:
#   * the canonical schema is never mutated (review #3),
#   * re-running on the same genomes yields the same allele IDs (idempotence),
#   * two labs starting from the same schema stay numerically compatible.
#
# Overlay layout mirrors the canonical one:
#   novel_overlay/
#     SACOL0001.fasta      â† appended novel alleles for SACOL0001
#     SACOL0001.lmdb/      â† {md5(seq) -> overlay_id} for the same locus
#     SACOL0001.meta.json  â† {max_canonical_id, next_id} bookkeeping
#
# Overlay IDs are assigned as <canonical_max_id> + k, starting at k=1.
# Because lookup always tries canonical first then overlay, an overlay allele
# can never collide with a canonical one. Within the overlay, IDs are
# monotonically incremented and an md5->id map guarantees that the same
# sequence always gets the same overlay ID (idempotence across runs).

NOVEL_OVERLAY_MAP_SIZE = 50_000_000


def overlay_fasta_path(overlay_dir: Path, locus: str) -> Path:
    return overlay_dir / f"{locus}.fasta"


def overlay_lmdb_dir(overlay_dir: Path, locus: str) -> Path:
    return overlay_dir / f"{locus}.lmdb"


def overlay_meta_path(overlay_dir: Path, locus: str) -> Path:
    return overlay_dir / f"{locus}.meta.json"


def canonical_max_allele_id(alleles_dir: Path, locus: str) -> int:
    """Highest numeric allele ID in the canonical FASTA for a locus (0 if none).

    Reads only FASTA headers - does not load sequences - so it is fast even
    for loci with thousands of alleles.
    """
    fasta = alleles_dir / f"{locus}.fasta"
    if not fasta.is_file():
        return 0
    max_id = 0
    with open(fasta, encoding="utf-8") as f:
        for line in f:
            if not line.startswith(">"):
                continue
            header = line[1:].strip()
            # cgmlst.org FASTA headers are bare integers ("1", "2", ...).
            # Older code also produced ">LOCUS_allele_NNN"; handle both.
            for tok in (header, header.rsplit("_", 1)[-1]):
                try:
                    max_id = max(max_id, int(tok))
                    break
                except ValueError:
                    continue
    return max_id


def overlay_load_meta(overlay_dir: Path, locus: str) -> dict:
    """Read overlay bookkeeping JSON, creating defaults if absent."""
    import json

    meta_path = overlay_meta_path(overlay_dir, locus)
    if meta_path.is_file():
        try:
            with open(meta_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    # Default: next overlay allele = canonical_max + 1
    return {
        "canonical_max_id": 0,  # filled on first registration
        "next_overlay_offset": 1,  # k for the next novel allele
    }


def overlay_save_meta(overlay_dir: Path, locus: str, meta: dict) -> None:
    import json

    overlay_dir.mkdir(parents=True, exist_ok=True)
    meta_path = overlay_meta_path(overlay_dir, locus)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def overlay_open_lmdb(overlay_dir: Path, locus: str, write: bool = False):
    """Open (creating if needed) the overlay LMDB for a locus.

    `readahead=False` keeps RSS low for point-lookups (matches LmdbLookup);
    `writemap=write` allows in-place updates only when writing.
    """
    import lmdb

    overlay_dir.mkdir(parents=True, exist_ok=True)
    db_dir = overlay_lmdb_dir(overlay_dir, locus)
    return lmdb.open(
        str(db_dir),
        map_size=NOVEL_OVERLAY_MAP_SIZE,
        max_dbs=1,
        subdir=True,
        readonly=not write,
        lock=False,
        writemap=write,
        readahead=False,
    )


def overlay_lookup_fasta(overlay_dir: Path, locus: str, md5_hex: str) -> str:
    fasta = overlay_fasta_path(overlay_dir, locus)
    if not fasta.is_file():
        return ""
    header = ""
    seq_parts: list[str] = []
    with open(fasta, encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header and seq_parts:
                    seq = "".join(seq_parts).upper()
                    if hashlib.md5(seq.encode("ascii")).hexdigest() == md5_hex:
                        return header.split(maxsplit=1)[0]
                header = line[1:].strip()
                seq_parts = []
                continue
            seq_parts.append(line)
    if header and seq_parts:
        seq = "".join(seq_parts).upper()
        if hashlib.md5(seq.encode("ascii")).hexdigest() == md5_hex:
            return header.split(maxsplit=1)[0]
    return ""


def overlay_lookup(overlay_dir: Path, locus: str, md5_hex: str) -> str:
    """Return overlay allele_id for md5_hex, or '' if not registered.

    Opens the overlay LMDB point-wise when present. If LMDB is disabled or
    missing, falls back to scanning the overlay FASTA. Idempotent: returns the
    same overlay ID for the same sequence across runs.
    Utilizes global _worker_overlay_env_cache to avoid repeated env open/close.
    """
    if overlay_lmdb_dir(overlay_dir, locus).is_dir():
        try:
            env = _worker_overlay_env_cache.get(locus)
            if env is None:
                env = overlay_open_lmdb(overlay_dir, locus, write=False)
                _worker_overlay_env_cache[locus] = env

            with env.begin() as txn:
                val = txn.get(md5_hex.encode("ascii"))
                if val is not None:
                    result = val.decode("ascii")
                else:
                    result = ""
            if result:
                return result
        except Exception:
            pass
    return overlay_lookup_fasta(overlay_dir, locus, md5_hex)


def _try_reclaim_stale_lock(lock_dir: Path, owner_file: Path, stale_after: float) -> bool:
    """Reclaim an abandoned overlay lock dir, returning True if it was removed.

    Conservative: only reclaims when BOTH conditions hold -
      * the lock dir's age exceeds `stale_after`, AND
      * the recorded owner pid is no longer alive (or owner.json is missing,
        in which case age alone governs).
    Any ambiguity (unreadable owner, young lock, live pid) leaves the lock
    untouched so a healthy concurrent holder is never disturbed.
    """
    import json

    try:
        age = time.time() - lock_dir.stat().st_mtime
    except OSError:
        return False  # lock vanished - caller's next mkdir will succeed
    if age < stale_after:
        return False
    owner_alive = False
    if owner_file.is_file():
        try:
            with open(owner_file, encoding="utf-8") as f:
                pid = int(json.load(f).get("pid", -1))
            owner_alive = _pid_alive(pid)
        except Exception:
            # Unreadable owner metadata on an old lock: treat as abandoned.
            owner_alive = False
    if owner_alive:
        return False
    # Best-effort teardown of the stale lock dir.
    try:
        if owner_file.exists():
            owner_file.unlink()
        os.rmdir(lock_dir)
        logger.warning("  Reclaimed stale novel-overlay lock (age %.0fs): %s", age, lock_dir)
        return True
    except OSError:
        return False


def _pid_alive(pid: int) -> bool:
    """Best-effort check whether a process id is currently alive.

    Cross-platform: on POSIX uses os.kill(pid, 0); on Windows probes via
    OpenProcess. Any uncertainty errs towards 'alive' (returns True) so we
    never reclaim a lock that might still be held.
    """
    if pid <= 0:
        return True
    try:
        if os.name == "nt":
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but we cannot signal it (different owner) -> alive.
        return True
    except Exception:
        return True


def _novel_overlay_lock(overlay_dir: Path, timeout: float = 60.0, stale_after: float = 300.0):
    """Context manager guarding the novel-allele write critical section.

    Novel registration (register_novel_allele) performs a non-atomic
    read-modify-write across FOUR files (overlay FASTA, overlay LMDB,
    meta.json, novel_alleles.tsv). Within a single pipeline run there is no
    concurrency (stage_type registers sequentially, pass2/pass3/qc_rescue are
    single-threaded), but two parallel runs against the same --novel-overlay-dir
    would otherwise be able to assign the SAME overlay offset to two different
    sequences. This lock serializes the critical section across processes.

    Implementation: atomic os.mkdir as a cross-platform mutex (works on every
    filesystem without third-party packages; os.mkdir is atomic per POSIX and
    Win32 semantics). Lock dir is created once at the top of the overlay tree.

    Stale-lock recovery: a process killed (SIGKILL) inside the critical section
    would otherwise leave the lock dir forever, hanging every later run until
    `timeout`. We write owner metadata (pid + mtime) into the lock dir; when we
    fail to acquire, we reclaim the lock if it is older than `stale_after` AND
    its owner pid is no longer alive.
    """
    import contextlib
    import json

    @contextlib.contextmanager
    def _cm():
        overlay_dir.mkdir(parents=True, exist_ok=True)
        lock_dir = overlay_dir / ".novel.lock"
        deadline = time.monotonic() + timeout
        sleep_for = 0.05
        acquired = False
        owner_file = lock_dir / "owner.json"
        # Spin until we acquire; os.mkdir raises FileExistsError if taken.
        while not acquired:
            try:
                os.mkdir(lock_dir)
                acquired = True
                # Record owner so a crashed holder can be detected later.
                try:
                    with open(owner_file, "w", encoding="utf-8") as of:
                        json.dump({"pid": os.getpid(), "acquired_utc": time.time()}, of)
                except Exception:
                    pass
            except FileExistsError:
                # Try to reclaim a stale lock left by a crashed process.
                if _try_reclaim_stale_lock(lock_dir, owner_file, stale_after):
                    continue  # retry mkdir immediately
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"Could not acquire novel-allele lock {lock_dir} "
                        f"within {timeout:.0f}s; another cgmlst run may be "
                        f"writing to the same overlay directory."
                    )
                time.sleep(sleep_for)
                sleep_for = min(sleep_for * 1.5, 1.0)
        try:
            yield
        finally:
            # Only release OUR lock. If we never acquired it (timed out above)
            # we must not delete a lock owned by another process.
            if acquired:
                try:
                    if owner_file.exists():
                        owner_file.unlink()
                except OSError:
                    pass
                try:
                    os.rmdir(lock_dir)
                except OSError:
                    # Best-effort cleanup; a stale lock dir is recoverable on
                    # the next run only if empty, which it always is here.
                    pass

    return _cm()


def load_locus_info(
    alleles_dir: Path, locus: str, max_scan: int = 20, novel_trust_catalog_qc: bool = True
) -> LocusInfo:
    """Parse locus .fasta -> collect codons and decide Full-CDS vs Fragment.

    Schema rule (see ideology.md Â§3.7): a locus is "Full CDS" if **at least one**
    allele has a valid start codon (ATG/GTG/TTG) AND stop codon (TAA/TAG/TGA)
    on the same strand. To balance accuracy vs speed we scan up to `max_scan`
    first alleles: we collect start/stop triplets from all of them, and stop
    early as soon as a full-CDS allele is found. If none of the scanned alleles
    qualifies, the locus is treated as a fragment (codon checks -> SKIP).

    Start/stop triplets are collected from both strands of each scanned allele
    (forward + reverse complement), matching the strand-aware codon checks in
    `qc_extracted`.

    Scanning several alleles (instead of only allele 1) closes review #2: a
    locus whose allele 1 is a fragment but a later allele is a complete CDS is
    no longer misclassified as a fragment.

    When `novel_trust_catalog_qc` is True (default), we additionally run each
    scanned cataloged allele through `qc_extracted` and collect the set of QC
    check names that at least one cataloged allele FAILs. Novel alleles with
    these same defects are then accepted (the catalog is the authority - it
    already tolerates the defect). This removes the "double standards" where a
    cataloged allele with an internal stop codon is trusted but the identical
    sequence as novel is rejected. To reliably detect cataloged defects (which
    may sit far from allele 1) the scan window is widened (default 500) and
    stops early once the primary defect (internal stop) is found.
    """
    RELAXED_SCAN_WINDOW = 500  # large enough to reach cataloged defects
    # The expensive check is qc_no_internal_stop (full scan of in-frame codons
    # per allele). It is also the most common cataloged defect. Once we find it
    # (or any other defect), we have enough to relax that check for novel
    # alleles of this locus-so we stop scanning for defects. The cheap checks
    # (in_frame, ambig, codon membership) are still inspected for the alleles
    # we already read on the way.
    RELAXED_PRIMARY_CHECK = "qc_no_internal_stop"
    fasta = alleles_dir / f"{locus}.fasta"
    starts: set[str] = set()
    stops: set[str] = set()
    is_full = False
    allele_lengths: set[int] = set()
    relaxed: set[str] = set()
    # Break threshold for the scan loop. When trust-catalog-qc is ON, we scan
    # the larger window so cataloged defects (which may live in later alleles)
    # are captured. When OFF, keep the original small window for speed.
    scan_cap = max(max_scan, RELAXED_SCAN_WINDOW) if novel_trust_catalog_qc else max_scan

    def _relax_from_allele(seq: str, seq_rc: str, use_rc: bool) -> None:
        """Inspect one cataloged allele and add any FAILing check names to
        `relaxed`. Inline version - avoids building a full QC dict. `use_rc`
        is True only when the RC strand is the coding strand (matches
        qc_extracted's orientation logic).
        """
        check_seq = seq_rc if use_rc else seq
        # qc_no_ambig
        if "qc_no_ambig" not in relaxed:
            for c in seq:
                if c not in "ATGC":
                    relaxed.add("qc_no_ambig")
                    break
        # qc_in_frame
        if "qc_in_frame" not in relaxed and len(seq) % 3 != 0:
            relaxed.add("qc_in_frame")
        # qc_start_codon / qc_stop_codon - checked against the starts/stops
        # accumulated SO FAR (cataloged alleles whose codons haven't been seen
        # yet). These can legitimately FAIL for rare codons.
        if "qc_start_codon" not in relaxed and check_seq[:3] not in starts:
            relaxed.add("qc_start_codon")
        if "qc_stop_codon" not in relaxed and check_seq[-3:] not in stops:
            relaxed.add("qc_stop_codon")
        # qc_no_internal_stop - the expensive one. Only run if not yet found.
        if RELAXED_PRIMARY_CHECK not in relaxed and len(check_seq) >= 6:
            for i in range(3, len(check_seq) - 3, 3):
                if check_seq[i : i + 3] in STOP_CODONS:
                    relaxed.add(RELAXED_PRIMARY_CHECK)
                    break

    ref_length = 0
    if fasta.is_file():
        with open(fasta, encoding="utf-8") as f:
            scanned = 0
            seq_lines: list[str] = []
            primary_found = False
            for line in f:
                line = line.rstrip("\n")
                if line.startswith(">"):
                    if seq_lines:
                        scanned += 1
                        seq = "".join(seq_lines).upper()
                        if seq:
                            allele_lengths.add(len(seq))
                            if ref_length == 0:
                                ref_length = len(seq)
                            seq_rc = rc(seq)
                            # Orientation: prefer strand with start+stop.
                            fwd_full = seq[:3] in START_CODONS and seq[-3:] in STOP_CODONS
                            rc_full = seq_rc[:3] in START_CODONS and seq_rc[-3:] in STOP_CODONS
                            use_rc = (not fwd_full) and rc_full
                            for s in (seq, seq_rc):
                                starts.add(s[:3])
                                stops.add(s[-3:])
                                if s[:3] in START_CODONS and s[-3:] in STOP_CODONS:
                                    is_full = True
                            if novel_trust_catalog_qc:
                                _relax_from_allele(seq, seq_rc, use_rc)
                                # Primary defect (internal-stop) drives the
                                # expensive scan. Once found, we keep reading
                                # only as long as the codon-statistics window
                                # isn't full (is_full+max_scan), then stop.
                                if RELAXED_PRIMARY_CHECK in relaxed:
                                    primary_found = True
                        seq_lines = []
                        # Stop scanning once: (a) primary defect found AND we
                        # have enough codon statistics (is_full+max_scan), or
                        # (b) we hit the full scan_cap without finding it.
                        if (primary_found and is_full and scanned >= max_scan) or (
                            scanned >= scan_cap
                        ):
                            break
                    continue
                seq_lines.append(line.strip())
            # last allele in the file (no trailing ">" line). Always count
            # it for lengths/codons - the main loop would have done so if a
            # trailing ">" existed; skipping it here (the old guard) dropped
            # the final allele's length, breaking valid_lengths completeness.
            if seq_lines:
                seq = "".join(seq_lines).upper()
                if seq:
                    allele_lengths.add(len(seq))
                    if ref_length == 0:
                        ref_length = len(seq)
                    seq_rc = rc(seq)
                    fwd_full = seq[:3] in START_CODONS and seq[-3:] in STOP_CODONS
                    rc_full = seq_rc[:3] in START_CODONS and seq_rc[-3:] in STOP_CODONS
                    use_rc = (not fwd_full) and rc_full
                    for s in (seq, seq_rc):
                        starts.add(s[:3])
                        stops.add(s[-3:])
                        if s[:3] in START_CODONS and s[-3:] in STOP_CODONS:
                            is_full = True
                    if novel_trust_catalog_qc:
                        _relax_from_allele(seq, seq_rc, use_rc)

    starts = starts or START_CODONS
    stops = stops or STOP_CODONS

    valid_lengths: set[int] = set()
    for l in allele_lengths:
        for offset in range(-9, 10):
            valid_lengths.add(l + offset)

    return LocusInfo(
        starts, stops, is_full, allele_lengths, valid_lengths, frozenset(relaxed), ref_length
    )


def load_all_allele_lengths(alleles_dir: Path, locus: str) -> set[int]:
    fasta = alleles_dir / f"{locus}.fasta"
    lengths: set[int] = set()
    if fasta.is_file():
        with open(fasta, encoding="utf-8") as f:
            current_len = 0
            for line in f:
                line = line.strip()
                if not line:
                    continue
                if line.startswith(">"):
                    if current_len > 0:
                        lengths.add(current_len)
                        current_len = 0
                else:
                    current_len += len(line)
            if current_len > 0:
                lengths.add(current_len)
    valid: set[int] = set()
    for l in lengths:
        for offset in range(-9, 10):
            valid.add(l + offset)
    return valid


def register_novel_allele(
    alleles_dir: Path,
    locus: str,
    seq: str,
    md5v: str,
    genome: str,
    pident: float,
    qcov: float,
    novel_registry: Path | None = None,
    min_divergence_warn: float = 70.0,
    _cache: dict | None = None,
    overlay_dir: Path | None = None,
    write_lmdb: bool = True,
) -> tuple[int, str]:
    """Register a novel allele in the OVERLAY layer (review #3) and
    cache-friendly way (review #6).

    The canonical schema (alleles_dir/*.fasta + *.lmdb) is NEVER mutated.
    Instead the novel allele is written to overlay_dir:
      * overlay_dir/{locus}.fasta   - appended novel sequence
      * overlay_dir/{locus}.lmdb    - {md5(seq) -> overlay_id} (optional)
      * overlay_dir/{locus}.meta.json - {canonical_max_id, next_overlay_offset}

    Overlay IDs are canonical_max_id + offset (offset starts at 1). The same
    sequence (same md5) always resolves to the same overlay ID across runs -
    so re-running on the same genomes is idempotent.

    Returns (overlay_allele_id, warning_message). If the sequence is already
    registered in the overlay (idempotent re-entry), returns its existing ID.

    The `_cache` stores only allele 1 of the locus + canonical max_id + overlay
    meta (review #6: do not cache all thousands of sequences).
    """
    from datetime import date

    warning = ""

    # â”€â”€ 0. Resolve overlay dir (default: ./novel_overlay) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if overlay_dir is None:
        overlay_dir = alleles_dir.parent / "novel_overlay"
    overlay_dir.mkdir(parents=True, exist_ok=True)

    # C5: use shared helper (cleanliness)
    _ensure_portable_overlay(overlay_dir)

    # â”€â”€ 1. Cache: allele 1 (reference) + canonical max id + overlay meta â”€â”€â”€â”€
    if _cache and locus in _cache:
        cached = _cache[locus]
        allele1_seq = cached["allele1"]
        canonical_max = cached["canonical_max"]
        meta = cached["meta"]
    else:
        allele1_seq = ""
        canonical_fasta = alleles_dir / f"{locus}.fasta"
        if canonical_fasta.is_file():
            # Read ONLY the first allele (review #6).
            seq_lines: list[str] = []
            with open(canonical_fasta, encoding="utf-8") as f:
                f.readline()  # first header
                for line in f:
                    if line.startswith(">"):
                        break
                    seq_lines.append(line.strip())
            allele1_seq = "".join(seq_lines).upper()
        canonical_max = canonical_max_allele_id(alleles_dir, locus)
        meta = overlay_load_meta(overlay_dir, locus)
        # Pin canonical_max on first registration so overlay IDs are stable
        # even if the canonical schema is later refreshed.
        if meta.get("canonical_max_id", 0) == 0:
            meta["canonical_max_id"] = canonical_max
        if _cache is not None:
            _cache[locus] = {
                "allele1": allele1_seq,
                "canonical_max": canonical_max,
                "meta": meta,
            }

    # â”€â”€ 2. Idempotence: if md5 already in overlay, reuse the existing ID â”€â”€â”€â”€
    existing = overlay_lookup(overlay_dir, locus, md5v)
    if existing:
        return int(existing), warning

    # â”€â”€ 3. Divergence check vs allele 1 (reference) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Review #15: compare against allele 1 specifically (the reference),
    # not "the first allele within Â±9bp of length". Allele 1 is the canonical
    # reference of the locus.
    #
    # Metric: real GLOBAL alignment identity (Needleman-Wunsch) via parasail,
    # NOT positional zip. Positional zip is destroyed by any early indel: a
    # single 1bp insertion near the start shifts every downstream base and the
    # positional count collapses even for an otherwise-identical sequence. The
    # stats-enabled NW result exposes `matches` and `length`, giving true
    # identity = matches / alignment_length * 100. Identity is computed on both
    # strands and the maximum is reported.
    best_identity = 0.0
    if allele1_seq and parasail is not None:
        matrix = _ensure_parasail_matrix()
        seq_rc_val = rc(seq)
        for cand in (seq, seq_rc_val):
            res = parasail.nw_stats(
                allele1_seq, cand, PARASAIL_GAP_OPEN, PARASAIL_GAP_EXTEND, matrix
            )  # type: ignore
            alen = getattr(res, "length", 0)
            if alen > 0:
                best_identity = max(best_identity, res.matches / alen * 100)  # type: ignore
        if (
            parasail is not None
            and best_identity < min_divergence_warn
            and pident < min_divergence_warn
        ):
            warning = (
                f"WARNING: identity={best_identity:.1f}% vs allele 1 "
                f"(threshold {min_divergence_warn}%). Possible mis-alignment "
                f"or contamination / variable locus."
            )

    # â”€â”€ 4-8. Critical section: assign overlay ID + persist (process-safe) â”€â”€â”€
    # Serialized across processes via the atomic-mkdir lock so two parallel
    # runs against the same --novel-overlay-dir cannot assign the same offset
    # to two different sequences. Idempotence is RE-checked inside the lock
    # (double-checked locking): a concurrent process may have registered this
    # same md5 while we were waiting, in which case we reuse its ID.
    with _novel_overlay_lock(overlay_dir):
        existing = overlay_lookup(overlay_dir, locus, md5v)
        if existing:
            return int(existing), warning

        # Re-read meta from disk (a concurrent process may have bumped offset).
        meta = overlay_load_meta(overlay_dir, locus)
        if meta.get("canonical_max_id", 0) == 0:
            meta["canonical_max_id"] = canonical_max

        # â”€â”€ 4. C5: call portable register for ID assignment (SHA primary, collision aware)
        p_id, p_warn = portable_register_novel_allele(
            locus, seq, base_dir=str(overlay_dir), alleles_dir=alleles_dir
        )
        used_portable_id = False
        if p_id:
            new_id = int(p_id) if str(p_id).isdigit() else p_id
            if p_warn:
                warning = (warning + " " + p_warn).strip() if warning else p_warn
            offset = int(
                meta.get("next_overlay_offset", 1)
            )  # for subsequent meta bump (narrow compat)
            used_portable_id = True
        else:
            # fallback
            offset = int(meta.get("next_overlay_offset", 1))
            canonical_max_pinned = int(meta.get("canonical_max_id", canonical_max))
            new_id = canonical_max_pinned + offset

        # â”€â”€ 5. Append to overlay FASTA (skip if portable provided the ID, to avoid duplicate block;
        # portable already wrote the basic >id\nseq entry; runner still records metadata in TSV)
        if not used_portable_id:
            ofasta = overlay_fasta_path(overlay_dir, locus)
            fasta_header = (
                f">{new_id} [novel from {genome} date={date.today().isoformat()} locus={locus}]"
            )
            with open(ofasta, "a", encoding="utf-8") as f:
                f.write(f"{fasta_header}\n")
                f.writelines(seq[i : i + 60] + "\n" for i in range(0, len(seq), 60))

        # C5 wiring: populate portable global stores so get_global_allele_id (SHA)
        # immediately sees the newly registered novel (FASTA is truth).
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:
            # best-effort; the legacy overlay path still functions
            pass

        # â”€â”€ 6. Append to overlay LMDB (optional) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        if write_lmdb:
            try:
                clear_worker_overlay_cache(
                    locus
                )  # close readonly env before write-open (Windows LMDB)
                env = overlay_open_lmdb(overlay_dir, locus, write=True)
                with env.begin(write=True) as txn:
                    txn.put(md5v.encode("ascii"), str(new_id).encode("ascii"))
                env.close()
            except Exception as e:
                logger.warning("  Failed to update overlay LMDB for %s: %s", locus, e)

        # â”€â”€ 7. Bump overlay meta (next offset) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        meta["next_overlay_offset"] = offset + 1
        overlay_save_meta(overlay_dir, locus, meta)
        if _cache is not None and locus in _cache:
            _cache[locus]["meta"] = meta

        # â”€â”€ 8. Append to novel registry TSV â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        if novel_registry:
            file_exists = novel_registry.is_file()
            with open(novel_registry, "a", encoding="utf-8") as f:
                if not file_exists:
                    f.write("locus\tallele_id\tgenome\tpident\tqcov\tlength\tmd5\tdate\twarning\n")
                f.write(
                    f"{locus}\t{new_id}\t{genome}\t{pident:.1f}\t{qcov:.1f}\t"
                    f"{len(seq)}\t{md5v}\t{date.today().isoformat()}\t{warning}\n"
                )

    return new_id, warning


def qc_extracted(
    seq: str,
    qlen: int,
    qstart: int,
    qend: int,
    locus_starts: set[str],
    locus_stops: set[str],
    is_full_cds: bool,
    valid_lengths: set[int] | None = None,
    relaxed_checks: frozenset[str] = frozenset(),
) -> dict:
    """Run QC checks on extracted allele sequence.
    For fragment loci (is_full_cds=False): skip codon checks (reading frame undefined).

    `relaxed_checks` (review #19 "trust-catalog-qc"): a set of QC check names
    that at least one cataloged allele of this locus FAILs. When a check name
    is in this set and would otherwise FAIL for a novel candidate, it is
    downgraded to "PASS:catalog_relaxed" - the catalog already tolerates the
    defect, so we accept the same defect in novel alleles (no double standards).
    Cataloged (known) alleles are unaffected: their status is always 'known'.
    """
    out: dict[str, str] = {}

    # 1. Query coverage
    out["qc_query_covered"] = (
        "PASS" if qstart == 1 and qend == qlen else f"FAIL:{qstart}-{qend}/1-{qlen}"
    )

    diff = abs(len(seq) - qlen)
    out["qc_len_ok"] = "PASS" if diff <= 9 else f"FAIL:diff={diff}bp"

    # 3. No ambiguous bases
    bad = set(seq) - {"A", "T", "G", "C"}
    out["qc_no_ambig"] = "PASS" if not bad else f"FAIL:{','.join(sorted(bad))}"

    # 4. In frame
    out["qc_in_frame"] = "PASS" if len(seq) % 3 == 0 else f"FAIL:len={len(seq)},mod={len(seq) % 3}"

    # 5-7. Codon checks - full CDS only
    if is_full_cds:
        seq_rc = rc(seq)
        use_rc = False
        # Determine orientation: prefer strand with real start+stop codons
        fwd_full = seq[:3] in START_CODONS and seq[-3:] in STOP_CODONS
        rc_full = seq_rc[:3] in START_CODONS and seq_rc[-3:] in STOP_CODONS
        if not fwd_full and rc_full:
            use_rc = True
        check_seq = seq_rc if use_rc else seq

        # For codon checks: use full locus_starts/stops from DB (both strands)
        start_ok = check_seq[:3] in locus_starts
        stop_ok = check_seq[-3:] in locus_stops
        out["qc_start_codon"] = (
            "PASS" if start_ok else f"FAIL:fwd={seq[:3]},rc={seq_rc[:3]} not in db"
        )
        out["qc_stop_codon"] = (
            "PASS" if stop_ok else f"FAIL:fwd={seq[-3:]},rc={seq_rc[-3:]} not in db"
        )

        internal = []
        if len(check_seq) >= 6:
            for i in range(3, len(check_seq) - 3, 3):
                if check_seq[i : i + 3] in STOP_CODONS:
                    internal.append(f"{'rc' if use_rc else 'fwd'}@{i}:{check_seq[i : i + 3]}")
        out["qc_no_internal_stop"] = (
            "PASS"
            if not internal
            else f"FAIL:{','.join(internal[:5])}{'...' if len(internal) > 5 else ''}"
        )
    else:
        out["qc_start_codon"] = "SKIP:fragment"
        out["qc_stop_codon"] = "SKIP:fragment"
        out["qc_no_internal_stop"] = "SKIP:fragment"

    # Apply catalog-relaxed checks: downgrade a FAIL to PASS:catalog_relaxed
    # when the catalog itself tolerates the defect (no double standards).
    if relaxed_checks:
        for check_name, val in out.items():
            if check_name == "qc_overall":
                continue
            if check_name in relaxed_checks and val.startswith("FAIL"):
                out[check_name] = "PASS:catalog_relaxed"

    # Overall
    fails = sum(1 for v in out.values() if v.startswith("FAIL"))
    out["qc_overall"] = "PASS" if fails == 0 else "FAIL"
    return out


def extract_with_nw_edge_extension(
    genome_seq: str,
    sstart: int,
    send: int,
    sstr: str,
    qlen: int,
    qstart: int,
    qend: int,
    ref_seq: str,
    edge_threshold: int = NW_EDGE_THRESHOLD,
    flank_margin: int = NW_EDGE_FLANK_MARGIN,
) -> tuple[str, bool, int, int] | None:
    if parasail is None or not ref_seq or len(ref_seq) != qlen:
        return None

    left_deficit = qstart - 1
    right_deficit = qlen - qend
    extend_left = 0 < left_deficit < edge_threshold
    extend_right = 0 < right_deficit < edge_threshold
    if not extend_left and not extend_right:
        return None
    if left_deficit >= edge_threshold or right_deficit >= edge_threshold:
        return None

    left_extra = left_deficit + flank_margin if extend_left else 0
    right_extra = right_deficit + flank_margin if extend_right else 0
    if sstr == "-":
        low_extra = right_extra
        high_extra = left_extra
    else:
        low_extra = left_extra
        high_extra = right_extra

    window_start = max(1, sstart - low_extra)
    window_end = min(len(genome_seq), send + high_extra)
    cand = genome_seq[window_start - 1 : window_end]
    if sstr == "-":
        cand = rc(cand)
    if not cand:
        return None

    matrix = _ensure_parasail_matrix()
    if matrix is None:
        return None
    trace = parasail.nw_trace(cand, ref_seq, PARASAIL_GAP_OPEN, PARASAIL_GAP_EXTEND, matrix)  # type: ignore
    cigar = _cigar_str(trace)

    projected = _project_query_to_reference(cand, cigar)
    if (
        projected.had_ref_deletion
        or not projected.sequence
        or projected.first_query_pos < 0
        or projected.last_query_pos < 0
    ):
        return None

    start, end = _projected_genome_bounds(
        window_start, window_end, sstr, projected.first_query_pos, projected.last_query_pos
    )
    extended = start != sstart or end != send
    return projected.sequence, extended, start, end


def extract_with_edge_extension(
    genome_seq: str,
    sstart: int,
    send: int,
    sstr: str,
    qlen: int,
    qstart: int,
    qend: int,
    locus_starts: set[str],
    locus_stops: set[str],
) -> tuple[str, bool, int, int]:
    """Extract allele with iterative, **strand-aware** edge extension (review #4).

    Extends only the truncated reference ends:
      * left_truncated  (qstart > 1)        -> recover the reference 5' (start codon)
      * right_truncated (qend  < qlen)      -> recover the reference 3' (stop codon)
    Tries Â±3/Â±6/Â±9 bp increments to match start/stop codons from the DB.

    Strand awareness: LexicMap always reports sstart < send; orientation lives
    only in `sstr`. After reverse-complement, the reference 5' end maps to:
      * `+` strand -> the LOW genome coord (sstart)
      * `-` strand -> the HIGH genome coord (send)
    so the genome direction we must extend to recover the reference 5' depends
    on the strand. The previous code always extended `sstart - ext` for "left",
    which on the minus strand extended the WRONG reference end (3'/stop side)
    and silently dropped minus-strand left-truncated hits.

    Returns (seq, extended, start, end) where seq is in reference orientation.
    """
    g_len = len(genome_seq)

    if qstart == 1 and qend == qlen:
        seq = genome_seq[sstart - 1 : send]
        if sstr == "-":
            seq = rc(seq)
        return seq, False, sstart, send

    left_truncated = qstart > 1
    right_truncated = qend < qlen

    core = genome_seq[sstart - 1 : send]
    if sstr == "-":
        core = rc(core)

    best_start = sstart
    best_end = send
    best_len = len(core)

    # Which genome direction recovers each reference end, per strand.
    # 'low'  = extend sstart - ext (towards lower coords)
    # 'high' = extend send + ext  (towards higher coords)
    if sstr == "-":
        # Reference 5' (start) is at HIGH coord; 3' (stop) at LOW coord.
        ref_left_dir = "high"
        ref_right_dir = "low"
    else:
        ref_left_dir = "low"
        ref_right_dir = "high"

    def window(lo_ext: int, hi_ext: int) -> tuple[int, int]:
        return max(1, sstart - lo_ext), min(g_len, send + hi_ext)

    for codons in (1, 2, 3):
        ext = codons * 3

        # Build the set of extension trials for this increment.
        # Each trial: (lo_ext, hi_ext, check_start, check_stop)
        trials: list[tuple[int, int, bool, bool]] = []
        if left_truncated and right_truncated:
            if ref_left_dir == "high" and ref_right_dir == "low":
                # minus strand: left=high, right=low
                trials.append((ext, ext, True, True))  # sym
                trials.append((ext, 0, False, True))  # right (low)
                trials.append((0, ext, True, False))  # left  (high)
            else:
                # plus strand: left=low, right=high
                trials.append((ext, ext, True, True))  # sym
                trials.append((ext, 0, True, False))  # left  (low)
                trials.append((0, ext, False, True))  # right (high)
        elif left_truncated:
            # Recover reference 5' (start codon) on the correct side.
            if ref_left_dir == "high":
                trials.append((0, ext, True, False))
            else:
                trials.append((ext, 0, True, False))
        # Recover reference 3' (stop codon) on the correct side.
        elif ref_right_dir == "high":
            trials.append((0, ext, False, True))
        else:
            trials.append((ext, 0, False, True))

        for lo_ext, hi_ext, want_start, want_stop in trials:
            ns, ne = window(lo_ext, hi_ext)
            cand = genome_seq[ns - 1 : ne]
            if sstr == "-":
                cand = rc(cand)

            if len(cand) <= best_len or len(cand) < 3:
                continue
            if not set(cand).issubset({"A", "T", "G", "C"}):
                continue

            cand_rc = rc(cand)
            start_ok = (cand[:3] in locus_starts) or (cand_rc[:3] in locus_starts)
            stop_ok = (cand[-3:] in locus_stops) or (cand_rc[-3:] in locus_stops)

            ok = True
            if want_start:
                ok = ok and start_ok
            if want_stop:
                ok = ok and stop_ok

            if ok:
                best_start = ns
                best_end = ne
                best_len = len(cand)

    extended = best_start != sstart or best_end != send
    if extended:
        seq = genome_seq[best_start - 1 : best_end]
        if sstr == "-":
            seq = rc(seq)
        return seq, True, best_start, best_end
    return core, False, sstart, send


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  Stage 5 - type: parallel implementation (review #7)
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#
# Architecture for scale (tens/hundreds of thousands of genomes):
#
#  1. The main process reads `search_out` (res_merged.tsv) once and groups rows
#     by genome. This is a streaming pass - only the row dicts for one chunk
#     are held in memory at a time.
#  2. Genome pseudogenome sequences are NOT loaded into one big dict. Each
#     worker loads only the genomes of its chunk from the merged FASTA files.
#     This caps peak RAM at O(chunk_size Ã— avg_genome_size) instead of
#     O(total_genomes Ã— avg_genome_size).
#  3. Work is dispatched by genome chunks via ProcessPoolExecutor. Each worker
#     receives: its chunk's search rows + chunk genome IDs + the (pickleable)
#     per-locus LocusInfo + ref_lens. Workers open their own LmdbLookup envs
#     (mmap handles cannot cross processes).
#  4. Workers do NOT write to the overlay (avoids write-lock contention /
#     non-idempotent concurrent LMDB writes). Instead they return:
#        (result_rows, novel_candidates)
#     where novel_candidates = list of dicts (locus, seq, md5, genome, ...).
#  5. The main process streams result_rows into results.tsv, then registers
#     novel candidates sequentially via register_novel_allele (idempotent,
#     write-lock-safe). After registration the relevant rows' allele_id/status
#     are back-filled into the output.
#
# Fallback: workers<=1 keeps the original single-process loop (no chunking),
# preserving exact prior behavior and zero IPC overhead for small inputs.

# HitRow is defined as TypedDict at the top of the file (line 71).


def _type_one_hit(
    row: HitRow,
    gseq: str | None,
    locus_info_entry: LocusInfo,
    lmdb_lookup: LmdbLookup | None,
    overlay_dir: Path | None,
    min_identity: float,
    alleles_dir: Path,
) -> tuple[list[str], dict | None]:
    """Type a single search hit. Pure function (no I/O except LMDB reads).

    Returns (result_row, novel_candidate_or_None). `result_row` is a list of
    strings matching RESULTS_HEADER. `novel_candidate` is set only when the
    hit is a novel candidate (QC PASS, not in canonical LMDB nor overlay); the
    caller decides whether to register it.
    """
    # C5 wiring (inner type path): ensure portable overlay stores are loaded
    # even in worker chunks or direct calls, so get_global_allele_id sees
    # pre-registered novels.
    if overlay_dir:
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:
            pass

    gid = row["sgenome"]
    locus = row["query"]
    # Defensive parse: a single malformed row from lexicmap search must not
    # crash the whole worker/chunk in parallel stage_type (mirrors the
    # try/except parsing in stage_pass2 / stage_pass3). On bad data we emit an
    # 'invalid' row with a parse_error note instead of raising.
    sstr = row.get("sstr", "")
    try:
        pident = float(row["pident"])
        qcov = float(row["qcovHSP"])
        qlen = int(row["qlen"])
        alen = int(row["alenHSP"])
        qstart = int(row["qstart"])
        qend = int(row["qend"])
        sstart = int(row["sstart"])
        send = int(row["send"])
    except (KeyError, ValueError, TypeError) as e:
        qc = ["FAIL"] + [""] * 7
        return [
            gid,
            locus,
            "",
            "invalid",
            "",
            "",
            "",
            "",
            sstr,
            "",
            "",
            "",
            *qc,
            f"parse_error:{type(e).__name__}",
        ], None

    info = locus_info_entry
    starts, stops, is_full = info.starts, info.stops, info.is_full_cds

    if pident < min_identity:
        qc = ["FAIL", "", "", "", "", "", "", ""]
        return [
            gid,
            locus,
            "",
            "low_identity",
            "",
            pident,
            qcov,
            "",
            sstr,
            "",
            "",
            "",
            *qc,
            "",
        ], None  # trailing note (review #3: keep 21 cols)

    if gseq is None:
        qc = ["FAIL"] + [""] * 7
        return [
            gid,
            locus,
            "",
            "genome_not_found",
            "",
            pident,
            qcov,
            "",
            sstr,
            "",
            "",
            "",
            *qc,
            "",
        ], None  # trailing note (review #3: keep 21 cols)

    seq = gseq[sstart - 1 : send]
    if sstr == "-":
        seq = rc(seq)
    extended = False
    start, end = sstart, send
    if alen < qlen:
        ref_seq = _load_edge_reference_allele(alleles_dir, locus, qlen)
        nw_ext = extract_with_nw_edge_extension(
            gseq,
            sstart,
            send,
            sstr,
            qlen,
            qstart,
            qend,
            ref_seq,
        )
        if nw_ext is not None:
            seq, extended, start, end = nw_ext
        else:
            seq, extended, start, end = extract_with_edge_extension(
                gseq,
                sstart,
                send,
                sstr,
                qlen,
                qstart,
                qend,
                starts,
                stops,
            )
    qstart2, qend2 = (1, qlen) if extended else (qstart, qend)

    qc = qc_extracted(
        seq,
        qlen,
        qstart2,
        qend2,
        starts,
        stops,
        is_full,
        valid_lengths=info.valid_lengths,
        relaxed_checks=info.catalog_relaxed_checks,
    )

    md5_f = md5_seq(seq)
    md5_r = md5_seq(rc(seq))
    allele_id = ""
    if lmdb_lookup:
        allele_id = lmdb_lookup.get(md5_f, "") or lmdb_lookup.get(md5_r, "")
    if not allele_id and overlay_dir is not None:
        allele_id = overlay_lookup(overlay_dir, locus, md5_f) or overlay_lookup(
            overlay_dir, locus, md5_r
        )

    if allele_id and qc["qc_overall"] == "PASS":
        return [
            gid,
            locus,
            allele_id,
            "known",
            len(seq),
            pident,
            qcov,
            str(extended),
            sstr,
            start,
            end,
            md5_f,
            qc["qc_overall"],
            qc["qc_query_covered"],
            qc["qc_len_ok"],
            qc["qc_no_ambig"],
            qc["qc_in_frame"],
            qc["qc_start_codon"],
            qc["qc_stop_codon"],
            qc["qc_no_internal_stop"],
            "",
        ], None

    if qc["qc_overall"] == "PASS":
        cand = {
            "locus": locus,
            "seq": seq,
            "md5": md5_f,
            "genome": gid,
            "pident": pident,
            "qcov": qcov,
        }
        return [
            gid,
            locus,
            "",
            "novel_candidate",
            len(seq),
            pident,
            qcov,
            str(extended),
            sstr,
            start,
            end,
            md5_f,
            qc["qc_overall"],
            qc["qc_query_covered"],
            qc["qc_len_ok"],
            qc["qc_no_ambig"],
            qc["qc_in_frame"],
            qc["qc_start_codon"],
            qc["qc_stop_codon"],
            qc["qc_no_internal_stop"],
            "",
        ], cand

    fail_reasons = [k for k, v in qc.items() if v.startswith("FAIL")]
    note = "; ".join(f"{k}:{qc[k].split(':', 1)[1]}" for k in fail_reasons if ":" in qc[k])
    return [
        gid,
        locus,
        "",
        "invalid",
        len(seq),
        pident,
        qcov,
        str(extended),
        sstr,
        start,
        end,
        md5_f,
        qc["qc_overall"],
        qc["qc_query_covered"],
        qc["qc_len_ok"],
        qc["qc_no_ambig"],
        qc["qc_in_frame"],
        qc["qc_start_codon"],
        qc["qc_stop_codon"],
        qc["qc_no_internal_stop"],
        note,
    ], None


# Results schema header (single source of truth for stage_type output).
RESULTS_HEADER = [
    "genome",
    "locus",
    "allele_id",
    "status",
    "length",
    "pident",
    "qcov",
    "extended",
    "strand",
    "genome_start",
    "genome_end",
    "md5",
    "qc_overall",
    "qc_query_covered",
    "qc_len_ok",
    "qc_no_ambig",
    "qc_in_frame",
    "qc_start_codon",
    "qc_stop_codon",
    "qc_no_internal_stop",
    "note",
]


def _load_genome_sequences_for(merged_dir: Path, genome_ids: set[str] | None) -> dict[str, str]:
    """Load pseudogenome sequences from merged_dir (one record per file).

    Streams files; each merged file contains a single record whose id is the
    genome name (only the FIRST record is read, matching the merge stage).

    `genome_ids=None` loads every genome in `merged_dir`; otherwise only the
    requested ids are kept in RAM. This is the single definition of genome
    loading shared by stage_type, stage_validate and stage_qc_rescue, so all
    stages agree on the one-record-per-file convention.
    """
    load_all = genome_ids is None
    wanted = None if load_all else set(genome_ids)
    out: dict[str, str] = {}
    if not load_all and not wanted:
        return out
    if load_all:
        # Load every genome: scan the whole directory.
        fpaths = sorted(list(merged_dir.glob("*.fna")) + list(merged_dir.glob("*.fna.gz")))
    else:
        # Targeted load: merged files are named {genome}.fna(.gz), so open them
        # by direct path instead of scanning (and header-parsing) every file in
        # the directory. Falls back to a full scan only for IDs whose direct
        # path is absent (keeps the function robust if the naming convention
        # ever drifts).
        fpaths = []
        missing: set[str] = set()
        for gid in sorted(wanted):
            for ext in (".fna", ".fna.gz"):
                p = merged_dir / f"{gid}{ext}"
                if p.is_file():
                    fpaths.append(p)
                    break
            else:
                missing.add(gid)
        if missing:
            fpaths += sorted(list(merged_dir.glob("*.fna")) + list(merged_dir.glob("*.fna.gz")))
    for fpath in fpaths:
        if not load_all and not wanted:
            break
        with open_maybe_gzip(fpath) as fh:
            for rec in SeqIO.parse(fh, "fasta"):
                if load_all or rec.id in wanted:
                    out[rec.id] = str(rec.seq).upper()
                    if wanted is not None:
                        wanted.discard(rec.id)
                break  # one record per merged file
    return out


# Global worker caches to avoid IPC serialization overhead across chunks
_worker_locus_map: dict[str, LocusInfo] = {}
_worker_overlay_env_cache: dict[str, Any] = {}


def _worker_init(locus_map: dict[str, LocusInfo]) -> None:
    """Initializer for ProcessPoolExecutor to cache read-only dictionaries per process."""
    global _worker_locus_map, _worker_overlay_env_cache
    _worker_locus_map = locus_map
    _worker_overlay_env_cache = {}


def clear_worker_overlay_cache(locus: str | None = None) -> None:
    """Close and remove cached LMDB environments to allow write-access in the same process."""
    global _worker_overlay_env_cache
    if locus is None:
        for env in _worker_overlay_env_cache.values():
            try:
                env.close()
            except Exception:
                pass
        _worker_overlay_env_cache.clear()
    else:
        env = _worker_overlay_env_cache.pop(locus, None)
        if env is not None:
            try:
                env.close()
            except Exception:
                pass


def _type_chunk(
    search_tsv_str: str,
    genome_ids_set: set[str],
    merged_dir_str: str,
    alleles_dir_str: str,
    overlay_dir_str: str | None,
    min_identity: float,
    inline_rescue_min_pident: float = INLINE_RESCUE_MIN_PIDENT,
    inline_rescue_min_qcov: float = INLINE_RESCUE_MIN_QCOV,
) -> tuple[list[list[str]], list[dict], int]:
    """Worker entry point: type all hits for a chunk of genomes.

    Reads and filters search.tsv for this chunk genomes (review #3: avoids
    receiving ~93K DictReader rows via IPC pickle). Opens its own LmdbLookup
    envs (mmap handles are per-process). Does NOT register novel alleles -
    returns candidates for the main process to register sequentially.
    Returns (result_rows, novel_candidates).
    """
    merged_dir = Path(merged_dir_str)
    alleles_dir = Path(alleles_dir_str)
    overlay_dir = Path(overlay_dir_str) if overlay_dir_str else None

    genomes = _load_genome_sequences_for(merged_dir, genome_ids_set)

    # Read and filter search.tsv for this chunk genomes only. Guard against
    # a missing file (race in --watch mode: search.tsv removed between the
    # main scan and worker dispatch) -> return empty instead of crashing.
    chunk_rows: list[HitRow] = []
    search_tsv = Path(search_tsv_str)
    if search_tsv.is_file():
        with open_maybe_gzip(search_tsv) as sf:
            for row in csv.DictReader(sf, delimiter="\t"):
                if row["sgenome"] in genome_ids_set:
                    chunk_rows.append(row)  # type: ignore

    loci_in_chunk = {r["query"] for r in chunk_rows}
    lmdb_cache: dict[str, LmdbLookup | None] = {}
    for loc in loci_in_chunk:
        lmdb_cache[loc] = load_allele_lmdb(alleles_dir, loc)

    result_rows: list[list[str]] = []
    novel_candidates: list[dict] = []
    inline_rescued_count = 0

    for row in chunk_rows:
        gid = row["sgenome"]
        locus = row["query"]
        info = _worker_locus_map.get(locus)
        if info is None:
            info = LocusInfo(START_CODONS, STOP_CODONS, False, set(), set())
        gseq = genomes.get(gid)

        rrow, cand = _type_one_hit(
            row,
            gseq,
            info,
            lmdb_cache.get(locus),
            overlay_dir,
            min_identity,
            alleles_dir,
        )

        if rrow[3] == "invalid" and rrow[16].startswith("FAIL") and parasail is not None:
            pident_val = float(rrow[5]) if rrow[5] else 0.0
            qcov_val = float(rrow[6]) if rrow[6] else 0.0
            if pident_val >= inline_rescue_min_pident and qcov_val >= inline_rescue_min_qcov:
                ref_seq = _load_edge_reference_allele(alleles_dir, locus, int(row["qlen"]))
                if ref_seq:
                    sstart_r = int(rrow[9]) if rrow[9] else 0
                    send_r = int(rrow[10]) if rrow[10] else 0
                    if sstart_r and send_r and gseq:
                        sstr_r = rrow[8]
                        raw_seq = gseq[sstart_r - 1 : send_r]
                        if sstr_r == "-":
                            raw_seq = rc(raw_seq)
                        rescue_result = _try_inline_rescue(
                            raw_seq,
                            ref_seq,
                            info,
                            lmdb_cache.get(locus),
                            overlay_dir,
                        )
                        if rescue_result is not None:
                            inline_rescued_count += 1
                            rebuilt, md5_f, qc_dict = rescue_result
                            md5_r = md5_seq(rc(rebuilt))
                            lmdb_lk = lmdb_cache.get(locus)
                            allele_id = ""
                            if lmdb_lk:
                                allele_id = lmdb_lk.get(md5_f, "") or lmdb_lk.get(md5_r, "")
                            if not allele_id and overlay_dir is not None:
                                allele_id = overlay_lookup(
                                    overlay_dir, locus, md5_f
                                ) or overlay_lookup(overlay_dir, locus, md5_r)
                            status = "known" if allele_id else "novel_candidate"
                            rrow = [
                                gid,
                                locus,
                                allele_id,
                                status,
                                len(rebuilt),
                                rrow[5],
                                rrow[6],
                                rrow[7],
                                rrow[8],
                                rrow[9],
                                rrow[10],
                                md5_f,
                                qc_dict["qc_overall"],
                                qc_dict["qc_query_covered"],
                                qc_dict["qc_len_ok"],
                                qc_dict["qc_no_ambig"],
                                qc_dict["qc_in_frame"],
                                qc_dict["qc_start_codon"],
                                qc_dict["qc_stop_codon"],
                                qc_dict["qc_no_internal_stop"],
                                "inline_rescued_nw",
                            ]
                            if status == "novel_candidate":
                                cand = {
                                    "locus": locus,
                                    "seq": rebuilt,
                                    "md5": md5_f,
                                    "genome": gid,
                                    "pident": pident_val,
                                    "qcov": qcov_val,
                                }

        result_rows.append(rrow)
        if cand is not None:
            novel_candidates.append(cand)

    for lk in lmdb_cache.values():
        if lk is not None:
            lk.close()

    # Close open overlay LMDB envs in worker (free mmap handles).
    clear_worker_overlay_cache()

    return result_rows, novel_candidates, inline_rescued_count


def _infer_spacer_length(intervals: tuple[PseudogenomeInterval, ...]) -> int:
    """Recover the merge-stage N-spacer width from consecutive interval gaps."""
    ordered = sorted(intervals, key=lambda iv: iv.pseudo_start)
    for prev, nxt in itertools.pairwise(ordered):
        gap = nxt.pseudo_start - prev.pseudo_end - 1
        if gap > 0:
            return gap
    return 0


def _staged_genomes_for_pass1(
    merged_dir: Path,
    genome_ids: set[str],
) -> dict[str, StagedGenome]:
    """Rebuild StagedGenome objects for pass1 candidate evidence.

    Reuses the merge-stage pseudogenome files and the `contig_intervals.tsv`
    sidecar so pseudogenome->contig mapping (and therefore reconstructed
    sequences / digests) is genuine rather than fabricated. Genomes lacking a
    persisted interval map are skipped (the producer would only be able to
    emit empty-coordinate evidence for them).
    """
    interval_map = _load_contig_interval_map(merged_dir)
    if not interval_map:
        return {}
    sequences = _load_genome_sequences_for(merged_dir, genome_ids or None)
    staged: dict[str, StagedGenome] = {}
    for genome, pseudogenome in sequences.items():
        intervals = interval_map.get(genome, ())
        if not intervals:
            continue
        staged_intervals = tuple(
            StagedInterval(
                genome_id=GenomeId(genome),
                contig_id=ContigId(iv.contig),
                pseudo_start=iv.pseudo_start,
                pseudo_end=iv.pseudo_end,
                contig_start=iv.contig_start,
                contig_end=iv.contig_end,
            )
            for iv in intervals
        )
        staged[genome] = StagedGenome(
            genome_id=GenomeId(genome),
            pseudogenome=pseudogenome,
            input_sha256=hashlib.sha256(pseudogenome.encode("ascii")).hexdigest(),
            spacer_length=_infer_spacer_length(intervals),
            intervals=staged_intervals,
        )
    return staged


def _emit_pass1_candidate_ledger(  # noqa: PLR0913 - explicit stage inputs, no shared config object yet
    search_out: Path,
    merged_dir: Path,
    output_dir: Path,
    genome_ids: set[str],
    schema: SchemaIdentity,
    batch: BatchIdentity,
) -> None:
    """C4/O1 slice-1 (shadow): write an immutable pass1 candidate ledger.

    Non-authoritative evidence only: this runs the existing pass1 producer
    over the same search TSV that legacy typing consumed and persists one
    candidate per HSP to `pass1_candidates.<digest>.tsv.gz`. It does NOT
    influence results.tsv, novel registration, untyped selection, or any
    downstream decision - the future centralized resolver will consume it.
    Any failure is swallowed so the shadow producer can never break typing.
    """
    try:
        staged = _staged_genomes_for_pass1(merged_dir, genome_ids)
        if not staged:
            logger.info("  Pass1 candidate ledger skipped (no staged interval map)")
            return
        context = LexicMapPass1Context(
            run_id=batch.run_id,
            batch_id=batch.batch_id,
            batch_ordinal=batch.ordinal,
            schema=schema,
            staged_genomes=staged,
        )
        produced = produce_pass1_candidates(search_out, context)
        if not produced.candidates:
            logger.info("  Pass1 candidate ledger: no candidates emitted")
            return
        ledger = write_multi_allele_candidate_ledger(
            produced.candidates,
            MultiAlleleCandidateLedgerTarget(
                directory=output_dir,
                stem="pass1_candidates",
            ),
        )
        logger.info(
            "  Pass1 candidate ledger: %s (%d candidates; %d rejected, %d malformed)",
            ledger.path.name,
            ledger.candidate_count,
            produced.stats.rejected_rows,
            produced.stats.malformed_rows,
        )
    except Exception:  # noqa: BLE001 - shadow ledger must never break legacy typing
        logger.warning(
            "  Pass1 candidate ledger emission failed (shadow, non-fatal)", exc_info=True
        )


def _extract_candidate_sequence(
    c: CandidateCall, staged: dict[str, StagedGenome]
) -> str:
    """Extract the oriented candidate sequence from the staged pseudogenome."""
    sg = staged.get(str(c.genome.genome))
    if sg is None or c.pseudogenome_start <= 0 or c.pseudogenome_end <= 0:
        return ""
    raw = sg.pseudogenome[c.pseudogenome_start - 1 : c.pseudogenome_end]
    if c.alignment.strand == "-":
        raw = rc(raw)
    return raw.upper()


def _enrich_pass1_candidate_qc(
    candidates: list[CandidateCall],
    staged: dict[str, StagedGenome],
    ref_sequences: dict[str, str],
    min_identity: float,
    seq_by_cid: dict[str, str],
) -> list[CandidateCall]:
    """Compute real QC for pass1 candidates and return enriched copies."""
    enriched: list[CandidateCall] = []
    for c in candidates:
        seq = _extract_candidate_sequence(c, staged)
        seq_by_cid[str(c.candidate_id)] = seq
        if c.acceptance is not Acceptance.ACCEPTED:
            enriched.append(c)
            continue
        try:
            pident_val = float(c.raw_pident or 0)
        except (ValueError, TypeError):
            pident_val = 0.0
        if pident_val < min_identity:
            enriched.append(
                replace(
                    c,
                    acceptance=Acceptance.REJECTED,
                    failure_reason=FailureReason.LOW_IDENTITY,
                    decision_reason=(c.decision_reason + ";low_identity")
                    if c.decision_reason
                    else "low_identity",
                )
            )
            continue
        refseq = ref_sequences.get(str(c.locus), "")
        qc = QcResult.empty()
        if refseq and seq:
            try:
                aln_res = align_global(refseq, seq)
                tqc = evaluate_target_qc(
                    refseq, seq, aln_res, "fragment", min_identity=min_identity
                )
                qc = QcResult(
                    overall=tqc.overall,
                    query_covered=tqc.query_covered,
                    length_ok=tqc.length_ok,
                    no_ambig=tqc.no_ambig,
                    in_frame=tqc.in_frame,
                    start_codon=tqc.start_codon,
                    stop_codon=tqc.stop_codon,
                    no_internal_stop=tqc.no_internal_stop,
                )
            except Exception:  # noqa: BLE001
                pass
        if qc.overall:
            enriched.append(replace(c, qc=qc, selected=True))
        else:
            enriched.append(
                replace(
                    c, qc=qc, acceptance=Acceptance.REJECTED,
                    failure_reason=FailureReason.QC_FAILED,
                    decision_reason=(c.decision_reason + ";qc_failed")
                    if c.decision_reason else "qc_failed",
                )
            )
    return enriched



def _final_status_to_legacy(
    status: FinalStatus, qc_overall: bool, note: str
) -> str:
    """Map a FinalStatus enum to the legacy AlleleStatus string."""
    if status is FinalStatus.KNOWN:
        return "known"
    if status is FinalStatus.REGISTERED:
        return "registered"
    if status is FinalStatus.PARALOG:
        return "paralog"
    if status is FinalStatus.LOW_IDENTITY:
        return "low_identity"
    if status is FinalStatus.AMBIGUOUS:
        return "invalid"
    if status is FinalStatus.INVALID:
        if "genome_not_found" in note:
            return "genome_not_found"
        return "invalid"
    if qc_overall:
        return "novel_candidate"
    return "invalid"


def _final_call_to_result_row(fc: FinalCall) -> list[str]:
    """Convert a FinalCall to a RESULTS_HEADER-ordered result row list."""
    status = _final_status_to_legacy(fc.status, fc.qc.overall, fc.note)
    p = "PASS"
    return [
        str(fc.genome.genome),
        str(fc.locus),
        fc.allele_id,
        status,
        str(fc.length or ""),
        fc.pident or "",
        fc.qcov or "",
        str(fc.extended).lower(),
        fc.strand or "",
        str(fc.genome_start or ""),
        str(fc.genome_end or ""),
        fc.md5 or "",
        p if fc.qc.overall else "FAIL",
        p if fc.qc.query_covered else "FAIL",
        p if fc.qc.length_ok else "FAIL",
        p if fc.qc.no_ambig else "FAIL",
        p if fc.qc.in_frame else "FAIL",
        p if fc.qc.start_codon else "FAIL",
        p if fc.qc.stop_codon else "FAIL",
        p if fc.qc.no_internal_stop else "FAIL",
        fc.note or "",
    ]



def _resolve_pass1_to_rows(
    search_out: Path,
    merged_dir: Path,
    alleles_dir: Path,
    ref_fasta: Path,
    schema: SchemaIdentity,
    batch: BatchIdentity,
    overlay_dir: Path | None,
    min_identity: float,
    output_dir: Path | None = None,
) -> tuple[list[list[str]], list[dict], int]:
    """Resolver-driven pass1 typing: produce candidates, enrich QC, resolve, convert.

    Replaces the legacy _type_chunk + _filter_paralogs path. The resolver is
    the sole scientific decision-maker: no engine-specific override, no legacy
    paralog filter, no direct result mutation.
    """
    genome_ids: set[str] = set()
    all_loci: set[str] = set()
    total_hits = 0
    with open_maybe_gzip(search_out) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            genome_ids.add(row["sgenome"])
            all_loci.add(row["query"])
            total_hits += 1
    logger.info("  Genomes: %d, Search hits: %d", len(genome_ids), total_hits)

    staged = _staged_genomes_for_pass1(merged_dir, genome_ids)
    if not staged:
        logger.warning("  No staged interval map; resolver-driven pass1 skipped")
        return [], [], 0

    ref_sequences = load_reference_sequences(ref_fasta, all_loci)
    load_canonical_fasta(alleles_dir)
    if overlay_dir:
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:  # noqa: BLE001
            pass

    context = LexicMapPass1Context(
        run_id=batch.run_id,
        batch_id=batch.batch_id,
        batch_ordinal=batch.ordinal,
        schema=schema,
        staged_genomes=staged,
    )
    produced = produce_pass1_candidates(search_out, context)
    candidates = list(produced.candidates)
    logger.info(
        "  Pass1 candidates: %d emitted (%d rejected, %d malformed)",
        len(candidates),
        produced.stats.rejected_rows,
        produced.stats.malformed_rows,
    )

    seq_by_cid: dict[str, str] = {}
    enriched = _enrich_pass1_candidate_qc(
        candidates, staged, ref_sequences, min_identity, seq_by_cid
    )

    if enriched:
        ledger = write_multi_allele_candidate_ledger(
            tuple(enriched),
            MultiAlleleCandidateLedgerTarget(
                directory=output_dir or ref_fasta.parent.parent,
                stem="pass1_candidates",
            ),
        )
        logger.info(
            "  Pass1 candidate ledger: %s (%d candidates)",
            ledger.path.name,
            ledger.candidate_count,
        )

    finals = resolve_candidates(enriched)
    logger.info("  Resolver produced %d final calls", len(finals))

    result_rows: list[list[str]] = []
    novel_candidates: list[dict] = []
    for fc in finals:
        row = _final_call_to_result_row(fc)
        result_rows.append(row)
        if fc.status is FinalStatus.MISSING and fc.qc.overall:
            seq = seq_by_cid.get(str(fc.candidate_id), "")
            if seq:
                novel_candidates.append(
                    {
                        "locus": str(fc.locus),
                        "seq": seq,
                        "md5": fc.md5,
                        "genome": str(fc.genome.genome),
                        "pident": fc.pident,
                        "qcov": fc.qcov,
                    }
                )

    return result_rows, novel_candidates, 0



def stage_type(
    search_out: Path,
    merged_dir: Path,
    alleles_dir: Path,
    ref_fasta: Path,
    output: Path,
    untyped: Path,
    min_identity: float = 90.0,
    novel_registry: Path | None = None,
    register_novel: bool = False,
    overlay_dir: Path | None = None,
    min_genome_typing: float = 70.0,
    workers: int = 1,
    chunk_size: int = 50,
    novel_trust_catalog_qc: bool = True,
    novel_warn_identity: float = 70.0,
    novel_lmdb: bool = True,
    paralog_filter: bool = True,
    paralog_overlap_iou: float = 0.5,
    paralog_include_invalid: bool = False,
    inline_rescue_min_pident: float = INLINE_RESCUE_MIN_PIDENT,
    inline_rescue_min_qcov: float = INLINE_RESCUE_MIN_QCOV,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
) -> None:
    """Type all search hits -> results.tsv (review #7: parallel + streaming).

    `workers>1` dispatches genome chunks to a ProcessPoolExecutor; each worker
    loads only its chunk's genomes (caps RAM at O(chunk Ã— genome_size) instead
    of O(all Ã— genome_size)). `workers<=1` runs `_type_chunk` serially in this
    process (identical results, zero IPC).

    Novel alleles are NOT registered inside workers (write-lock unsafe). Each
    worker returns novel_candidates; the main process registers them
    sequentially via `register_novel_allele` (idempotent) and back-fills the
    allele_id/status into the result rows.
    """
    logger.info("=== Stage 4: type alleles ===")

    # C4/O1 slice-1: compat batch identity for the shadow pass1 candidate
    # ledger (mirrors stage_pass2/stage_pass3 defaults when the CLI does not
    # thread genuine identity through). Never affects legacy typing.
    pass1_schema = schema or SchemaIdentity(
        schema_fingerprint=SequenceDigest("c2-compat"), schema_code="c2"
    )
    pass1_batch = batch or BatchIdentity(
        run_id=RunId("c2-compat"), batch_id=BatchId("batch_0"), ordinal=0
    )

    # C5 wiring: load any existing overlay novels into portable stores so
    # get_global_allele_id can resolve previously registered novels during typing.
    if overlay_dir:
        try:
            load_overlay_fasta(overlay_dir)
        except Exception:
            pass

    t_start = time.time()
    batch_genome_ids = {genome_stem(path) for path in iter_genome_files(merged_dir)}

    # â”€ Scan search TSV for genome IDs + loci (rows NOT stored in RAM) â”€â”€â”€â”€â”€
    genome_ids_set: set[str] = set()
    all_loci: set[str] = set()
    total_hits = 0
    with open_maybe_gzip(search_out) as f:
        for row in csv.DictReader(f, delimiter="\t"):
            genome_ids_set.add(row["sgenome"])
            all_loci.add(row["query"])
            total_hits += 1
    genome_ids = sorted(genome_ids_set)
    logger.info("  Genomes: %d, Search hits: %d", len(genome_ids), total_hits)
    if not genome_ids:
        if not batch_genome_ids:
            logger.error("  No search hits and no merged genomes; aborting stage_type")
            raise CgmlstError("Fatal error (see log above)")
        logger.warning("  No search hits; carrying all batch loci to pass2")

    # â”€â”€ Load per-locus info (pickleable; shared across workers) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    locus_info_map: dict[str, LocusInfo] = {}
    for loc in sorted(all_loci):
        locus_info_map[loc] = load_locus_info(
            alleles_dir, loc, novel_trust_catalog_qc=novel_trust_catalog_qc
        )
    logger.info("  Loci: %d", len(all_loci))

    # C4/O1: resolver-driven pass1 typing. The resolver is the sole scientific
    # decision-maker: no engine-specific override, no legacy paralog filter.
    all_result_rows, all_novel_candidates, inline_rescued_total = (
        _resolve_pass1_to_rows(
            search_out=search_out,
            merged_dir=merged_dir,
            alleles_dir=alleles_dir,
            ref_fasta=ref_fasta,
            schema=pass1_schema,
            batch=pass1_batch,
            overlay_dir=overlay_dir,
            min_identity=min_identity,
            output_dir=output.parent,
        )
    )

    # Legacy chunk/worker path removed (C4/O1): resolver is sole decision-maker.

    # â”€â”€ Register novel candidates sequentially (write-lock safe) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Build a md5->allele_id map from registration so subsequent candidates of
    # the same sequence reuse the id (mirrors prior in-process behaviour).
    stats = {
        "total": len(all_result_rows),
        "known": 0,
        "novel": 0,
        "failed": 0,
        "extended": 0,
        "qc_pass": 0,
        "registered": 0,
        "inline_rescued": inline_rescued_total,
    }
    novel_cache: dict = {}  # locus -> {allele1, canonical_max, meta} (review #6)
    novel_aid_by_md5: dict[tuple[str, str], str] = {}

    if register_novel and all_novel_candidates:
        # Deterministic ordering: workers may return candidates in arbitrary
        # order (as_completed). Sorting by (locus, md5, genome) makes overlay
        # allele IDs stable across runs regardless of worker count or timing
        # - so re-running on the same genomes yields identical allele_id
        # assignments (idempotence between runs, review #3 + #7).
        for cand in sorted(all_novel_candidates, key=lambda c: (c["locus"], c["md5"], c["genome"])):
            locus = cand["locus"]
            md5v = cand["md5"]
            key = (locus, md5v)
            if key in novel_aid_by_md5:
                continue  # already registered in this run
            new_aid, _reg_warn = register_novel_allele(
                alleles_dir,
                locus,
                cand["seq"],
                md5v,
                cand["genome"],
                cand["pident"],
                cand["qcov"],
                novel_registry=novel_registry,
                _cache=novel_cache,
                overlay_dir=overlay_dir,
                min_divergence_warn=novel_warn_identity,
                write_lmdb=novel_lmdb,
            )
            if new_aid:
                novel_aid_by_md5[key] = str(new_aid)

    # â”€â”€ Back-fill registered novel allele_ids (in memory) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    for rrow in all_result_rows:
        if rrow[3] == "novel_candidate" and register_novel:
            locus = rrow[1]
            md5v = rrow[11]
            new_aid = novel_aid_by_md5.get((locus, md5v), "")
            if new_aid:
                rrow[2] = new_aid  # allele_id
                rrow[3] = "registered"
    # Count novel candidates AFTER back-fill: only rows that remain
    # 'novel_candidate' (unregistered). This avoids double-counting registered
    # alleles, which are already included in stats['known'] below, so
    # typed = known + novel is correct.



    # â”€â”€ Write results.tsv â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Count novel candidates after back-fill + paralog filter so the figure
    # reflects the final output (only unregistered novel_candidate rows).
    stats["novel"] = sum(1 for r in all_result_rows if r[3] == "novel_candidate")
    untyped_set: set[tuple[str, str]] = set()
    with open_write(output, "w") as out:
        w = csv.writer(out, delimiter="\t")
        w.writerow(RESULTS_HEADER)
        for rrow in all_result_rows:
            # rrow schema: genome, locus, allele_id, status, ...
            final_status = rrow[3]
            if final_status in ("known", "registered"):
                stats["known"] += 1
                if rrow[12] == "PASS":  # qc_overall
                    stats["qc_pass"] += 1
                if final_status == "registered":
                    stats["registered"] += 1
            elif final_status in ("invalid", "low_identity", "genome_not_found", "paralog"):
                stats["failed"] += 1
                if final_status in ("invalid", "low_identity", "paralog"):
                    untyped_set.add((rrow[0], rrow[1]))
            if str(rrow[7]).lower() == "true":
                stats["extended"] += 1
            w.writerow(rrow)

    present_pairs = {(str(rrow[0]), str(rrow[1])) for rrow in all_result_rows}
    ref_loci = _load_reference_locus_names(ref_fasta)
    no_hsp_pairs = _missing_reference_pairs(
        batch_genome_ids or set(genome_ids),
        ref_loci,
        present_pairs,
    )
    if no_hsp_pairs:
        logger.info("  No-HSP pairs queued for pass2: %d", len(no_hsp_pairs))
        untyped_set.update(no_hsp_pairs)

    with open_write(untyped, "w") as f:
        f.write("genome\tlocus\n")
        for g, l in sorted(untyped_set):
            f.write(f"{g}\t{l}\n")

    typed = stats["known"]
    logger.info(
        "  Known: %d  Novel: %d  Failed: %d  Extended: %d  Registered: %d  Inline rescued: %d",
        stats["known"],
        stats["novel"],
        stats["failed"],
        stats["extended"],
        stats["registered"],
        stats["inline_rescued"],
    )
    logger.info(
        "  QC PASS: %d/%d (%.1f%%)",
        stats["qc_pass"],
        stats["total"],
        stats["qc_pass"] / max(stats["total"], 1) * 100,
    )
    logger.info(
        "  Typed: %d/%d (%.1f%%)  -> %s",
        typed,
        stats["total"],
        typed / max(stats["total"], 1) * 100,
        output,
    )
    logger.info("  Elapsed: %.1fs", time.time() - t_start)

    # â”€â”€ Species / assembly sanity check (review #17) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # If a genome's typing rate is very low, it likely is the wrong species
    # or a poor assembly. Warn (do NOT fail) so the user can review.
    _warn_low_typing_per_genome(output, min_genome_typing_pct=min_genome_typing)



def _warn_low_typing_per_genome(results_path: Path, min_genome_typing_pct: float = 70.0) -> None:
    """Review #17: warn about genomes with typing% below threshold.

    Counts, per genome, the fraction of rows whose status indicates a typed
    allele (known / registered / novel_candidate) vs all rows for that genome.
    A low ratio typically means the genome is the wrong species or a poor
    assembly. Emits WARNING lines (never raises) listing the offenders.
    """
    if not results_path.is_file() or min_genome_typing_pct <= 0:
        return
    # Only known / registered carry a genuinely assigned allele_id. A
    # novel_candidate is NOT typed unless it was registered (which changes its
    # status to 'registered'); counting it here would let wrong-species or
    # poor-assembly genomes pass the sanity check via unregistered candidates.
    typed_statuses = {"known", "registered"}
    per_genome: dict[str, list[int]] = {}  # gid -> [typed, total]
    try:
        with open_maybe_gzip(results_path) as f:
            for row in csv.DictReader(f, delimiter="\t"):
                gid = row.get("genome", "")
                if not gid:
                    continue
                c = per_genome.setdefault(gid, [0, 0])
                c[1] += 1
                if row.get("status", "") in typed_statuses:
                    c[0] += 1
    except Exception as e:  # noqa: BLE001
        logger.warning("  Species/assembly check skipped: %s", e)
        return

    if not per_genome:
        return

    offenders = []
    for gid, (typed_n, total_n) in per_genome.items():
        if total_n == 0:
            continue
        pct = typed_n / total_n * 100
        if pct < min_genome_typing_pct:
            offenders.append((gid, typed_n, total_n, pct))

    overall_typed = sum(t for t, _ in per_genome.values())
    overall_total = sum(n for _, n in per_genome.values())
    overall_pct = overall_typed / max(overall_total, 1) * 100

    if offenders:
        logger.warning(
            "  âš  LOW TYPING: %d/%d genome(s) below %.0f%% - possible wrong "
            "species or poor assembly:",
            len(offenders),
            len(per_genome),
            min_genome_typing_pct,
        )
        for gid, t, n, pct in sorted(offenders, key=lambda x: x[3]):
            logger.warning("    %s : %d/%d (%.1f%%)", gid, t, n, pct)
    if overall_pct < min_genome_typing_pct:
        logger.warning(
            "  âš  Overall typing %.1f%% < %.0f%% threshold - check that the "
            "schema matches the input species and that assemblies are intact.",
            overall_pct,
            min_genome_typing_pct,
        )


# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
#  CLI
# â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•


def _print_summary(results_tsv: Path) -> None:
    if not results_tsv.is_file():
        return
    typed = novel = failed = total = 0
    with open_maybe_gzip(results_tsv) as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            total += 1
            st = row.get("status", "")
            if st in ("known", "registered"):
                typed += 1
            elif st == "novel_candidate":
                novel += 1
            else:
                failed += 1
    if total == 0:
        return
    print("\n" + "=" * 50)
    print("      cgMLST Typing Summary")
    print("=" * 50)
    print(f"Total genome-locus pairs: {total}")
    print(f"Typed (known/registered): {typed} ({(typed / total) * 100:.1f}%)")
    print(f"Novel candidates:         {novel} ({(novel / total) * 100:.1f}%)")
    print(f"Failed / untyped:         {failed} ({(failed / total) * 100:.1f}%)")
    print("=" * 50 + "\n")


def get_processed_genomes(results_tsv: Path, untyped_tsv: Path) -> set[str]:
    """Returns a set of genome IDs that have already been processed.
    Uses ultra-fast raw line splitting instead of csv.DictReader to handle massive files.
    Supports reading from compressed (.gz/.xz/.bz2) and uncompressed files.
    """
    processed = set()
    for file_path in (results_tsv, untyped_tsv):
        if file_path.is_file():
            try:
                with open_maybe_gzip(file_path) as f:
                    # Skip header
                    next(f, None)
                    for line in f:
                        if line.strip():
                            # genome is always the first column in these files
                            processed.add(line.split("\t", 1)[0])
            except Exception as e:
                logger.debug(f"Exception reading processed genomes from {file_path}: {e}")
    return processed


def append_tsv_results(batch_tsv: Path, main_tsv: Path) -> None:
    """Append rows from batch TSV to main TSV, copying the header only when the
    main file does not yet exist. Streams row-by-row instead of loading the
    whole batch into memory (review #2: avoids MemoryError on large batches).
    Supports reading/writing transparently to .gz/.xz/.bz2 files.
    """
    if not batch_tsv.is_file():
        return

    file_exists = main_tsv.is_file() and main_tsv.stat().st_size > 0
    mode = "a" if file_exists else "w"
    with open_write(main_tsv, mode) as out, open_maybe_gzip(batch_tsv) as f:
        skip_header = file_exists  # drop the batch header when appending
        for line in f:
            if skip_header:
                skip_header = False
                continue
            out.write(line)


def resolve_pass1_reference(explicit_ref: Path | None) -> Path:
    if explicit_ref is not None:
        return explicit_ref.resolve()
    ref_dir = Path.cwd() / "cgmlst_prep_temp" / "01" / "pass1_reference"
    candidates = sorted(ref_dir.glob("*_ref_downloaded_pass1.fasta"))
    if len(candidates) == 1:
        return candidates[0].resolve()
    if not candidates:
        logger.error("Pass1 reference not found in %s", ref_dir)
        logger.error("Run prepare_cgmlst.py pass1 or pass --ref-fasta explicitly.")
        raise CgmlstError("Fatal error (see log above)")
    logger.error("Several Pass1 references found in %s:", ref_dir)
    for candidate in candidates:
        logger.error("  %s", candidate)
    logger.error("Use --ref-fasta to choose the schema-specific reference.")
    raise CgmlstError("Fatal error (see log above)")


def run_batch_pipeline(
    batch_files: list[Path], args, batch_idx: int, run_id: str
) -> tuple[Path, Path, Path, Path, Path]:

    stage = args.stage

    batch_merged_dir = args.merged_dir / f"batch_{batch_idx}"
    batch_index_dir = args.index_dir / f"batch_{batch_idx}"
    batch_work_base = args.batch_work_dir if args.batch_work_dir is not None else args.output.parent
    batch_out_dir = batch_work_base / f"batch_{batch_idx}_tmp"
    batch_out_dir.mkdir(parents=True, exist_ok=True)

    search_out = batch_out_dir / "search.tsv"
    subseq_out = batch_out_dir / "subseq.fasta"
    output = batch_out_dir / "results.tsv"
    untyped = batch_out_dir / "untyped.txt"
    input_sha256_by_genome = _input_sha256_by_genome(batch_files)

    alleles_dir = args.alleles_dir.resolve()
    ref_fasta = args.ref_fasta.resolve()

    if stage in ("all", "merge"):
        stage_merge(batch_files, batch_merged_dir, args.min_contig, force=args.force)
    if stage in ("all", "index"):
        if not batch_merged_dir.is_dir():
            logger.error("Merged dir not found; run merge stage first: %s", batch_merged_dir)
            raise CgmlstError("Fatal error (see log above)")
        stage_index(batch_merged_dir, batch_index_dir)
    if stage in ("all", "search"):
        if not batch_index_dir.is_dir():
            logger.error("Index dir not found; run index stage first: %s", batch_index_dir)
            raise CgmlstError("Fatal error (see log above)")
        if not ref_fasta.is_file():
            logger.error("Reference not found: %s", ref_fasta)
            raise CgmlstError("Fatal error (see log above)")
        stage_search(
            batch_index_dir,
            ref_fasta,
            search_out,
            min_identity=args.min_identity,
            min_qcov=INLINE_RESCUE_MIN_QCOV,
            lexicmap_min_pident=args.lexicmap_min_pident,
        )
    if stage == "subseq":
        if not batch_index_dir.is_dir():
            logger.error("Index dir not found: %s", batch_index_dir)
            raise CgmlstError("Fatal error (see log above)")
        if not search_out.is_file():
            logger.error("Search output not found; run search first: %s", search_out)
            raise CgmlstError("Fatal error (see log above)")
        stage_subseq(batch_index_dir, search_out, subseq_out)
    if stage in ("all", "type"):
        if not search_out.is_file():
            logger.error("Search output not found: %s", search_out)
            raise CgmlstError("Fatal error (see log above)")
        stage_type(
            search_out,
            batch_merged_dir,
            alleles_dir,
            ref_fasta,
            output,
            untyped,
            args.min_identity,
            novel_registry=args.novel_registry,
            register_novel=args.register_novel,
            overlay_dir=args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None,
            min_genome_typing=args.min_genome_typing,
            workers=args.workers,
            chunk_size=args.chunk_size,
            novel_trust_catalog_qc=args.novel_trust_catalog_qc,
            novel_warn_identity=args.novel_warn_identity,
            novel_lmdb=args.novel_lmdb,
            paralog_filter=args.paralog_filter,
            paralog_overlap_iou=args.paralog_overlap_iou,
            paralog_include_invalid=args.paralog_include_invalid,
            inline_rescue_min_pident=args.inline_rescue_min_pident,
            inline_rescue_min_qcov=args.inline_rescue_min_qcov,
            schema=SchemaIdentity(schema_fingerprint=SequenceDigest(run_id), schema_code="c2"),
            batch=BatchIdentity(
                run_id=RunId(run_id), batch_id=BatchId(f"batch_{batch_idx}"), ordinal=batch_idx
            ),
        )
    if stage in ("all", "pass2") or args.stage == "pass2":
        if not untyped.is_file():
            logger.error("Untyped file not found; run type stage first: %s", untyped)
            raise CgmlstError("Fatal error (see log above)")
        schema = SchemaIdentity(schema_fingerprint=SequenceDigest(run_id), schema_code="c2")
        batch = BatchIdentity(
            run_id=RunId(run_id), batch_id=BatchId(f"batch_{batch_idx}"), ordinal=batch_idx
        )
        stage_pass2(
            untyped,
            batch_index_dir,
            alleles_dir,
            output,
            overlay_dir=args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None,
            novel_registry=args.novel_registry,
            register_novel=args.register_novel,
            novel_lmdb=args.novel_lmdb,
            novel_trust_catalog_qc=args.novel_trust_catalog_qc,
            novel_warn_identity=args.novel_warn_identity,
            reference_options=MultiAlleleReferenceOptions(
                mode=args.multi_allele_ref_mode,
                max_alleles_per_locus=200,
                reps_per_length=args.multi_allele_reps_per_length,
            ),
            merged_dir=batch_merged_dir,
            schema=schema,
            batch=batch,
            input_sha256_by_genome=input_sha256_by_genome,
        )

    if stage in ("all", "pass3") or args.stage == "pass3":
        if not output.is_file():
            logger.error("Results file not found; run type stage first: %s", output)
            raise CgmlstError("Fatal error (see log above)")
        if "schema" not in locals() or schema is None:
            schema = SchemaIdentity(schema_fingerprint=SequenceDigest(run_id), schema_code="c2")
            batch = BatchIdentity(
                run_id=RunId(run_id), batch_id=BatchId(f"batch_{batch_idx}"), ordinal=batch_idx
            )
        rescued = stage_pass3(
            output,
            batch_index_dir,
            alleles_dir,
            output,
            untyped,
            merged_dir=batch_merged_dir,
            search_out=search_out,
            overlay_dir=args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None,
            novel_registry=args.novel_registry,
            register_novel=args.register_novel,
            novel_lmdb=args.novel_lmdb,
            novel_trust_catalog_qc=args.novel_trust_catalog_qc,
            novel_warn_identity=args.novel_warn_identity,
            pass3_mode=args.pass3_mode,
            pass3_fast_threshold=args.pass3_fast_threshold,
            reference_options=MultiAlleleReferenceOptions(
                mode=args.multi_allele_ref_mode,
                max_alleles_per_locus=500,
                reps_per_length=args.multi_allele_reps_per_length,
            ),
            schema=schema,
            batch=batch,
            input_sha256_by_genome=input_sha256_by_genome,
        )
        if rescued:
            logger.info("Pass3 complete: %d loci saved", rescued)

    if stage in ("all", "qc_rescue") or args.stage == "qc_rescue":
        if not output.is_file():
            logger.error("Results file not found; run type stage first: %s", output)
            raise CgmlstError("Fatal error (see log above)")
        rescued = stage_qc_rescue(
            output,
            batch_merged_dir,
            alleles_dir,
            ref_fasta,
            output,
            untyped,
            novel_registry=args.novel_registry,
            register_novel=args.register_novel,
            overlay_dir=args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None,
            novel_trust_catalog_qc=args.novel_trust_catalog_qc,
            novel_warn_identity=args.novel_warn_identity,
            novel_lmdb=args.novel_lmdb,
        )
        if rescued:
            logger.info("QC rescue complete: %d loci saved", rescued)

    blastn_requested = args.blastn_fallback == "on" or (
        args.sensitivity_mode == "ultimate" and args.blastn_fallback != "off"
    )
    if stage == "all" and blastn_requested:
        if not output.is_file():
            logger.error("Results file not found; run type stage first: %s", output)
            raise CgmlstError("Fatal error (see log above)")
        recovered = stage_blastn_fallback(
            output,
            untyped,
            batch_files,
            batch_merged_dir,
            alleles_dir,
            ref_fasta,
            batch_out_dir / "blastn_fallback",
            options=BlastnOptions(
                mode=args.blastn_fallback,
                blastn_bin=args.blastn_bin,
                tools_dir=args.tools_dir,
                word_size=args.blastn_word_size,
                reward=args.blastn_reward,
                penalty=args.blastn_penalty,
                gapopen=args.blastn_gapopen,
                gapextend=args.blastn_gapextend,
                max_target_seqs=args.blastn_max_target_seqs,
                scope=args.blastn_scope,
            ),
            min_identity=args.min_identity,
            overlay_dir=args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None,
            novel_registry=args.novel_registry,
            register_novel=args.register_novel,
            novel_lmdb=args.novel_lmdb,
            novel_trust_catalog_qc=args.novel_trust_catalog_qc,
            novel_warn_identity=args.novel_warn_identity,
        )
        if recovered:
            logger.info("BLASTN fallback complete: %d loci saved", recovered)

    if stage in ("all", "paralog_filter") or args.stage == "paralog_filter":
        if not output.is_file():
            logger.error("Results file not found; run type stage first: %s", output)
            raise CgmlstError("Fatal error (see log above)")
        stage_paralog_filter(
            output,
            untyped=untyped,
            overlap_iou=args.paralog_overlap_iou,
            include_invalid=args.paralog_include_invalid,
        )

    if args.stage == "validate" or args.validate:
        if not output.is_file():
            logger.error("Results file not found; run type stage first: %s", output)
            raise CgmlstError("Fatal error (see log above)")
        overlay = args.novel_overlay_dir.resolve() if args.novel_overlay_dir else None
        vn = max(0, args.validate_n)
        val_report_path = args.validate_report
        if args.batch_size > 0:
            val_report_path = (
                args.validate_report.parent
                / f"{args.validate_report.stem}_batch_{batch_idx}{args.validate_report.suffix}"
            )
        stage_validate(
            results=output,
            merged_dir=batch_merged_dir,
            alleles_dir=alleles_dir,
            output_report=val_report_path,
            n=vn,
            seed=args.validate_seed,
            identity=args.validate_identity,
            coverage=args.validate_coverage,
            window=args.validate_window,
            overlay_dir=overlay,
        )

    return output, untyped, batch_out_dir, batch_merged_dir, batch_index_dir


def main() -> None:
    parser = argparse.ArgumentParser(
        description="cgMLST typing pipeline using LexicMap (BLAST-free).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  # Full pipeline\n"
            "  python cgmlst_run.py --genomes-dir ./genomes --ref-fasta pass1.fasta\n"
            "\n"
            "  # Single stage\n"
            "  python cgmlst_run.py --stage merge --genomes-dir ./genomes\n"
            "  python cgmlst_run.py --stage index\n"
            "  python cgmlst_run.py --stage search\n"
            "  python cgmlst_run.py --stage subseq\n"
            "  python cgmlst_run.py --stage type\n"
            "  python cgmlst_run.py --stage pass2\n"
            "  python cgmlst_run.py --stage pass3\n"
            "  python cgmlst_run.py --stage qc_rescue\n"
            "  python cgmlst_run.py --stage paralog_filter\n"
            "  python cgmlst_run.py --stage profile\n"
            "\n"
            "  # Prepare databases\n"
            '  python cgmlst_run.py --prepare-cgmlst --schema "Staphylococcus aureus"\n'
        ),
    )

    # All stages
    parser.add_argument(
        "--stage",
        default="all",
        choices=[
            "all",
            "merge",
            "index",
            "search",
            "subseq",
            "type",
            "pass2",
            "pass3",
            "qc_rescue",
            "paralog_filter",
            "validate",
            "profile",
            "manifest",
        ],
        help="Pipeline stage to run (default: all)",
    )

    # Paths
    parser.add_argument(
        "--genomes-dir",
        type=Path,
        default=Path.cwd() / "genomes",
        help="Input genome FASTA dir (default: ./genomes)",
    )
    parser.add_argument(
        "--merged-dir",
        type=Path,
        default=Path.cwd() / "genomes_merged",
        help="Merged pseudogenomes dir (default: ./genomes_merged)",
    )
    parser.add_argument(
        "--index-dir",
        type=Path,
        default=Path.cwd() / "DBS_merged",
        help="LexicMap index dir (default: ./DBS_merged)",
    )
    parser.add_argument(
        "--batch-work-dir",
        type=Path,
        default=None,
        help="Directory for temporary per-batch search/subseq/results files. "
        "Default: output directory.",
    )
    parser.add_argument(
        "--ref-fasta",
        type=Path,
        default=None,
        help="Pass1 reference FASTA. If omitted, auto-detects the single "
        "*_ref_downloaded_pass1.fasta in ./cgmlst_prep_temp/01/pass1_reference.",
    )
    parser.add_argument(
        "--alleles-dir",
        type=Path,
        default=Path.cwd() / "cgmlst_prep_dbs_alleles",
        help="Alleles dir with .fasta + .lmdb (default: ./cgmlst_prep_dbs_alleles)",
    )
    parser.add_argument(
        "--tools-dir",
        type=Path,
        default=None,
        help="Directory with OS/architecture-specific tool binaries "
        "(for example lexicmap-linux-amd64, blastn-linux-arm64).",
    )
    parser.add_argument(
        "--lexicmap-bin",
        type=Path,
        default=None,
        help="Explicit LexicMap executable path. Overrides auto-detection.",
    )

    # Outputs
    parser.add_argument(
        "--search-out",
        type=Path,
        default=Path.cwd() / "res_merged.tsv",
        help="LexicMap search output TSV",
    )
    parser.add_argument(
        "--subseq-out",
        type=Path,
        default=Path.cwd() / "extracted.fasta",
        help="Subseq output FASTA",
    )
    parser.add_argument(
        "--output", type=Path, default=Path.cwd() / "results.tsv", help="Final typing results TSV"
    )
    parser.add_argument(
        "--untyped", type=Path, default=Path.cwd() / "untyped_full.txt", help="Untyped loci output"
    )
    parser.add_argument(
        "--sensitivity-mode",
        default="standard",
        choices=["standard", "high", "ultimate"],
        help="Detection/audit mode. standard = current strict profile; "
        "high = standard plus candidate audit; "
        "ultimate = high plus future fallback engines as they are enabled.",
    )
    parser.add_argument(
        "--candidate-audit-out",
        type=Path,
        default=None,
        help="Candidate audit TSV(.gz) written in high/ultimate mode "
        "(default: output directory / candidate_audit.tsv.gz).",
    )
    parser.add_argument(
        "--candidate-fasta-out",
        type=Path,
        default=None,
        help="Candidate target FASTA(.gz) written in high/ultimate mode "
        "(default: output directory / candidate_sequences.fasta.gz).",
    )
    parser.add_argument(
        "--candidate-window-bp",
        type=int,
        default=300,
        help="Reserved window size for fallback candidate boundary reconstruction.",
    )
    parser.add_argument(
        "--blastn-fallback",
        default="auto",
        choices=["off", "on", "auto"],
        help="Reserved BLASTN fallback mode for ultimate sensitivity.",
    )
    parser.add_argument(
        "--blastn-bin", type=Path, default=None, help="Reserved BLASTN executable path."
    )
    parser.add_argument(
        "--blastn-word-size", type=int, default=11, help="Reserved BLASTN word size."
    )
    parser.add_argument(
        "--blastn-reward", type=int, default=1, help="Reserved BLASTN match reward."
    )
    parser.add_argument(
        "--blastn-penalty", type=int, default=-1, help="Reserved BLASTN mismatch penalty."
    )
    parser.add_argument(
        "--blastn-gapopen", type=int, default=5, help="Reserved BLASTN gap open penalty."
    )
    parser.add_argument(
        "--blastn-gapextend", type=int, default=2, help="Reserved BLASTN gap extension penalty."
    )
    parser.add_argument(
        "--blastn-max-target-seqs",
        type=int,
        default=20,
        help="Reserved BLASTN max target sequences per query.",
    )
    parser.add_argument(
        "--blastn-scope",
        default="unresolved",
        choices=["unresolved", "all"],
        help="Reserved BLASTN fallback scope.",
    )
    parser.add_argument(
        "--minimap2-fallback",
        default="off",
        choices=["off", "on", "auto"],
        help="Reserved minimap2 fallback mode.",
    )
    parser.add_argument(
        "--minimap2-bin", type=Path, default=None, help="Reserved minimap2 executable path."
    )
    parser.add_argument(
        "--minimap2-preset",
        default="asm10",
        choices=["asm5", "asm10", "asm20"],
        help="Reserved minimap2 preset.",
    )
    parser.add_argument(
        "--final-validation",
        default="sample",
        choices=["off", "sample", "all"],
        help="Reserved final mapping validation mode.",
    )
    parser.add_argument(
        "--final-validation-report",
        type=Path,
        default=None,
        help="Reserved final mapping validation report path.",
    )
    parser.add_argument(
        "--register-novel", action="store_true", help="Register novel alleles into LMDB + FASTA"
    )
    parser.add_argument(
        "--novel-trust-catalog-qc",
        action="store_true",
        default=True,
        help="Accept novel alleles that FAIL a QC check if at "
        "least one cataloged allele of the same locus also "
        "FAILs that check (catalog is the authority - no "
        "double standards). Default: ON. Use "
        "--no-novel-trust-catalog-qc to enforce strict QC "
        "on all novel alleles.",
    )
    parser.add_argument(
        "--no-novel-trust-catalog-qc",
        dest="novel_trust_catalog_qc",
        action="store_false",
        help="Disable catalog-relaxed QC for novel alleles (strict QC: any FAIL -> invalid).",
    )
    parser.add_argument(
        "--novel-registry",
        type=Path,
        default=Path.cwd() / "novel_alleles.tsv",
        help="Novel allele registry TSV (default: ./novel_alleles.tsv)",
    )
    parser.add_argument(
        "--novel-overlay-dir",
        type=Path,
        default=Path.cwd() / "novel_overlay",
        help="Directory for novel-allele overlay (FASTA + LMDB + meta). "
        "Keeps the canonical cgmlst.org schema immutable. "
        "Default: ./novel_overlay",
    )
    parser.add_argument(
        "--no-novel-lmdb",
        dest="novel_lmdb",
        action="store_false",
        help="Do not create/update LMDB files for novel alleles. "
        "Novel alleles are still saved to overlay FASTA, "
        "meta JSON, and the novel registry TSV.",
    )
    parser.add_argument(
        "--novel-warn-identity",
        type=float,
        default=70.0,
        help="Warn if novel allele identity < threshold (default: 70)",
    )

    # Selective validation stage (parasail). Runs between qc_rescue and profile.
    # Disabled by default; opt-in via --validate or --stage validate.
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Run the selective allele-validation stage "
        "(parasail local alignment; read-only sanity check "
        "of known/registered allele calls in results.tsv). "
        "Inserted between qc_rescue and profile. Default: off.",
    )
    parser.add_argument(
        "--validate-n",
        type=int,
        default=200,
        help="Number of rows to sample for validation "
        "(deterministic; see --validate-seed). 0 = validate "
        "the whole candidate pool. Default: 200.",
    )
    parser.add_argument(
        "--validate-seed",
        type=int,
        default=42,
        help="RNG seed for deterministic row sampling. Default: 42.",
    )
    parser.add_argument(
        "--validate-identity",
        type=float,
        default=95.0,
        help="Min identity %% for a validated alignment to PASS "
        "(step1 catalog->genome and step2 extended->catalog). "
        "Default: 95.",
    )
    parser.add_argument(
        "--validate-coverage",
        type=float,
        default=90.0,
        help="Min coverage %% of the catalog allele spanned by the "
        "validated alignment. Default: 90.",
    )
    parser.add_argument(
        "--validate-window",
        type=int,
        default=5000,
        help="Half-window (bp) around the declared coordinates for "
        "the fast step1 catalog->genome check before escalating "
        "to a full-genome alignment. Default: 5000.",
    )
    parser.add_argument(
        "--validate-report",
        type=Path,
        default=Path.cwd() / "validation_report.tsv",
        help="Validation report TSV output. Default: ./validation_report.tsv",
    )

    # Paralog filter (SeqSphere cgMLST rule: "1 hit OK, >1 -> not found").
    # Collapses competing hits in distinct genomic coordinates for the same
    # (genome, locus) to a single status='paralog' row, and merges overlapping
    # HSPs of one physical locus to the best hit. Applied in `stage_type` and
    # also available as a standalone `paralog_filter` stage for an existing
    # results.tsv (e.g. after qc_rescue).
    parser.add_argument(
        "--no-paralog-filter",
        dest="paralog_filter",
        action="store_false",
        default=True,
        help="Disable paralog filtering in `stage type`. By "
        "default a locus with >=2 independent hits in "
        "distinct genomic coordinates is reported as "
        "'paralog' (not found). Use this flag to keep all "
        "hits (matches pre-paralog behavior).",
    )
    parser.add_argument(
        "--paralog-overlap-iou",
        type=float,
        default=0.5,
        help="IoU threshold above which two HSPs are treated as "
        "the SAME physical locus (overlapping, not paralog). "
        "Range 0-1. Lower = stricter (more hits count as "
        "distinct). Default: 0.5.",
    )
    parser.add_argument(
        "--paralog-include-invalid",
        action="store_true",
        default=False,
        help="Also treat 'invalid' hits as competing when "
        "detecting paralogs (default: only known / "
        "registered / novel_candidate compete). Rare; use "
        "only when an invalid QC-failing hit at a distinct "
        "coordinate should still flag a paralog.",
    )

    # Params
    parser.add_argument(
        "--min-contig", type=int, default=200, help="Min contig length (default: 200)"
    )
    parser.add_argument(
        "--min-identity", type=float, default=80.0, help="Min identity %% (default: 80)"
    )
    parser.add_argument(
        "--lexicmap-min-pident",
        type=float,
        default=70.0,
        help="LexicMap pass1 search identity threshold %% "
        "(default: 70). This expands candidate hits only; "
        "--min-identity still controls acceptance.",
    )
    parser.add_argument(
        "--lexicmap-timeout",
        type=int,
        default=0,
        help="Maximum seconds for one LexicMap command. 0 disables the inner "
        "timeout (default), leaving the outer job/session timeout in control.",
    )
    parser.add_argument(
        "--min-genome-typing",
        type=float,
        default=70.0,
        help="Per-genome typing%% below which a WARNING is emitted "
        "(possible wrong species / poor assembly). Pipeline "
        "does not fail. Set 0 to disable. (default: 70)",
    )
    default_workers = min(4, os.cpu_count() or 1)
    parser.add_argument(
        "--workers",
        type=int,
        default=default_workers,
        help="Parallel workers for stage type (review ?7). "
        "1 = serial (same behavior as before). "
        f"Default = {default_workers} (= min(4, cpu_count)). "
        "Each worker loads ~chunk_size genomes into RAM "
        "(~250 MB per worker at chunk_size=50 * 5 MB genome). "
        "Set 1 on memory-constrained HPC nodes. ",
    )

    parser.add_argument(
        "--pass3-mode",
        default="auto",
        choices=["auto", "fast", "full", "off"],
        help="Pass3 rescue strategy (default: auto). "
        "auto = fast-path (md5+parasail) for < threshold pairs, "
        "full LexicMap otherwise; "
        "fast = only fast-path (no LexicMap); "
        "full = only LexicMap (legacy); "
        "off = skip pass3.",
    )
    parser.add_argument(
        "--pass3-fast-threshold",
        type=int,
        default=50,
        help="When --pass3-mode=auto, use fast-path if low_identity "
        "pairs are below this threshold (default: 50).",
    )
    parser.add_argument(
        "--multi-allele-ref-mode",
        default="representatives-then-full",
        choices=["all", "representatives", "representatives-then-full"],
        help="Reference FASTA for pass2/pass3 LexicMap rescue "
        "(default: representatives-then-full). "
        "all = legacy full allele list; "
        "representatives = only length representatives; "
        "representatives-then-full = representatives first, then "
        "full fallback for unresolved pairs.",
    )
    parser.add_argument(
        "--multi-allele-reps-per-length",
        type=int,
        default=2,
        help="Representative alleles per observed length within refÂ±9 bp "
        "for --multi-allele-ref-mode representatives* (default: 2).",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=50,
        help="Genomes per worker chunk in parallel stage type "
        "(review ?7). Smaller = lower peak RAM; larger = "
        "less IPC overhead. Default: 50.",
    )
    parser.add_argument(
        "--inline-rescue-min-pident",
        type=float,
        default=90.0,
        help="Min identity%% for inline NW rescue in stage type "
        "(default: 90). Quality gate for the expensive parasail "
        "re-alignment of QC-FAIL hits, NOT the acceptance gate "
        "(--min-identity). Lowering expands candidates and "
        "slows the run. Clamped to >= --min-identity at startup.",
    )
    parser.add_argument(
        "--inline-rescue-min-qcov",
        type=float,
        default=90.0,
        help="Min query coverage%% for inline NW rescue (default: 90). "
        "See --inline-rescue-min-pident.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=0,
        help="Process genomes in batches of N. 0 = process all at once (default). "
        "Useful for massive datasets or incremental runs.",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Daemon mode: continuously watch --genomes-dir for new files. "
        "Processes them in --batch-size chunks. Never exits.",
    )
    parser.add_argument(
        "--watch-sleep",
        type=int,
        default=60,
        help="Seconds to sleep when no new genomes are found in --watch mode (default: 60).",
    )
    parser.add_argument(
        "--watch-idle-timeout",
        type=int,
        default=0,
        help="Exit --watch mode after this many seconds with no new genomes. "
        "0 = never exit (default).",
    )
    parser.add_argument(
        "--max-runtime-seconds",
        type=int,
        default=0,
        help="Soft runtime watchdog. Exit before starting more work after this "
        "many seconds since cgmlst_run.py startup. 0 = disabled (default).",
    )
    parser.add_argument(
        "--min-runtime-for-new-batch",
        type=int,
        default=0,
        help="When --max-runtime-seconds is enabled, do not start a new batch "
        "unless at least this many seconds remain. 0 = disabled (default).",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="Recursively search for genome files in subdirectories",
    )
    parser.add_argument(
        "--pattern", type=str, default="*", help="Glob pattern for genome files (default: '*')"
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing merged files")

    # Prepare cgMLST databases
    parser.add_argument(
        "--prepare-cgmlst",
        action="store_true",
        help="Run prepare_cgmlst.py to download schema + build LMDB",
    )
    parser.add_argument(
        "--schema",
        default="Staphylococcus aureus",
        help="Schema name for prepare_cgmlst (default: 'Staphylococcus aureus')",
    )

    # Profile matrix
    parser.add_argument(
        "--ref-loci",
        type=Path,
        default=Path.cwd() / "ref_loci.csv",
        help="Schema ref_loci.csv for profile matrix",
    )
    parser.add_argument(
        "--matrix-out",
        type=Path,
        default=Path.cwd() / "allele_profile_matrix.tsv",
        help="Allele profile matrix output TSV",
    )
    parser.add_argument(
        "--manifest-out",
        type=Path,
        default=Path.cwd() / "run_manifest.json",
        help="Structured run manifest (JSON) - pipeline version, "
        "params, schema, per-stage timings, sha256 of inputs/outputs. "
        "Default: ./run_manifest.json",
    )
    parser.add_argument(
        "--no-manifest", action="store_true", help="Skip generating run_manifest.json"
    )

    args = parser.parse_args()
    stage = args.stage

    # Fail-fast: inline-rescue thresholds gate the EXPENSIVE parasail NW
    # re-alignment of QC-FAIL hits, not acceptance (--min-identity does that).
    # They must be >= --min-identity (rescue only near-misses) and in [0,100].
    # Clamp + warn instead of aborting, so a slightly-off value doesn't kill a
    # long --watch run (review #3: expose the hidden 90.0 policy as a flag).
    if args.inline_rescue_min_pident < args.min_identity:
        logger.warning(
            "--inline-rescue-min-pident (%.1f) < --min-identity (%.1f); "
            "clamping to --min-identity (rescue only near-misses).",
            args.inline_rescue_min_pident,
            args.min_identity,
        )
        args.inline_rescue_min_pident = args.min_identity
    for _attr in ("inline_rescue_min_pident", "inline_rescue_min_qcov", "lexicmap_min_pident"):
        _v = getattr(args, _attr)
        if _v < 0 or _v > 100:
            logger.warning("%s=%.1f out of [0,100]; clamping.", _attr, _v)
            setattr(args, _attr, min(100.0, max(0.0, _v)))
    if args.multi_allele_reps_per_length < 1:
        logger.warning(
            "--multi-allele-reps-per-length=%d; clamping to 1.", args.multi_allele_reps_per_length
        )
        args.multi_allele_reps_per_length = 1
    if args.watch_idle_timeout < 0:
        logger.warning("--watch-idle-timeout=%d; clamping to 0.", args.watch_idle_timeout)
        args.watch_idle_timeout = 0
    if args.lexicmap_timeout < 0:
        logger.warning("--lexicmap-timeout=%d; clamping to 0.", args.lexicmap_timeout)
        args.lexicmap_timeout = 0
    if args.max_runtime_seconds < 0:
        logger.warning("--max-runtime-seconds=%d; clamping to 0.", args.max_runtime_seconds)
        args.max_runtime_seconds = 0
    if args.min_runtime_for_new_batch < 0:
        logger.warning(
            "--min-runtime-for-new-batch=%d; clamping to 0.",
            args.min_runtime_for_new_batch,
        )
        args.min_runtime_for_new_batch = 0

    # â”€â”€ prepare-cgmlst â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if args.prepare_cgmlst:
        logger.info("=== Running prepare_cgmlst ===")
        cmd = [sys.executable, str(SCRIPT_DIR / "prepare_cgmlst.py"), "--schema", args.schema]
        try:
            proc = subprocess.run(cmd, check=False, timeout=3600)
        except subprocess.TimeoutExpired:
            logger.error("prepare_cgmlst timed out after 3600s")
            raise CgmlstError("TimeoutExpired: prepare_cgmlst")
        if proc.returncode != 0:
            logger.error("prepare_cgmlst failed")
            raise CgmlstError(f"prepare_cgmlst failed with code {proc.returncode}")
        logger.info("prepare_cgmlst complete")
        # --prepare-cgmlst is a standalone one-time setup step: download the
        # schema + build LMDB, then exit. It must NOT fall through into the
        # rest of the pipeline unless the user explicitly requested it (but usually
        # runs unintentionally right after preparation).
        return

    # Resolve
    genomes_dir = args.genomes_dir.resolve()
    merged_dir = args.merged_dir.resolve()
    index_dir = args.index_dir.resolve()
    ref_fasta = resolve_pass1_reference(args.ref_fasta)
    args.ref_fasta = ref_fasta
    alleles_dir = args.alleles_dir.resolve()
    tools_dir = args.tools_dir.resolve() if args.tools_dir else None
    search_out = args.search_out.resolve()
    subseq_out = args.subseq_out.resolve()
    output = args.output.resolve()
    untyped = args.untyped.resolve()
    candidate_audit_out = (
        args.candidate_audit_out or (output.parent / "candidate_audit.tsv.gz")
    ).resolve()
    candidate_fasta_out = (
        args.candidate_fasta_out or (output.parent / "candidate_sequences.fasta.gz")
    ).resolve()
    final_validation_report = (
        args.final_validation_report or (output.parent / "final_validation_report.tsv")
    ).resolve()

    import shutil
    import time

    run_id = f"{output.stem}_{int(time.time())}"
    run_started_at = time.monotonic()

    global LEXICMAP, LEXICMAP_TIMEOUT_SECONDS
    LEXICMAP_TIMEOUT_SECONDS = args.lexicmap_timeout or None
    resolved_lexicmap = resolve_tool(
        ToolSearchRequest(
            name="lexicmap",
            script_dir=SCRIPT_DIR,
            explicit=args.lexicmap_bin,
            tools_dir=tools_dir,
            env_var="CGMLST_LEXICMAP",
        ),
    )
    if resolved_lexicmap is None:
        logger.error(
            "LexicMap executable not found. Use --lexicmap-bin, --tools-dir, or CGMLST_LEXICMAP."
        )
        raise CgmlstError("LexicMap executable not found")
    LEXICMAP = resolved_lexicmap
    logger.info("Tool lexicmap: %s", LEXICMAP)

    # Auto-resume: Find the highest existing batch index
    batch_idx = 1
    if args.merged_dir.is_dir():
        import re

        existing = [
            int(m.group(1))
            for d in args.merged_dir.iterdir()
            if d.is_dir() and (m := re.match(r"^batch_(\d+)$", d.name))
        ]
        if existing:
            batch_idx = max(existing) + 1

    idle_started_at: float | None = None
    while True:
        elapsed_runtime = time.monotonic() - run_started_at
        if args.max_runtime_seconds > 0 and elapsed_runtime >= args.max_runtime_seconds:
            logger.info(
                "Runtime watchdog reached %ds (elapsed %.0fs). Exiting cleanly.",
                args.max_runtime_seconds,
                elapsed_runtime,
            )
            break
        processed = get_processed_genomes(output, untyped)
        all_files = iter_genome_files(genomes_dir, args.recursive, args.pattern)
        pending_files = [f for f in all_files if genome_stem(f) not in processed]

        if not pending_files:
            if args.watch:
                sleep_for = args.watch_sleep
                if args.max_runtime_seconds > 0:
                    remaining_runtime = args.max_runtime_seconds - (
                        time.monotonic() - run_started_at
                    )
                    if remaining_runtime <= 0:
                        logger.info(
                            "Runtime watchdog reached %ds while idle. Exiting cleanly.",
                            args.max_runtime_seconds,
                        )
                        break
                    sleep_for = min(sleep_for, max(1, int(remaining_runtime)))
                if args.watch_idle_timeout > 0:
                    now = time.monotonic()
                    if idle_started_at is None:
                        idle_started_at = now
                    idle_elapsed = now - idle_started_at
                    remaining = args.watch_idle_timeout - idle_elapsed
                    if remaining <= 0:
                        logger.info(
                            "No new genomes found for %ds. Exiting watch mode.",
                            args.watch_idle_timeout,
                        )
                        break
                    sleep_for = min(args.watch_sleep, max(1, int(remaining)))
                    logger.info(
                        "No new genomes found. Sleeping for %ds... (idle %.0fs/%ds)",
                        sleep_for,
                        idle_elapsed,
                        args.watch_idle_timeout,
                    )
                else:
                    logger.info(f"No new genomes found. Sleeping for {sleep_for}s...")
                time.sleep(sleep_for)
                continue
            if batch_idx == 1:
                logger.info("All genomes processed. Exiting.")
            break

        idle_started_at = None
        if args.max_runtime_seconds > 0 and args.min_runtime_for_new_batch > 0:
            remaining_runtime = args.max_runtime_seconds - (time.monotonic() - run_started_at)
            if remaining_runtime <= args.min_runtime_for_new_batch:
                logger.info(
                    "Runtime watchdog: %.0fs remain, below --min-runtime-for-new-batch=%ds. "
                    "Exiting before starting another batch.",
                    max(0.0, remaining_runtime),
                    args.min_runtime_for_new_batch,
                )
                break
        bsize = args.batch_size if args.batch_size > 0 else len(pending_files)
        current_batch = pending_files[:bsize]

        logger.info(
            f"=== Starting Batch {batch_idx}: Processing {len(current_batch)} new genomes ==="
        )

        b_res, b_unt, b_tmp_dir, b_merged_dir, b_index_dir = run_batch_pipeline(
            current_batch, args, batch_idx, run_id
        )

        append_tsv_results(b_res, output)
        append_tsv_results(b_unt, untyped)
        if args.sensitivity_mode in ("high", "ultimate") and b_res.is_file():
            audit_context = CandidateAuditContext(
                run_id=run_id,
                batch_id=f"batch_{batch_idx}",
                engine="lexicmap_ref",
                engine_round="final_results",
                query_kind="ref_seq",
            )
            audit_rows = write_result_rows_audit(
                b_res,
                candidate_audit_out,
                audit_context,
                append=candidate_audit_out.is_file(),
            )
            logger.info("Candidate audit rows written: %d -> %s", audit_rows, candidate_audit_out)
            fasta_rows = write_result_rows_candidate_fasta(
                b_res,
                b_merged_dir,
                candidate_fasta_out,
                audit_context,
                append=candidate_fasta_out.is_file(),
            )
            logger.info(
                "Candidate FASTA records written: %d -> %s", fasta_rows, candidate_fasta_out
            )

        if stage in ("all", "profile") or args.stage == "profile":
            # Append only the new batch genomes to the matrix to avoid re-parsing output
            stage_profile_matrix(b_res, args.ref_loci, args.matrix_out, append_mode=True)

        if not args.no_manifest:
            stage_manifest(
                results=output,
                genome_files=current_batch,
                alleles_dir=alleles_dir,
                ref_fasta=ref_fasta,
                output_paths={
                    "results": output,
                    "untyped": untyped,
                    "search_tsv": search_out,
                    "subseq_fasta": subseq_out,
                    "profile_matrix": args.matrix_out,
                    "candidate_audit": candidate_audit_out
                    if args.sensitivity_mode in ("high", "ultimate")
                    else None,
                    "candidate_fasta": candidate_fasta_out
                    if args.sensitivity_mode in ("high", "ultimate")
                    else None,
                    "novel_registry": args.novel_registry,
                    "novel_overlay": args.novel_overlay_dir or None,
                },
                manifest_out=args.manifest_out,
                schema=args.schema,
                run_params={
                    "stage": stage,
                    "min_identity": args.min_identity,
                    "lexicmap_min_pident": args.lexicmap_min_pident,
                    "lexicmap_timeout": args.lexicmap_timeout,
                    "max_runtime_seconds": args.max_runtime_seconds,
                    "min_runtime_for_new_batch": args.min_runtime_for_new_batch,
                    "min_contig": args.min_contig,
                    "min_genome_typing": args.min_genome_typing,
                    "sensitivity_mode": args.sensitivity_mode,
                    "candidate_window_bp": args.candidate_window_bp,
                    "blastn_fallback": args.blastn_fallback,
                    "blastn_bin": str(args.blastn_bin) if args.blastn_bin else None,
                    "tools_dir": str(tools_dir) if tools_dir else None,
                    "lexicmap_bin": str(LEXICMAP),
                    "blastn_word_size": args.blastn_word_size,
                    "blastn_reward": args.blastn_reward,
                    "blastn_penalty": args.blastn_penalty,
                    "blastn_gapopen": args.blastn_gapopen,
                    "blastn_gapextend": args.blastn_gapextend,
                    "blastn_max_target_seqs": args.blastn_max_target_seqs,
                    "blastn_scope": args.blastn_scope,
                    "minimap2_fallback": args.minimap2_fallback,
                    "minimap2_bin": str(args.minimap2_bin) if args.minimap2_bin else None,
                    "minimap2_preset": args.minimap2_preset,
                    "final_validation": args.final_validation,
                    "final_validation_report": str(final_validation_report),
                    "register_novel": args.register_novel,
                    "novel_lmdb": args.novel_lmdb,
                    "novel_warn_identity": args.novel_warn_identity,
                    "force": args.force,
                },
            )

        shutil.rmtree(b_tmp_dir, ignore_errors=True)
        # Only clean up merged/index batch dirs for a full run: single-stage
        # invocations (--stage merge/index/search) produce these as their
        # primary output, so deleting them would destroy the result. The batch
        # results.tsv (b_tmp_dir) is already appended to the main output above
        # and is always safe to remove.
        if stage == "all":
            shutil.rmtree(b_merged_dir, ignore_errors=True)
            shutil.rmtree(b_index_dir, ignore_errors=True)

        if stage in ("all", "type", "pass3", "qc_rescue", "paralog_filter"):
            _print_summary(output)

        batch_idx += 1

        if not args.watch and bsize >= len(pending_files):
            break


import sys

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
        sys.exit(130)
    except CgmlstError as e:
        logger.error(str(e))
        sys.exit(1)
