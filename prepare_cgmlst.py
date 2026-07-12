#!/usr/bin/env python3
# prepare_cgmlst.py — self-contained resource preparation for cgMLST pipeline.
# No dependencies on main_scr/ modules — only pip packages.
"""
Подготавливает ресурсы для cgMLST-пайплайна:

  1. Скачивает схему с cgmlst.org: ref_loci.csv + аллельные FASTA.
  2. Собирает Pass1 референс локально из аллелей в порядке ref_loci.csv.
  3. Для каждого локуса строит LMDB (md5 → allele_id).

Всё — одной командой, без зависимостей от main_scr/*.py.
"""
from __future__ import annotations

class CgmlstError(Exception):
    """Pipeline error indicating a validation or execution failure."""
    pass

import argparse
import hashlib
import io
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

# Force UTF-8 for stdout/stderr so Cyrillic prints correctly on Windows (cp1252).
if sys.stdout.encoding and sys.stdout.encoding.upper() not in ("UTF-8", "UTF8"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import requests
import urllib3
from bs4 import BeautifulSoup
from tqdm import tqdm
from urllib.parse import urljoin

from pass1_reference import Pass1ReferenceBuildError, Pass1ReferenceBuildRequest, build_pass1_reference_from_alleles, pass1_reference_filename, _ordered_locus_filenames
from cgmlst.schema import SchemaPolicyError, build_schema_policy, write_schema_policy

try:
    import lmdb
    LMDB_AVAILABLE = True
except ImportError:
    LMDB_AVAILABLE = False

try:
    from Bio import SeqIO
    BIOPYTHON_AVAILABLE = True
except ImportError:
    BIOPYTHON_AVAILABLE = False


# ── logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("prepare_cgmlst")

# ── константы ──────────────────────────────────────────────────────────────
CGMLST_SCHEMAS_URL = "https://www.cgmlst.org/ncs/"
# LMDB map_size controls the maximum DB file size. With writemap=True LMDB
# creates data.mdb approximately as large as map_size, so a fixed 100 MiB per
# locus makes the Beam Volume look huge and slows down copying thousands of DBs.
# The DB stores only md5(seq) -> allele_id, not the sequence itself, so most
# loci need only a few MiB. The builder below estimates per-locus size and
# retries with a larger map when needed.
LMDB_MAP_SIZE_MIN_BYTES = 4 * 1024 * 1024      # 4 MiB per small locus
LMDB_MAP_SIZE_MAX_BYTES = 512 * 1024 * 1024    # safety cap for unusually huge loci
LMDB_MAP_SIZE_PER_RECORD_BYTES = 1024          # generous LMDB/page overhead estimate
LMDB_MAP_SIZE_FIXED_OVERHEAD_BYTES = 256 * 1024


# ═══════════════════════════════════════════════════════════════════════════
#  Хелперы
# ═══════════════════════════════════════════════════════════════════════════

def _os_default_exe(name: str) -> str:
    """Вернуть имя exe для текущей ОС (добавить .exe / _m)."""
    s = platform.system()
    script_dir = Path(__file__).parent.resolve()
    if s == "Windows":
        return str(script_dir / f"{name}.exe")
    elif s == "Darwin":
        return str(script_dir / f"{name}_m")
    else:
        return str(script_dir / name)


def _ensure_dir(path: Path, label: str) -> None:
    """Создать директорию, если её нет."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.error("Не удалось создать %s (%s): %s", label, path, e)
        raise CgmlstError("Fatal error (see log above)")


def _sha256(path: Path) -> str | None:
    """SHA-256 хеш файла."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════════════
#  1. Локальная сборка Pass1 референса
# ═══════════════════════════════════════════════════════════════════════════

def build_pass1_reference(schema_name: str, ref_loci_path: Path, alleles_dir: Path, dest_dir: Path) -> Path:
    output_path = dest_dir / pass1_reference_filename(schema_name)
    request = Pass1ReferenceBuildRequest(
        ref_loci_path=ref_loci_path,
        alleles_dir=alleles_dir,
        output_path=output_path,
        schema_name=schema_name,
    )
    try:
        generated = build_pass1_reference_from_alleles(request)
    except Pass1ReferenceBuildError as e:
        logger.error("Не удалось собрать локальный Pass1: %s", e)
        raise CgmlstError("Fatal error (see log above)") from e
    logger.info(
        "Pass1 собран локально: %s (%d локусов; allele 1=%d, правила=%d, sequence override=%d)",
        generated.path,
        generated.locus_count,
        generated.first_allele_count,
        generated.rule_allele_count,
        generated.literal_override_count,
    )
    return generated.path


# ═══════════════════════════════════════════════════════════════════════════
#  2. Скачивание схемы с cgmlst.org
# ═══════════════════════════════════════════════════════════════════════════

def fetch_schema_table() -> list[dict]:
    """Public: Получить таблицу схем с cgmlst.org. (GUI and scripts should prefer this)."""
    return _fetch_schema_table()


def _fetch_schema_table() -> list[dict]:
    """Получить таблицу схем с cgmlst.org."""
    logger.info("Загружаю список схем с %s", CGMLST_SCHEMAS_URL)
    resp = requests.get(CGMLST_SCHEMAS_URL, timeout=(15, 60), verify=False)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    table = soup.find("table")
    if not table:
        logger.error("Таблица схем не найдена на странице")
        return []
    rows = []
    for tr in table.find_all("tr")[1:]:
        cells = tr.find_all("td")
        if not cells:
            continue
        first = cells[0]
        link_tag = first.find("a", href=True)
        if not link_tag:
            continue
        href = urljoin(CGMLST_SCHEMAS_URL, link_tag["href"])
        if "/ncs/schema/" not in href:
            continue
        name = first.get_text(strip=True)
        code = href.strip("/").split("/")[-1]
        rows.append({"name": name, "code": code, "url": href.strip("/") + "/"})
    logger.info("Найдено %d схем", len(rows))
    return rows


def _find_schema(schema_arg: str, table: list[dict]) -> dict | None:
    """Найти схему по частичному совпадению имени."""
    arg_lower = schema_arg.lower()
    normalized_arg = "".join(char for char in arg_lower if char.isalnum())
    exact = None
    partials = []
    for s in table:
        normalized_name = "".join(char for char in s["name"].lower() if char.isalnum())
        normalized_code = "".join(char for char in s["code"].lower() if char.isalnum())
        if (
            arg_lower == s["name"].lower()
            or arg_lower == s["code"].lower()
            or normalized_arg == normalized_name.removesuffix("cgmlst")
            or normalized_arg == normalized_code
        ):
            exact = s
            break
        if arg_lower in s["name"].lower() or arg_lower in s["code"].lower():
            partials.append(s)
    if exact:
        return exact
    if len(partials) == 1:
        return partials[0]
    if len(partials) > 1:
        logger.error("Несколько совпадений для '%s': %s",
                     schema_arg, [p["name"] for p in partials])
        return None
    logger.error("Схема '%s' не найдена. Доступные: %s",
                 schema_arg, ", ".join(s["name"] for s in table[:20]))
    return None


def _download_ref_loci_csv(schema_info: dict, locus_path: Path) -> bool:
    locus_url = f'{schema_info["url"]}locus/?content-type=csv'
    staged_path = locus_path.with_name(f".{locus_path.name}.download")
    logger.info("Скачиваю ref_loci.csv заново: %s", locus_url)
    try:
        response = requests.get(locus_url, timeout=(15, 600), verify=False)
        response.raise_for_status()
        staged_path.unlink(missing_ok=True)
        with open(staged_path, "wb") as handle:
            handle.write(response.content)
        staged_path.replace(locus_path)
    except (OSError, requests.RequestException) as error:
        staged_path.unlink(missing_ok=True)
        logger.error("Ошибка ref_loci.csv: %s", error)
        return False
    logger.info("ref_loci.csv сохранён: %s (%d байт)", locus_path, locus_path.stat().st_size)
    return True


def refresh_ref_loci_csv(schema_name: str, locus_path: Path) -> dict | None:
    table = _fetch_schema_table()
    if not table:
        return None
    schema_info = _find_schema(schema_name, table)
    if not schema_info:
        return None
    if not _download_ref_loci_csv(schema_info, locus_path):
        return None
    return schema_info


from concurrent.futures import ThreadPoolExecutor, as_completed
import time
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def _download_single_allele(url: str, dest: Path) -> bool:
    try:
        resp = requests.get(url, timeout=(15, 60), verify=False)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            f.write(resp.content)
        return True
    except Exception as e:
        logger.debug("Ошибка загрузки %s: %s", url, e)
        return False

def _download_alleles_fallback(schema_url: str, db_dir: Path) -> bool:
    """Fallback: парсит HTML страницу локусов и качает FASTA-файлы индивидуально."""
    locus_url = urljoin(schema_url, "locus/")
    logger.info("Fallback: парсинг списка локусов из %s", locus_url)
    
    try:
        resp = requests.get(locus_url, timeout=(15, 60), verify=False)
        resp.raise_for_status()
    except Exception as e:
        logger.error("Fallback не удался (ошибка доступа к %s): %s", locus_url, e)
        return False
        
    soup = BeautifulSoup(resp.text, "lxml")
    table = soup.find("table")
    if not table:
        logger.error("Fallback не удался: таблица не найдена на %s", locus_url)
        return False
        
    download_links = []
    for a in table.find_all("a"):
        href = a.get("href", "")
        if href.endswith(".fasta/"):
            # cgmlst.org links are like /ncs/schema/Saureus/locus/SACOL0001.fasta/
            # and when downloaded they return the FASTA text. 
            # We map it to db_dir / SACOL0001.fasta
            fname = href.rstrip('/').split('/')[-1]
            full_url = urljoin(locus_url, href)
            download_links.append((full_url, db_dir / fname))
            
    if not download_links:
        logger.error("Fallback не удался: не найдено ссылок на .fasta/")
        return False
        
    logger.info("Fallback: найдено %d аллелей для скачивания. Запуск загрузки...", len(download_links))
    
    success = 0
    fail = 0
    
    # 10 threads is gentle enough for the server but fast enough to avoid hours of waiting
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_download_single_allele, url, dest): dest.name for url, dest in download_links}
        
        # Simple progress tracking
        from tqdm import tqdm
        for fut in tqdm(as_completed(futures), total=len(futures), desc="Fallback Download", unit="fasta"):
            if fut.result():
                success += 1
            else:
                fail += 1
                
    logger.info("Fallback завершен: %d успешно, %d ошибок", success, fail)
    return fail == 0


def _allele_fastas_complete(ref_loci_path: Path, db_dir: Path) -> bool:
    try:
        expected = [filename for _locus, filename in _ordered_locus_filenames(ref_loci_path)]
    except Pass1ReferenceBuildError as e:
        logger.warning("Не удалось проверить локальные allele FASTA: %s", e)
        return False
    missing = [filename for filename in expected if not (db_dir / filename).is_file()]
    if missing:
        logger.info(
            "Локальные allele FASTA неполные: нет %d/%d файлов",
            len(missing),
            len(expected),
        )
        return False
    logger.info("Локальные allele FASTA уже готовы: %d/%d файлов", len(expected), len(expected))
    return True


def _clear_schema_outputs(db_dir: Path) -> None:
    fasta_count = 0
    lmdb_count = 0
    for fasta_path in db_dir.glob("*.fasta"):
        fasta_path.unlink()
        fasta_count += 1
    for lmdb_dir in db_dir.glob("*.lmdb"):
        if lmdb_dir.is_dir():
            shutil.rmtree(lmdb_dir)
            lmdb_count += 1
    if fasta_count or lmdb_count:
        logger.info("--force: удалено FASTA=%d, LMDB=%d из %s", fasta_count, lmdb_count, db_dir)


def download_schema(schema_name: str, db_dir: Path, force: bool = False) -> dict | None:
    """Скачать схему: ref_loci.csv + аллельные FASTA (zip)."""
    table = _fetch_schema_table()
    if not table:
        return None
    found = _find_schema(schema_name, table)
    if not found:
        return None

    logger.info("Схема: %s (code=%s)", found["name"], found["code"])

    locus_path = db_dir.parent / "ref_loci.csv"
    if not _download_ref_loci_csv(found, locus_path):
        return None
    if force:
        _clear_schema_outputs(db_dir)
    elif _allele_fastas_complete(locus_path, db_dir):
        return {
            "schema_name": found["name"],
            "schema_code": found["code"],
            "schema_url": found["url"],
            "dbs_dir": str(db_dir),
            "locus_file": str(locus_path),
        }

    # alleles.zip
    alleles_url = f'{found["url"]}alleles/'
    zip_path = db_dir.parent / f"dbs_{found['code']}.zip"
    logger.info("Скачиваю аллели: %s", alleles_url)
    try:
        # stream=True with iter_content prevents MemoryError and keeps connection active
        resp = requests.get(alleles_url, timeout=(30, 3600), verify=False, stream=True)
        resp.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
        logger.info("ZIP скачан: %s (%d МБ)", zip_path.name,
                    zip_path.stat().st_size // 1024 // 1024)
        # распаковка
        _ensure_dir(db_dir, "alleles dir")
        logger.info("Распаковываю в %s ...", db_dir)
        with zipfile.ZipFile(zip_path, "r") as z:
            z.extractall(db_dir)
        zip_path.unlink()
        logger.info("Распаковано в %s", db_dir)
    except requests.RequestException as e:
        logger.error("Ошибка скачивания аллелей ZIP-архивом: %s. Переход к fallback-загрузке...", e)
        fallback_ok = _download_alleles_fallback(found["url"], db_dir)
        if not fallback_ok:
            return None
    except zipfile.BadZipFile:
        logger.error("Невалидный ZIP. Переход к fallback-загрузке...")
        zip_path.unlink(missing_ok=True)
        fallback_ok = _download_alleles_fallback(found["url"], db_dir)
        if not fallback_ok:
            return None

    return {
        "schema_name": found["name"],
        "schema_code": found["code"],
        "schema_url": found["url"],
        "dbs_dir": str(db_dir),
        "locus_file": str(locus_path),
    }


# ═══════════════════════════════════════════════════════════════════════════
#  3. LMDB создание (один локус)
# ═══════════════════════════════════════════════════════════════════════════

def _round_up_to_mib(value: int) -> int:
    """Round byte count up to a whole MiB for stable LMDB map sizes."""
    mib = 1024 * 1024
    return ((value + mib - 1) // mib) * mib


def estimate_lmdb_map_size(records: list[tuple[bytes, bytes]]) -> int:
    """Estimate LMDB map_size for one locus.

    The LMDB stores md5(sequence) -> allele_id plus a few metadata keys. It does
    not store the allele sequence, so the required DB size depends mostly on the
    number of alleles and ID lengths. A small minimum keeps LMDB page overhead
    safe; create_lmdb_from_fasta() retries with a larger map on MapFullError.
    """
    id_bytes = sum(len(allele_id) for allele_id, _seq in records)
    estimated = (
        LMDB_MAP_SIZE_FIXED_OVERHEAD_BYTES
        + len(records) * LMDB_MAP_SIZE_PER_RECORD_BYTES
        + id_bytes * 4
    )
    estimated = max(LMDB_MAP_SIZE_MIN_BYTES, _round_up_to_mib(estimated))
    return min(estimated, LMDB_MAP_SIZE_MAX_BYTES)


def create_lmdb_from_fasta(fasta_path: Path, output_dir: Path) -> bool:
    """Построить LMDB для одного локуса: {md5(seq) → allele_id}.

    Ключ — md5 от upper-cased последовательности (per-strand).
    Поиск в run_lmdb.py пробует обе цепи, так что этого достаточно.
    """
    if not LMDB_AVAILABLE:
        logger.error("lmdb не установлен")
        return False
    if not fasta_path.exists() or fasta_path.stat().st_size == 0:
        return True  # пустой FASTA — не ошибка

    lmdb_dir = output_dir / f"{fasta_path.stem}.lmdb"
    if lmdb_dir.exists():
        shutil.rmtree(lmdb_dir, ignore_errors=True)

    # читаем записи, оцениваем размер
    records = []
    total_len = 0
    for rec in SeqIO.parse(str(fasta_path), "fasta"):
        seq = str(rec.seq).upper().encode("utf-8")
        if not seq:
            continue
        records.append((rec.id.encode("utf-8"), seq))
        total_len += len(seq)

    if not records:
        return True

    map_size = estimate_lmdb_map_size(records)

    # If the estimate is too small for an unusual locus, retry by doubling the
    # map_size instead of failing the whole prepare step. This keeps common loci
    # compact while remaining safe for large allele catalogs.
    for attempt in range(8):
        if lmdb_dir.exists():
            shutil.rmtree(lmdb_dir, ignore_errors=True)
        try:
            with lmdb.open(str(lmdb_dir), map_size=map_size, writemap=True) as env:
                with env.begin(write=True) as txn:
                    for allele_id_bytes, seq_bytes in records:
                        key = hashlib.md5(seq_bytes).hexdigest().encode("ascii")
                        txn.put(key, allele_id_bytes)
                    txn.put(b"__COUNT__", str(len(records)).encode("utf-8"))
                    txn.put(b"__SOURCE_FASTA_NAME__", fasta_path.name.encode("utf-8"))
                    txn.put(b"__CREATED_TIMESTAMP__",
                            str(int(time.time())).encode("utf-8"))
            logger.debug(
                "LMDB: %s (%d записей, map_size=%.1f MiB)",
                lmdb_dir.name, len(records), map_size / 1024 / 1024,
            )
            return True
        except lmdb.MapFullError:
            map_size *= 2
            if map_size > LMDB_MAP_SIZE_MAX_BYTES:
                logger.error(
                    "LMDB map_size exceeded cap for %s (> %.1f MiB)",
                    fasta_path.name, LMDB_MAP_SIZE_MAX_BYTES / 1024 / 1024,
                )
                break
            logger.warning(
                "LMDB map_size too small for %s; retrying with %.1f MiB",
                fasta_path.name, map_size / 1024 / 1024,
            )
        except Exception as e:
            logger.error("Ошибка LMDB для %s: %s", fasta_path.name, e)
            break

    if lmdb_dir.exists():
        shutil.rmtree(lmdb_dir, ignore_errors=True)
    return False


def lmdb_ready_for_fasta(fasta_path: Path, output_dir: Path) -> bool:
    data_path = output_dir / f"{fasta_path.stem}.lmdb" / "data.mdb"
    return data_path.is_file() and data_path.stat().st_size > 0


def fastas_requiring_lmdb(fastas: list[Path], output_dir: Path, force: bool) -> list[Path]:
    if force:
        return fastas
    return [fasta_path for fasta_path in fastas if not lmdb_ready_for_fasta(fasta_path, output_dir)]


# ═══════════════════════════════════════════════════════════════════════════
#  4. Параллельное создание баз
# ═══════════════════════════════════════════════════════════════════════════

def build_databases(schema_info: dict, processes: int,
                    skip_lmdb: bool = False,
                    force: bool = False) -> bool:
    """Для каждого FASTA в schema_info['dbs_dir'] построить LMDB."""
    dbs_dir = Path(schema_info["dbs_dir"])
    if not dbs_dir.is_dir():
        logger.error("Директория аллелей не найдена: %s", dbs_dir)
        return False

    fastas = sorted(dbs_dir.glob("*.fasta"))
    if not fastas:
        logger.warning("FASTA-файлы не найдены в %s", dbs_dir)
        return False
    logger.info("Всего локусов: %d", len(fastas))

    overall_ok = True

    # ── LMDB ──────────────────────────────────────────────────────────────
    if not skip_lmdb:
        ok = 0
        fail = 0
        t0 = time.time()
        pending_fastas = fastas_requiring_lmdb(fastas, dbs_dir, force)
        ready = len(fastas) - len(pending_fastas)
        if not pending_fastas:
            logger.info("LMDB уже готовы: %d/%d; пересборка не нужна", ready, len(fastas))
            return overall_ok
        if ready:
            logger.info("LMDB уже готовы: %d/%d; создать/обновить: %d",
                        ready, len(fastas), len(pending_fastas))
        # LMDB через ProcessPoolExecutor: ограничиваем процессы до 4,
        # чтобы не переполнить память memory-mapped файлами.
        lmdb_proc = min(processes, 4)
        logger.info("Создаю LMDB (%d шт., %d процессов) ...", len(pending_fastas), lmdb_proc)
        with ProcessPoolExecutor(max_workers=lmdb_proc) as pool:
            fut = {pool.submit(create_lmdb_from_fasta, fp, dbs_dir): fp
                   for fp in pending_fastas}
            for f in tqdm(as_completed(fut), total=len(fut),
                          desc="LMDB", unit="локус"):
                fp = fut[f]
                try:
                    if f.result():
                        ok += 1
                    else:
                        fail += 1
                        logger.warning("LMDB ошибка: %s", fp.name)
                except Exception as e:
                    fail += 1
                    logger.error("LMDB exception %s: %s", fp.name, e)
        dt = time.time() - t0
        logger.info("LMDB: %d OK, %d ошибок за %.1fс", ok, fail, dt)
        if fail:
            overall_ok = False
    else:
        logger.info("LMDB пропущен (--skip-lmdb)")

    return overall_ok


# ═══════════════════════════════════════════════════════════════════════════
#  5. Manifest
# ═══════════════════════════════════════════════════════════════════════════

def write_manifest(manifest_dir: Path, resource_set: str,
                   schema_info: dict | None, locus_file: str | None,
                   alleles_dir: Path | None) -> None:
    """Написать resource_manifest.json."""
    n_loci = None
    if locus_file and Path(locus_file).is_file():
        try:
            with open(locus_file) as f:
                n_loci = sum(1 for line in f if line.strip()) - 1
            if n_loci is not None and n_loci < 0:
                n_loci = 0
        except Exception:
            pass

    n_fasta = None
    if alleles_dir and alleles_dir.is_dir():
        try:
            n_fasta = len(list(alleles_dir.glob("*.fasta")))
        except Exception:
            pass

    manifest = {
        "manifest_version": 2,
        "resource_set": resource_set,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "schema_name": schema_info["schema_name"] if schema_info else None,
        "schema_code": schema_info["schema_code"] if schema_info else None,
        "locus_count": n_loci,
        "allele_fasta_count": n_fasta,
        "ref_loci_csv": str(Path(locus_file).resolve()) if locus_file else None,
        "ref_loci_csv_sha256": _sha256(Path(locus_file)) if locus_file and Path(locus_file).is_file() else None,
    }
    if schema_info and locus_file and alleles_dir and alleles_dir.is_dir():
        pass1_candidates = sorted((manifest_dir / "pass1_reference").glob("*.fasta"))
        if pass1_candidates:
            try:
                policy = build_schema_policy(
                    schema_code=schema_info["schema_code"],
                    schema_name=schema_info["schema_name"],
                    ref_loci_path=Path(locus_file),
                    pass1_fasta_path=pass1_candidates[0],
                    alleles_dir=alleles_dir,
                )
                policy_path = manifest_dir / "schema_policy.json"
                write_schema_policy(policy, policy_path)
                manifest["schema_policy_json"] = str(policy_path.resolve())
                manifest["schema_fingerprint"] = policy.fingerprint
            except SchemaPolicyError as e:
                logger.warning("Не удалось записать schema_policy.json: %s", e)
    path = manifest_dir / "resource_manifest.json"
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        logger.info("Манифест: %s", path)
    except Exception as e:
        logger.warning("Не удалось записать манифест: %s", e)


# ═══════════════════════════════════════════════════════════════════════════
#  Subcommands: schema | pass1 | build-lmdb
# ═══════════════════════════════════════════════════════════════════════════

def cmd_download_only(args) -> None:
    """schema — скачать только FASTA аллели (без LMDB)."""
    db_dir = args.db_dir.resolve()
    _ensure_dir(db_dir.parent, "parent of db-dir")
    _ensure_dir(db_dir, "db-dir")

    logger.info("=== schema: только скачивание FASTA аллелей (без БД) ===")
    info = download_schema(args.schema, db_dir, force=args.force)
    if not info:
        raise CgmlstError("Fatal error (see log above)")
    # манифест
    temp_dir_set = args.temp_dir.resolve() / args.resource_set
    _ensure_dir(temp_dir_set, "temp dir")
    write_manifest(temp_dir_set, args.resource_set, info,
                   Path(db_dir.parent / "ref_loci.csv"), db_dir)
    logger.info("FASTA аллелей в: %s", db_dir)
    logger.info("ref_loci.csv: %s", info["locus_file"])


def cmd_build_lmdb(args) -> None:
    """build-lmdb — построить LMDB из существующих FASTA."""
    db_dir = args.db_dir.resolve()
    if not db_dir.is_dir() or not list(db_dir.glob("*.fasta")):
        logger.error("FASTA не найдены в %s", db_dir)
        raise CgmlstError("Fatal error (see log above)")
    if not LMDB_AVAILABLE:
        logger.error("lmdb модуль не установлен (pip install lmdb)")
        raise CgmlstError("Fatal error (see log above)")
    if not BIOPYTHON_AVAILABLE:
        logger.error("biopython модуль не установлен (pip install biopython)")
        raise CgmlstError("Fatal error (see log above)")

    logger.info("=== build-lmdb: %d локусов -> %s", len(sorted(db_dir.glob("*.fasta"))), db_dir)
    ok = build_databases(
        {"dbs_dir": str(db_dir)},
        args.processes,
        skip_lmdb=False,
        force=args.force,
    )
    if not ok:
        raise CgmlstError("Fatal error (see log above)")


def cmd_pass1(args) -> None:
    db_dir = args.db_dir.resolve()
    ref_loci_path = db_dir.parent / "ref_loci.csv"
    if not list(db_dir.glob("*.fasta")):
        logger.error("Для pass1 нужны allele FASTA в %s", db_dir)
        raise CgmlstError("Сначала запустите полную подготовку без --skip-schema")
    if args.use_existing_ref_loci:
        if not ref_loci_path.is_file():
            logger.error("Для --use-existing-ref-loci нужен %s", ref_loci_path)
            raise CgmlstError("Fatal error (see log above)")
    else:
        _ensure_dir(db_dir.parent, "parent of db-dir")
        if not refresh_ref_loci_csv(args.schema, ref_loci_path):
            raise CgmlstError("Не удалось обновить ref_loci.csv с cgmlst.org")
    pass1_dir = args.temp_dir.resolve() / args.resource_set / "pass1_reference"
    _ensure_dir(pass1_dir, "Pass1 dir")
    logger.info("=== pass1: локальная сборка референса ===")
    pass1_schema = args.pass1_schema or args.schema
    fasta = build_pass1_reference(pass1_schema, ref_loci_path, db_dir, pass1_dir)
    logger.info("Pass1: %s", fasta)


def cmd_all(args) -> None:
    """(по умолчанию) — сделать всё: Pass1 + схема + LMDB."""
    verify_tls = not args.insecure
    if not verify_tls:
        try:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        except Exception:
            pass

    logger.info("=" * 60)
    logger.info("prepare_cgmlst.py  —  schema=%s  resource_set=%s",
                args.schema, args.resource_set)
    logger.info("DB dir:  %s", args.db_dir.resolve())
    logger.info("Temp dir: %s", args.temp_dir.resolve())
    logger.info("=" * 60)

    pass1_fasta: Path | None = None
    pass1_dir = args.temp_dir.resolve() / args.resource_set / "pass1_reference"
    pass1_schema = args.pass1_schema or args.schema
    if not args.skip_pass1:
        _ensure_dir(pass1_dir, "Pass1 dir")
    else:
        logger.info("Pass1 пропущен (--skip-pass1)")

    schema_info: dict | None = None
    if not args.skip_schema:
        db_dir = args.db_dir.resolve()
        _ensure_dir(db_dir.parent, "parent of db-dir")
        _ensure_dir(db_dir, "db-dir")
        schema_info = download_schema(args.schema, db_dir, force=args.force)
        if not schema_info:
            raise CgmlstError("Fatal error (see log above)")
        if not args.skip_pass1:
            pass1_fasta = build_pass1_reference(
                pass1_schema,
                Path(schema_info["locus_file"]),
                db_dir,
                pass1_dir,
            )
        ok = build_databases(
            schema_info,
            args.processes,
            skip_lmdb=args.skip_lmdb,
            force=args.force,
        )
        if not ok:
            logger.warning("Некоторые БД не созданы (см. лог выше).")
        temp_dir_set = args.temp_dir.resolve() / args.resource_set
        _ensure_dir(temp_dir_set, "temp dir manifest")
        write_manifest(temp_dir_set, args.resource_set, schema_info,
                       Path(db_dir.parent / "ref_loci.csv"), db_dir)
    else:
        logger.info("Схема пропущена (--skip-schema)")
        if not args.skip_pass1:
            logger.error("Нельзя собрать Pass1 при --skip-schema")
            raise CgmlstError("Fatal error (see log above)")

    logger.info("=" * 60)
    logger.info("Готово!")
    if pass1_fasta:
        logger.info("  Pass1: %s", pass1_fasta)
    if schema_info:
        logger.info("  Аллели: %s", schema_info["dbs_dir"])
        logger.info("  ref_loci.csv: %s", schema_info["locus_file"])
    logger.info("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare cgMLST resources: Pass1 ref + schema download + "
                    "LMDB database building. Each step can be run separately "
                    "via subcommands.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  # 1. Скачать только FASTA аллели (без БД)\n"
            "  python prepare_cgmlst.py schema --schema Staphylococcus_aureus\n"
            "\n"
            "  # 2. Потом отдельно построить LMDB\n"
            "  python prepare_cgmlst.py build-lmdb --db-dir ./cgmlst_prep_dbs_alleles\n"
            "\n"
            "  # 3. Собрать Pass1 из уже скачанных аллелей\n"
            "  python prepare_cgmlst.py pass1 --schema Ecoli --pass1-schema Escherichia_coli\n"
            "\n"
            "  # 4. Всё сразу\n"
            "  python prepare_cgmlst.py --schema Staphylococcus_aureus\n"
        ),
    )

    sub = parser.add_subparsers(dest="command", title="subcommands")

    # schema
    p_schema = sub.add_parser("schema", help="Скачать только FASTA аллели (без БД)")
    p_schema.add_argument("--schema", required=True, help="Название схемы")
    p_schema.add_argument("--db-dir", default=Path.cwd() / "cgmlst_prep_dbs_alleles", type=Path)
    p_schema.add_argument("--temp-dir", default=Path.cwd() / "cgmlst_prep_temp", type=Path)
    p_schema.add_argument("--resource-set", default="01")
    p_schema.add_argument(
        "--force",
        action="store_true",
        help="Удалить локальные allele FASTA и LMDB перед свежей загрузкой схемы",
    )
    p_schema.set_defaults(func=cmd_download_only)

    # pass1
    p_p1 = sub.add_parser("pass1", help="Собрать Pass1 из локальных allele FASTA")
    p_p1.add_argument("--schema", required=True, help="Код или название схемы на cgmlst.org")
    p_p1.add_argument(
        "--pass1-schema",
        help="Имя для Pass1 и набора специальных правил; по умолчанию --schema",
    )
    p_p1.add_argument("--db-dir", default=Path.cwd() / "cgmlst_prep_dbs_alleles", type=Path)
    p_p1.add_argument("--temp-dir", default=Path.cwd() / "cgmlst_prep_temp", type=Path)
    p_p1.add_argument("--resource-set", default="01")
    p_p1.add_argument("--insecure", action="store_true")
    p_p1.add_argument(
        "--use-existing-ref-loci",
        action="store_true",
        help="Не обновлять ref_loci.csv с cgmlst.org; использовать существующий локальный файл",
    )
    p_p1.set_defaults(func=cmd_pass1)

    # build-lmdb
    p_lmdb = sub.add_parser("build-lmdb", help="Построить LMDB из существующих FASTA")
    p_lmdb.add_argument("--db-dir", default=Path.cwd() / "cgmlst_prep_dbs_alleles", type=Path)
    p_lmdb.add_argument("--processes", type=int, default=max(1, (os.cpu_count() or 1) // 2))
    p_lmdb.add_argument(
        "--force",
        action="store_true",
        help="Пересобрать LMDB даже если готовые базы уже есть",
    )
    p_lmdb.set_defaults(func=cmd_build_lmdb)


    # старый flat-интерфейс (всё сразу)
    parser.add_argument("--schema", help="Schema name (e.g. Staphylococcus_aureus)")
    parser.add_argument(
        "--pass1-schema",
        help="Pass1 filename base and rule-set name; defaults to --schema",
    )
    parser.add_argument("--db-dir", default=Path.cwd() / "cgmlst_prep_dbs_alleles", type=Path)
    parser.add_argument("--temp-dir", default=Path.cwd() / "cgmlst_prep_temp", type=Path)
    parser.add_argument("--resource-set", default="01")
    parser.add_argument("--skip-pass1", action="store_true")
    parser.add_argument("--skip-schema", action="store_true")
    parser.add_argument("--skip-lmdb", action="store_true")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Удалить локальные allele FASTA и LMDB перед свежей загрузкой и пересборкой",
    )
    parser.add_argument("--processes", type=int, default=max(1, (os.cpu_count() or 1) // 2))
    parser.add_argument("--insecure", action="store_true")

    args = parser.parse_args()

    if hasattr(args, "func"):
        args.func(args)
    else:
        # старый режим: всё сразу
        if not args.schema:
            parser.error("--schema обязателен")
        cmd_all(args)


import sys

if __name__ == "__main__":
    try:
        main()
    except CgmlstError as e:
        logger.error(str(e))
        sys.exit(1)
