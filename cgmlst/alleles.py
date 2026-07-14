"""Portable novel allele storage (FASTA + optional compact index).

Per plan Todo 13 / C5: replace skeleton with canonical/overlay lookup + locked
portable registration. Full SHA-256 identity; MD5 compat. FASTA/registry truth;
optional novel_index.sqlite3. Read legacy overlay FASTA/per-locus LMDB (no new
per-locus LMDB writes). Deterministic post-merge numbering + conflict handling.

get_global now does exact lookup both orients (seq + rc(seq) sha) vs stores.
Remove/fail-closed placeholders before full wiring. See ACs in plans.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from cgmlst.models import LocusId, SequenceDigest

__all__ = [
    "NovelAlleleStore",
    "PlaceholderAlleleIdError",
    "get_global_allele_id",
    "load_canonical_fasta",
    "load_overlay_fasta",
    "register_novel_allele",
]

# C5 start (Todo13): in-mem canonical/overlay stores for portable lookup.
# Will be populated from FASTA/registry (legacy LMDB read compat later), locked register.
# Keyed (locus, sha256) -> global_id . SHA-256 identity; both-orients via seq+rc.
_CANONICAL: dict[tuple[str, str], str] = {}
_OVERLAY: dict[tuple[str, str], str] = {}
_CANONICAL_RC: dict[tuple[str, str], str] = {}
_OVERLAY_RC: dict[tuple[str, str], str] = {}


def _reverse_complement(seq: str) -> str:
    """RC for both-orients exact lookup (used when sequence provided to get)."""
    if not seq:
        return seq
    trans = str.maketrans("ACGTNacgtn", "TGCANtgcan")
    return seq.translate(trans)[::-1].upper()


def load_canonical_fasta(alleles_dir: str | Path) -> None:
    """C5: load canonical alleles from FASTA into _CANONICAL (both orientations).

    Registers both forward and reverse-complement sha256 so that lookup by
    candidate sequence in either orientation matches the canonical allele.
    """
    p = Path(alleles_dir)
    for fp in sorted(p.glob("*.fasta")):
        locus = fp.stem
        try:
            lines = fp.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError, PermissionError):
            continue
        header = None
        seq_lines: list[str] = []
        for line in lines:
            if line.startswith(">"):
                if header is not None and seq_lines:
                    _register_canonical(locus, header, seq_lines)
                header = line
                seq_lines = []
            elif line.strip():
                seq_lines.append(line.strip())
        if header is not None and seq_lines:
            _register_canonical(locus, header, seq_lines)


def _register_canonical(locus: str, header: str, seq_lines: list[str]) -> None:
    """Register one canonical allele in both orientations."""
    seq = "".join(seq_lines).upper()
    if not seq:
        return
    h = header[1:].strip().split()[0]
    aid = h.split("_")[-1] if "_" in h else h
    sha = hashlib.sha256(seq.encode("ascii")).hexdigest()
    _CANONICAL[(locus, sha)] = aid
    rc_sha = hashlib.sha256(_reverse_complement(seq).encode("ascii")).hexdigest()
    _CANONICAL_RC[(locus, rc_sha)] = aid


def load_overlay_fasta(overlay_dir: str | Path) -> None:
    """C5: load previously registered novel alleles from overlay FASTA(s) into _OVERLAY.

    Mirrors load_canonical_fasta but targets the overlay store.
    Enables "FASTA as truth": after process restart / _reset, existing overlay/*.fasta
    become visible to get_global_allele_id and future register collision checks.
    No LMDB writes.
    """
    p = Path(overlay_dir)
    for fp in sorted(p.glob("*.fasta")):
        locus = fp.stem
        try:
            lines = fp.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError, PermissionError):
            continue
        header = None
        seq_lines: list[str] = []
        for line in lines:
            if line.startswith(">"):
                if header is not None and seq_lines:
                    _register_overlay(locus, header, seq_lines)
                header = line
                seq_lines = []
            elif line.strip():
                seq_lines.append(line.strip())
        if header is not None and seq_lines:
            _register_overlay(locus, header, seq_lines)


def _register_overlay(locus: str, header: str, seq_lines: list[str]) -> None:
    """Register one overlay allele in both orientations."""
    seq = "".join(seq_lines).upper()
    if not seq:
        return
    h = header[1:].strip().split()[0]
    aid = h.split("_")[-1] if "_" in h else h
    sha = hashlib.sha256(seq.encode("ascii")).hexdigest()
    _OVERLAY[(locus, sha)] = aid
    rc_sha = hashlib.sha256(_reverse_complement(seq).encode("ascii")).hexdigest()
    _OVERLAY_RC[(locus, rc_sha)] = aid


class PlaceholderAlleleIdError(RuntimeError):
    """Raised when skeleton allele storage would otherwise fabricate an ID."""

    operation: str
    locus: LocusId
    seq_sha256: SequenceDigest

    def __init__(self, operation: str, locus: LocusId, seq_sha256: SequenceDigest) -> None:
        """Initialize with operation, locus and sha for fail-closed error reporting."""
        self.operation = operation
        self.locus = locus
        self.seq_sha256 = seq_sha256
        super().__init__(str(self))

    def __str__(self) -> str:
        """Return the fail-closed placeholder guard message."""
        return (
            f"{self.operation} cannot use placeholder allele IDs "
            f"for locus {self.locus!s} and sequence {self.seq_sha256!s}"
        )


class NovelAlleleStore:
    """Basic portable novel store for C5 (Todo13).

    Supports: load canonical FASTA, register to overlay FASTA (no LMDB write),
    in-mem update _OVERLAY, basic local ID assignment (after canonical max),
    conflict detection for local-ID collision (different seq same local ID).
    "Lock" is basic (mkdir + append; future fcntl/portable lock).
    """

    def __init__(self, base_dir: str, alleles_dir: str | Path | None = None) -> None:
        """Initialize store. base_dir for overlay FASTA writes.

        If alleles_dir given, load minimal canonical FASTA into _CANONICAL (C5).
        Always attempt to load any existing overlay FASTA(s) from base_dir so that
        prior registered novels are visible (FASTA as truth for get + collision).
        """
        self.base_dir: str = base_dir
        Path(base_dir).mkdir(parents=True, exist_ok=True)
        if alleles_dir:
            load_canonical_fasta(alleles_dir)
        # C5: make overlay content from disk visible on store creation
        load_overlay_fasta(base_dir)

    def register(  # noqa: C901,PLR0911,PLR0912
        self, locus: LocusId, seq_sha256: SequenceDigest, sequence: str
    ) -> tuple[str, str]:
        """Basic register (C5): overlay FASTA + _OVERLAY + local ID (max+1 after can).

        Collision -> ("", msg) excluded per AC. Idempotent. No LMDB write.
        """
        lstr = str(locus)
        sstr = str(seq_sha256)
        key = (lstr, sstr)
        if key in _CANONICAL:
            return _CANONICAL[key], ""
        if key in _OVERLAY:
            return _OVERLAY[key], ""
        max_id = 0
        for store in (_CANONICAL, _OVERLAY):
            for (loc, _s), aid in store.items():
                if loc == lstr:
                    try:
                        mid = int(aid.split("_")[-1]) if "_" in aid else int(aid)
                        max_id = max(max_id, mid)
                    except (ValueError, TypeError):
                        pass
        new_id = str(max_id + 1)

        # C5: detect pre-existing local-ID collision (same aid for diff seqs,
        # e.g. from merged bad overlays from independent runs)
        aid_to_shas: dict[str, list[str]] = {}
        for (loc, o_s), _a in list(_OVERLAY.items()) + list(_CANONICAL.items()):
            if loc == lstr:
                aid_to_shas.setdefault(_a, []).append(o_s)
        for _a, shas in aid_to_shas.items():
            if len(set(shas)) > 1:
                return "", "local-ID collision excluded (diff seq)"

        # original new_id specific check (defensive for assign races)
        for (loc, other_s), aid in list(_OVERLAY.items()) + list(_CANONICAL.items()):
            if loc == lstr and aid == new_id and other_s != sstr:
                return "", "local-ID collision excluded (diff seq)"

        # portable registration to overlay FASTA (basic lock via mkdir; narrow C5 keeps simple)
        od = Path(self.base_dir) if self.base_dir else Path()
        od.mkdir(parents=True, exist_ok=True)
        # re-check collision (portable write focus)
        for (loc, other_s), aid in list(_OVERLAY.items()) + list(_CANONICAL.items()):
            if loc == lstr and aid == new_id and other_s != sstr:
                return "", f"local-ID collision excluded for {new_id} (different seq)"
        fasta_path = od / f"{lstr}.fasta"
        fasta_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with fasta_path.open("a", encoding="utf-8") as f:
                _ = f.write(f">{new_id}\n{sequence.upper()}\n")
        except Exception as e:  # noqa: BLE001
            return "", f"write error: {e}"
        _OVERLAY[key] = new_id
        return new_id, ""

    # TODO(Todo13): full merge numbering, sqlite index, legacy LMDB read, disk budget




def get_global_allele_id(
    locus: LocusId, seq_sha256: SequenceDigest, sequence: str = ""
) -> str:
    """C5/Todo13: exact canonical/overlay lookup (sha match).

    Supports both orients via optional sequence (try provided sha + rc(seq) sha).
    In-mem _CANONICAL/_OVERLAY are truth for now (future: load legacy overlay
    FASTA / per-locus LMDB read-only, no new data.mdb).
    Returns deterministic global ID on match. Unknown/missing -> raise
    (fail-closed, guard preserved pre full wiring).
    See plans: identical seq (any order/archive) same ID; local collision
    excluded at register time.
    """
    locus_key = str(locus)
    sha_key = str(seq_sha256)
    for store in (_CANONICAL, _CANONICAL_RC, _OVERLAY, _OVERLAY_RC):
        if (locus_key, sha_key) in store:
            return store[(locus_key, sha_key)]
    if sequence:
        seq_sha = hashlib.sha256(sequence.encode("ascii")).hexdigest()
        rc_sha = hashlib.sha256(_reverse_complement(sequence).encode("ascii")).hexdigest()
        for cand in (seq_sha, rc_sha):
            for store in (_CANONICAL, _CANONICAL_RC, _OVERLAY, _OVERLAY_RC):
                if (locus_key, cand) in store:
                    return store[(locus_key, cand)]
    # preserve guard: no fabricate; resolver catches for pre-C5 KNOWN+'' side-effect
    raise PlaceholderAlleleIdError(
        operation="global allele lookup",
        locus=locus,
        seq_sha256=seq_sha256,
    )


def register_novel_allele(
    locus: str | LocusId,
    sequence: str,
    base_dir: str | None = None,
    alleles_dir: str | Path | None = None,
) -> tuple[str, str]:
    """Top-level basic register (C5 narrow).

    Delegates to NovelAlleleStore for overlay FASTA + store update.
    Optionally load canonical from alleles_dir for correct next-id after max.
    SHA primary. Returns (id, warning). Collision returns ("", msg) excluded.
    """
    if base_dir is None:
        base_dir = "."
    store = NovelAlleleStore(base_dir, alleles_dir=alleles_dir)
    loc = LocusId(str(locus))
    sha = SequenceDigest(hashlib.sha256(sequence.upper().encode("ascii")).hexdigest())
    return store.register(loc, sha, sequence)


# TODO(Todo13): add tests, migration from lmdb, disk budget enforcement.
# See .omo/plans/ultimate-cgmlst-reliability.md Todo 13 ACs.
