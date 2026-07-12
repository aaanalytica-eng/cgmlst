# Pass1 Reference Rules

`prepare_cgmlst.py` builds the Pass1 reference locally after it downloads
`ref_loci.csv` and the allele FASTA files from cgmlst.org. The normal workflow
does not download a reference FASTA from GitHub.

For every schema, loci appear in the exact row order from `ref_loci.csv`.
The allele FASTA filename is read from `Alleles`, or from the single trailing
FASTA cell used by the local cgmlst.org table layout. Unless a schema-specific
rule is listed below, the selected sequence is the first FASTA record in that
locus file.

## Acinetobacter baumannii

The local `abaumannii~` resource set contains 2,390 nonempty allele FASTA
files. Every historical Pass1 reference sequence matches the first record of
the corresponding FASTA file: 2,390 of 2,390 loci, with no missing loci,
extra files, or sequence differences. No schema-specific override is needed.

## Bacillus anthracis

The local `banthracis~` resource set contains 3,803 nonempty allele FASTA
files. Every historical Pass1 reference sequence matches the first record of
the corresponding FASTA file: 3,803 of 3,803 loci, with no missing loci,
extra files, or sequence differences. No schema-specific override is needed.

## E. coli (`Ecoli` or `Escherichia_coli`)

The historical E. coli Pass1 reference was checked against the local `eco~`
allele set. It uses first records for 2,501 of 2,513 loci, the following
explicit allele records for 11 loci, and one fixed historical sequence.

| Locus | Selected allele |
| --- | ---: |
| `AEJV01_03887` | 2 |
| `b2935` | 27 |
| `C_RS24035` | 3 |
| `C_RS24040` | 2 |
| `EAKF1_RS07940` | 3 |
| `EFER_RS06010` | 369 |
| `EFER_RS09440` | 42 |
| `NCTC12129_00311` | 2577 |
| `NCTC12129_01305` | 277 |
| `NCTC12129_03460` | 403 |
| `NCTC12129_03503` | 3 |

`NCTC12130_00627` uses a literal historical reference sequence. That sequence
is not present as a direct or reverse-complement allele in the current local
allele file, so no allele number can reproduce the validated historical Pass1
reference for this locus.

The rules are implemented in `pass1_reference.py`. When additional scheme
folders are ready, compare their validated Pass1 references with their allele
files and add an explicit rule only where the first FASTA record differs.

## Update 2026-07-10

`prepare_cgmlst.py` should still download a fresh `ref_loci.csv` from
cgmlst.org for every preparation run. The local Pass1 FASTA is built from
the downloaded allele files and `pass1_reference.py`; GitHub reference FASTA
download is no longer part of the normal workflow.

When prepared resources already exist, the script can reuse complete allele
FASTA and LMDB outputs. Use `--force` only when the schema files must be
rebuilt from scratch.
