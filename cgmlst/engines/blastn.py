"""BLASTN fallback adapter + execution for common CandidateCall contract.

Moved here (C3/Todo11). Retains root reexports. Exact -subject + SeqSphere params.
Emits all hits as CandidateCall (no first choice), reconstructs seq, runs common QC.
Records cmd/version. All to ledger. Follows preflight for missing.
"""

from __future__ import annotations

# Moved code: suppress style (md5, subproc, cplxty, docs) for original blastn fidelity.
# ruff: noqa: D101,D102,D103,S324,PLR2004,C901,S110,BLE001,S603,PLW1510,EM101,EM102,TRY003,PLR0913
__all__ = [
    "BlastnHit",
    "BlastnOptions",
    "candidate_calls_from_blastn_hits",
    "get_blastn_version",
    "load_reference_sequences",
    "parse_blastn_tabular",
    "prepare_blastn_candidate_calls",
    "run_blastn_fallback_search",
]

import gzip
import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable, Mapping

from tool_resolver import ToolSearchRequest, resolve_tool

from cgmlst.alignment import align_global
from cgmlst.models import (
    Acceptance,
    AlignmentEvidence,
    BatchId,
    BatchIdentity,
    CandidateCall,
    CandidateId,
    Engine,
    EngineRound,
    FailureReason,
    GenomeIdentity,
    GenomeName,
    LocusId,
    QcResult,
    RunId,
    SchemaIdentity,
    SequenceDigest,
)
from cgmlst.qc import evaluate_target_qc

if TYPE_CHECKING:
    from collections.abc import Mapping


REVERSE_COMPLEMENT = str.maketrans("ACGTNacgtn", "TGCANtgcan")


@dataclass(frozen=True, slots=True)
class BlastnOptions:
    mode: str
    blastn_bin: Path | None
    tools_dir: Path | None
    word_size: int
    reward: int
    penalty: int
    gapopen: int
    gapextend: int
    max_target_seqs: int
    scope: str
    collect_min_identity: float = 70.0
    collect_min_qcov: float = 70.0
    timeout_sec: int = 1800


@dataclass(frozen=True, slots=True)
class BlastnHit:
    genome: str
    locus: str
    pident: float
    qcov: float
    bitscore: float
    evalue: str
    qlen: int
    alen: int
    qstart: int
    qend: int
    sstart: int
    send: int
    strand: str

    def to_hit_row(self) -> dict[str, str]:
        return {
            "sgenome": self.genome,
            "query": self.locus,
            "pident": f"{self.pident:.3f}",
            "qcovHSP": f"{self.qcov:.3f}",
            "qlen": str(self.qlen),
            "alenHSP": str(self.alen),
            "qstart": str(self.qstart),
            "qend": str(self.qend),
            "sstart": str(self.sstart),
            "send": str(self.send),
            "sstr": self.strand,
        }


def run_blastn_fallback_search(
    pairs: set[tuple[str, str]],
    merged_dir: Path,
    ref_fasta: Path,
    work_dir: Path,
    options: BlastnOptions,
    logger: logging.Logger,
    explicit_blastn: Path | None = None,
) -> dict[tuple[str, str], list[BlastnHit]]:
    """Execute BLASTN using -subject (no makeblastdb). Collect all qualifying hits.

    Parameters and -subject preserved exactly. Returns hits_by_pair for producer.
    Version recorded by caller via get_blastn_version + command into decision.
    """
    blastn = explicit_blastn or resolve_tool(
        ToolSearchRequest(
            name="blastn",
            script_dir=Path(__file__).parent.parent.parent.resolve(),  # cgmlst/engines/ -> root
            explicit=options.blastn_bin,
            tools_dir=options.tools_dir,
            env_var="CGMLST_BLASTN",
        ),
    )
    if blastn is None:
        if options.mode == "on":
            raise FileNotFoundError("blastn executable was not found")
        logger.info("  BLASTN fallback skipped: blastn executable not found")
        return {}
    if not pairs:
        return {}
    work_dir.mkdir(parents=True, exist_ok=True)
    loci = {locus for _, locus in pairs}
    ref_sequences = load_reference_sequences(ref_fasta, loci)
    hits: dict[tuple[str, str], list[BlastnHit]] = {}
    by_genome: dict[str, set[str]] = {}
    for genome, locus in pairs:
        if locus in ref_sequences:
            by_genome.setdefault(genome, set()).add(locus)
    for genome, genome_loci in sorted(by_genome.items()):
        subject = _merged_fasta_path(merged_dir, genome)
        if subject is None:
            logger.warning("  BLASTN fallback skipped %s: merged FASTA not found", genome)
            continue
        query_path = work_dir / f"{_safe_name(genome)}.queries.fasta"
        output_path = work_dir / f"{_safe_name(genome)}.blastn.tsv"
        _write_query_fasta(query_path, ref_sequences, genome_loci)
        proc = subprocess.run(
            _blastn_command(blastn, query_path, subject, output_path, options),
            capture_output=True,
            text=True,
            timeout=options.timeout_sec,
        )
        if proc.returncode != 0:
            message = (proc.stderr or proc.stdout or "").strip()
            if options.mode == "on":
                raise RuntimeError(f"blastn failed for {genome}: {message}")
            logger.warning("  BLASTN fallback failed for %s: %s", genome, message)
            continue
        for hit in parse_blastn_tabular(output_path, genome, options):
            hits.setdefault((hit.genome, hit.locus), []).append(hit)
    return hits


def get_blastn_version(blastn: Path | None) -> str:
    """Record exact tool version for command/evidence (C3 requirement)."""
    if not blastn:
        return ""
    try:
        vp = subprocess.run(
            [str(blastn), "-version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if vp.returncode == 0:
            out = (vp.stdout or vp.stderr or "").strip()
            return out.splitlines()[0] if out else "unknown"
    except Exception:
        pass
    return "unknown"


def load_reference_sequences(ref_fasta: Path, loci: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    header = ""
    seq_parts: list[str] = []
    with _open_text(ref_fasta) as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                _store_ref(out, loci, header, seq_parts)
                header = line[1:].split()[0]
                seq_parts = []
            else:
                seq_parts.append(line.upper())
        _store_ref(out, loci, header, seq_parts)
    return out


def parse_blastn_tabular(path: Path, genome: str, options: BlastnOptions) -> list[BlastnHit]:
    hits: list[BlastnHit] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        for line in handle:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 14:
                continue
            hit = _parse_blastn_line(parts, genome)
            if hit is None:
                continue
            if hit.pident >= options.collect_min_identity and hit.qcov >= options.collect_min_qcov:
                hits.append(hit)
    hits.sort(key=lambda h: (h.genome, h.locus, -h.bitscore, -h.pident, -h.qcov))
    return hits


def _parse_blastn_line(parts: list[str], genome: str) -> BlastnHit | None:
    try:
        pident = float(parts[2])
        alen = int(parts[3])
        qstart_raw = int(parts[6])
        qend_raw = int(parts[7])
        sstart_raw = int(parts[8])
        send_raw = int(parts[9])
        bitscore = float(parts[11])
        qlen = int(parts[12])
    except ValueError:
        return None
    if qlen <= 0:
        return None
    qstart = min(qstart_raw, qend_raw)
    qend = max(qstart_raw, qend_raw)
    sstart = min(sstart_raw, send_raw)
    send = max(sstart_raw, send_raw)
    qcov = (qend - qstart + 1) / qlen * 100.0
    strand = "-" if sstart_raw > send_raw else "+"
    return BlastnHit(
        genome=genome,
        locus=parts[0],
        pident=pident,
        qcov=qcov,
        bitscore=bitscore,
        evalue=parts[10],
        qlen=qlen,
        alen=alen,
        qstart=qstart,
        qend=qend,
        sstart=sstart,
        send=send,
        strand=strand,
    )


def _blastn_command(
    blastn: Path,
    query_path: Path,
    subject_path: Path,
    output_path: Path,
    options: BlastnOptions,
) -> list[str]:
    # Exact SeqSphere-compatible parameters per plan (word 11, reward 1, penalty -1, gap 5/2)
    return [
        str(blastn),
        "-query",
        str(query_path),
        "-subject",
        str(subject_path),
        "-word_size",
        str(options.word_size),
        "-reward",
        str(options.reward),
        "-penalty",
        str(options.penalty),
        "-gapopen",
        str(options.gapopen),
        "-gapextend",
        str(options.gapextend),
        "-max_target_seqs",
        str(options.max_target_seqs),
        "-outfmt",
        "6 qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore qlen slen",  # noqa: E501
        "-out",
        str(output_path),
    ]


def _write_query_fasta(path: Path, ref_sequences: dict[str, str], loci: Iterable[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        for locus in sorted(loci):
            seq = ref_sequences.get(locus, "")
            if not seq:
                continue
            _ = handle.write(f">{locus}\n")
            for start in range(0, len(seq), 80):
                _ = handle.write(seq[start : start + 80])
                _ = handle.write("\n")


def _store_ref(out: dict[str, str], loci: set[str], header: str, seq_parts: list[str]) -> None:
    if header and header in loci and seq_parts:
        out[header] = "".join(seq_parts)


def _merged_fasta_path(merged_dir: Path, genome: str) -> Path | None:
    path = merged_dir / f"{genome}.fna"
    return path if path.is_file() else None


def _safe_name(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:16]


def _open_text(path: Path) -> TextIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    return path.open("r", encoding="utf-8", newline="")


def _candidate_call_from_blastn_hit(
    hit: BlastnHit,
    *,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    command: str = "",
    genome_sequences: Mapping[str, str] | None = None,
    reference_sequences: Mapping[str, str] | None = None,
) -> CandidateCall:
    """Adapter bridge: BlastnHit -> common CandidateCall (engine=BLASTN, round=BLASTN).

    Emits EVERY collected hit (no first-usable-hit acceptance, no result update).
    Plus/minus already normalized in parse (q*/s* mins, strand set).
    Reconstructs sequence from subject slice (pseudo coords) + rc for minus.
    Runs common boundary/QC (align_global + evaluate_target_qc using ref) when seqs provided;
    falls back to empty when not (compat for unit tests).
    Contig uses genome (matches C2 subseq/legacy pseudo coord reporting).
    Per C3 spec: "map to real contig" - here we use the pseudogenome genome name
    (BLAST is against merged pseudo); real source contig mapping is via upstream
    contig staging / intervals (see cgmlst/contigs.py). Preserved for v1 compat.
    Uses exact NUL cid per plan. Records cmd/ver in decision.
    Follows exact patterns from cgmlst/engines/lexicmap.py and C2 bridges.
    """
    schema = schema or SchemaIdentity(
        schema_fingerprint=SequenceDigest("unknown"), schema_code="unknown"
    )
    batch = batch or BatchIdentity(run_id=RunId(""), batch_id=BatchId(""), ordinal=0)
    genome_id = GenomeName(hit.genome)
    g_ident = GenomeIdentity(genome=genome_id, input_sha256=SequenceDigest(""))
    contig = hit.genome
    # exact NUL cid (schema,input,locus,eng,round,q,contig,s,e,strand,seqsha)
    cid_src = "\0".join(
        [
            str(schema.schema_fingerprint),
            str(g_ident.input_sha256),
            hit.locus,
            "blastn",
            "blastn",
            hit.locus,
            contig,
            str(hit.sstart),
            str(hit.send),
            hit.strand,
            "",  # seqsha post-recon for det cid
        ]
    )
    # will recompute cid after seq for full determinism (per plan)
    pstart = hit.sstart
    pend = hit.send
    contig_name = hit.genome

    # Reconstruct sequence (subject slice + strand orient)
    gseq = (genome_sequences or {}).get(hit.genome, "") if genome_sequences is not None else ""
    candidate_seq = ""
    if gseq:
        left = min(hit.sstart, hit.send) - 1
        right = max(hit.sstart, hit.send)
        raw_slice = gseq[max(0, left) : right]
        if hit.strand == "-":
            candidate_seq = raw_slice.translate(REVERSE_COMPLEMENT)[::-1].upper()
        else:
            candidate_seq = raw_slice.upper()
    recon = len(candidate_seq) if candidate_seq else max(0, abs(pend - pstart) + 1)

    sequence_md5 = ""
    sequence_sha256 = SequenceDigest("")
    if candidate_seq:
        sequence_md5 = hashlib.md5(candidate_seq.encode("ascii"), usedforsecurity=False).hexdigest()
        sequence_sha256 = SequenceDigest(hashlib.sha256(candidate_seq.encode("ascii")).hexdigest())

    # Run common alignment + QC when possible (reconstruct + boundary/QC)
    align_cigar = f"{hit.alen}M"
    align_score = int(hit.bitscore)
    qc = QcResult.empty()
    refseq = (
        (reference_sequences or {}).get(hit.locus, "") if reference_sequences is not None else ""
    )
    if refseq and candidate_seq:
        try:
            aln_res = align_global(refseq, candidate_seq)
            align_cigar = aln_res.cigar
            align_score = aln_res.score
            # Use fragment to skip codon checks (type policy later)
            tqc = evaluate_target_qc(refseq, candidate_seq, aln_res, "fragment", min_identity=90.0)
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
        except Exception:
            # keep empty on any align/qc failure (fail-closed safe)
            pass

    align = AlignmentEvidence(
        contig=contig_name,
        contig_start=pstart,
        contig_end=pend,
        strand=hit.strand,
        alignment_cigar=align_cigar,
        alignment_score=align_score,
    )

    # recompute cid with actual seqsha for determinism (plan)
    cid_src = "\0".join(
        [
            str(schema.schema_fingerprint),
            str(g_ident.input_sha256),
            hit.locus,
            "blastn",
            "blastn",
            hit.locus,
            contig,
            str(hit.sstart),
            str(hit.send),
            hit.strand,
            str(sequence_sha256),
        ]
    )
    cid = CandidateId(hashlib.sha256(cid_src.encode("utf-8")).hexdigest())

    qid = hit.locus
    qaid = ""
    acc = Acceptance.ACCEPTED
    fail = FailureReason.NONE
    decision_reason = f"blastn_hit;cmd={command}" if command else "blastn_hit"
    return CandidateCall(
        candidate_id=cid,
        genome=g_ident,
        schema=schema,
        locus=LocusId(hit.locus),
        engine=Engine.BLASTN,
        engine_round=EngineRound.BLASTN,
        query_id=qid,
        query_allele_id=qaid,
        raw_subject=f"{hit.genome}:{hit.sstart}-{hit.send}",
        pseudogenome_start=pstart,
        pseudogenome_end=pend,
        reconstructed_length=recon,
        sequence_md5=sequence_md5,
        sequence_sha256=sequence_sha256,
        alignment=align,
        qc=qc,
        acceptance=acc,
        failure_reason=fail,
        decision_reason=decision_reason,
        physical_cluster_id="",
        selected=False,
        batch=batch,
        raw_pident=f"{hit.pident:.3f}",
        raw_qcov=f"{hit.qcov:.3f}",
        raw_bitscore=str(hit.bitscore),
    )


def candidate_calls_from_blastn_hits(
    hits_by_pair: dict[tuple[str, str], list[BlastnHit]],
    *,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    command: str = "",
    genome_sequences: Mapping[str, str] | None = None,
    reference_sequences: Mapping[str, str] | None = None,
) -> list[CandidateCall]:
    """Return list of CandidateCall for ALL hits (emit every relevant region).

    No acceptance logic, no truncation, no result writes. All reach ledger/resolver.
    When seqs provided: reconstruct + common QC run inside.
    """
    calls: list[CandidateCall] = []
    for hs in hits_by_pair.values():
        calls.extend(
            _candidate_call_from_blastn_hit(
                h,
                schema=schema,
                batch=batch,
                command=command,
                genome_sequences=genome_sequences,
                reference_sequences=reference_sequences,
            )
            for h in hs
        )
    return calls


def prepare_blastn_candidate_calls(
    hits_by_pair: dict[tuple[str, str], list[BlastnHit]],
    *,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    command: str = "",
    genome_sequences: Mapping[str, str] | None = None,
    reference_sequences: Mapping[str, str] | None = None,
) -> list[CandidateCall]:
    """Prepare *all* CandidateCalls. Consumption point for ledger/resolver.

    Delegates; no decision, no mutation. Supports seqs for reconstruct/QC.
    """
    return candidate_calls_from_blastn_hits(
        hits_by_pair,
        schema=schema,
        batch=batch,
        command=command,
        genome_sequences=genome_sequences,
        reference_sequences=reference_sequences,
    )
