"""Manutenzione, report redatti e aggiornamenti ZIP sicuri di StutterPulse.

Comandi:
  python manage_parts.py status [--json]
  python manage_parts.py report [--copy] [--yes]
  python manage_parts.py apply-zip <file.zip> [--dry-run] [--yes]
  python manage_parts.py rollback-code [--backup ID] [--force] [--yes]

Principi v5:
* manifest con schema versionato, ma lettura compatibile del formato legacy;
* SHA-256 completo, mai rigenerato ciecamente dopo una patch;
* report redatti, clipboard solo su richiesta esplicita;
* ZIP validata, estratta in staging, mostrata in anteprima e applicata con
  backup univoco, journal e sostituzioni atomiche per file;
* niente eseguibili/DLL, path traversal, symlink, ADS, nomi riservati o zip bomb.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

APP_VERSION = "5.1.0"
MANIFEST_SCHEMA_VERSION = 2
BASE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BASE_DIR / "PARTS_MANIFEST.json"
LOGS_DIR = BASE_DIR / "logs"
DATA_DIR = BASE_DIR / "data"
CODE_BACKUPS_DIR = DATA_DIR / "code_backups"

MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 500
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 100 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100.0

try:  # Il modulo e' indipendente e contiene la redazione condivisa.
    from core.debug_bundle import redact_text, redact_value
except Exception:  # pragma: no cover - fallback se core e' danneggiato
    def redact_text(text: Any, roots: Iterable[Any] = ()) -> str:
        result = "" if text is None else str(text)
        result = re.sub(r"(?i)\b[A-Z]:\\Users\\[^\\\s\"']+(?:\\[^\s\"']*)?", "[PERCORSO_UTENTE]", result)
        result = re.sub(r"(?i)\b(password|secret|token|api[_-]?key)\s*[:=]\s*[^\s,;]+", r"\1=[REDATTO]", result)
        return result

    def redact_value(value: Any, roots: Iterable[Any] = (), **_kwargs: Any) -> Any:
        if isinstance(value, dict):
            return {
                str(k): redact_value(v, roots)
                for k, v in value.items()
                if str(k).lower() not in {"argv", "cwd", "locals", "frames", "environment", "token", "password"}
            }
        if isinstance(value, list):
            return [redact_value(v, roots) for v in value]
        if isinstance(value, str):
            return redact_text(value, roots)
        return value


class ManageError(Exception):
    """Errore utente con messaggio gia' pronto per la CLI."""


_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_PROTECTED_PREFIXES = (".venv/", "data/", "logs/", ".git/", "__pycache__/")
_KNOWN_ROOT_FILES = {
    "0_DOWNLOAD_EVERYTHING.bat", "3_START_APP_ADMIN.bat", "BUILD_EXE.bat",
    "desktop_app.py", "overlay_app.py", "manage_parts.py", "StutterPulse.bat",
    "PARTS_MANIFEST.json", "requirements.txt", "LICENSE",
    "pyproject.toml", ".gitignore", "StutterPulse.spec", "_bootstrap.bat",
    "requirements-build.txt", "version_info.txt",
}
_KNOWN_V5_FILES = _KNOWN_ROOT_FILES | {
    "core/debug_bundle.py", "README.md", "CHANGELOG.md", "CHANGELOG_V51.txt",
}
_ALLOWED_PATTERNS = (
    re.compile(r"^core/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.py$"),
    re.compile(r"^tests/(?:test_[A-Za-z0-9_.-]+|run_all|__init__)\.py$"),
    re.compile(r"^tests/fixtures/[A-Za-z0-9_.-]+\.(?:json|txt|csv)$"),
    re.compile(r"^assets/[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:ico|png|svg)$"),
    re.compile(r"^ui/[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:html|css|js|ico|png|svg)$"),
    re.compile(r"^tools/[A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:txt|md|json)$"),
    re.compile(r"^docs/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:md|txt)$"),
    re.compile(r"^native/(?:[A-Za-z0-9_.-]+/)*(?:CMakeLists\.txt|[A-Za-z0-9_.-]+\.(?:cpp|hpp|h|md|txt))$"),
    re.compile(r"^packaging/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.(?:py|ps1|iss|md|txt)$"),
    re.compile(r"^[A-Za-z0-9_.-]+\.(?:md|txt)$"),
)
_ALLOWED_EXTENSIONS = {".py", ".bat", ".txt", ".md", ".json", ".html", ".css", ".js", ".ico", ".png", ".svg", ".toml", ".spec", ".csv", ".cpp", ".hpp", ".h", ".ps1", ".iss"}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_BACKUP_ID_RE = re.compile(r"^backup_[A-Za-z0-9_.-]+$")


def _manifest_path() -> Path:
    return MANIFEST_PATH if MANIFEST_PATH.parent == BASE_DIR else BASE_DIR / "PARTS_MANIFEST.json"


def _configured_dirs() -> Tuple[Path, Path]:
    """Cartelle dati/log: env/config se coerenti, altrimenti layout portabile."""
    env_data = os.environ.get("STUTTERPULSE_DATA_DIR")
    if env_data:
        data = Path(env_data).expanduser()
        return data, data.parent / "logs" if data.name == "data" else data / "logs"
    try:
        from core import config as app_config  # type: ignore

        if Path(app_config.BASE_DIR).resolve() == BASE_DIR.resolve():
            return Path(app_config.DATA_DIR), Path(app_config.LOGS_DIR)
    except Exception:
        pass
    return BASE_DIR / "data", BASE_DIR / "logs"


def _data_dir() -> Path:
    return _configured_dirs()[0]


def _logs_dir() -> Path:
    return _configured_dirs()[1]


def _code_backups_dir() -> Path:
    return _data_dir() / "code_backups"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    _atomic_write_bytes(path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _validate_relpath(raw: Any) -> str:
    if not isinstance(raw, str) or not raw or len(raw) > 240:
        raise ManageError(f"Percorso relativo non valido: {raw!r}")
    if "\\" in raw or "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise ManageError(f"Percorso relativo non valido: {raw!r}")
    if raw.startswith("/") or raw.startswith("//") or re.match(r"^[A-Za-z]:", raw):
        raise ManageError(f"Percorso assoluto non ammesso: {raw}")
    if ":" in raw:
        raise ManageError(f"Alternate data stream o drive non ammesso: {raw}")
    segments = raw.split("/")
    for segment in segments:
        if segment in {"", ".", ".."}:
            raise ManageError(f"Percorso relativo non valido: {raw}")
        if segment.endswith(".") or segment.endswith(" ") or len(segment) > 255:
            raise ManageError(f"Nome file Windows non valido: {raw}")
        stem = segment.split(".", 1)[0].upper()
        if stem in _RESERVED_NAMES:
            raise ManageError(f"Nome riservato Windows non ammesso: {raw}")
        if any(c in segment for c in '<>"|?*'):
            raise ManageError(f"Carattere non ammesso nel percorso: {raw}")
    return "/".join(segments)


def _is_protected_relpath(rel: str) -> bool:
    lowered = rel.lower()
    return (
        any(lowered.startswith(prefix) for prefix in _PROTECTED_PREFIXES)
        or "/__pycache__/" in lowered
        or lowered.endswith(".pyc")
        or lowered.startswith("tools/presentmon")
    )


def _is_allowlisted(rel: str, manifest_files: Iterable[str] = ()) -> bool:
    if _is_protected_relpath(rel):
        return False
    if rel in set(manifest_files) or rel in _KNOWN_V5_FILES:
        return Path(rel).suffix.lower() in _ALLOWED_EXTENSIONS or rel == "LICENSE"
    if Path(rel).suffix.lower() not in _ALLOWED_EXTENSIONS:
        return False
    return any(pattern.fullmatch(rel) for pattern in _ALLOWED_PATTERNS)


def _normalize_hash(value: Any, rel: str) -> Optional[str]:
    if value in (None, "", "MISSING"):
        return None
    if not isinstance(value, str):
        raise ManageError(f"Hash non valido nel manifest per {rel}.")
    normalized = value.strip().lower()
    if _SHA256_RE.fullmatch(normalized):
        return normalized
    if re.fullmatch(r"[0-9a-f]{8,63}", normalized):
        return normalized  # legacy: status lo segnalera' come non verificabile
    raise ManageError(f"Hash non valido nel manifest per {rel}.")


def normalize_manifest(raw: Any) -> Dict[str, Any]:
    """Normalizza schema legacy e schema v2 in un unico formato interno."""
    if not isinstance(raw, dict):
        raise ManageError("PARTS_MANIFEST.json deve contenere un oggetto JSON.")
    schema_version = raw.get("schema_version", 1)
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        raise ManageError("schema_version del manifest non valido.")
    if schema_version > MANIFEST_SCHEMA_VERSION:
        raise ManageError(
            f"Manifest schema {schema_version} troppo nuovo per questo manage_parts.py "
            f"(supportato fino a {MANIFEST_SCHEMA_VERSION})."
        )
    raw_parts = raw.get("parts", {})
    if not isinstance(raw_parts, dict):
        raise ManageError("Campo parts del manifest non valido.")
    global_hashes_raw = raw.get("file_hashes", {})
    if not isinstance(global_hashes_raw, dict):
        raise ManageError("Campo file_hashes del manifest non valido.")
    global_hashes: Dict[str, Optional[str]] = {}
    for rel, digest in global_hashes_raw.items():
        clean = _validate_relpath(rel)
        global_hashes[clean] = _normalize_hash(digest, clean)

    parts: Dict[str, Dict[str, Any]] = {}
    all_files: List[str] = []
    seen_casefold: Dict[str, str] = {}
    for part_id, part_value in raw_parts.items():
        if not isinstance(part_id, str) or not part_id:
            raise ManageError("ID parte non valido nel manifest.")
        if isinstance(part_value, list):
            title = part_id.replace("_", " ").title()
            files_raw = part_value
            part_hashes_raw: Dict[str, Any] = {}
        elif isinstance(part_value, dict):
            title = str(part_value.get("title") or part_id)
            files_raw = part_value.get("files", [])
            part_hashes_raw = part_value.get("file_hashes", {})
            if not isinstance(part_hashes_raw, dict):
                raise ManageError(f"file_hashes non valido per la parte {part_id}.")
        else:
            raise ManageError(f"Parte {part_id} non valida nel manifest.")
        if not isinstance(files_raw, list):
            raise ManageError(f"Elenco file non valido per la parte {part_id}.")
        files: List[str] = []
        hashes: Dict[str, str] = {}
        for item in files_raw:
            rel = _validate_relpath(item)
            folded = rel.casefold()
            if folded in seen_casefold:
                raise ManageError(f"File duplicato nel manifest: {rel}")
            seen_casefold[folded] = rel
            files.append(rel)
            all_files.append(rel)
            digest = _normalize_hash(part_hashes_raw.get(rel, global_hashes.get(rel)), rel)
            if digest:
                hashes[rel] = digest
                global_hashes[rel] = digest
        parts[part_id] = {"title": title, "files": files, "file_hashes": hashes}

    for rel in global_hashes:
        if rel.casefold() not in seen_casefold:
            seen_casefold[rel.casefold()] = rel
            all_files.append(rel)

    normalized_hashes = {rel: digest for rel, digest in global_hashes.items() if digest}
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "project": str(raw.get("project") or "StutterPulse"),
        "version": str(raw.get("version") or "unknown"),
        "description": str(raw.get("description") or ""),
        "parts": parts,
        "files": sorted(all_files),
        "file_hashes": normalized_hashes,
        "updated_at_utc": raw.get("updated_at_utc"),
    }


def load_manifest(path: Optional[Path] = None) -> Dict[str, Any]:
    manifest_path = Path(path) if path else _manifest_path()
    if not manifest_path.exists():
        return normalize_manifest({"version": "unknown", "parts": {}, "file_hashes": {}})
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ManageError(f"Impossibile leggere {manifest_path.name}: {exc}") from exc
    return normalize_manifest(raw)


def save_manifest(manifest: Dict[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    normalized = normalize_manifest(manifest)
    _atomic_write_json(Path(path) if path else _manifest_path(), normalized)
    return normalized


def refresh_manifest_hashes() -> Dict[str, Any]:
    """Rigenera hash solo su richiesta esplicita del manutentore.

    Non viene chiamata da apply-zip/rollback: dopo una patch gli hash devono
    arrivare dal manifest fidato incluso nel pacchetto, non essere riscritti
    per far sembrare integro qualunque contenuto appena estratto.
    """
    manifest = load_manifest()
    hashes: Dict[str, str] = {}
    for rel in manifest["files"]:
        fp = BASE_DIR / rel
        if fp.is_file() and not fp.is_symlink():
            hashes[rel] = sha256_file(fp)
    manifest["file_hashes"] = hashes
    for part in manifest["parts"].values():
        part["file_hashes"] = {rel: hashes[rel] for rel in part["files"] if rel in hashes}
    manifest["updated_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    return save_manifest(manifest)


def get_status(manifest: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    manifest = manifest or load_manifest()
    entries: List[Dict[str, Any]] = []
    counts = {"ok": 0, "missing": 0, "modified": 0, "unverified": 0}
    part_by_file: Dict[str, str] = {}
    for part_id, part in manifest["parts"].items():
        for rel in part["files"]:
            part_by_file[rel] = part_id
    for rel in manifest["files"]:
        fp = BASE_DIR / rel
        expected = manifest["file_hashes"].get(rel)
        if not fp.is_file() or fp.is_symlink():
            status = "missing"
            current = None
        else:
            current = sha256_file(fp)
            if not expected or not _SHA256_RE.fullmatch(expected):
                status = "unverified"
            elif current == expected:
                status = "ok"
            else:
                status = "modified"
        counts[status] += 1
        entries.append({
            "path": rel,
            "part": part_by_file.get(rel, "ALTRI_FILE"),
            "status": status,
            "sha256": current,
            "expected_sha256": expected,
        })
    return {
        "project": manifest["project"],
        "version": manifest["version"],
        "schema_version": manifest["schema_version"],
        "counts": counts,
        "entries": entries,
        "parts": {
            part_id: {"title": part["title"], "files": part["files"]}
            for part_id, part in manifest["parts"].items()
        },
    }


def cmd_status(as_json: bool = False) -> int:
    try:
        manifest = load_manifest()
        status = get_status(manifest)
    except ManageError as exc:
        print(f"[ERRORE] {exc}")
        return 1
    if as_json:
        print(json.dumps(status, indent=2, ensure_ascii=False))
    else:
        print("=" * 68)
        print(f"  STUTTERPULSE - STATO FILE (pacchetto {status['version']}, schema {status['schema_version']})")
        print("=" * 68)
        current_part = None
        for entry in sorted(status["entries"], key=lambda e: (e["part"], e["path"])):
            if entry["part"] != current_part:
                current_part = entry["part"]
                title = status["parts"].get(current_part, {}).get("title", "Altri file")
                print(f"\n[{current_part}] {title}")
            label = {
                "ok": "OK", "missing": "MANCANTE",
                "modified": "MODIFICATO", "unverified": "NON VERIFICATO",
            }[entry["status"]]
            digest = (entry["sha256"] or "-")[:12]
            print(f"  [{label:<14}] {entry['path']} ({digest})")
        counts = status["counts"]
        print("\n" + "-" * 68)
        print(
            f"Riepilogo: ok={counts['ok']} | mancanti={counts['missing']} | "
            f"modificati={counts['modified']} | non verificati={counts['unverified']}"
        )
    counts = status["counts"]
    return 1 if counts["missing"] or counts["modified"] else 0


def _find_latest_file(root: Path, patterns: List[str]) -> List[Path]:
    if not root.exists() or root.is_symlink():
        return []
    found: List[Path] = []
    for pattern in patterns:
        for fp in root.rglob(pattern):
            try:
                if fp.is_file() and not fp.is_symlink() and fp.resolve().is_relative_to(root.resolve()):
                    found.append(fp)
            except OSError:
                continue
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


def _read_tail_text(path: Path, max_bytes: int = 256 * 1024) -> str:
    size = path.stat().st_size
    with path.open("rb") as fp:
        if size > max_bytes:
            fp.seek(size - max_bytes)
        data = fp.read(max_bytes)
    return data.decode("utf-8", errors="replace")


def _copy_to_windows_clipboard(text: str) -> bool:
    if os.name != "nt":
        return False
    try:
        proc = subprocess.run(
            ["clip"], input=text.encode("utf-16le"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _confirm(prompt: str, assume_yes: bool = False) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        raise ManageError("Conferma interattiva non disponibile: ripeti con --yes dopo aver letto l'anteprima.")
    answer = input(f"{prompt} [s/N] ").strip().lower()
    return answer in {"s", "si", "sì", "y", "yes"}


def cmd_report(copy_to_clipboard: bool = False, assume_yes: bool = False) -> int:
    try:
        manifest = load_manifest()
        status = get_status(manifest)
    except ManageError as exc:
        print(f"[ERRORE] {exc}")
        return 1
    logs_dir = _logs_dir()
    crashes = _find_latest_file(logs_dir, ["crash_report_*.json", "error_snapshot_*.json"])
    app_logs = _find_latest_file(logs_dir, ["app.log"])

    lines: List[str] = [
        "=== REPORT ERRORE STUTTERPULSE (REDATTO) ===",
        f"Data UTC      : {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}",
        f"Versione App  : {manifest['version']} (manage_parts v{APP_VERSION})",
        f"Sistema       : {platform.system()} {platform.release()} | Python {platform.python_version()}",
        "",
        "--- STATO FILE ---",
    ]
    counts = status["counts"]
    lines.append(
        f"ok={counts['ok']} mancanti={counts['missing']} "
        f"modificati={counts['modified']} non_verificati={counts['unverified']}"
    )
    for entry in status["entries"]:
        if entry["status"] != "ok":
            lines.append(f"{entry['path']}={entry['status'].upper()}")
    lines.append("")

    crash_payload: Optional[Dict[str, Any]] = None
    if crashes:
        latest = crashes[0]
        lines.append(f"--- ULTIMO CRASH / ERROR SNAPSHOT ({latest.parent.name}/{latest.name}) ---")
        try:
            raw_crash = json.loads(_read_tail_text(latest, 128 * 1024))
            crash_payload = redact_value(raw_crash, roots=(BASE_DIR, logs_dir, Path.home()))
            lines.append(f"Sorgente : {crash_payload.get('source')}")
            exc = crash_payload.get("exception") if isinstance(crash_payload.get("exception"), dict) else {}
            lines.append(f"Errore   : {exc.get('type')}: {exc.get('message')}")
            traceback_text = str(exc.get("traceback", "")).strip()
            if traceback_text:
                lines.append("Traceback redatto:")
                lines.append(redact_text(traceback_text, roots=(BASE_DIR, logs_dir, Path.home()))[:6000])
            # Compatibilita' schema: le frame possono stare sotto exception.frames,
            # ma locals/argv/cwd non vengono mai inclusi nel report condivisibile.
            frames = exc.get("frames") or crash_payload.get("frames") or []
            if isinstance(frames, list) and frames:
                safe_frames = []
                for frame in frames[-10:]:
                    if isinstance(frame, dict):
                        safe_frames.append({
                            key: frame.get(key)
                            for key in ("filename", "file", "line", "lineno", "function", "name")
                            if frame.get(key) is not None
                        })
                if safe_frames:
                    lines.append("Frame (senza variabili locali):")
                    lines.append(json.dumps(safe_frames, indent=2, ensure_ascii=False)[:3000])
        except Exception as exc:
            lines.append(f"(Impossibile leggere JSON crash: {type(exc).__name__})")
        lines.append("")
    else:
        lines.extend(["--- CRASH REPORT ---", "Nessun crash/error snapshot presente.", ""])

    log_tail = ""
    if app_logs:
        latest_log = app_logs[0]
        log_tail = "\n".join(_read_tail_text(latest_log).splitlines()[-80:])
        log_tail = redact_text(log_tail, roots=(BASE_DIR, logs_dir, Path.home()))
        lines.append(f"--- ULTIME 80 RIGHE DI {latest_log.parent.name}/app.log (REDATTE) ---")
        lines.append(log_tail)
    else:
        lines.extend(["--- APP.LOG ---", "Nessun app.log trovato ancora."])

    report_text = redact_text("\n".join(lines) + "\n", roots=(BASE_DIR, logs_dir, Path.home()))
    output_dir = BASE_DIR
    try:
        out_txt = output_dir / "STUTTERPULSE_REPORT.txt"
        _atomic_write_bytes(out_txt, report_text.encode("utf-8"))
    except OSError:
        output_dir = _data_dir() / "reports"
        out_txt = output_dir / "STUTTERPULSE_REPORT.txt"
        _atomic_write_bytes(out_txt, report_text.encode("utf-8"))

    out_zip = output_dir / "STUTTERPULSE_DEBUG.zip"
    fd, tmp_name = tempfile.mkstemp(prefix=".stutterpulse_debug_", suffix=".tmp", dir=str(output_dir))
    os.close(fd)
    tmp_zip = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("STUTTERPULSE_REPORT.txt", report_text)
            zf.writestr(
                "PARTS_MANIFEST.json",
                json.dumps(redact_value(manifest, roots=(BASE_DIR,)), indent=2, ensure_ascii=False),
            )
            if crash_payload is not None:
                zf.writestr(
                    "ultimo_crash_redatto.json",
                    json.dumps(crash_payload, indent=2, ensure_ascii=False),
                )
            if log_tail:
                zf.writestr("app_log_coda_redatta.txt", log_tail)
        os.replace(tmp_zip, out_zip)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink()

    copied = False
    if copy_to_clipboard:
        try:
            if _confirm("Copiare il report redatto negli appunti?", assume_yes):
                copied = _copy_to_windows_clipboard(report_text)
        except ManageError as exc:
            print(f"[ERRORE] {exc}")
            return 1
    print("=" * 68)
    print("  REPORT STUTTERPULSE REDATTO PRONTO")
    print("=" * 68)
    print(f"  File testo  : {out_txt.name}")
    print(f"  File ZIP    : {out_zip.name}")
    print("  Contenuto   : solo report/manifest/crash/log in allowlist, con redazione.")
    if copy_to_clipboard:
        print("  Appunti     : " + ("copiato." if copied else "copia non riuscita o annullata."))
    else:
        print("  Appunti     : non copiato (usa --copy se vuoi copiarlo).")
    print("=" * 68)
    return 0


def _process_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _detect_running_app() -> List[str]:
    """Rileva desktop della stessa copia, senza fidarsi solo del nome."""
    found: List[str] = []
    own_pid = os.getpid()
    parent_pid = os.getppid()
    for lock in (_data_dir() / "app.lock", _logs_dir() / "app.lock", BASE_DIR / ".stutterpulse.lock"):
        try:
            if lock.is_file() and not lock.is_symlink():
                text = lock.read_text(encoding="utf-8", errors="replace").strip()
                pid = int(re.search(r"\d+", text).group(0)) if re.search(r"\d+", text) else 0
                if pid not in {own_pid, parent_pid} and _process_exists(pid):
                    found.append(f"lock {lock.name} (PID {pid})")
        except Exception:
            continue
    if found:
        return found

    scripts = ("desktop_app.py",)
    if sys.platform.startswith("linux"):
        proc_root = Path("/proc")
        if proc_root.exists():
            for entry in proc_root.iterdir():
                if not entry.name.isdigit() or int(entry.name) in {own_pid, parent_pid}:
                    continue
                try:
                    cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
                except OSError:
                    continue
                if str(BASE_DIR) in cmdline and any(script in cmdline for script in scripts):
                    found.append(f"processo PID {entry.name}")
        return found

    if os.name == "nt":
        command = (
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.Name -match '^pythonw?\\.exe$' -and "
            "$_.CommandLine -like '*desktop_app.py*' } | "
            "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"
        )
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, text=True, timeout=6, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout)
                rows = parsed if isinstance(parsed, list) else [parsed]
                base_norm = str(BASE_DIR).replace("/", "\\").lower()
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    pid = int(row.get("ProcessId") or 0)
                    cmdline = str(row.get("CommandLine") or "").replace("/", "\\").lower()
                    if pid in {own_pid, parent_pid}:
                        continue
                    # Se il percorso base e' nella command line e' certamente questa copia;
                    # in caso contrario blocchiamo comunque: sostituire codice con una
                    # UI Python omonima aperta e' un rischio evitabile.
                    if any(script in cmdline for script in scripts):
                        suffix = " (stessa cartella)" if base_norm in cmdline else ""
                        found.append(f"{row.get('Name', 'python')} PID {pid}{suffix}")
        except Exception:
            pass
    return found


def _safe_destination(rel: str) -> Path:
    rel = _validate_relpath(rel)
    current = BASE_DIR
    for segment in rel.split("/")[:-1]:
        current = current / segment
        if current.is_symlink():
            raise ManageError(f"Cartella symlink non ammessa nel percorso: {rel}")
        if current.exists() and not current.is_dir():
            raise ManageError(f"Percorso bloccato da un file: {rel}")
    destination = BASE_DIR / rel
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise ManageError(f"Destinazione non valida: {rel}")
    parent_resolved = destination.parent.resolve()
    if not parent_resolved.is_relative_to(BASE_DIR.resolve()):
        raise ManageError(f"Destinazione fuori dalla cartella applicazione: {rel}")
    return destination


def _atomic_copy_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".sp-tmp", dir=str(destination.parent)
    )
    tmp = Path(tmp_name)
    try:
        with source.open("rb") as src, os.fdopen(fd, "wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())
        if destination.exists():
            shutil.copymode(destination, tmp)
        os.replace(tmp, destination)
        try:
            dir_fd = os.open(destination.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    finally:
        if tmp.exists():
            tmp.unlink()


def _zip_member_relpath(info: zipfile.ZipInfo, root_prefix: str) -> Tuple[Optional[str], bool]:
    """Restituisce (relpath, is_directory) o solleva ManageError."""
    raw = info.filename
    if not raw or "\x00" in raw or any(ord(c) < 32 for c in raw):
        raise ManageError(f"Nome entry ZIP non valido: {raw!r}")
    normalized = raw.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("//") or re.match(r"^[A-Za-z]:", normalized):
        raise ManageError(f"Entry ZIP con percorso assoluto/drive non ammessa: {raw}")
    is_directory = normalized.endswith("/") or info.is_dir()
    if root_prefix:
        if not normalized.startswith(root_prefix):
            raise ManageError("ZIP con cartella radice incoerente.")
        normalized = normalized[len(root_prefix):]
    normalized = normalized.strip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if not normalized:
        return None, True
    return _validate_relpath(normalized), is_directory


def _inspect_zip(zpath: Path, manifest_files: Iterable[str]) -> Tuple[Dict[str, zipfile.ZipInfo], List[str]]:
    if zpath.stat().st_size > MAX_ZIP_BYTES:
        raise ManageError(f"ZIP troppo grande: massimo {MAX_ZIP_BYTES // (1024 * 1024)} MB.")
    if not zipfile.is_zipfile(zpath):
        raise ManageError("File ZIP non valido.")
    with zipfile.ZipFile(zpath, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ManageError(f"ZIP con troppi file: massimo {MAX_ZIP_ENTRIES}.")
        # Cartella radice opzionale: StutterPulse/ oppure una sola cartella
        # contenente PARTS_MANIFEST.json. Strutture miste vengono rifiutate.
        names = [info.filename.replace("\\", "/") for info in infos if info.filename.strip("/")]
        root_prefix = ""
        if names:
            first_segments = {name.split("/", 1)[0] for name in names if "/" in name}
            has_root_files = any("/" not in name.strip("/") for name in names)
            if len(first_segments) == 1 and not has_root_files:
                candidate = next(iter(first_segments))
                if candidate.lower() not in {"core", "ui", "tests", "docs", "tools"} and (
                    candidate.lower().startswith("stutterpulse")
                    or any(name == f"{candidate}/PARTS_MANIFEST.json" for name in names)
                ):
                    root_prefix = candidate + "/"

        planned: Dict[str, zipfile.ZipInfo] = {}
        seen_casefold: Dict[str, str] = {}
        skipped: List[str] = []
        total_size = 0
        allowed_compression = {
            zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED,
            getattr(zipfile, "ZIP_BZIP2", -1), getattr(zipfile, "ZIP_LZMA", -2),
        }
        for info in infos:
            rel, is_directory = _zip_member_relpath(info, root_prefix)
            if rel is None:
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode) if mode else 0
            if file_type and file_type not in {stat.S_IFREG, stat.S_IFDIR}:
                raise ManageError(f"Entry ZIP speciale/symlink non ammessa: {rel}")
            if is_directory:
                if not _is_protected_relpath(rel + "/") and rel.split("/")[0] not in {
                    "core", "ui", "tests", "docs", "tools"
                }:
                    # Cartelle vuote sconosciute non servono e possono confondere.
                    skipped.append(rel + "/")
                continue
            if info.flag_bits & 0x1:
                raise ManageError(f"Entry ZIP cifrata non ammessa: {rel}")
            if info.compress_type not in allowed_compression:
                raise ManageError(f"Compressione ZIP non supportata per {rel}.")
            if info.file_size > MAX_FILE_BYTES:
                raise ManageError(f"File troppo grande nella ZIP: {rel}")
            total_size += info.file_size
            if total_size > MAX_TOTAL_BYTES:
                raise ManageError("ZIP decompressa troppo grande (possibile zip bomb).")
            if info.file_size > 1024 * 1024 and info.compress_size > 0:
                ratio = info.file_size / info.compress_size
                if ratio > MAX_COMPRESSION_RATIO:
                    raise ManageError(f"Rapporto di compressione sospetto per {rel} (possibile zip bomb).")
            folded = rel.casefold()
            if folded in seen_casefold:
                raise ManageError(f"File duplicato nella ZIP: {rel}")
            seen_casefold[folded] = rel
            if _is_protected_relpath(rel):
                skipped.append(rel)
                continue
            if not _is_allowlisted(rel, manifest_files):
                raise ManageError(f"File non in allowlist v5.1, ZIP rifiutata: {rel}")
            planned[rel] = info
    if not planned:
        raise ManageError("La ZIP non contiene file applicabili in allowlist.")
    return planned, skipped


def _stage_zip(
    zpath: Path,
    planned: Dict[str, zipfile.ZipInfo],
) -> Tuple[Path, Dict[str, Dict[str, Any]], Dict[str, str], List[str]]:
    stage_dir = Path(tempfile.mkdtemp(prefix=".sp-stage-", dir=str(BASE_DIR)))
    details: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []
    try:
        with zipfile.ZipFile(zpath, "r") as zf:
            for rel, info in sorted(planned.items()):
                staged = stage_dir / rel
                staged.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                written = 0
                with zf.open(info, "r") as src, staged.open("wb") as dst:
                    while True:
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_FILE_BYTES or written != info.file_size and written > info.file_size:
                            raise ManageError(f"Dimensione inattesa durante estrazione: {rel}")
                        digest.update(chunk)
                        dst.write(chunk)
                    dst.flush()
                    os.fsync(dst.fileno())
                if written != info.file_size:
                    raise ManageError(f"Dimensione inattesa durante estrazione: {rel}")
                current = _safe_destination(rel)
                before_hash = sha256_file(current) if current.is_file() else None
                after_hash = digest.hexdigest()
                action = "nuovo" if before_hash is None else ("invariato" if before_hash == after_hash else "sostituisci")
                details[rel] = {
                    "staged": staged,
                    "size": written,
                    "before_sha256": before_hash,
                    "after_sha256": after_hash,
                    "action": action,
                }

        declared_hashes: Dict[str, str] = {}
        staged_manifest = stage_dir / "PARTS_MANIFEST.json"
        if staged_manifest.exists():
            try:
                incoming = normalize_manifest(json.loads(staged_manifest.read_text(encoding="utf-8")))
            except (ValueError, ManageError) as exc:
                raise ManageError(f"PARTS_MANIFEST.json nella ZIP non valido: {exc}") from exc
            declared_hashes = dict(incoming["file_hashes"])
            for rel, detail in details.items():
                expected = declared_hashes.get(rel)
                if expected:
                    if not _SHA256_RE.fullmatch(expected) or expected != detail["after_sha256"]:
                        raise ManageError(f"Hash dichiarato non corrisponde per {rel}; ZIP rifiutata.")
                elif rel != "PARTS_MANIFEST.json":
                    warnings.append(f"{rel}: nessun hash dichiarato nel manifest incluso")
            if incoming["version"] != APP_VERSION:
                warnings.append(
                    f"manifest incluso dichiara versione {incoming['version']}, attesa {APP_VERSION}"
                )
        else:
            warnings.append("nessun PARTS_MANIFEST.json nella ZIP: hash non verificabili da manifest")

        for rel, detail in details.items():
            staged = detail["staged"]
            if rel.endswith(".py"):
                try:
                    compile(staged.read_bytes(), rel, "exec")
                except SyntaxError as exc:
                    raise ManageError(f"Sintassi Python non valida in {rel}: {exc}") from exc
            elif rel.endswith(".json"):
                try:
                    json.loads(staged.read_text(encoding="utf-8"))
                except ValueError as exc:
                    raise ManageError(f"JSON non valido in {rel}: {exc}") from exc
            elif rel.endswith(".bat"):
                data = staged.read_bytes()
                if b"\n" in data and b"\r\n" not in data:
                    warnings.append(f"{rel}: terminazioni LF invece di CRLF")
        return stage_dir, details, declared_hashes, warnings
    except Exception:
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise


def _append_journal(event: Dict[str, Any]) -> None:
    try:
        journal = _code_backups_dir() / "journal.jsonl"
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(event, ensure_ascii=False) + "\n")
            fp.flush()
            os.fsync(fp.fileno())
    except OSError:
        pass


def _write_backup_meta(backup_dir: Path, meta: Dict[str, Any]) -> None:
    _atomic_write_json(backup_dir / "backup_meta.json", meta)
    _append_journal({
        "at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "backup_id": backup_dir.name,
        "state": meta.get("state"),
    })


def _create_backup(
    details: Dict[str, Dict[str, Any]],
    source_name: str,
    source_sha256: str,
) -> Tuple[Path, Dict[str, Any]]:
    backups_root = _code_backups_dir()
    backups_root.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_dir = backups_root / f"backup_{stamp}_{uuid.uuid4().hex[:8]}"
    (backup_dir / "files").mkdir(parents=True, exist_ok=False)
    files: List[Dict[str, Any]] = []
    for rel, detail in sorted(details.items()):
        destination = _safe_destination(rel)
        existed = destination.is_file()
        backup_rel = f"files/{rel}" if existed else None
        if existed:
            backup_path = backup_dir / "files" / rel
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(destination, backup_path)
            if sha256_file(backup_path) != detail["before_sha256"]:
                raise ManageError(f"Backup non verificato per {rel}; aggiornamento annullato.")
        files.append({
            "path": rel,
            "existed": existed,
            "before_sha256": detail["before_sha256"],
            "after_sha256": detail["after_sha256"],
            "backup_path": backup_rel,
        })
    meta: Dict[str, Any] = {
        "schema_version": 2,
        "state": "prepared",
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": {"name": Path(source_name).name, "sha256": source_sha256},
        "files": files,
    }
    _write_backup_meta(backup_dir, meta)
    return backup_dir, meta


def _load_backup_meta(backup_dir: Path) -> Dict[str, Any]:
    meta_path = backup_dir / "backup_meta.json"
    if not meta_path.is_file() or meta_path.is_symlink():
        raise ManageError(f"Backup senza metadata valido: {backup_dir.name}")
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManageError(f"Metadata backup non leggibile: {backup_dir.name}") from exc
    if not isinstance(raw, dict):
        raise ManageError(f"Metadata backup non valido: {backup_dir.name}")
    if "files" not in raw and ("existed" in raw or "newly_added" in raw):
        files = []
        for rel in raw.get("existed", []):
            files.append({
                "path": _validate_relpath(rel), "existed": True,
                "before_sha256": None, "after_sha256": None,
                "backup_path": f"files/{rel}",
            })
        for rel in raw.get("newly_added", []):
            files.append({
                "path": _validate_relpath(rel), "existed": False,
                "before_sha256": None, "after_sha256": None,
                "backup_path": None,
            })
        raw = {
            "schema_version": 1,
            "state": raw.get("state", "applied"),
            "created_at_utc": raw.get("created_at_utc"),
            "files": files,
        }
    if not isinstance(raw.get("files"), list):
        raise ManageError(f"Metadata backup senza elenco file: {backup_dir.name}")
    return raw


def _restore_backup(backup_dir: Path, *, force: bool = False, mark: bool = True) -> List[str]:
    backups_root = _code_backups_dir().resolve()
    if backup_dir.is_symlink() or not backup_dir.resolve().is_relative_to(backups_root):
        raise ManageError("Cartella backup fuori dall'area consentita.")
    meta = _load_backup_meta(backup_dir)
    manifest_files = load_manifest()["files"]
    restored: List[str] = []
    # Prima valida tutto: un rollback non deve partire e fermarsi a meta'.
    plan: List[Tuple[str, Path, Optional[Path], Dict[str, Any]]] = []
    for item in meta["files"]:
        if not isinstance(item, dict):
            raise ManageError("Voce backup non valida.")
        rel = _validate_relpath(item.get("path"))
        if _is_protected_relpath(rel) or not _is_allowlisted(rel, manifest_files):
            raise ManageError(f"Percorso backup non in allowlist: {rel}")
        destination = _safe_destination(rel)
        after_hash = item.get("after_sha256")
        if destination.is_file() and after_hash and not force:
            if sha256_file(destination) != after_hash:
                raise ManageError(
                    f"{rel} e' cambiato dopo l'aggiornamento; rollback annullato. "
                    "Usa --force solo se vuoi sovrascrivere quella modifica."
                )
        backup_source: Optional[Path] = None
        if item.get("existed"):
            backup_rel = _validate_relpath(item.get("backup_path") or f"files/{rel}")
            if not backup_rel.startswith("files/"):
                raise ManageError(f"Percorso interno backup non valido: {backup_rel}")
            backup_source = backup_dir / backup_rel
            if backup_source.is_symlink() or not backup_source.is_file():
                raise ManageError(f"File backup mancante: {rel}")
            if not backup_source.resolve().is_relative_to(backup_dir.resolve()):
                raise ManageError(f"File backup fuori dalla cartella backup: {rel}")
            before_hash = item.get("before_sha256")
            if before_hash and sha256_file(backup_source) != before_hash:
                raise ManageError(f"Hash backup non corrisponde: {rel}")
        plan.append((rel, destination, backup_source, item))

    for rel, destination, backup_source, item in plan:
        if backup_source is not None:
            _atomic_copy_file(backup_source, destination)
            before_hash = item.get("before_sha256")
            if before_hash and sha256_file(destination) != before_hash:
                raise ManageError(f"Verifica rollback fallita: {rel}")
        elif destination.exists():
            destination.unlink()
        restored.append(rel)
    if mark:
        meta["state"] = "rolled_back"
        meta["rolled_back_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        _write_backup_meta(backup_dir, meta)
    return restored


def cmd_apply_zip(zip_path_str: str, assume_yes: bool = False, dry_run: bool = False) -> int:
    zpath = Path(zip_path_str).expanduser()
    if not zpath.is_file() or zpath.is_symlink():
        print(f"[ERRORE] File ZIP non trovato o non valido: {zpath.name}")
        return 1
    zpath = zpath.resolve()
    stage_dir: Optional[Path] = None
    backup_dir: Optional[Path] = None
    meta: Optional[Dict[str, Any]] = None
    applied_any = False
    try:
        manifest = load_manifest()
        planned, skipped = _inspect_zip(zpath, manifest["files"])
        stage_dir, details, _declared, warnings = _stage_zip(zpath, planned)
        print(f"[*] Anteprima aggiornamento da {zpath.name} ({len(details)} file)")
        for rel, detail in sorted(details.items()):
            print(
                f"  [{detail['action']:<11}] {rel} "
                f"({detail['size']} byte, sha256 {detail['after_sha256'][:12]})"
            )
        for rel in skipped:
            print(f"  [saltato    ] {rel} (protetto/generato)")
        for warning in warnings:
            print(f"  [avviso] {warning}")
        if dry_run:
            print("[OK] Dry-run completato: nessun file modificato.")
            return 0
        if not _confirm("Applicare questi file dopo aver creato il backup?", assume_yes):
            print("[OK] Aggiornamento annullato: nessun file modificato.")
            return 0
        running = _detect_running_app()
        if running:
            raise ManageError(
                "StutterPulse sembra in esecuzione (" + ", ".join(running) + "). "
                "Chiudi l'app e ripeti l'aggiornamento."
            )
        source_hash = sha256_file(zpath)
        backup_dir, meta = _create_backup(details, zpath.name, source_hash)
        print(f"[*] Backup verificato: {backup_dir.name}")
        meta["state"] = "applying"
        _write_backup_meta(backup_dir, meta)
        for rel, detail in sorted(details.items()):
            if detail["action"] == "invariato":
                continue
            _atomic_copy_file(detail["staged"], _safe_destination(rel))
            applied_any = True
            if sha256_file(_safe_destination(rel)) != detail["after_sha256"]:
                raise ManageError(f"Verifica post-applicazione fallita: {rel}")
            print(f"  [applicato] {rel}")
        meta["state"] = "applied"
        meta["applied_at_utc"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        _write_backup_meta(backup_dir, meta)
        print("\n[OK] Aggiornamento applicato e verificato.")
        print("     Gli hash del manifest non sono stati rigenerati automaticamente.")
        print("     Per tornare indietro: python manage_parts.py rollback-code")
        return 0
    except (ManageError, OSError, zipfile.BadZipFile) as exc:
        print(f"\n[ERRORE] {exc}")
        if backup_dir is not None and meta is not None and applied_any:
            print("[*] Ripristino automatico del backup...")
            try:
                _restore_backup(backup_dir, force=True, mark=False)
                meta["state"] = "failed_rolled_back"
                _write_backup_meta(backup_dir, meta)
                print("[OK] Codice precedente ripristinato.")
            except Exception as rollback_exc:
                print(f"[ERRORE CRITICO] Rollback automatico fallito: {rollback_exc}")
                print(f"                 Backup da conservare: {backup_dir.name}")
        elif backup_dir is not None and meta is not None:
            meta["state"] = "failed_no_changes"
            try:
                _write_backup_meta(backup_dir, meta)
            except Exception:
                pass
        return 1
    finally:
        if stage_dir is not None:
            shutil.rmtree(stage_dir, ignore_errors=True)


def cmd_rollback_code(
    backup_id: Optional[str] = None,
    assume_yes: bool = False,
    force: bool = False,
) -> int:
    backups_root = _code_backups_dir()
    if not backups_root.exists():
        print("Nessun backup del codice trovato.")
        return 1
    try:
        if backup_id:
            if not _BACKUP_ID_RE.fullmatch(backup_id):
                raise ManageError("ID backup non valido.")
            candidates = [backups_root / backup_id]
        else:
            candidates = [
                entry for entry in backups_root.iterdir()
                if entry.is_dir() and not entry.is_symlink() and (entry / "backup_meta.json").exists()
            ]
            candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        selected: Optional[Path] = None
        selected_meta: Optional[Dict[str, Any]] = None
        for candidate in candidates:
            if not candidate.is_dir():
                continue
            meta = _load_backup_meta(candidate)
            if backup_id or meta.get("state") not in {"rolled_back", "failed_rolled_back", "failed_no_changes"}:
                selected = candidate
                selected_meta = meta
                break
        if selected is None or selected_meta is None:
            print("Nessun backup applicato disponibile per il rollback.")
            return 1
        print(f"[*] Anteprima rollback da {selected.name} (stato: {selected_meta.get('state', 'legacy')})")
        for item in selected_meta["files"]:
            action = "ripristina" if item.get("existed") else "rimuovi nuovo"
            print(f"  [{action:<13}] {item.get('path')}")
        if not _confirm("Eseguire il rollback del codice?", assume_yes):
            print("[OK] Rollback annullato.")
            return 0
        running = _detect_running_app()
        if running:
            raise ManageError(
                "StutterPulse sembra in esecuzione (" + ", ".join(running) + "). "
                "Chiudi l'app e ripeti il rollback."
            )
        restored = _restore_backup(selected, force=force, mark=True)
        print(f"[OK] Rollback completato: {len(restored)} file da {selected.name}.")
        return 0
    except (ManageError, OSError) as exc:
        print(f"[ERRORE] {exc}")
        return 1


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="StutterPulse v5.1.0 - manutenzione e aggiornamenti sicuri")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_status = sub.add_parser("status", help="Mostra stato e integrita' dei file")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_report = sub.add_parser("report", help="Genera report redatto")
    p_report.add_argument("--copy", action="store_true", help="Copia negli appunti dopo conferma")
    p_report.add_argument("--yes", action="store_true", help="Conferma la copia negli appunti")
    p_apply = sub.add_parser("apply-zip", help="Valida e applica una ZIP con backup")
    p_apply.add_argument("zip_file", help="Percorso del file .zip da applicare")
    p_apply.add_argument("--dry-run", action="store_true", help="Solo anteprima, nessuna modifica")
    p_apply.add_argument("--yes", action="store_true", help="Applica senza prompt dopo l'anteprima")
    p_rollback = sub.add_parser("rollback-code", help="Ripristina un backup del codice")
    p_rollback.add_argument("--backup", help="ID backup specifico")
    p_rollback.add_argument("--force", action="store_true", help="Sovrascrive anche modifiche successive")
    p_rollback.add_argument("--yes", action="store_true", help="Esegue senza prompt dopo l'anteprima")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        return cmd_status(as_json=args.json)
    if args.cmd == "report":
        return cmd_report(copy_to_clipboard=args.copy, assume_yes=args.yes)
    if args.cmd == "apply-zip":
        return cmd_apply_zip(args.zip_file, assume_yes=args.yes, dry_run=args.dry_run)
    if args.cmd == "rollback-code":
        return cmd_rollback_code(backup_id=args.backup, assume_yes=args.yes, force=args.force)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
