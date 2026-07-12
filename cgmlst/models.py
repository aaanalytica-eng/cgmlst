"""Immutable domain contracts for the typed cgMLST pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum, unique
from typing import NewType

CandidateId = NewType("CandidateId", str)
GenomeName = NewType("GenomeName", str)
LocusId = NewType("LocusId", str)
SequenceDigest = NewType("SequenceDigest", str)
RunId = NewType("RunId", str)
BatchId = NewType("BatchId", str)


@unique
class Engine(StrEnum):
    """Search or alignment backend that produced candidate evidence."""

    UNKNOWN = "unknown"
    LEXICMAP = "lexicmap"
    BLASTN = "blastn"


@unique
class EngineRound(StrEnum):
    """Logical engine pass that produced a candidate."""

    UNKNOWN = "unknown"
    PASS1 = "pass1"
    MULTI = "multi"
    BLASTN = "blastn"


@unique
class Stage(StrEnum):
    """Pipeline stage name for manifests and typed failures."""

    UNKNOWN = "unknown"
    FINDER = "finder"
    RECONSTRUCTION = "reconstruction"
    QC = "qc"
    RESOLUTION = "resolution"
    EXPORT = "export"


@unique
class Acceptance(StrEnum):
    """Candidate-level acceptance outcome before final resolution."""

    ACCEPTED = "accepted"
    REJECTED = "rejected"
    AMBIGUOUS = "ambiguous"


@unique
class FinalStatus(StrEnum):
    """Closed status set for one committed genome/locus final call."""

    KNOWN = "known"
    REGISTERED = "registered"
    MISSING = "missing"
    INVALID = "invalid"
    LOW_IDENTITY = "low_identity"
    AMBIGUOUS = "ambiguous"
    PARALOG = "paralog"


@unique
class FailureReason(StrEnum):
    """Machine-readable reason for rejected or non-selected evidence."""

    NONE = "none"
    UNKNOWN = "unknown"
    REJECTED_CONTIG_BOUNDARY = "rejected_contig_boundary"
    INVALID_COORDINATES = "invalid_coordinates"
    LOW_IDENTITY = "low_identity"
    QC_FAILED = "qc_failed"
    AMBIGUOUS = "ambiguous"
    PARALOG = "paralog"
    NO_HIT = "no_hit"


@dataclass(frozen=True, slots=True)
class GenomeIdentity:
    """Stable genome name and input content identity."""

    genome: GenomeName
    input_sha256: SequenceDigest


@dataclass(frozen=True, slots=True)
class SchemaIdentity:
    """Schema code and content fingerprint used for a run."""

    schema_fingerprint: SequenceDigest
    schema_code: str


@dataclass(frozen=True, slots=True)
class BatchIdentity:
    """Run-local immutable batch identity."""

    run_id: RunId
    batch_id: BatchId
    ordinal: int


@dataclass(frozen=True, slots=True)
class AlignmentEvidence:
    """Coordinates and alignment proof for reconstructed candidate sequence."""

    contig: str
    contig_start: int
    contig_end: int
    strand: str
    alignment_cigar: str
    alignment_score: int


@dataclass(frozen=True, slots=True)
class QcResult:
    """Boolean SeqSphere-like quality gates for a candidate or final call."""

    overall: bool
    query_covered: bool
    length_ok: bool
    no_ambig: bool
    in_frame: bool
    start_codon: bool
    stop_codon: bool
    no_internal_stop: bool

    @classmethod
    def empty(cls) -> QcResult:
        """Return explicit false/unknown QC values for sparse legacy rows."""
        return cls(
            overall=False,
            query_covered=False,
            length_ok=False,
            no_ambig=False,
            in_frame=False,
            start_codon=False,
            stop_codon=False,
            no_internal_stop=False,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidateCall:
    """Lossless candidate evidence emitted by a finder before resolution."""

    candidate_id: CandidateId
    genome: GenomeIdentity
    schema: SchemaIdentity
    locus: LocusId
    engine: Engine
    engine_round: EngineRound
    query_id: str
    query_allele_id: str
    raw_subject: str
    pseudogenome_start: int
    pseudogenome_end: int
    reconstructed_length: int
    sequence_md5: str
    sequence_sha256: SequenceDigest
    alignment: AlignmentEvidence
    qc: QcResult
    acceptance: Acceptance
    failure_reason: FailureReason
    decision_reason: str
    physical_cluster_id: str
    selected: bool
    batch: BatchIdentity = BatchIdentity(run_id=RunId(""), batch_id=BatchId(""), ordinal=0)
    raw_pident: str = ""
    raw_qcov: str = ""
    raw_bitscore: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class FinalCall:
    """Exactly one committed result row for a genome/locus pair."""

    genome: GenomeIdentity
    schema: SchemaIdentity
    locus: LocusId
    allele_id: str
    status: FinalStatus
    length: int
    pident: str
    qcov: str
    extended: bool
    strand: str
    genome_start: int
    genome_end: int
    md5: str
    qc: QcResult
    note: str
    contig: str
    contig_start: int
    contig_end: int
    engine: Engine
    engine_round: EngineRound
    candidate_id: CandidateId
    alignment_cigar: str
    alignment_score: int
    decision_reason: str
    sequence_sha256: SequenceDigest
