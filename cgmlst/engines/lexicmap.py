"""LexicMap search TSV adapter for pass1 candidate evidence."""

from __future__ import annotations

import hashlib
import pathlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from cgmlst.contigs import IntervalRejected, MappedInterval, StagedGenome, map_pseudogenome_interval
from cgmlst.engines.lexicmap_rows import (
    ParsedLexicMapRow,
    RawLexicMapRow,
    alignment_score,
    candidate_id,
    parse_lexicmap_row,
    read_lexicmap_rows,
)
from cgmlst.engines.multi_allele import (
    MultiAlleleReferenceOptions,
    MultiAlleleReferenceRound,
    plan_multi_allele_rounds,
    write_reference_fasta,
)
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

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

EMPTY_MD5 = "d41d8cd98f00b204e9800998ecf8427e"
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
REVERSE_COMPLEMENT = str.maketrans("ACGTNacgtn", "TGCANtgcan")
_SHA256_HEX_LEN = 64


@dataclass(frozen=True, slots=True)
class LexicMapPass1Context:
    """Immutable batch context for LexicMap pass1 candidate production."""

    run_id: RunId
    batch_id: BatchId
    batch_ordinal: int
    schema: SchemaIdentity
    staged_genomes: Mapping[str, StagedGenome]


@dataclass(frozen=True, slots=True)
class LexicMapProducerStats:
    """Instrumentation counters for one batch TSV pass."""

    tsv_reads: int
    total_rows: int
    emitted_candidates: int
    malformed_rows: int
    rejected_rows: int


@dataclass(frozen=True, slots=True)
class LexicMapProducedCandidates:
    """Candidate evidence plus parse counters emitted from one search TSV."""

    candidates: tuple[CandidateCall, ...]
    stats: LexicMapProducerStats


@dataclass(frozen=True, slots=True)
class _CandidateBuild:
    parsed: ParsedLexicMapRow
    context: LexicMapPass1Context
    failure: FailureReason
    decision: str
    acceptance: Acceptance
    contig: str
    contig_start: int
    contig_end: int
    sequence: str


class LexicMapCommandRunner(Protocol):
    """Execution boundary supplied by the CLI compatibility layer."""

    def __call__(self, cmd_args: list[str], desc: str, log: bool = True) -> None:
        """Execute one LexicMap command or raise an engine-facing error."""
        ...


@dataclass(frozen=True, slots=True)
class LexicMapMultiSearchThresholds:
    """LexicMap thresholds for one multi-allele producer stage."""

    min_qcov: int
    min_identity: int
    max_pvalue: int = 13
    max_pvalue_gap: int = 14
    seed_max_gap: int = 100
    seed_max_dist: int = 2000


@dataclass(frozen=True, slots=True)
class LexicMapMultiSearchRequest:
    """Typed, immutable request for all representative/exhaustive search rounds."""

    stage: str
    index_dir: Path
    alleles_dir: Path
    output_dir: Path
    loci: tuple[str, ...]
    reference_options: MultiAlleleReferenceOptions
    thresholds: LexicMapMultiSearchThresholds
    label_prefix: str = ""


@dataclass(frozen=True, slots=True)
class LexicMapMultiSearchRoundResult:
    """Artifacts and parsed evidence produced by one LexicMap round."""

    plan: MultiAlleleReferenceRound
    label: str
    reference_fasta: Path
    search_tsv: Path
    subseq_fasta: Path
    pair_stats: Mapping[tuple[str, str], tuple[float, float]]


@dataclass(frozen=True, slots=True)
class LexicMapMultiSearchResult:
    """Ordered round outputs; callers must resolve only after collecting all rounds."""

    rounds: tuple[LexicMapMultiSearchRoundResult, ...]


def run_multi_allele_search(
    request: LexicMapMultiSearchRequest,
    command_runner: LexicMapCommandRunner,
) -> LexicMapMultiSearchResult:
    """Plan, execute, and parse every multi-allele round behind the engine API."""
    planned = plan_multi_allele_rounds(
        request.alleles_dir,
        request.loci,
        request.reference_options,
    )
    completed: list[LexicMapMultiSearchRoundResult] = []
    for round_plan in planned:
        label = _multi_round_label(request.label_prefix, round_plan)
        reference_fasta = request.output_dir / f"{request.stage}_reference_{label}.fasta"
        search_tsv = request.output_dir / f"res_{request.stage}_{label}.tsv"
        subseq_fasta = request.output_dir / f"extracted_{request.stage}_{label}.fasta"
        request.output_dir.mkdir(parents=True, exist_ok=True)
        with reference_fasta.open("w", encoding="utf-8") as handle:
            _ = write_reference_fasta(handle, round_plan.records)
        command_runner(
            _multi_search_args(request, reference_fasta, search_tsv),
            f"{request.stage}-{label}-search",
        )
        command_runner(
            [
                "utils",
                "subseq",
                "-d",
                str(request.index_dir),
                "-f",
                str(search_tsv),
                "-o",
                str(subseq_fasta),
            ],
            f"{request.stage}-{label}-subseq",
        )
        completed.append(
            LexicMapMultiSearchRoundResult(
                plan=round_plan,
                label=label,
                reference_fasta=reference_fasta,
                search_tsv=search_tsv,
                subseq_fasta=subseq_fasta,
                pair_stats=load_subseq_pair_stats(search_tsv),
            ),
        )
    return LexicMapMultiSearchResult(rounds=tuple(completed))


def _multi_round_label(prefix: str, plan: MultiAlleleReferenceRound) -> str:
    if plan.mode == "all" and prefix:
        return f"{prefix}_{plan.label}"
    return prefix or plan.label


def _multi_search_args(
    request: LexicMapMultiSearchRequest,
    reference_fasta: Path,
    search_tsv: Path,
) -> list[str]:
    thresholds = request.thresholds
    return [
        "search",
        "-d",
        str(request.index_dir),
        str(reference_fasta),
        "-o",
        str(search_tsv),
        "-q",
        str(thresholds.min_qcov),
        "-i",
        str(thresholds.min_identity),
        "-p",
        str(thresholds.max_pvalue),
        "-P",
        str(thresholds.max_pvalue_gap),
        "--seed-max-gap",
        str(thresholds.seed_max_gap),
        "--seed-max-dist",
        str(thresholds.seed_max_dist),
        "-a",
    ]


def produce_pass1_candidates(
    search_tsv: Path,
    context: LexicMapPass1Context,
) -> LexicMapProducedCandidates:
    """Read one LexicMap TSV once and emit one candidate per HSP row."""
    raw_rows = read_lexicmap_rows(search_tsv)
    candidates = tuple(_candidate_from_row(row, context) for row in raw_rows)
    malformed = sum(
        1 for candidate in candidates if candidate.decision_reason.startswith("parse_error:")
    )
    rejected = sum(1 for candidate in candidates if candidate.acceptance is Acceptance.REJECTED)
    return LexicMapProducedCandidates(
        candidates=candidates,
        stats=LexicMapProducerStats(
            tsv_reads=1,
            total_rows=len(raw_rows),
            emitted_candidates=len(candidates),
            malformed_rows=malformed,
            rejected_rows=rejected,
        ),
    )


def _candidate_from_row(row: RawLexicMapRow, context: LexicMapPass1Context) -> CandidateCall:
    parsed = parse_lexicmap_row(row)
    match parsed:
        case str() as reason:
            return _rejected_candidate(row, context, reason)
        case ParsedLexicMapRow():
            staged = context.staged_genomes.get(parsed.genome)
            if staged is None:
                return _candidate_from_parsed(
                    parsed,
                    context,
                    FailureReason.UNKNOWN,
                    "genome_not_found",
                    None,
                )
            mapped = map_pseudogenome_interval(
                staged,
                min(parsed.sstart, parsed.send),
                max(parsed.sstart, parsed.send),
            )
            return _candidate_from_interval(parsed, context, mapped)


def _candidate_from_interval(
    parsed: ParsedLexicMapRow,
    context: LexicMapPass1Context,
    mapped: MappedInterval | IntervalRejected,
) -> CandidateCall:
    match mapped:
        case MappedInterval() as interval:
            return _candidate_from_parsed(
                parsed,
                context,
                FailureReason.NONE,
                "finder_hit",
                interval,
            )
        case IntervalRejected(reason=reason):
            return _candidate_from_parsed(
                parsed,
                context,
                FailureReason.REJECTED_CONTIG_BOUNDARY,
                reason,
                None,
            )


def _candidate_from_parsed(
    parsed: ParsedLexicMapRow,
    context: LexicMapPass1Context,
    failure: FailureReason,
    decision: str,
    interval: MappedInterval | None,
) -> CandidateCall:
    sequence = _oriented_sequence(interval.sequence, parsed.strand) if interval else ""
    acceptance = Acceptance.ACCEPTED if failure is FailureReason.NONE else Acceptance.REJECTED
    return _candidate(
        _CandidateBuild(
            parsed=parsed,
            context=context,
            failure=failure,
            decision=decision,
            acceptance=acceptance,
            contig=str(interval.contig_id) if interval else "",
            contig_start=interval.contig_start if interval else 0,
            contig_end=interval.contig_end if interval else 0,
            sequence=sequence,
        ),
    )


def _rejected_candidate(
    row: RawLexicMapRow,
    context: LexicMapPass1Context,
    decision: str,
) -> CandidateCall:
    parsed = ParsedLexicMapRow(
        index=row.index,
        query=row.values.get("query", ""),
        genome=row.values.get("sgenome", ""),
        raw_subject=row.values.get("sseqid", row.values.get("sgenome", "")),
        sstart=0,
        send=0,
        strand=row.values.get("sstr", ""),
        pident=row.values.get("pident", ""),
        qcov=row.values.get("qcovHSP", ""),
        bitscore=row.values.get("bitscore", ""),
        cells=row.cells,
    )
    return _candidate(
        _CandidateBuild(
            parsed=parsed,
            context=context,
            failure=FailureReason.UNKNOWN,
            decision=decision,
            acceptance=Acceptance.REJECTED,
            contig="",
            contig_start=0,
            contig_end=0,
            sequence="",
        ),
    )


def _candidate(build: _CandidateBuild) -> CandidateCall:
    parsed = build.parsed
    context = build.context
    staged = context.staged_genomes.get(parsed.genome)
    sequence_md5 = (
        hashlib.md5(build.sequence.encode("ascii"), usedforsecurity=False).hexdigest()
        if build.sequence
        else EMPTY_MD5
    )
    sequence_sha256 = (
        hashlib.sha256(build.sequence.encode("ascii")).hexdigest()
        if build.sequence
        else EMPTY_SHA256
    )
    return CandidateCall(
        candidate_id=candidate_id(context.run_id, context.batch_id, parsed),
        genome=GenomeIdentity(
            genome=GenomeName(parsed.genome),
            input_sha256=SequenceDigest(staged.input_sha256 if staged else ""),
        ),
        schema=context.schema,
        locus=LocusId(parsed.query),
        engine=Engine.LEXICMAP,
        engine_round=EngineRound.PASS1,
        query_id=parsed.query,
        query_allele_id="ref",
        raw_subject=parsed.raw_subject,
        pseudogenome_start=min(parsed.sstart, parsed.send) if parsed.sstart and parsed.send else 0,
        pseudogenome_end=max(parsed.sstart, parsed.send) if parsed.sstart and parsed.send else 0,
        reconstructed_length=len(build.sequence),
        sequence_md5=sequence_md5,
        sequence_sha256=SequenceDigest(sequence_sha256),
        alignment=AlignmentEvidence(
            contig=build.contig,
            contig_start=build.contig_start,
            contig_end=build.contig_end,
            strand=parsed.strand,
            alignment_cigar="",
            alignment_score=alignment_score(parsed.bitscore),
        ),
        qc=QcResult.empty(),
        acceptance=build.acceptance,
        failure_reason=build.failure,
        decision_reason=build.decision,
        physical_cluster_id="",
        selected=False,
        batch=BatchIdentity(
            run_id=context.run_id,
            batch_id=context.batch_id,
            ordinal=context.batch_ordinal,
        ),
        raw_pident=parsed.pident,
        raw_qcov=parsed.qcov,
        raw_bitscore=parsed.bitscore,
    )


def _oriented_sequence(sequence: str, strand: str) -> str:
    if strand == "-":
        return sequence.translate(REVERSE_COMPLEMENT)[::-1].upper()
    return sequence.upper()


def candidate_call_from_subseq_evidence(
    ev: Mapping[str, str],
    *,
    schema: SchemaIdentity | None = None,
    batch: BatchIdentity | None = None,
    input_sha256: SequenceDigest | None = None,
) -> CandidateCall:
    """Convert multi-allele subseq evidence into a strict CandidateCall."""
    schema = schema or SchemaIdentity(
        schema_fingerprint=SequenceDigest("unknown"), schema_code="unknown"
    )
    batch = batch or BatchIdentity(run_id=RunId(""), batch_id=BatchId(""), ordinal=0)
    input_digest = SequenceDigest(str(input_sha256 or ev.get("input_sha256", "")))
    genome_id = GenomeName(ev.get("genome", ""))
    genome_identity = GenomeIdentity(genome=genome_id, input_sha256=input_digest)
    pstart = _int_or_zero(ev.get("pseudogenome_start", ""))
    pend = _int_or_zero(ev.get("pseudogenome_end", ""))
    cstart = _int_or_zero(ev.get("contig_start", ""))
    cend = _int_or_zero(ev.get("contig_end", ""))
    score = _int_or_zero(ev.get("alignment_score", ""))
    contig_name = ev.get("contig", "")
    strand = ev.get("strand", "")
    cigar = ev.get("alignment_cigar", "")
    sequence_sha256 = ev.get("sequence_sha256", "")
    qid = ev.get("query_id", "")
    qaid = qid.rsplit("__allele__", 1)[-1] if "__allele__" in qid else ""
    qc = QcResult(
        overall=ev.get("qc_overall") == "PASS",
        query_covered=ev.get("qc_query_covered") == "PASS",
        length_ok=ev.get("qc_len_ok") == "PASS",
        no_ambig=ev.get("qc_no_ambig") == "PASS",
        in_frame=ev.get("qc_in_frame") == "PASS",
        start_codon=ev.get("qc_start_codon") == "PASS",
        stop_codon=ev.get("qc_stop_codon") == "PASS",
        no_internal_stop=ev.get("qc_no_internal_stop") == "PASS",
    )
    has_identity = (
        _is_sha256_hex(str(input_digest))
        and _has_schema_fingerprint(str(schema.schema_fingerprint))
        and bool(batch.run_id)
        and bool(batch.batch_id)
    )
    has_alignment = (
        bool(contig_name)
        and cstart > 0
        and cend >= cstart
        and strand in {"+", "-"}
        and _valid_simple_match_cigar(cigar, max(0, pend - pstart + 1))
        and score > 0
        and _is_sha256_hex(sequence_sha256)
    )
    has_call_evidence = ev.get("decision_reason") in {
        "candidate_reconstructed",
        "exact_known",  # compatibility adapter only
        "novel_candidate",  # compatibility adapter only
    }
    has_consistent_qc = _qc_fields_are_consistent(ev)
    is_accepted = has_identity and has_alignment and has_consistent_qc and has_call_evidence
    failure = FailureReason.NONE if is_accepted else FailureReason.INVALID_COORDINATES
    if has_identity and has_alignment and not has_consistent_qc:
        failure = FailureReason.QC_FAILED
    cid_src = "\0".join(
        (
            str(schema.schema_fingerprint),
            str(input_digest),
            ev.get("locus", ""),
            Engine.LEXICMAP.value,
            EngineRound.MULTI.value,
            qid,
            contig_name,
            str(cstart),
            str(cend),
            strand,
            sequence_sha256,
        ),
    )
    return CandidateCall(
        candidate_id=CandidateId(hashlib.sha256(cid_src.encode("utf-8")).hexdigest()),
        genome=genome_identity,
        schema=schema,
        locus=LocusId(ev.get("locus", "")),
        engine=Engine.LEXICMAP,
        engine_round=EngineRound.MULTI,
        query_id=qid,
        query_allele_id=qaid,
        raw_subject=ev.get("raw_subject", ""),
        pseudogenome_start=pstart,
        pseudogenome_end=pend,
        reconstructed_length=max(0, pend - pstart + 1),
        sequence_md5=ev.get("sequence_md5", ""),
        sequence_sha256=SequenceDigest(sequence_sha256),
        alignment=AlignmentEvidence(
            contig=contig_name,
            contig_start=cstart,
            contig_end=cend,
            strand=strand,
            alignment_cigar=cigar,
            alignment_score=score,
        ),
        qc=qc,
        acceptance=Acceptance.ACCEPTED if is_accepted else Acceptance.REJECTED,
        failure_reason=failure,
        decision_reason=ev.get("decision_reason", ""),
        physical_cluster_id="",
        selected=is_accepted,
        batch=batch,
    )


def _int_or_zero(value: str) -> int:
    try:
        return int(value or "0")
    except ValueError:
        return 0


def _valid_simple_match_cigar(value: str, expected_len: int) -> bool:
    """Accept the current subseq bridge's concrete CIGAR evidence shape only."""
    if not value.endswith("M"):
        return False
    try:
        return int(value[:-1]) == expected_len and expected_len > 0
    except ValueError:
        return False


def _qc_fields_are_consistent(ev: Mapping[str, str]) -> bool:
    """Reject contradictory synthetic QC, while allowing documented fragment skips."""
    if ev.get("qc_overall") != "PASS":
        return False
    core_fields = ("qc_query_covered", "qc_len_ok", "qc_no_ambig", "qc_in_frame")
    if any(ev.get(field) != "PASS" for field in core_fields):
        return False
    codon_fields = ("qc_start_codon", "qc_stop_codon", "qc_no_internal_stop")
    return all(ev.get(field) in {"PASS", "SKIP:fragment"} for field in codon_fields)


def _has_schema_fingerprint(value: str) -> bool:
    """Require the production schema fingerprint shape, not just a truthy label."""
    return _is_sha256_hex(value)


def _is_sha256_hex(value: str) -> bool:
    return len(value) == _SHA256_HEX_LEN and all(c in "0123456789abcdef" for c in value)


def load_subseq_pair_stats(search_tsv: object) -> dict[tuple[str, str], tuple[float, float]]:
    """Parse pass2/pass3 (multi-allele) search TSV for (pident, qcov) using LexicMap engine parser.

    Moved parsing into engine layer (C2/Todo10). Replaces custom inline parser in runner.
    Used only for novel registration audit trail.
    """
    pair_stats: dict[tuple[str, str], tuple[float, float]] = {}
    if not search_tsv or not getattr(search_tsv, "is_file", lambda: False)():
        return pair_stats
    pth = search_tsv if isinstance(search_tsv, pathlib.Path) else pathlib.Path(str(search_tsv))
    raw_rows = read_lexicmap_rows(pth)  # type: ignore[arg-type]
    for rrow in raw_rows:
        parsed = parse_lexicmap_row(rrow)
        if isinstance(parsed, str):
            continue
        qid = parsed.query or ""
        gid = parsed.genome or ""
        if not gid or not qid or "__allele__" not in qid:
            continue
        locus = qid.split("__allele__", 1)[0]
        if not locus:
            continue
        try:
            pident = float(parsed.pident or 0)
            qcov = float(parsed.qcov or 0)
            pair_stats[(gid, locus)] = (pident, qcov)
        except (ValueError, TypeError):
            pass
    return pair_stats
