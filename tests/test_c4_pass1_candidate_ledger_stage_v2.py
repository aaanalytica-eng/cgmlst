"""C4/O1 slice-1 stage-level test: stage_type emits a shadow pass1 ledger.

Drives the real `cgmlst_run.stage_type` against a small but genuine synthetic
context (merged pseudogenome + contig interval sidecar produced by the real
`stage_merge`, a locus catalog, a reference FASTA, and a LexicMap-style search
TSV). Asserts that stage_type writes an immutable `pass1_candidates` candidate
ledger (in addition to its legacy results.tsv behaviour) whose accepted pass1
row round-trips through the canonical `parse_candidate_ledger_rows` contract
parser (genuine contig coordinates / strand / score / SHA-256 / QC), while the
cross-spacer HSP is preserved as rejected evidence and the legacy result row
for the same hit is unchanged.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
from typing import TYPE_CHECKING

import cgmlst_run
from cgmlst._contract_schema import CANDIDATE_LEDGER_V1_COLUMNS
from cgmlst.contracts import parse_candidate_ledger_rows
from cgmlst.engines.lexicmap_rows import alignment_score
from cgmlst.models import Acceptance, FailureReason

if TYPE_CHECKING:
    from pathlib import Path

# A valid, in-frame CDS-like locus: ATG start, TAA stop, no internal stop.
_LOCUS_SEQ = "ATG" + ("GCT" * 18) + "TAA"  # 60 bp
_PREFIX = "CACACACACACACACACACA"  # 20 bp
_SUFFIX = "TGTGTGTGTGTGTGTGTGTG"  # 20 bp
_CONTIG1 = f"{_PREFIX}{_LOCUS_SEQ}{_SUFFIX}"  # 100 bp; locus at pseudo 21..80
_CONTIG2 = "AGCTAGCTAG" * 10  # 100 bp filler contig

_EXPECTED_LOCUS_LENGTH = 60
_EXPECTED_HSP_COUNT = 2
_SHA256_HEX_WIDTH = 64
_LOCUS_CONTIG_START = 21  # 1-based locus start within contig1
_LOCUS_CONTIG_END = 80  # 1-based locus end within contig1

_ACCEPTANCE_COLUMN = CANDIDATE_LEDGER_V1_COLUMNS.index("acceptance")


def _write_inputs(tmp_path: Path) -> dict[str, Path]:
    """Build a genuine synthetic merge/search context for stage_type."""
    genomes_dir = tmp_path / "genomes"
    genomes_dir.mkdir()
    genome_fasta = genomes_dir / "g1.fasta"
    genome_fasta.write_text(
        f">contig1\n{_CONTIG1}\n>contig2\n{_CONTIG2}\n",
        encoding="utf-8",
    )

    merged_dir = tmp_path / "merged"
    # Real merge stage builds the pseudogenome + contig_intervals.tsv sidecar
    # so downstream pseudogenome->contig mapping is genuine, not fabricated.
    cgmlst_run.stage_merge([genome_fasta], merged_dir, min_contig=10)

    alleles_dir = tmp_path / "alleles"
    alleles_dir.mkdir()
    (alleles_dir / "LOC_A.fasta").write_text(
        f">LOC_A_1\n{_LOCUS_SEQ}\n",
        encoding="utf-8",
    )

    ref_fasta = tmp_path / "ref.fasta"
    ref_fasta.write_text(f">LOC_A\n{_LOCUS_SEQ}\n", encoding="utf-8")

    # LexicMap-style search TSV. Locus maps to pseudogenome 21..80 inside
    # contig1 (a clean single-contig HSP -> accepted candidate) plus a second
    # HSP that straddles the N-spacer between contig1 and contig2 -> rejected
    # candidate evidence (still preserved in the ledger).
    search_out = tmp_path / "search.tsv"
    header = (
        "query",
        "sgenome",
        "sseqid",
        "sstart",
        "send",
        "sstr",
        "pident",
        "qcovHSP",
        "bitscore",
        "qlen",
        "alenHSP",
        "qstart",
        "qend",
    )
    accepted_row = (
        "LOC_A", "g1", "g1", "21", "80", "+",
        "100.000", "100.000", "120.0", "60", "60", "1", "60",
    )
    cross_spacer_row = (
        "LOC_A", "g1", "g1", "95", "120", "+",
        "97.000", "100.000", "40.0", "26", "26", "1", "26",
    )
    with search_out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(header)
        writer.writerow(accepted_row)
        writer.writerow(cross_spacer_row)

    return {
        "merged_dir": merged_dir,
        "alleles_dir": alleles_dir,
        "ref_fasta": ref_fasta,
        "search_out": search_out,
        "output": tmp_path / "results.tsv",
        "untyped": tmp_path / "untyped.tsv",
    }


def _read_ledger_rows(path: Path) -> tuple[tuple[str, ...], ...]:
    """Read the immutable gzip ledger data rows (header validated separately)."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        reader = csv.reader(handle, delimiter="\t")
        rows = [tuple(row) for row in reader]
    assert rows[0] == tuple(CANDIDATE_LEDGER_V1_COLUMNS)
    return tuple(rows[1:])


def test_stage_type_emits_authoritative_pass1_candidate_ledger(tmp_path: Path) -> None:
    """stage_type writes a canonically-parseable authoritative pass1 ledger (C4/O1)."""
    paths = _write_inputs(tmp_path)

    cgmlst_run.stage_type(
        paths["search_out"],
        paths["merged_dir"],
        paths["alleles_dir"],
        paths["ref_fasta"],
        paths["output"],
        paths["untyped"],
        register_novel=False,
    )

    # Legacy behaviour: results.tsv row for the accepted hit is unchanged.
    assert paths["output"].is_file()
    with paths["output"].open(encoding="utf-8") as handle:
        result_rows = list(csv.DictReader(handle, delimiter="\t"))
    accepted_results = [
        r for r in result_rows if r["genome"] == "g1" and r["locus"] == "LOC_A"
    ]
    assert accepted_results, "legacy result row for (g1, LOC_A) must be present"
    legacy = accepted_results[0]
    assert legacy["strand"] == "+"
    assert legacy["genome_start"] == "21"
    assert legacy["genome_end"] == "80"

    # Authoritative ledger: exactly one immutable pass1_candidates ledger written.
    ledgers = tuple(paths["output"].parent.glob("pass1_candidates.*.tsv.gz"))
    assert len(ledgers) == 1, f"expected one pass1 ledger, found {ledgers}"

    rows = _read_ledger_rows(ledgers[0])
    # Every HSP row preserved as candidate evidence.
    assert len(rows) == _EXPECTED_HSP_COUNT

    accepted_rows = tuple(r for r in rows if r[_ACCEPTANCE_COLUMN] == "accepted")
    rejected_rows = tuple(r for r in rows if r[_ACCEPTANCE_COLUMN] == "rejected")
    assert len(accepted_rows) == 1
    assert len(rejected_rows) == 1  # cross-spacer HSP retained as rejected evidence

    # The FULL pass1 ledger (accepted AND rejected evidence) round-trips through
    # the canonical contract parser. A central resolver must be able to parse
    # every ledger row, especially rejected alternatives.
    all_calls = parse_candidate_ledger_rows(CANDIDATE_LEDGER_V1_COLUMNS, rows)
    accepted_calls = tuple(c for c in all_calls if c.acceptance is Acceptance.ACCEPTED)
    rejected_calls = tuple(c for c in all_calls if c.acceptance is Acceptance.REJECTED)
    assert len(accepted_calls) == 1
    assert len(rejected_calls) == 1
    call = accepted_calls[0]
    assert call.acceptance is Acceptance.ACCEPTED
    assert call.failure_reason is FailureReason.NONE
    assert call.decision_reason == "finder_hit"
    assert str(call.locus) == "LOC_A"
    assert str(call.genome.genome) == "g1"
    assert call.engine.value == "lexicmap"
    assert call.engine_round.value == "pass1"
    # Genuine contig coordinates from the real interval sidecar (contig1: 1..100).
    assert call.alignment.contig == "contig1"
    assert call.alignment.contig_start == _LOCUS_CONTIG_START
    assert call.alignment.contig_end == _LOCUS_CONTIG_END
    assert call.alignment.strand == "+"
    assert call.alignment.alignment_score == alignment_score("120.0")
    # Genuine reconstructed sequence: length 60, real SHA-256 (not the sentinel).
    assert call.reconstructed_length == _EXPECTED_LOCUS_LENGTH
    assert len(str(call.sequence_sha256)) == _SHA256_HEX_WIDTH
    assert str(call.sequence_sha256) == hashlib.sha256(_LOCUS_SEQ.encode("ascii")).hexdigest()
    # Genuine batch identity threaded from the stage (non-empty run id).
    assert str(call.batch.run_id) != ""

    # Cross-spacer HSP preserved as rejected evidence (S2 edge in-stage). The
    # rejected decision_reason is the raw producer reason string; assert on the
    # serialized ledger columns directly.
    decision_column = CANDIDATE_LEDGER_V1_COLUMNS.index("decision_reason")
    contig_column = CANDIDATE_LEDGER_V1_COLUMNS.index("contig")
    rej = rejected_rows[0]
    assert rej[decision_column] == "REJECTED_CONTIG_BOUNDARY"
    assert rej[contig_column] == ""

    # The rejected alternative also round-trips canonically: the uppercase
    # producer reason normalizes to its FailureReason equivalent while the raw
    # decision_reason string is retained verbatim for provenance.
    assert rejected_calls[0].failure_reason is FailureReason.REJECTED_CONTIG_BOUNDARY
    assert rejected_calls[0].decision_reason == "REJECTED_CONTIG_BOUNDARY"
