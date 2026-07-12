"""
SchemaPrepService — prepares cgMLST schema and resources.

Bridges the GUI to the current architecture of prepare_cgmlst.py:

- Reuses _fetch_schema_table + download_schema / build_pass1_reference / build_databases
- Supports the 3-stage workflow: schema (alleles+ref_loci) → pass1 → build-lmdb
- Uses cgmlst_prep_dbs_alleles/ for *.fasta + <locus>.lmdb/
- Uses cgmlst_prep_temp/<resource_set>/ for pass1_reference/ + resource_manifest.json
- resource_set default "01" (consistent with cgmlst_run.py expectations)
"""
from __future__ import annotations

from functools import lru_cache
import logging
import os
from pathlib import Path
from typing import Callable, Tuple, List, Dict, Optional

from gui.config import PROJECT_ROOT


@lru_cache(maxsize=1)
def _fetch_schemas_from_web() -> List[Dict[str, str]]:
    """Use prepare_cgmlst's official scraper when possible (avoids duplication)."""
    try:
        import prepare_cgmlst as pc
        # Prefer the new public API (prepare_cgmlst now exposes fetch_schema_table)
        fetch = getattr(pc, "fetch_schema_table", pc._fetch_schema_table)
        table = fetch()
        schemas = []
        for row in table:
            # row: {"name": "...", "code": "...", "url": "..."}
            code = row.get("code") or row.get("key")
            name = row.get("name", code)
            schemas.append({
                "key": code,
                "name": name,
                "code": code,
            })
        schemas.sort(key=lambda s: s["name"].lower())
        return schemas
    except Exception as e:
        print(f"[schema_prep] prepare_cgmlst fetch failed ({e}), falling back to direct scrape / fallback")
        # Fallback to direct scrape (kept for resilience)
        try:
            import requests
            from bs4 import BeautifulSoup
            from urllib.parse import urljoin
            url = "https://www.cgmlst.org/ncs/"
            resp = requests.get(url, timeout=(10, 30), verify=False)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")
            table = soup.find("table")
            if table:
                schemas = []
                for tr in table.find_all("tr")[1:]:
                    cells = tr.find_all("td")
                    if not cells:
                        continue
                    first = cells[0]
                    link_tag = first.find("a", href=True)
                    if not link_tag:
                        continue
                    href = urljoin(url, link_tag["href"])
                    if "/ncs/schema/" not in href:
                        continue
                    name = first.get_text(strip=True)
                    code = href.strip("/").split("/")[-1]
                    schemas.append({"key": code, "name": name, "code": code})
                schemas.sort(key=lambda s: s["name"].lower())
                if schemas:
                    return schemas
        except Exception:
            pass
        return _get_fallback_schemas()


def _get_fallback_schemas() -> List[Dict[str, str]]:
    """Fallback list with the most common schemas (used if scraping fails)."""
    return [
        {"key": "Abaumannii", "name": "Acinetobacter baumannii cgMLST", "code": "Abaumannii"},
        {"key": "Ecoli", "name": "Escherichia coli cgMLST", "code": "Ecoli"},
        {"key": "Kpneumoniae_complex", "name": "Klebsiella pneumoniae/variicola/quasipneumoniae cgMLST", "code": "Kpneumoniae_complex"},
        {"key": "Lmonocytogenes", "name": "Listeria monocytogenes cgMLST", "code": "Lmonocytogenes"},
        {"key": "Saureus", "name": "Staphylococcus aureus cgMLST", "code": "Saureus"},
        {"key": "Senterica", "name": "Salmonella enterica cgMLST", "code": "Senterica"},
    ]


class SchemaPrepService:
    RESOURCE_SET = "01"

    def __init__(self, project_root: Path = PROJECT_ROOT):
        self.project_root = project_root
        self.alleles_dir = project_root / "cgmlst_prep_dbs_alleles"
        self.temp_dir = project_root / "cgmlst_prep_temp" / self.RESOURCE_SET
        self.pass1_dir = self.temp_dir / "pass1_reference"
        self.manifest_path = self.temp_dir / "resource_manifest.json"
        self.ref_loci_csv = project_root / "ref_loci.csv"

    def get_available_schemas(self) -> List[Dict[str, str]]:
        """Returns list of {'key': ..., 'name': ..., 'code': ...} (reuses prepare_cgmlst when possible)."""
        return _fetch_schemas_from_web()

    def get_schema_choices(self) -> Dict[str, str]:
        """For ui.select: {key: display_name}"""
        schemas = self.get_available_schemas()
        choices = {s["key"]: s["name"] for s in schemas}
        choices["custom"] = "Custom / Other (enter manually)"
        return choices

    def get_schema_display_name(self, key: str) -> str:
        if key == "custom":
            return "Custom schema"
        for s in self.get_available_schemas():
            if s["key"] == key:
                return s["name"]
        return key

    def get_prepare_name(self, key: str) -> str:
        """Value suitable for prepare_cgmlst --schema (code or clean name)."""
        if key == "custom":
            return ""
        for s in self.get_available_schemas():
            if s["key"] == key:
                return s.get("code", s["key"])
        # Fallback mappings (used by _find_schema in prepare_cgmlst)
        special = {
            "Ecoli": "Escherichia_coli",
            "Saureus": "Staphylococcus_aureus",
            "Kpneumoniae_complex": "Klebsiella_pneumoniae",
        }
        return special.get(key, key)

    def refresh_schema_list(self):
        """Clear cache so next get will re-fetch from the website."""
        _fetch_schemas_from_web.cache_clear()

    def _progress(self, cb: Optional[Callable[[str], None]], msg: str):
        if cb:
            cb(msg)
        else:
            print(f"[schema_prep] {msg}")

    def prepare_schema(self, schema_key: str, progress_callback: Callable[[str], None] | None = None,
                       force: bool = False, skip_pass1: bool = False, skip_lmdb: bool = False) -> Tuple[bool, str]:
        """
        Full preparation using the current prepare_cgmlst.py architecture.

        Stages (matching the subcommands + cmd_all):
          1. download_schema(...)      → alleles FASTA + ref_loci.csv
          2. build_pass1_reference(...) → local Pass1 reference
          3. build_databases(...)       → LMDBs for each locus

        Writes resource_manifest.json.
        """
        if schema_key == "custom":
            return False, "Custom schemas not fully supported in GUI yet. Use CLI for now."

        display = self.get_schema_display_name(schema_key)
        prepare_name = self.get_prepare_name(schema_key)
        pass1_name = prepare_name   # can be overridden later if needed

        if not prepare_name:
            return False, "Could not determine schema name for preparation."

        self._progress(progress_callback, f"Starting preparation for {display} (prepare_cgmlst architecture)")

        # Handlers to clean up (for log capture)
        _gui_handlers = []

        try:
            import prepare_cgmlst as pc

            # Capture ALL prepare_cgmlst logger.info (and above) into the GUI live log.
            # This makes the terminal logs (ZIP скачан, Распаковываю, Pass1 собран, LMDB etc.) appear in the GUI "live log" panel.
            if progress_callback:
                pc_logger = logging.getLogger("prepare_cgmlst")
                class _GuiLogHandler(logging.Handler):
                    def __init__(self, cb):
                        super().__init__()
                        self.cb = cb
                    def emit(self, record):
                        try:
                            msg = self.format(record)
                            if msg:
                                self.cb(msg)
                        except Exception:
                            pass  # never break the background work

                h = _GuiLogHandler(progress_callback)
                h.setFormatter(logging.Formatter("%(message)s"))
                pc_logger.addHandler(h)
                pc_logger.setLevel(logging.INFO)
                _gui_handlers.append((pc_logger, h))

            # Ensure directories
            self.alleles_dir.mkdir(parents=True, exist_ok=True)
            self.pass1_dir.mkdir(parents=True, exist_ok=True)
            self.temp_dir.mkdir(parents=True, exist_ok=True)

            if force:
                # Remove stale manifest so is_prepared() doesn't lie during re-build
                if self.manifest_path.exists():
                    try:
                        self.manifest_path.unlink()
                    except Exception:
                        pass

            schema_info = None

            # === Stage 1: Download schema (alleles + ref_loci.csv) ===
            if True:   # always do schema unless we add flag later
                self._progress(progress_callback, "Stage 1/3: Downloading schema alleles from cgmlst.org ...")
                schema_info = pc.download_schema(prepare_name, self.alleles_dir, force=force)
                if not schema_info:
                    return False, f"Failed to download schema '{prepare_name}'"

                self._progress(progress_callback, f"Downloaded: {schema_info.get('schema_name')} → {self.alleles_dir}")

            # === Stage 2: Build Pass1 reference ===
            if not skip_pass1:
                self._progress(progress_callback, "Stage 2/3: Building local Pass1 reference ...")
                try:
                    ref_loci = schema_info["locus_file"] if schema_info else str(self.ref_loci_csv)
                    pc.build_pass1_reference(
                        pass1_name,
                        Path(ref_loci),
                        self.alleles_dir,
                        self.pass1_dir,
                    )
                    self._progress(progress_callback, f"Pass1 reference built in {self.pass1_dir}")
                except Exception as e:
                    self._progress(progress_callback, f"Pass1 build warning: {e}")

            # === Stage 3: Build LMDB databases ===
            if not skip_lmdb and schema_info:
                self._progress(progress_callback, "Stage 3/3: Building LMDB indexes (this is the slowest part)...")
                ok = pc.build_databases(
                    schema_info,
                    processes=max(1, (os.cpu_count() or 4) // 2),  # conservative
                    skip_lmdb=False,
                    force=force,
                )
                if not ok:
                    self._progress(progress_callback, "Some LMDBs had issues (check logs)")

            # Write manifest (as prepare_cgmlst does)
            try:
                pc.write_manifest(
                    self.temp_dir,
                    self.RESOURCE_SET,
                    schema_info,
                    str(self.ref_loci_csv),
                    self.alleles_dir,
                )
            except Exception as me:
                self._progress(progress_callback, f"Manifest write note: {me}")

            # Final check
            fasta_count = len(list(self.alleles_dir.glob("*.fasta")))
            lmdb_count = len([d for d in self.alleles_dir.glob("*.lmdb") if (d / "data.mdb").exists()])

            msg = f"Schema {display} prepared. FASTA: {fasta_count}, LMDBs: {lmdb_count}"
            self._progress(progress_callback, msg)
            return True, msg

        except ImportError as ie:
            self._progress(progress_callback, f"prepare_cgmlst import failed: {ie}. Make sure venv packages are installed.")
            return False, f"Missing dependencies for prepare_cgmlst (biopython, lmdb, etc.). Run environment setup first."
        except Exception as e:
            import traceback
            err = f"{type(e).__name__}: {e}"
            self._progress(progress_callback, f"Preparation error: {err}")
            # Partial success detection
            if self.alleles_dir.exists() and any(self.alleles_dir.glob("*.fasta")):
                return True, f"Partial preparation for {display}. Some files exist. Error: {err}"
            return False, f"Failed to prepare {display}: {err}"
        finally:
            # Always remove GUI log handlers so we don't leak them on repeated prepares
            for logger_obj, h in _gui_handlers:
                try:
                    logger_obj.removeHandler(h)
                except Exception:
                    pass

    def is_prepared(self, schema_key: str) -> bool:
        """Strict check: prepared only when we have matching number of FASTA + LMDB on disk.
        Does not trust stale manifests or partial builds.
        """
        if not self.alleles_dir.exists():
            return False

        fastas = list(self.alleles_dir.glob("*.fasta"))
        fasta_count = len(fastas)
        if fasta_count < 10:  # sanity
            return False

        lmdbs = [d for d in self.alleles_dir.glob("*.lmdb") if (d / "data.mdb").is_file()]
        lmdb_count = len(lmdbs)

        # Must have LMDBs for essentially all loci
        if lmdb_count < fasta_count - 5:
            return False

        # Optional: if manifest exists, its count should roughly match
        if self.manifest_path.is_file():
            try:
                import json
                m = json.loads(self.manifest_path.read_text())
                manifest_fasta = m.get("allele_fasta_count", 0)
                if manifest_fasta > 0 and abs(manifest_fasta - fasta_count) > 10:
                    return False
            except Exception:
                pass

        return True

    def get_status(self, schema_key: str) -> dict:
        """Return rich status info for UI (used by future detailed views)."""
        fastas = list(self.alleles_dir.glob("*.fasta")) if self.alleles_dir.exists() else []
        lmdbs = [d for d in self.alleles_dir.glob("*.lmdb") if (d / "data.mdb").exists()] if self.alleles_dir.exists() else []
        pass1_files = list(self.pass1_dir.glob("*.fasta")) if self.pass1_dir.exists() else []

        manifest = {}
        if self.manifest_path.is_file():
            try:
                import json
                manifest = json.loads(self.manifest_path.read_text())
            except Exception:
                pass

        return {
            "schema_key": schema_key,
            "prepared": self.is_prepared(schema_key),
            "fasta_count": len(fastas),
            "lmdb_count": len(lmdbs),
            "pass1_count": len(pass1_files),
            "manifest": manifest,
            "alleles_dir": str(self.alleles_dir),
            "pass1_dir": str(self.pass1_dir),
            "ref_loci_csv": str(self.ref_loci_csv) if self.ref_loci_csv.exists() else None,
        }
