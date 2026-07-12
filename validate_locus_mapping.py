from __future__ import annotations

import argparse
import csv
import gzip
import html
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO


RC_MAP = str.maketrans("ACGTNacgtn", "TGCANtgcan")
CALL_STATUSES = frozenset({"known", "registered", "novel_candidate"})
FASTA_SUFFIXES = (".fasta", ".fa", ".fna")


@dataclass(frozen=True, slots=True)
class GenomeRecord:
    genome_id: str
    path: Path
    contigs: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class AlleleRecord:
    locus: str
    allele_id: str
    source: str
    sequence: str


@dataclass(frozen=True, slots=True)
class MappingHit:
    contig: str
    start: int
    end: int
    strand: str


def rc(seq: str) -> str:
    return seq.translate(RC_MAP)[::-1].upper()


def md5_seq(seq: str) -> str:
    import hashlib

    return hashlib.md5(seq.upper().encode("ascii")).hexdigest()


def genome_stem(path: Path) -> str:
    name = path.name
    lowered = name.lower()
    if lowered.endswith((".gz", ".xz", ".bz2")):
        name = Path(name).stem
        lowered = name.lower()
    for suffix in FASTA_SUFFIXES:
        if lowered.endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


def open_text(path: Path, mode: str = "rt") -> TextIO:
    lowered = path.name.lower()
    if lowered.endswith(".gz"):
        return gzip.open(path, mode, encoding="utf-8", newline="")
    return path.open(mode, encoding="utf-8", newline="")


def iter_genome_paths(genomes_dir: Path, pattern: str, recursive: bool) -> list[Path]:
    paths = genomes_dir.rglob(pattern) if recursive else genomes_dir.glob(pattern)
    return sorted(path for path in paths if path.is_file())


def parse_fasta(path: Path) -> tuple[tuple[str, str], ...]:
    records: list[tuple[str, str]] = []
    header = ""
    seq_parts: list[str] = []
    with open_text(path) as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header:
                    records.append((header, "".join(seq_parts).upper()))
                header = line[1:].split(maxsplit=1)[0]
                seq_parts = []
                continue
            seq_parts.append(line)
    if header:
        records.append((header, "".join(seq_parts).upper()))
    return tuple(records)


def read_results(results: Path) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    with open_text(results) as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            grouped.setdefault(row.get("genome", ""), []).append(row)
    return grouped


def read_allele_from_fasta(path: Path, allele_id: str) -> str:
    if not path.is_file():
        return ""
    target = str(allele_id)
    header = ""
    seq_parts: list[str] = []
    with open_text(path) as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith(">"):
                if header and header.split(maxsplit=1)[0] == target:
                    return "".join(seq_parts).upper()
                header = line[1:].strip()
                seq_parts = []
                continue
            seq_parts.append(line)
    if header.split(maxsplit=1)[0] == target:
        return "".join(seq_parts).upper()
    return ""


def load_allele(
    alleles_dir: Path,
    novel_overlay: Path | None,
    locus: str,
    allele_id: str,
) -> AlleleRecord | None:
    canonical = read_allele_from_fasta(alleles_dir / f"{locus}.fasta", allele_id)
    if canonical:
        return AlleleRecord(locus, allele_id, "canonical", canonical)
    if novel_overlay is not None:
        novel = read_allele_from_fasta(novel_overlay / f"{locus}.fasta", allele_id)
        if novel:
            return AlleleRecord(locus, allele_id, "novel_overlay", novel)
    return None


def find_all(seq: str, needle: str) -> list[int]:
    positions: list[int] = []
    start = seq.find(needle)
    while start >= 0:
        positions.append(start)
        start = seq.find(needle, start + 1)
    return positions


def map_allele_to_genome(allele_seq: str, genome: GenomeRecord) -> list[MappingHit]:
    hits: list[MappingHit] = []
    forward = allele_seq.upper()
    reverse = rc(forward)
    for contig, contig_seq in genome.contigs:
        for pos in find_all(contig_seq, forward):
            hits.append(MappingHit(contig, pos + 1, pos + len(forward), "+"))
        if reverse != forward:
            for pos in find_all(contig_seq, reverse):
                hits.append(MappingHit(contig, pos + 1, pos + len(reverse), "-"))
    return hits


def choose_hit(hits: list[MappingHit], result_row: dict[str, str]) -> MappingHit | None:
    if not hits:
        return None
    try:
        reported_start = int(result_row.get("genome_start", "") or 0)
        reported_end = int(result_row.get("genome_end", "") or 0)
    except ValueError:
        reported_start = 0
        reported_end = 0
    reported_strand = result_row.get("strand", "")
    for hit in hits:
        if hit.start == reported_start and hit.end == reported_end and hit.strand == reported_strand:
            return hit
    return hits[0]


def audit_status(row: dict[str, str], allele: AlleleRecord | None, hits: list[MappingHit]) -> str:
    if row.get("status", "") not in CALL_STATUSES or not row.get("allele_id", ""):
        return "SKIP_NO_ALLELE"
    if allele is None:
        return "FAIL_ALLELE_NOT_FOUND"
    if not hits:
        return "FAIL_NO_EXACT_MAPPING"
    if len(hits) > 1:
        return "MULTIHIT_EXACT"
    return "PASS_EXACT"


def row_from_audit(
    genome: GenomeRecord,
    result_row: dict[str, str],
    allele: AlleleRecord | None,
    hits: list[MappingHit],
) -> dict[str, str]:
    selected = choose_hit(hits, result_row)
    allele_seq = allele.sequence if allele is not None else ""
    mapped_md5 = md5_seq(allele_seq) if selected is not None and allele_seq else ""
    return {
        "genome": genome.genome_id,
        "genome_file": str(genome.path),
        "locus": result_row.get("locus", ""),
        "allele_id": result_row.get("allele_id", ""),
        "result_status": result_row.get("status", ""),
        "audit_status": audit_status(result_row, allele, hits),
        "allele_source": allele.source if allele is not None else "",
        "allele_length": str(len(allele_seq)) if allele_seq else "",
        "allele_md5": md5_seq(allele_seq) if allele_seq else "",
        "result_md5": result_row.get("md5", ""),
        "exact_hit_count": str(len(hits)),
        "mapped_contig": selected.contig if selected is not None else "",
        "mapped_start": str(selected.start) if selected is not None else "",
        "mapped_end": str(selected.end) if selected is not None else "",
        "mapped_strand": selected.strand if selected is not None else "",
        "mapped_identity": "100.0" if selected is not None else "",
        "mapped_coverage": "100.0" if selected is not None else "",
        "mapped_md5": mapped_md5,
        "reported_start": result_row.get("genome_start", ""),
        "reported_end": result_row.get("genome_end", ""),
        "reported_strand": result_row.get("strand", ""),
        "reported_pident": result_row.get("pident", ""),
        "reported_qcov": result_row.get("qcov", ""),
        "qc_overall": result_row.get("qc_overall", ""),
        "note": result_row.get("note", ""),
    }


def find_overlaps(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    by_genome_contig: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in rows:
        if not row["mapped_start"] or not row["mapped_end"]:
            continue
        by_genome_contig.setdefault((row["genome"], row["mapped_contig"]), []).append(row)
    overlaps: list[dict[str, str]] = []
    for (genome, contig), group in by_genome_contig.items():
        sorted_group = sorted(group, key=lambda item: int(item["mapped_start"]))
        for left, right in zip(sorted_group, sorted_group[1:]):
            left_end = int(left["mapped_end"])
            right_start = int(right["mapped_start"])
            if right_start <= left_end:
                overlaps.append({
                    "genome": genome,
                    "contig": contig,
                    "left_locus": left["locus"],
                    "left_start": left["mapped_start"],
                    "left_end": left["mapped_end"],
                    "right_locus": right["locus"],
                    "right_start": right["mapped_start"],
                    "right_end": right["mapped_end"],
                    "overlap_bp": str(left_end - right_start + 1),
                })
    return overlaps


def write_tsv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, delimiter="\t", fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_bed(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        for row in rows:
            if not row["mapped_start"] or not row["mapped_end"]:
                continue
            name = f"{row['genome']}|{row['locus']}|{row['allele_id']}|{row['audit_status']}"
            handle.write(
                f"{row['mapped_contig']}\t{int(row['mapped_start']) - 1}\t"
                f"{row['mapped_end']}\t{name}\t0\t{row['mapped_strand']}\n"
            )


def write_gff3(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write("##gff-version 3\n")
        for row in rows:
            if not row["mapped_start"] or not row["mapped_end"]:
                continue
            attrs = {
                "ID": f"{row['genome']}_{row['locus']}_{row['allele_id']}",
                "Name": row["locus"],
                "allele_id": row["allele_id"],
                "audit_status": row["audit_status"],
                "genome": row["genome"],
            }
            attr_text = ";".join(f"{key}={html.escape(value)}" for key, value in attrs.items())
            handle.write(
                f"{row['mapped_contig']}\tcgmlst-audit\tgene\t{row['mapped_start']}\t"
                f"{row['mapped_end']}\t.\t{row['mapped_strand']}\t.\t{attr_text}\n"
            )


def status_class(status: str) -> str:
    if status.startswith("PASS"):
        return "pass"
    if status.startswith("MULTIHIT"):
        return "warn"
    if status.startswith("SKIP"):
        return "skip"
    return "fail"


def write_html_report(
    path: Path,
    rows: list[dict[str, str]],
    overlaps: list[dict[str, str]],
    missing_genomes: list[dict[str, str]],
) -> None:
    from collections import Counter

    counts = Counter(row["audit_status"] for row in rows)
    genome_counts = Counter(row["genome"] for row in rows)
    display_rows = rows[:2000]
    with path.open("w", encoding="utf-8") as handle:
        handle.write("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>cgMLST locus mapping audit</title>
<style>
body{font-family:Arial,sans-serif;margin:24px;background:#f7f7f4;color:#222}
h1,h2{margin:0 0 12px}
section{margin:22px 0}
table{border-collapse:collapse;width:100%;background:white}
th,td{border:1px solid #ddd;padding:6px 8px;font-size:12px;text-align:left;vertical-align:top}
th{background:#ecece6;position:sticky;top:0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.card{background:white;border:1px solid #ddd;padding:12px}
.pass{background:#e7f5e8}.warn{background:#fff3cd}.fail{background:#f8d7da}.skip{background:#e9ecef}
.small{color:#666;font-size:12px}
</style>
</head>
<body>
<h1>cgMLST locus mapping audit</h1>
""")
        handle.write("<section class=\"cards\">")
        handle.write(f"<div class=\"card\"><b>Genomes with rows</b><br>{len(genome_counts)}</div>")
        handle.write(f"<div class=\"card\"><b>Audit rows</b><br>{len(rows)}</div>")
        handle.write(f"<div class=\"card\"><b>Overlaps</b><br>{len(overlaps)}</div>")
        handle.write(f"<div class=\"card\"><b>Missing genomes</b><br>{len(missing_genomes)}</div>")
        for status, count in counts.most_common():
            handle.write(f"<div class=\"card {status_class(status)}\"><b>{html.escape(status)}</b><br>{count}</div>")
        handle.write("</section>")
        if missing_genomes:
            handle.write("<section><h2>Genomes without results rows</h2><table><tr><th>genome</th><th>file</th></tr>")
            for row in missing_genomes:
                handle.write(
                    f"<tr><td>{html.escape(row['genome'])}</td><td>{html.escape(row['genome_file'])}</td></tr>"
                )
            handle.write("</table></section>")
        if overlaps:
            handle.write("<section><h2>Mapped interval overlaps</h2><table><tr>")
            for key in overlaps[0]:
                handle.write(f"<th>{html.escape(key)}</th>")
            handle.write("</tr>")
            for row in overlaps[:1000]:
                handle.write("<tr>")
                for key in row:
                    handle.write(f"<td>{html.escape(row[key])}</td>")
                handle.write("</tr>")
            handle.write("</table></section>")
        handle.write("<section><h2>Locus mapping rows</h2>")
        handle.write("<p class=\"small\">Showing first 2000 rows; full data is in mapping_audit.tsv.</p><table><tr>")
        columns = [
            "genome",
            "locus",
            "allele_id",
            "result_status",
            "audit_status",
            "exact_hit_count",
            "mapped_contig",
            "mapped_start",
            "mapped_end",
            "mapped_strand",
            "reported_pident",
            "reported_qcov",
            "qc_overall",
        ]
        for key in columns:
            handle.write(f"<th>{html.escape(key)}</th>")
        handle.write("</tr>")
        for row in display_rows:
            handle.write(f"<tr class=\"{status_class(row['audit_status'])}\">")
            for key in columns:
                handle.write(f"<td>{html.escape(row.get(key, ''))}</td>")
            handle.write("</tr>")
        handle.write("</table></section></body></html>\n")


def audit_genomes(args: argparse.Namespace) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    results = read_results(args.results)
    genome_paths = iter_genome_paths(args.genomes_dir, args.pattern, args.recursive)
    if args.genome_id:
        selected = set(args.genome_id)
        genome_paths = [path for path in genome_paths if genome_stem(path) in selected]
    if args.max_genomes > 0:
        genome_paths = genome_paths[: args.max_genomes]
    rows: list[dict[str, str]] = []
    missing_genomes: list[dict[str, str]] = []
    for path in genome_paths:
        genome = GenomeRecord(genome_stem(path), path, parse_fasta(path))
        result_rows = results.get(genome.genome_id, [])
        if not result_rows:
            missing_genomes.append({"genome": genome.genome_id, "genome_file": str(path)})
            continue
        for result_row in result_rows:
            allele = None
            hits: list[MappingHit] = []
            if result_row.get("allele_id", "") and result_row.get("status", "") in CALL_STATUSES:
                allele = load_allele(
                    args.alleles_dir,
                    args.novel_overlay if args.novel_overlay else None,
                    result_row.get("locus", ""),
                    result_row.get("allele_id", ""),
                )
                if allele is not None:
                    hits = map_allele_to_genome(allele.sequence, genome)
            rows.append(row_from_audit(genome, result_row, allele, hits))
    overlaps = find_overlaps(rows)
    return rows, overlaps, missing_genomes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create an HTML/TSV mapping audit for cgMLST allele calls.")
    parser.add_argument("--results", type=Path, required=True, help="results.tsv or results.tsv.gz")
    parser.add_argument("--genomes-dir", type=Path, required=True, help="Folder with genome FASTA files")
    parser.add_argument("--alleles-dir", type=Path, required=True, help="Canonical cgMLST allele FASTA folder")
    parser.add_argument("--novel-overlay", type=Path, help="Global novel overlay folder")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output report directory")
    parser.add_argument("--genome-id", action="append", help="Specific genome ID to audit; repeatable")
    parser.add_argument("--pattern", default="*.gz", help="Genome glob pattern. Default: *.gz")
    parser.add_argument("-r", "--recursive", action="store_true", help="Search genomes recursively")
    parser.add_argument("--max-genomes", type=int, default=0, help="Limit number of genomes; 0 = no limit")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    rows, overlaps, missing_genomes = audit_genomes(args)
    fieldnames = [
        "genome",
        "genome_file",
        "locus",
        "allele_id",
        "result_status",
        "audit_status",
        "allele_source",
        "allele_length",
        "allele_md5",
        "result_md5",
        "exact_hit_count",
        "mapped_contig",
        "mapped_start",
        "mapped_end",
        "mapped_strand",
        "mapped_identity",
        "mapped_coverage",
        "mapped_md5",
        "reported_start",
        "reported_end",
        "reported_strand",
        "reported_pident",
        "reported_qcov",
        "qc_overall",
        "note",
    ]
    write_tsv(args.out_dir / "mapping_audit.tsv", rows, fieldnames)
    write_tsv(args.out_dir / "overlaps.tsv", overlaps, list(overlaps[0]) if overlaps else [
        "genome",
        "contig",
        "left_locus",
        "left_start",
        "left_end",
        "right_locus",
        "right_start",
        "right_end",
        "overlap_bp",
    ])
    write_tsv(args.out_dir / "missing_genomes.tsv", missing_genomes, ["genome", "genome_file"])
    write_bed(args.out_dir / "locus_mapping.bed", rows)
    write_gff3(args.out_dir / "locus_mapping.gff3", rows)
    write_html_report(args.out_dir / "report.html", rows, overlaps, missing_genomes)
    print(f"audited_rows={len(rows)} overlaps={len(overlaps)} missing_genomes={len(missing_genomes)}")
    print(f"html={args.out_dir / 'report.html'}")


if __name__ == "__main__":
    main()
