"""cgmlst/pipeline.py.

C6 / original Todo14: transactional pipeline orchestrator and compatibility CLI facade.

Per plan (continuation-agent-spec.md and reliability.md).

Must:
- Create cgmlst/pipeline.py as sole orchestrator for discovery, preflight,
  staging, finder rounds, common reconstruction/QC, resolution, novel
  registration, validation, transaction commit, checkpoint and export.
- Make cgmlst_run.py parse/translate/delegate only.
- Resume only committed SQLite checkpoints.
- Watchdog stops only between safe units.
- Preserve stage-specific legacy invocations through adapters.

Must NOT (in this todo): wholesale rewrite of cgmlst_run.py; change
scientific behavior; infer resume from TSV/log/size.

References: state modules; cgmlst_run.py batch orchestration; runtime tests.

This is the first narrow skeleton. Implementation added in subsequent steps.

Acceptance (high level): effective presets; semantic resume reject; interrupt
loses only in-progress; committed never reprocess; no TSV resume; no engine
override after resolver.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


# Stage names from plan (exact, per C6)
STAGES: list[str] = [
    "discovery",
    "preflight",
    "staging",
    "finder_pass1",
    "finder_multi",
    "reconstruction_qc",
    "resolution",
    "novel_registration",
    "validation",
    "transaction_commit",
    "checkpoint",
    "export",
]


@dataclass(frozen=True, slots=True)
class _PipelineConfig:
    """Placeholder for config contract (will be expanded narrow)."""

    # TODO(C6): replace with real config dataclass from plan


class Pipeline:
    """Sole orchestrator (C6 skeleton).

    Per plan: discovery, preflight, staging, finder rounds,
    common reconstruction/QC, resolution, novel registration,
    validation, transaction commit, checkpoint, export.

    Resume only committed checkpoints.
    """

    def __init__(self, config: _PipelineConfig | Mapping[str, str] | None = None) -> None:
        """Initialize with config (placeholder)."""
        self.config: _PipelineConfig | Mapping[str, str] = config or {}

    def run(self) -> None:
        """Run full or partial pipeline transactionally.

        Must (per plan):
        - Only advance committed batches.
        - Stop watchdog only at safe boundaries.
        - Delegate legacy stage invocations through adapters.
        """
        msg = "C6 implementation in progress (narrow steps)"
        raise NotImplementedError(msg)


def run_pipeline(config: _PipelineConfig | Mapping[str, str] | None = None) -> None:
    """Convenience entry (will delegate to Pipeline)."""
    Pipeline(config).run()


__all__ = ["STAGES", "Pipeline", "run_pipeline"]
