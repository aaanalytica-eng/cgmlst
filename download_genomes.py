#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import csv
import gzip
import json
import logging
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from tool_resolver import ToolSearchRequest, resolve_tool


LOGGER = logging.getLogger("download_genomes")

FASTA_EXTENSIONS = (
    ".fna",
    ".fa",
    ".fasta",
    ".fsa",
    ".fas",
    ".fna.gz",
    ".fa.gz",
    ".fasta.gz",
    ".fsa.gz",
    ".fas.gz",
)
ACCESSION_RE = re.compile(r"(?<![A-Za-z0-9])(?:GCA|GCF)_\d+\.\d+(?!\d)")
BIOPROJECT_RE = re.compile(r"(?<![A-Za-z0-9])PRJ[A-Z]{0,3}\d+(?!\d)")
BIOSAMPLE_RE = re.compile(r"(?<![A-Za-z0-9])(?:SAMN|SAMEA|SAMD)\d+(?!\d)")
NCBI_ACCESSION_PATTERNS = {
    "assembly": ACCESSION_RE,
    "bioproject": BIOPROJECT_RE,
    "biosample": BIOSAMPLE_RE,
}

NCBI_DATASETS_URLS: dict[tuple[str, str], str] = {
    ("linux", "amd64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-amd64/datasets",
    ("linux", "arm64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-arm64/datasets",
    ("linux", "arm"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-arm/datasets",
    ("macos", "universal"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/mac/datasets",
    ("windows", "amd64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/win64/datasets.exe",
}
NCBI_DATAFORMAT_URLS: dict[tuple[str, str], str] = {
    ("linux", "amd64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-amd64/dataformat",
    ("linux", "arm64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-arm64/dataformat",
    ("linux", "arm"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/linux-arm/dataformat",
    ("macos", "universal"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/mac/dataformat",
    ("windows", "amd64"): "https://ftp.ncbi.nlm.nih.gov/pub/datasets/command-line/v2/win64/dataformat.exe",
}


@dataclass(frozen=True, slots=True)
class DownloadedGenome:
    source: str
    source_id: str
    source_path: Path
    output_path: Path
    bytes: int
    action: str


@dataclass(frozen=True, slots=True)
class NcbiDownloadResult:
    fasta_files: tuple[Path, ...]
    staged_rows: tuple[DownloadedGenome, ...] | None = None


class DownloadError(RuntimeError):
    pass


def setup_logging(log_file: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=handlers,
        force=True,
    )


def current_ncbi_platform() -> tuple[str, str]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "linux":
        if machine in {"x86_64", "amd64"}:
            return ("linux", "amd64")
        if machine in {"aarch64", "arm64"}:
            return ("linux", "arm64")
        if machine.startswith("arm"):
            return ("linux", "arm")
    if system == "darwin":
        return ("macos", "universal")
    if system == "windows":
        if machine in {"amd64", "x86_64"}:
            return ("windows", "amd64")
    raise DownloadError(f"Unsupported platform for automatic NCBI CLI download: {system}/{machine}")


def executable_name(name: str) -> str:
    return f"{name}.exe" if platform.system().lower() == "windows" else name


def ensure_executable(path: Path) -> None:
    if platform.system().lower() == "windows":
        return
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def should_install(mode: str, existing: Path | None) -> bool:
    if mode == "always":
        return True
    if mode == "never":
        return False
    return existing is None


def resolve_or_download_ncbi_tool(
    *,
    name: str,
    explicit: Path | None,
    tools_dir: Path,
    install_tools: str,
    dry_run: bool,
) -> Path:
    script_dir = Path(__file__).resolve().parent
    resolved = resolve_tool(
        ToolSearchRequest(
            name=name,
            script_dir=script_dir,
            explicit=explicit,
            tools_dir=tools_dir,
            env_var=f"CGMLST_{name.upper()}",
        )
    )
    if not should_install(install_tools, resolved):
        if resolved is None:
            raise DownloadError(f"{name} was not found and --install-tools=never was used")
        return resolved

    os_name, arch = current_ncbi_platform()
    url_map = NCBI_DATASETS_URLS if name == "datasets" else NCBI_DATAFORMAT_URLS
    url = url_map[(os_name, arch)]
    target_dir = tools_dir / "ncbi_datasets" / f"{os_name}-{arch}"
    target = target_dir / executable_name(name)
    if dry_run:
        LOGGER.info("DRY-RUN: would download %s from %s to %s", name, url, target)
        return target
    target_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".download")
    LOGGER.info("Downloading %s CLI: %s", name, url)
    urllib.request.urlretrieve(url, tmp)
    tmp.replace(target)
    ensure_executable(target)
    LOGGER.info("Ready: %s", target)
    return target


def ensure_bakrep(install_tools: str, dry_run: bool) -> str:
    found = shutil.which("bakrep")
    if not should_install(install_tools, Path(found) if found else None):
        if not found:
            raise DownloadError("bakrep was not found and --install-tools=never was used")
        return found
    cmd = [sys.executable, "-m", "pip", "install", "git+https://github.com/ag-computational-bio/bakrep-cli.git"]
    if dry_run:
        LOGGER.info("DRY-RUN: would run %s", quote_cmd(cmd))
        return "bakrep"
    run_cmd(cmd, "install bakrep-cli")
    found = shutil.which("bakrep")
    if not found:
        raise DownloadError("bakrep-cli was installed, but the bakrep command is still not on PATH")
    return found


def quote_cmd(cmd: Iterable[object]) -> str:
    return " ".join(str(part) for part in cmd)


def run_cmd(cmd: list[str], label: str, *, dry_run: bool = False, cwd: Path | None = None) -> None:
    if dry_run:
        LOGGER.info("DRY-RUN: would run %s", quote_cmd(cmd))
        return
    LOGGER.info("Running %s: %s", label, quote_cmd(cmd))
    subprocess.run(cmd, check=True, cwd=str(cwd) if cwd is not None else None)


def run_cmd_to_file(cmd: list[str], label: str, out: Path, *, dry_run: bool = False) -> None:
    if dry_run:
        LOGGER.info("DRY-RUN: would run %s > %s", quote_cmd(cmd), out)
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Running %s: %s > %s", label, quote_cmd(cmd), out)
    with out.open("w", encoding="utf-8", newline="") as handle:
        subprocess.run(cmd, check=True, stdout=handle)


def split_accession_values(values: Iterable[str]) -> list[str]:
    accessions: list[str] = []
    seen: set[str] = set()
    for raw in values:
        for token in re.split(r"[\s,;]+", raw.strip()):
            if not token or token.startswith("#"):
                continue
            if token not in seen:
                seen.add(token)
                accessions.append(token)
    return accessions


def chunked_values(values: list[str], chunk_size: int) -> Iterable[list[str]]:
    for start in range(0, len(values), chunk_size):
        yield values[start : start + chunk_size]


def read_accessions(
    path: Path | None,
    manual: list[str],
    max_accessions: int | None = None,
    filter_column: str | None = None,
    filter_contains: str | None = None,
    filter_regex: str | None = None,
    species: str | None = None,
    accession_kind: str = "auto",
) -> list[str]:
    raw_values: list[str] = []
    if path is not None:
        if not path.is_file():
            raise DownloadError(f"Accession file does not exist: {path}")
        if filter_column or filter_contains or filter_regex or species:
            raw_values.extend(read_filtered_accessions(path, filter_column, filter_contains, filter_regex, species, accession_kind))
        else:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            found = extract_ncbi_accessions(text, accession_kind)
            raw_values.extend(found if found else text.splitlines())
    raw_values.extend(manual)
    accessions = split_accession_values(raw_values)
    if max_accessions is not None:
        return accessions[:max_accessions]
    return accessions


def extract_ncbi_accessions(text: str, accession_kind: str) -> list[str]:
    if accession_kind == "auto":
        assembly = ACCESSION_RE.findall(text)
        return assembly if assembly else BIOPROJECT_RE.findall(text)
    pattern = NCBI_ACCESSION_PATTERNS[accession_kind]
    return pattern.findall(text)


def read_filtered_accessions(
    path: Path,
    filter_column: str | None,
    filter_contains: str | None,
    filter_regex: str | None,
    species: str | None,
    accession_kind: str,
) -> list[str]:
    contains = filter_contains or species
    column = filter_column or ("Scientific name" if species else None)
    pattern = re.compile(filter_regex, re.IGNORECASE) if filter_regex else None
    accessions: list[str] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise DownloadError(f"NCBI metadata file has no header: {path}")
        resolved_column = find_column(reader.fieldnames, (column,)) if column else None
        if column and resolved_column is None:
            available = ", ".join(reader.fieldnames[:20])
            raise DownloadError(f"Filter column '{column}' was not found. First columns: {available}")
        for row in reader:
            target = row.get(resolved_column, "") if resolved_column else "\t".join(row.values())
            if contains and contains.lower() not in target.lower():
                continue
            if pattern and not pattern.search(target):
                continue
            accessions.extend(extract_ncbi_accessions("\t".join(row.values()), accession_kind))
    return accessions


def entrez_url(endpoint: str, params: dict[str, str]) -> str:
    return f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/{endpoint}.fcgi?{urllib.parse.urlencode(params)}"


def read_entrez_json(endpoint: str, params: dict[str, str], sleep_seconds: float) -> dict:
    last_error: Exception | None = None
    for attempt in range(1, 6):
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        url = entrez_url(endpoint, params)
        request = urllib.request.Request(url, headers={"User-Agent": "cgmlst-download-genomes/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in {429, 500, 502, 503, 504}:
                raise
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
        time.sleep(min(60.0, sleep_seconds * attempt + 2.0))
    raise DownloadError(f"NCBI E-utilities request failed after retries: {last_error}") from last_error


def resolve_biosamples_to_assemblies(
    biosamples: list[str],
    *,
    email: str | None,
    api_key: str | None,
    sleep_seconds: float,
    out_tsv: Path,
) -> list[str]:
    out_tsv.parent.mkdir(parents=True, exist_ok=True)
    rows: list[list[str]] = []
    assemblies: list[str] = []
    seen_assemblies: set[str] = set()
    base_params: dict[str, str] = {}
    if email:
        base_params["email"] = email
    if api_key:
        base_params["api_key"] = api_key
    for idx, biosample in enumerate(biosamples, start=1):
        LOGGER.info("Resolving BioSample %d/%d: %s", idx, len(biosamples), biosample)
        search_params = {
            **base_params,
            "db": "assembly",
            "term": f"{biosample}[BioSample]",
            "retmode": "json",
            "retmax": "20",
        }
        search = read_entrez_json("esearch", search_params, sleep_seconds)
        uid_list = search.get("esearchresult", {}).get("idlist", [])
        if not uid_list:
            rows.append([biosample, "", "", "", "not_found"])
            continue
        summary_params = {
            **base_params,
            "db": "assembly",
            "id": ",".join(uid_list),
            "retmode": "json",
        }
        summary = read_entrez_json("esummary", summary_params, sleep_seconds)
        result = summary.get("result", {})
        matched = 0
        for uid in result.get("uids", []):
            record = result.get(uid, {})
            accession = record.get("assemblyaccession", "")
            if not accession:
                continue
            matched += 1
            rows.append([
                biosample,
                accession,
                record.get("assemblyname", ""),
                record.get("speciesname", ""),
                "resolved",
            ])
            if accession not in seen_assemblies:
                seen_assemblies.add(accession)
                assemblies.append(accession)
        if matched == 0:
            rows.append([biosample, "", "", "", "no_accession"])
    with out_tsv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["biosample", "assembly_accession", "assembly_name", "species", "status"])
        writer.writerows(rows)
    LOGGER.info("BioSample resolution table: %s", out_tsv)
    LOGGER.info("BioSamples resolved to unique assemblies: %d", len(assemblies))
    return assemblies


def decide_source(args: argparse.Namespace) -> str:
    if args.source != "auto":
        return args.source
    has_ncbi = bool(args.accessions_file or args.accession or args.ncbi_bioproject or args.ncbi_taxon)
    has_bakrep = bool(args.bakrep_tsv)
    has_enterobase = bool(args.enterobase_file)
    if sum(bool(value) for value in (has_ncbi, has_bakrep, has_enterobase)) > 1:
        raise DownloadError("Several input sources were provided. Use --source ncbi, --source bakrep, or --source enterobase.")
    if has_ncbi:
        return "ncbi"
    if has_bakrep:
        return "bakrep"
    if has_enterobase:
        return "enterobase"
    raise DownloadError("No input source was provided. Use --accessions-file/--accession/--ncbi-*, --bakrep-tsv, or --enterobase-file.")


def ncbi_download_mode(args: argparse.Namespace, accession_count: int) -> bool:
    if args.ncbi_dehydrated == "always":
        return True
    if args.ncbi_dehydrated == "never":
        return False
    return accession_count >= args.ncbi_dehydrated_threshold


def ncbi_download(args: argparse.Namespace) -> NcbiDownloadResult:
    args.work_dir.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.tools_dir.mkdir(parents=True, exist_ok=True)

    datasets = resolve_or_download_ncbi_tool(
        name="datasets",
        explicit=args.datasets_bin,
        tools_dir=args.tools_dir,
        install_tools=args.install_tools,
        dry_run=args.dry_run,
    )
    dataformat = resolve_or_download_ncbi_tool(
        name="dataformat",
        explicit=args.dataformat_bin,
        tools_dir=args.tools_dir,
        install_tools=args.install_tools,
        dry_run=args.dry_run,
    )

    package_zip = args.work_dir / args.ncbi_zip_name
    extracted_dir = args.work_dir / "ncbi_dataset_package"
    accessions = read_accessions(
        args.accessions_file,
        args.accession or [],
        args.ncbi_max_accessions,
        args.ncbi_filter_column,
        args.ncbi_filter_contains,
        args.ncbi_filter_regex,
        args.ncbi_species,
        args.ncbi_accession_kind,
    )
    if args.ncbi_accession_kind == "biosample" and accessions and args.ncbi_chunk_size > 0:
        if args.accessions_file:
            LOGGER.info("NCBI BioSamples selected: %d", len(accessions))
        return ncbi_chunked_biosample_download(args, datasets, dataformat, accessions)
    if args.ncbi_accession_kind == "biosample" and accessions:
        biosample_file = args.work_dir / "biosamples.used.txt"
        biosample_file.write_text("\n".join(accessions) + "\n", encoding="utf-8")
        accessions = resolve_biosamples_to_assemblies(
            accessions,
            email=args.ncbi_eutils_email,
            api_key=args.ncbi_eutils_api_key,
            sleep_seconds=args.ncbi_eutils_sleep,
            out_tsv=args.work_dir / "biosample_to_assembly.tsv",
        )
    if args.accessions_file:
        LOGGER.info("NCBI genome accessions selected: %d", len(accessions))
    if args.accessions_file and not accessions and not args.ncbi_bioproject and not args.ncbi_taxon:
        raise DownloadError(f"No usable NCBI genome accessions were found from {args.accessions_file} after applying filters")
    accession_file = args.work_dir / "accessions.used.txt"
    if accessions:
        accession_file.write_text("\n".join(accessions) + "\n", encoding="utf-8")
    if accessions and args.ncbi_chunk_size > 0:
        return ncbi_chunked_accession_download(args, datasets, dataformat, accessions)

    cmd = [str(datasets), "download", "genome"]
    dehydrated = False
    if accessions:
        cmd.extend(["accession", "--inputfile", str(accession_file)])
        dehydrated = ncbi_download_mode(args, len(accessions))
    elif args.ncbi_bioproject:
        cmd.extend(["accession", args.ncbi_bioproject])
        dehydrated = args.ncbi_dehydrated == "always"
    elif args.ncbi_taxon:
        cmd.extend(["taxon", args.ncbi_taxon])
        dehydrated = args.ncbi_dehydrated == "always"
    else:
        raise DownloadError("NCBI source requires --accessions-file, --accession, --ncbi-bioproject, or --ncbi-taxon")

    if args.ncbi_include:
        cmd.extend(["--include", args.ncbi_include])
    if dehydrated:
        cmd.append("--dehydrated")
    for extra in args.ncbi_extra_arg or []:
        cmd.append(extra)
    cmd.extend(["--filename", str(package_zip)])

    run_cmd(cmd, "NCBI datasets download", dry_run=args.dry_run)
    if args.dry_run:
        return NcbiDownloadResult(())

    if not package_zip.is_file():
        raise DownloadError(f"NCBI package was not created: {package_zip}")

    if extracted_dir.exists() and args.force:
        shutil.rmtree(extracted_dir)
    extracted_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Extracting %s to %s", package_zip, extracted_dir)
    with zipfile.ZipFile(package_zip) as zf:
        zf.extractall(extracted_dir)

    if dehydrated:
        run_cmd([str(datasets), "rehydrate", "--directory", str(extracted_dir)], "NCBI datasets rehydrate")

    copy_metadata(extracted_dir, args.work_dir)
    write_assembly_report_tsv(dataformat, args.work_dir, args.dry_run)
    return NcbiDownloadResult(tuple(find_fasta_files(extracted_dir)))


def ncbi_chunked_biosample_download(
    args: argparse.Namespace,
    datasets: Path,
    dataformat: Path,
    biosamples: list[str],
) -> NcbiDownloadResult:
    biosample_file = args.work_dir / "biosamples.used.txt"
    biosample_file.write_text("\n".join(biosamples) + "\n", encoding="utf-8")
    chunks_dir = prepare_ncbi_chunks_dir(args)
    biosample_chunks = list(chunked_values(biosamples, args.ncbi_chunk_size))
    LOGGER.info(
        "NCBI chunked BioSample download: %d BioSamples in %d chunks of up to %d",
        len(biosamples),
        len(biosample_chunks),
        args.ncbi_chunk_size,
    )

    all_fasta_files: list[Path] = []
    staged_rows: list[DownloadedGenome] = []
    seen_assemblies: set[str] = set()
    biosample_maps: list[Path] = []
    accession_file = args.work_dir / "accessions.used.txt"
    for chunk_index, biosample_chunk in enumerate(biosample_chunks, start=1):
        chunk_dir = prepare_ncbi_chunk_dir(chunks_dir, chunk_index, args.force)
        chunk_map = chunk_dir / "biosample_to_assembly.tsv"
        LOGGER.info("NCBI BioSample chunk %d/%d: resolving %d BioSamples", chunk_index, len(biosample_chunks), len(biosample_chunk))
        chunk_assemblies = resolve_biosamples_to_assemblies(
            biosample_chunk,
            email=args.ncbi_eutils_email,
            api_key=args.ncbi_eutils_api_key,
            sleep_seconds=args.ncbi_eutils_sleep,
            out_tsv=chunk_map,
        )
        biosample_maps.append(chunk_map)
        new_assemblies = [accession for accession in chunk_assemblies if accession not in seen_assemblies]
        seen_assemblies.update(new_assemblies)
        accession_file.write_text("\n".join(sorted(seen_assemblies)) + ("\n" if seen_assemblies else ""), encoding="utf-8")
        if not new_assemblies:
            LOGGER.info("NCBI BioSample chunk %d/%d: no new assemblies to download", chunk_index, len(biosample_chunks))
            continue
        chunk_fasta_files = ncbi_download_accession_chunk(
            args=args,
            datasets=datasets,
            accessions=new_assemblies,
            chunk_dir=chunk_dir,
            chunk_label=f"{chunk_index}/{len(biosample_chunks)}",
        )
        all_fasta_files.extend(chunk_fasta_files)
        staged_rows.extend(stage_ncbi_chunk(chunk_fasta_files, args, staged_rows))

    combine_tsv_files(biosample_maps, args.work_dir / "biosample_to_assembly.tsv")
    combine_metadata_from_chunks(chunks_dir, args.work_dir)
    write_assembly_report_tsv(dataformat, args.work_dir, args.dry_run)
    LOGGER.info("BioSamples resolved to unique assemblies: %d", len(seen_assemblies))
    return NcbiDownloadResult(tuple(all_fasta_files), tuple(staged_rows))


def ncbi_chunked_accession_download(
    args: argparse.Namespace,
    datasets: Path,
    dataformat: Path,
    accessions: list[str],
) -> NcbiDownloadResult:
    chunks_dir = prepare_ncbi_chunks_dir(args)
    accession_chunks = list(chunked_values(accessions, args.ncbi_chunk_size))
    LOGGER.info(
        "NCBI chunked accession download: %d assemblies in %d chunks of up to %d",
        len(accessions),
        len(accession_chunks),
        args.ncbi_chunk_size,
    )

    all_fasta_files: list[Path] = []
    staged_rows: list[DownloadedGenome] = []
    for chunk_index, accession_chunk in enumerate(accession_chunks, start=1):
        chunk_dir = prepare_ncbi_chunk_dir(chunks_dir, chunk_index, args.force)
        chunk_fasta_files = ncbi_download_accession_chunk(
            args=args,
            datasets=datasets,
            accessions=accession_chunk,
            chunk_dir=chunk_dir,
            chunk_label=f"{chunk_index}/{len(accession_chunks)}",
        )
        all_fasta_files.extend(chunk_fasta_files)
        staged_rows.extend(stage_ncbi_chunk(chunk_fasta_files, args, staged_rows))

    combine_metadata_from_chunks(chunks_dir, args.work_dir)
    write_assembly_report_tsv(dataformat, args.work_dir, args.dry_run)
    return NcbiDownloadResult(tuple(all_fasta_files), tuple(staged_rows))


def prepare_ncbi_chunks_dir(args: argparse.Namespace) -> Path:
    chunks_dir = args.work_dir / "ncbi_chunks"
    if chunks_dir.exists() and args.force:
        shutil.rmtree(chunks_dir)
    chunks_dir.mkdir(parents=True, exist_ok=True)
    return chunks_dir


def prepare_ncbi_chunk_dir(chunks_dir: Path, chunk_index: int, force: bool) -> Path:
    chunk_dir = chunks_dir / f"part_{chunk_index:04d}"
    if chunk_dir.exists() and force:
        shutil.rmtree(chunk_dir)
    chunk_dir.mkdir(parents=True, exist_ok=True)
    return chunk_dir


def ncbi_download_accession_chunk(
    *,
    args: argparse.Namespace,
    datasets: Path,
    accessions: list[str],
    chunk_dir: Path,
    chunk_label: str,
) -> list[Path]:
    accession_file = chunk_dir / "accessions.txt"
    package_zip = chunk_dir / args.ncbi_zip_name
    extracted_dir = chunk_dir / "ncbi_dataset_package"
    accession_file.write_text("\n".join(accessions) + "\n", encoding="utf-8")
    dehydrated = ncbi_download_mode(args, len(accessions))
    cmd = [
        str(datasets),
        "download",
        "genome",
        "accession",
        "--inputfile",
        str(accession_file),
    ]
    if args.ncbi_include:
        cmd.extend(["--include", args.ncbi_include])
    if dehydrated:
        cmd.append("--dehydrated")
    for extra in args.ncbi_extra_arg or []:
        cmd.append(extra)
    cmd.extend(["--filename", str(package_zip)])

    LOGGER.info("NCBI chunk %s: downloading %d assemblies", chunk_label, len(accessions))
    run_cmd(cmd, f"NCBI datasets download chunk {chunk_label}", dry_run=args.dry_run)
    if args.dry_run:
        return []
    if not package_zip.is_file():
        raise DownloadError(f"NCBI package was not created: {package_zip}")
    if extracted_dir.exists() and args.force:
        shutil.rmtree(extracted_dir)
    extracted_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("Extracting %s to %s", package_zip, extracted_dir)
    with zipfile.ZipFile(package_zip) as zf:
        zf.extractall(extracted_dir)
    if dehydrated:
        run_cmd([str(datasets), "rehydrate", "--directory", str(extracted_dir)], f"NCBI datasets rehydrate chunk {chunk_label}")
    return find_fasta_files(extracted_dir)


def stage_ncbi_chunk(
    chunk_fasta_files: list[Path],
    args: argparse.Namespace,
    staged_rows: list[DownloadedGenome],
) -> list[DownloadedGenome]:
    chunk_rows = stage_fasta_files(chunk_fasta_files, args, "ncbi")
    if chunk_rows and not args.dry_run:
        write_manifest([*staged_rows, *chunk_rows], args.manifest_out)
        LOGGER.info("Chunk staged genomes: %d; total staged so far: %d", len(chunk_rows), len(staged_rows) + len(chunk_rows))
    return chunk_rows


def combine_tsv_files(srcs: list[Path], dst: Path) -> None:
    existing = [src for src in srcs if src.is_file()]
    if not existing:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    header_written = False
    with dst.open("w", encoding="utf-8", newline="") as out:
        for src in existing:
            with src.open("r", encoding="utf-8", newline="") as inp:
                for line_index, line in enumerate(inp):
                    if line_index == 0:
                        if header_written:
                            continue
                        header_written = True
                    out.write(line)


def combine_metadata_from_chunks(chunks_dir: Path, work_dir: Path) -> None:
    report_files = sorted(chunks_dir.rglob("assembly_data_report.jsonl"))
    if report_files:
        report_out = work_dir / "assembly_data_report.jsonl"
        with report_out.open("w", encoding="utf-8") as out:
            for report in report_files:
                text = report.read_text(encoding="utf-8", errors="replace")
                out.write(text)
                if text and not text.endswith("\n"):
                    out.write("\n")
    for name in ("dataset_catalog.json", "md5sum.txt"):
        for src in sorted(chunks_dir.rglob(name)):
            dst = work_dir / name
            try:
                shutil.copy2(src, dst)
            except OSError as exc:
                LOGGER.warning("Could not copy metadata %s: %s", src, exc)
            break


def copy_metadata(extracted_dir: Path, work_dir: Path) -> None:
    for name in ("assembly_data_report.jsonl", "dataset_catalog.json", "md5sum.txt"):
        for src in extracted_dir.rglob(name):
            dst = work_dir / name
            if src.resolve() == dst.resolve():
                continue
            try:
                shutil.copy2(src, dst)
            except OSError as exc:
                LOGGER.warning("Could not copy metadata %s: %s", src, exc)


def write_assembly_report_tsv(dataformat: Path, work_dir: Path, dry_run: bool) -> None:
    report_jsonl = work_dir / "assembly_data_report.jsonl"
    report_tsv = work_dir / "assembly_data_report.tsv"
    if not report_jsonl.is_file():
        LOGGER.info("NCBI assembly_data_report.jsonl was not found; skipping dataformat TSV conversion")
        return
    run_cmd_to_file(
        [str(dataformat), "tsv", "genome", "--inputfile", str(report_jsonl), "--force"],
        "NCBI dataformat genome report",
        report_tsv,
        dry_run=dry_run,
    )


def bakrep_download(args: argparse.Namespace) -> list[Path]:
    if args.bakrep_tsv is None:
        raise DownloadError("BakRep source requires --bakrep-tsv")
    if not args.bakrep_tsv.is_file():
        raise DownloadError(f"BakRep TSV does not exist: {args.bakrep_tsv}")
    raw_dir = args.work_dir / "bakrep_download"
    if raw_dir.exists() and args.force:
        shutil.rmtree(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    sanitized_tsv = sanitize_bakrep_tsv(args.bakrep_tsv, args.work_dir / "bakrep_input.tsv")
    bakrep = ensure_bakrep(args.install_tools, args.dry_run)
    cmd = [
        bakrep,
        "download",
        "--tsv",
        str(sanitized_tsv),
        "--match",
        args.bakrep_match,
        "--directory",
        str(raw_dir),
    ]
    for extra in args.bakrep_extra_arg or []:
        cmd.append(extra)
    run_cmd(cmd, "BakRep download", dry_run=args.dry_run)
    if args.dry_run:
        return []
    return find_fasta_files(raw_dir)


def sanitize_bakrep_tsv(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    text = src.read_text(encoding="utf-8-sig")
    dst.write_text(text, encoding="utf-8", newline="")
    return dst


def enterobase_download(args: argparse.Namespace) -> list[Path]:
    if args.enterobase_file is None:
        raise DownloadError("EnteroBase source requires --enterobase-file")
    rows = read_enterobase_rows(args.enterobase_file, args.enterobase_max_records)
    LOGGER.info("EnteroBase rows with assembly barcodes: %d", len(rows))
    if args.dry_run:
        for row in rows[:10]:
            LOGGER.info(
                "DRY-RUN: would fetch %s (%s) from EnteroBase database %s",
                row["assembly_barcode"],
                row["strain_name"],
                args.enterobase_database,
            )
        return []
    token = args.enterobase_token or os.environ.get("ENTEROBASE_API_TOKEN")
    if not token:
        raise DownloadError("EnteroBase download requires --enterobase-token or ENTEROBASE_API_TOKEN")
    raw_dir = args.work_dir / "enterobase_download"
    if raw_dir.exists() and args.force:
        shutil.rmtree(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    for idx, row in enumerate(rows, start=1):
        barcode = row["assembly_barcode"]
        link = fetch_enterobase_fasta_link(
            database=args.enterobase_database,
            barcode=barcode,
            token=token,
            server=args.enterobase_server,
        )
        if not link:
            LOGGER.warning("No download_fasta_link for %s", barcode)
            continue
        out = raw_dir / f"{barcode}.fasta"
        LOGGER.info("Downloading EnteroBase assembly %d/%d: %s", idx, len(rows), barcode)
        download_enterobase_file(link, out, token)
        downloaded.append(out)
        if args.enterobase_sleep > 0 and idx < len(rows):
            time.sleep(args.enterobase_sleep)
    return downloaded


def read_enterobase_rows(path: Path, max_records: int | None) -> list[dict[str, str]]:
    if not path.is_file():
        raise DownloadError(f"EnteroBase file does not exist: {path}")
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise DownloadError(f"EnteroBase file has no header: {path}")
        assembly_col = find_column(reader.fieldnames, ("Assembly barcode", "Assembly Barcode", "assembly_barcode"))
        name_col = find_column(reader.fieldnames, ("Name", "strain_name", "Strain"))
        uberstrain_col = find_column(reader.fieldnames, ("Uberstrain", "Barcode", "strain_barcode"))
        if assembly_col is None:
            raise DownloadError("EnteroBase file must contain an 'Assembly barcode' column")
        for raw in reader:
            barcode = (raw.get(assembly_col) or "").strip()
            if not barcode or barcode.lower() == "nan":
                continue
            strain_name = (raw.get(name_col or "") or "").strip()
            strain_barcode = (raw.get(uberstrain_col or "") or "").strip()
            rows.append({
                "assembly_barcode": barcode,
                "strain_name": strain_name or strain_barcode or barcode,
                "strain_barcode": strain_barcode,
            })
            if max_records is not None and len(rows) >= max_records:
                break
    return rows


def find_column(fieldnames: list[str], candidates: tuple[str, ...]) -> str | None:
    normalized = {field.strip().lower(): field for field in fieldnames}
    for candidate in candidates:
        found = normalized.get(candidate.lower())
        if found is not None:
            return found
    return None


def fetch_enterobase_fasta_link(*, database: str, barcode: str, token: str, server: str) -> str | None:
    query = urllib.parse.urlencode([
        ("barcode", barcode),
        ("only_fields", "download_fasta_link"),
        ("only_fields", "barcode"),
        ("limit", "1"),
    ])
    url = f"{server.rstrip('/')}/api/v2.0/{database}/assemblies?{query}"
    data = json.loads(open_enterobase_url(url, token).decode("utf-8"))
    records = data.get("Assemblies") or data.get("assemblies") or []
    if not records:
        return None
    return records[0].get("download_fasta_link")


def download_enterobase_file(url: str, out: Path, token: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = open_enterobase_url(url, token)
    out.write_bytes(payload)


def open_enterobase_url(url: str, token: str) -> bytes:
    auth = base64.b64encode(f"{token}:".encode("utf-8")).decode("ascii")
    request = urllib.request.Request(url, headers={"Authorization": f"Basic {auth}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise DownloadError(f"EnteroBase HTTP {exc.code} for {url}: {body[:300]}") from exc


def find_fasta_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    found: list[Path] = []
    for path in root.rglob("*"):
        if path.is_file() and is_fasta(path):
            found.append(path)
    return sorted(found)


def is_fasta(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(ext) for ext in FASTA_EXTENSIONS)


def infer_source_id(path: Path) -> str:
    for part in reversed(path.parts):
        match = ACCESSION_RE.search(part)
        if match:
            return match.group(0)
    name = path.name
    for suffix in (".gz", ".fna", ".fa", ".fasta", ".fsa", ".fas"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
    return name


def output_name_for(source: Path, source_id: str, gzip_output: bool) -> str:
    low = source.name.lower()
    if source_id and source_id != source.stem:
        base = source_id
    else:
        base = source.name
        if low.endswith(".gz"):
            base = base[:-3]
        for ext in (".fasta", ".fna", ".fsa", ".fas", ".fa"):
            if base.lower().endswith(ext):
                base = base[: -len(ext)]
                break
    return f"{base}.fna.gz" if gzip_output else f"{base}.fna"


def stage_fasta_files(files: list[Path], args: argparse.Namespace, source: str) -> list[DownloadedGenome]:
    args.out_dir.mkdir(parents=True, exist_ok=True)
    staged: list[DownloadedGenome] = []
    seen_outputs: set[Path] = set()
    for src in files:
        source_id = infer_source_id(src)
        dst = args.out_dir / output_name_for(src, source_id, args.gzip_output)
        dst = unique_output_path(dst, seen_outputs)
        seen_outputs.add(dst)
        if dst.exists() and not args.force:
            staged.append(DownloadedGenome(source, source_id, src, dst, dst.stat().st_size, "existing"))
            continue
        if src.resolve() == dst.resolve():
            staged.append(DownloadedGenome(source, source_id, src, dst, dst.stat().st_size, "in_place"))
            continue
        if args.dry_run:
            LOGGER.info("DRY-RUN: would stage %s -> %s", src, dst)
            continue
        LOGGER.info("Staging genome %s -> %s", src, dst)
        copy_fasta(src, dst, gzip_output=args.gzip_output)
        staged.append(DownloadedGenome(source, source_id, src, dst, dst.stat().st_size, "staged"))
    return staged


def unique_output_path(path: Path, seen: set[Path]) -> Path:
    if path not in seen:
        return path
    stem = path.name
    suffix = ""
    if stem.endswith(".gz"):
        suffix = ".gz"
        stem = stem[:-3]
    ext = Path(stem).suffix
    base = stem[: -len(ext)] if ext else stem
    for idx in range(2, 10_000):
        candidate = path.with_name(f"{base}_{idx}{ext}{suffix}")
        if candidate not in seen and not candidate.exists():
            return candidate
    raise DownloadError(f"Could not create unique output name for {path}")


def copy_fasta(src: Path, dst: Path, *, gzip_output: bool) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_gz = src.name.lower().endswith(".gz")
    dst_gz = dst.name.lower().endswith(".gz")
    if gzip_output and dst_gz:
        if src_gz:
            shutil.copy2(src, dst)
            return
        with src.open("rb") as inp, gzip.open(dst, "wb", compresslevel=6) as out:
            shutil.copyfileobj(inp, out)
        return
    if src_gz and not dst_gz:
        with gzip.open(src, "rb") as inp, dst.open("wb") as out:
            shutil.copyfileobj(inp, out)
        return
    shutil.copy2(src, dst)


def write_manifest(rows: list[DownloadedGenome], manifest: Path) -> None:
    manifest.parent.mkdir(parents=True, exist_ok=True)
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["source", "source_id", "source_path", "output_path", "bytes", "action"])
        for row in rows:
            writer.writerow([
                row.source,
                row.source_id,
                str(row.source_path),
                str(row.output_path),
                row.bytes,
                row.action,
            ])


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Prepare genome FASTA inputs for cgmlst_run.py from NCBI Datasets, BakRep, or EnteroBase.",
    )
    p.add_argument("--source", choices=("auto", "ncbi", "bakrep", "enterobase"), default="auto")
    p.add_argument("--out-dir", type=Path, default=Path("genomes"))
    p.add_argument("--work-dir", type=Path, default=Path("genome_download_work"))
    p.add_argument("--tools-dir", type=Path, default=Path("tools"))
    p.add_argument("--install-tools", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--log-file", type=Path, default=None)
    p.add_argument("--manifest-out", type=Path, default=None)
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-gzip-output", dest="gzip_output", action="store_false")
    p.set_defaults(gzip_output=True)

    ncbi = p.add_argument_group("NCBI Datasets input")
    ncbi.add_argument("--accessions-file", type=Path)
    ncbi.add_argument("--accession", action="append", default=[])
    ncbi.add_argument("--ncbi-bioproject")
    ncbi.add_argument("--ncbi-taxon")
    ncbi.add_argument("--ncbi-include", default="genome")
    ncbi.add_argument("--ncbi-dehydrated", choices=("auto", "always", "never"), default="auto")
    ncbi.add_argument("--ncbi-dehydrated-threshold", type=int, default=1000)
    ncbi.add_argument("--ncbi-max-accessions", type=int)
    ncbi.add_argument("--ncbi-chunk-size", type=int, default=0)
    ncbi.add_argument("--ncbi-accession-kind", choices=("auto", "assembly", "bioproject", "biosample"), default="auto")
    ncbi.add_argument("--ncbi-eutils-email")
    ncbi.add_argument("--ncbi-eutils-api-key")
    ncbi.add_argument("--ncbi-eutils-sleep", type=float, default=0.4)
    ncbi.add_argument("--ncbi-species")
    ncbi.add_argument("--ncbi-filter-column")
    ncbi.add_argument("--ncbi-filter-contains")
    ncbi.add_argument("--ncbi-filter-regex")
    ncbi.add_argument("--ncbi-extra-arg", action="append", default=[])
    ncbi.add_argument("--ncbi-zip-name", default="ncbi_genomes.zip")
    ncbi.add_argument("--datasets-bin", type=Path)
    ncbi.add_argument("--dataformat-bin", type=Path)

    bakrep = p.add_argument_group("BakRep input")
    bakrep.add_argument("--bakrep-tsv", type=Path)
    bakrep.add_argument("--bakrep-match", default="tool:bakta,filetype:fna")
    bakrep.add_argument("--bakrep-extra-arg", action="append", default=[])

    enterobase = p.add_argument_group("EnteroBase input")
    enterobase.add_argument("--enterobase-file", type=Path)
    enterobase.add_argument("--enterobase-database", default="ecoli")
    enterobase.add_argument("--enterobase-token")
    enterobase.add_argument("--enterobase-server", default="https://enterobase.warwick.ac.uk")
    enterobase.add_argument("--enterobase-max-records", type=int)
    enterobase.add_argument("--enterobase-sleep", type=float, default=2.0)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.log_file is None:
        args.log_file = args.work_dir / "download_genomes.log"
    if args.manifest_out is None:
        args.manifest_out = args.work_dir / "download_manifest.tsv"
    setup_logging(args.log_file)
    try:
        source = decide_source(args)
        LOGGER.info("Selected source: %s", source)
        if source == "ncbi":
            ncbi_result = ncbi_download(args)
            fasta_files = list(ncbi_result.fasta_files)
            if ncbi_result.staged_rows is None:
                rows = stage_fasta_files(fasta_files, args, source)
            else:
                rows = list(ncbi_result.staged_rows)
        elif source == "bakrep":
            fasta_files = bakrep_download(args)
            rows = stage_fasta_files(fasta_files, args, source)
        elif source == "enterobase":
            fasta_files = enterobase_download(args)
            rows = stage_fasta_files(fasta_files, args, source)
        else:
            raise DownloadError(f"Unsupported source: {source}")
        if not args.dry_run:
            write_manifest(rows, args.manifest_out)
        LOGGER.info("Genome FASTA files found: %d", len(fasta_files))
        LOGGER.info("Genome FASTA files staged in %s: %d", args.out_dir, len(rows))
        if args.manifest_out:
            LOGGER.info("Manifest: %s", args.manifest_out)
    except (DownloadError, subprocess.CalledProcessError, OSError, zipfile.BadZipFile) as exc:
        LOGGER.error("ERROR: %s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
