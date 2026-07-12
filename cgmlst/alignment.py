"""Small deterministic alignment helpers for target QC evidence."""

from __future__ import annotations

from dataclasses import dataclass

MATCH_SCORE = 1
MISMATCH_SCORE = -1
GAP_SCORE = -3


@dataclass(frozen=True, slots=True)
class AlignmentResult:
    """Global reference-to-candidate alignment evidence."""

    reference_aligned: str
    candidate_aligned: str
    cigar: str
    score: int
    matches: int
    mismatches: int
    inserted_bases: int
    deleted_bases: int

    @property
    def reference_coverage(self) -> float:
        """Return the percentage of reference positions represented."""
        reference_bases = sum(1 for base in self.reference_aligned if base != "-")
        if reference_bases == 0:
            return 0.0
        return 100.0

    @property
    def identity(self) -> float:
        """Return identity across aligned reference positions with candidate bases."""
        pairs = zip(self.reference_aligned, self.candidate_aligned, strict=True)
        aligned = sum(
            1
            for ref_base, query_base in pairs
            if ref_base != "-" and query_base != "-"
        )
        if aligned == 0:
            return 0.0
        return self.matches / aligned * 100.0


def align_global(reference: str, candidate: str) -> AlignmentResult:
    """Needleman-Wunsch global alignment with deterministic tie-breaking."""
    ref = reference.upper()
    query = candidate.upper()
    rows = len(ref) + 1
    cols = len(query) + 1
    scores = [[0] * cols for _ in range(rows)]
    moves = [[""] * cols for _ in range(rows)]

    for row in range(1, rows):
        scores[row][0] = row * GAP_SCORE
        moves[row][0] = "D"
    for col in range(1, cols):
        scores[0][col] = col * GAP_SCORE
        moves[0][col] = "I"

    for row in range(1, rows):
        for col in range(1, cols):
            diag_score = scores[row - 1][col - 1] + (
                MATCH_SCORE if ref[row - 1] == query[col - 1] else MISMATCH_SCORE
            )
            delete_score = scores[row - 1][col] + GAP_SCORE
            insert_score = scores[row][col - 1] + GAP_SCORE
            best_score, best_move = max(
                (diag_score, "M"),
                (delete_score, "D"),
                (insert_score, "I"),
                key=lambda item: (item[0], _move_priority(item[1])),
            )
            scores[row][col] = best_score
            moves[row][col] = best_move

    ref_aligned: list[str] = []
    query_aligned: list[str] = []
    row = len(ref)
    col = len(query)
    while row > 0 or col > 0:
        move = moves[row][col]
        if move == "M":
            row -= 1
            col -= 1
            ref_aligned.append(ref[row])
            query_aligned.append(query[col])
        elif move == "D":
            row -= 1
            ref_aligned.append(ref[row])
            query_aligned.append("-")
        else:
            col -= 1
            ref_aligned.append("-")
            query_aligned.append(query[col])

    ref_text = "".join(reversed(ref_aligned))
    query_text = "".join(reversed(query_aligned))
    return _summarize_alignment(ref_text, query_text, scores[-1][-1])


def _summarize_alignment(
    reference_aligned: str,
    candidate_aligned: str,
    score: int,
) -> AlignmentResult:
    matches = 0
    mismatches = 0
    inserted = 0
    deleted = 0
    cigar_parts: list[tuple[str, int]] = []
    for ref_base, query_base in zip(reference_aligned, candidate_aligned, strict=True):
        if ref_base == "-":
            op = "I"
            inserted += 1
        elif query_base == "-":
            op = "D"
            deleted += 1
        elif ref_base == query_base:
            op = "="
            matches += 1
        else:
            op = "X"
            mismatches += 1
        _append_cigar(cigar_parts, op)
    cigar = "".join(f"{count}{op}" for op, count in cigar_parts)
    return AlignmentResult(
        reference_aligned=reference_aligned,
        candidate_aligned=candidate_aligned,
        cigar=cigar,
        score=score,
        matches=matches,
        mismatches=mismatches,
        inserted_bases=inserted,
        deleted_bases=deleted,
    )


def _append_cigar(parts: list[tuple[str, int]], op: str) -> None:
    if parts and parts[-1][0] == op:
        previous_op, count = parts[-1]
        parts[-1] = (previous_op, count + 1)
        return
    parts.append((op, 1))


def _move_priority(move: str) -> int:
    priorities = {"M": 3, "D": 2, "I": 1}
    return priorities[move]
