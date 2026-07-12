# C2 Manual QA - Multi-Allele Candidate Ledger

Scenario: manual C2 ledger with allele 749 and a second exact hit on a separate original contig.
Invocation: PowerShell pipeline to `python -` from repository root, using `candidate_call_from_subseq_evidence(...)` with explicit schema fingerprint, input SHA, batch identity, contig coordinates, strand, CIGAR, score, sequence hashes, and QC, then `write_multi_allele_candidate_ledger(...)`.

Captured ledger artifact: `.omo/evidence/task-C2-manual-pass2-candidates.369647196e336658.tsv.gz`
Ledger SHA-256: `369647196e336658c6484fa637fe46143b433eb272984d031580bfded12ef6ab`
Binary observable: gzip TSV exists, parses with 2 rows, both accepted, both selected, both with non-empty input SHA, contig coordinates, strand, CIGAR, score, and sequence SHA.

Rows inspected:

| query_allele_id | candidate_id | input_sha256 | contig | contig_start | contig_end | strand | CIGAR | score | sequence_sha256 | acceptance | selected |
| --- | --- | --- | --- | ---: | ---: | --- | --- | ---: | --- | --- | --- |
| 749 | 2d803d73b1b70ae0d2482b670f65da274bdb9e5547d973c44aa651cf98632d6d | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | contig_a | 100 | 111 | + | 12M | 12 | 0592cedeabbf836d8d1c7456417c7653ac208f71e904d3d0ab37faf711021aff | accepted | true |
| 2 | a65693ec02169aea3f93c8074d22e5fae00ba37d546b6443fc79caca5c540bdd | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa | contig_b | 200 | 211 | + | 12M | 12 | 927795ebe6169f7b1a865a44820e26997dec9b51bf659a9a6de06b2958964a75 | accepted | true |

Manual verdict: pass. The ledger demonstrates allele 749 through candidate emission and two exact independent hits preserved as separate candidate rows with real evidence fields. Resolver/state final-call integration remains deferred to C4/C6 by plan.