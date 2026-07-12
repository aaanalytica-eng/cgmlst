# Continuation planning record

status: approved-and-generated
pending action: executor starts only after explicit execution request

## Objective
Create a decision-complete agent specification for continuing the existing ultimate-cgmlst-reliability plan from the actual mixed legacy/typed state.

## Grounded current state
- Original Todos 1-9 are checked and have task-completed ledger entries.
- Original Todos 10-13 are open.
- Todo 10 has deterministic representative/exhaustive planning and partial runtime integration, but pass2/pass3 still contain direct write-back and synthetic fallback.
- Todo 11 has a typed BLASTN adapter, but real contig/QC is incomplete and legacy decision still updates results.
- Todo 12 has partial clustering/ranking, but exact lookup is placeholder and the production smoke call discards resolver output.
- Todo 13 is a skeleton; its hash-prefix global ID is fabricated and must not reach production.
- No Git repository exists, so evidence uses file inventory/hashes rather than commit claims.

## Adopted decisions
- Original plan remains normative; continuation spec adds recovery ordering and anti-overclaim gates.
- Strict TDD and independent evidence review are required.
- Complete engine candidate contracts before resolver, resolver before novel store, and scientific components before pipeline/export/archive/Colab.
- Candidate multiplicity is persisted before Todo14, not deferred until exporter work.
- Preserve legacy CLI/v1 readers, but not independent legacy scientific decisions on v2 path.
- Real manual QA means agent-driven CLI execution with captured artifacts.
- Under required real-tool mode missing LexicMap/BLASTN/Parasail is failure; optional mode may skip with exact reason.
- Archive determinism applies to normalized canonical content and global mapping, not ZIP metadata bytes.
- Final user approval is handoff acceptance, not a substitute for agent-executed QA.
- No user questions were required because thresholds, contracts, compatibility and scope are fixed by the original approved plan.

## Gap-analysis findings incorporated
- Fail closed before placeholder allele lookup can generate a FinalCall.
- Remove direct pass2/pass3/BLASTN write-back and synthetic QC.
- Preserve losing candidates and test multi-region paralog behavior.
- Add archive v2 integrity, crash hooks, dependency exit matrix and real-tool E2E.
- Do not advance to pipeline/export while Todos 10-13 remain incomplete.

