# Results Schema V1

This document freezes the legacy `results.tsv` / `results.tsv.gz` contract before the reliability refactor. It is an executable inventory companion for `tests/test_contract_baseline.py`; it documents the current surface without changing production behavior.

## Column Order

```tsv
genome	locus	allele_id	status	length	pident	qcov	extended	strand	genome_start	genome_end	md5	qc_overall	qc_query_covered	qc_len_ok	qc_no_ambig	qc_in_frame	qc_start_codon	qc_stop_codon	qc_no_internal_stop	note
```

The first version has exactly 21 columns. Downstream readers must preserve this order when reading legacy v1 files.

## Column Inventory

| Position | Column | Current meaning |
| --- | --- | --- |
| 1 | `genome` | Genome identifier derived from the input FASTA stem. |
| 2 | `locus` | cgMLST locus identifier. |
| 3 | `allele_id` | Known or registered allele identifier when assigned; empty for unresolved/error states. |
| 4 | `status` | Current status string such as `known`, `registered`, `novel_candidate`, `invalid`, `low_identity`, or `paralog`. |
| 5 | `length` | Extracted allele/candidate length when available. |
| 6 | `pident` | Percent identity reported by the current search/typing path. |
| 7 | `qcov` | Query coverage reported by the current search/typing path. |
| 8 | `extended` | Extended or extracted candidate sequence text in legacy rows when present. |
| 9 | `strand` | `+` or `-` when coordinates are available. |
| 10 | `genome_start` | 1-based start coordinate in the merged/pseudogenome coordinate space. |
| 11 | `genome_end` | 1-based end coordinate in the merged/pseudogenome coordinate space. |
| 12 | `md5` | MD5 digest of the typed or candidate sequence when available. |
| 13 | `qc_overall` | Legacy QC aggregate value, commonly `PASS` or `FAIL`. |
| 14 | `qc_query_covered` | Legacy query-coverage QC detail. |
| 15 | `qc_len_ok` | Legacy length-window QC detail. |
| 16 | `qc_no_ambig` | Legacy ambiguity-base QC detail. |
| 17 | `qc_in_frame` | Legacy reading-frame QC detail. |
| 18 | `qc_start_codon` | Legacy start-codon QC detail. |
| 19 | `qc_stop_codon` | Legacy stop-codon QC detail. |
| 20 | `qc_no_internal_stop` | Legacy internal-stop QC detail. |
| 21 | `note` | Free-text note for diagnostics or failure context. |

## Archive V1 Baseline

Current v1-style run archives are plain ZIP archives without a versioned manifest contract. The captured E. coli ST131 archive member inventory is stored as `tests/fixtures/contract_baseline/v1_archive_members.txt`; it records 454 members from `merge/archives/colab_ecost131_cgmlst_run.zip`.

The compatibility surface discovered today is:

- one `results.tsv.gz` member under the run directory;
- a `novel_alleles.tsv` member when novel calls exist;
- a `novel_overlay/` tree containing paired `.fasta` and `.meta.json` files.

## Expected Deviations, Not Golden Behavior

These are current semantic defects or limitations that the baseline inventory records without blessing as future behavior:

- Legacy v1 coordinates are in the merged/pseudogenome coordinate space and do not prove literal contig coordinates.
- Some rescue paths can produce accepted or registered rows without complete alignment evidence.
- `novel_candidate` and `registered` behavior depends on the catalog-relaxed novel QC policy.
- The novel-divergence warning path depends on optional `parasail`; when `parasail` is absent, current code can register a distant novel sequence with an empty warning.
- Archive v1 discovery is member-name based and lacks member hashes, schema fingerprints, and an archive version field.

## Baseline Artifact Metrics

The current local E. coli artifacts were inspected for evidence only and were not copied into tests:

- `merge/global/results.tsv.gz`: 1,210,165 rows, 486 genomes, 2,499 loci, 21 v1 columns.
- `merge/global/allele_profile_matrix.tsv.gz`: 486 matrix rows.
- `merge/archives/colab_ecost131_cgmlst_run.zip`: 454 members, including `results.tsv.gz`, `novel_alleles.tsv`, and `novel_overlay/`.

