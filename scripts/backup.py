#!/usr/bin/env python3
"""
FreshGuard backup tool.

Creates a timestamped ``.zip`` archive containing everything needed to bring a
FreshGuard installation back after a failure:

  * ``backend/postgres_dump.sql`` - a plain ``pg_dump`` export when PostgreSQL is
    active (the default), or ``backend/db.sqlite3`` - a consistent SQLite online
    backup when ``DB_ENGINE=sqlite`` is selected.
  * ``ai_service/models/`` - champion model, class names and metadata.
  * ``ai_service/results/`` - benchmark JSON, Markdown, PNG charts and numeric CSVs.
  * ``backend/media/`` - uploads, only when the directory exists.

Code, the training dataset, virtualenvs, ``node_modules`` and caches are
deliberately excluded: they are reproducible from the repository and would make
the archive needlessly large.

Every file is hashed with SHA-256 and listed in
``freshguard-backup-manifest.json`` inside the archive. ``restore.py`` refuses to
restore an archive whose checksums do not match.

The script uses only the Python standard library and runs from a plain Windows
Command Prompt through ``backup.cmd``.

Examples
--------
    backup.cmd
    backup.cmd --label before-upgrade
    backup.cmd --out D:\\FreshGuardBackups --keep 10
    backup.cmd --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "backups"

DB_PATH = ROOT / "backend" / "db.sqlite3"
POSTGRES_DUMP_ARCNAME = "backend/postgres_dump.sql"
SQLITE_DB_ARCNAME = "backend/db.sqlite3"
MODEL_DIR = ROOT / "ai_service" / "models"
RESULTS_DIR = ROOT / "ai_service" / "results"
MEDIA_DIR = ROOT / "backend" / "media"

MANIFEST_NAME = "freshguard-backup-manifest.json"
FORMAT_VERSION = 1

EXCLUDED_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".git",
    ".venv",
    "venv",
    "node_modules",
}
EXCLUDED_FILE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp", ".partial"}

# Directories that restore.py is allowed to write into when restoring in place.
IN_PLACE_PREFIXES = (
    "backend/db.sqlite3",
    "backend/postgres_dump.sql",
    "backend/media/",
    "ai_service/models/",
    "ai_service/results/",
)


class BackupError(RuntimeError):
    """Raised when a backup cannot be produced or verified."""


def human_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def should_skip(path: Path) -> bool:
    if any(part in EXCLUDED_DIR_NAMES for part in path.parts):
        return True
    if path.name in EXCLUDED_FILE_NAMES:
        return True
    return path.suffix.lower() in EXCLUDED_SUFFIXES


def active_engine() -> str:
    """Return the Django database engine selected for this host."""
    engine = os.getenv("DB_ENGINE", "sqlite").strip().lower()
    return engine if engine in {"postgres", "postgresql"} else "sqlite"


def database_archive_path(engine: str | None = None) -> str:
    """Archive member used for the active database."""
    return SQLITE_DB_ARCNAME if (engine or active_engine()) == "sqlite" else POSTGRES_DUMP_ARCNAME


def postgres_settings() -> dict[str, str]:
    """Connection values mirrored from ``config/settings.py``."""
    return {
        "name": os.getenv("POSTGRES_DB", "smart_fridge"),
        "user": os.getenv("POSTGRES_USER", "smart_fridge"),
        "password": os.getenv("POSTGRES_PASSWORD", "Michel@12"),
        "host": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "port": os.getenv("POSTGRES_PORT", "5433"),
    }


def find_postgres_tool(env_name: str, executable: str) -> str:
    """Locate pg_dump / psql on PATH or in the standard Windows install."""
    configured = os.getenv(env_name)
    if configured and Path(configured).is_file():
        return configured
    on_path = shutil.which(executable)
    if on_path:
        return on_path
    program_files = os.getenv("ProgramFiles", r"C:\Program Files")
    standard = Path(program_files) / "PostgreSQL" / "18" / "bin" / executable
    if standard.is_file():
        return str(standard)
    raise BackupError(
        f"Could not find {executable}. Set {env_name} to the full path of the "
        "PostgreSQL client tool."
    )


def run_postgres_tool(tool: str, arguments: list[str]) -> None:
    """Run a PostgreSQL client with the password supplied via the environment."""
    environment = os.environ.copy()
    environment["PGPASSWORD"] = postgres_settings()["password"]
    try:
        completed = subprocess.run(
            [tool, *arguments],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as error:
        raise BackupError(f"Could not run {tool}: {error}") from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise BackupError(f"{Path(tool).name} failed: {detail or completed.returncode}")


def snapshot_postgres(destination: Path) -> None:
    """Export the live PostgreSQL database as a plain SQL dump."""
    tool = find_postgres_tool("PG_DUMP", "pg_dump.exe")
    settings = postgres_settings()
    run_postgres_tool(
        tool,
        [
            "--host", settings["host"],
            "--port", settings["port"],
            "--username", settings["user"],
            "--no-password",
            "--format=plain",
            "--no-owner",
            "--no-privileges",
            "--file", str(destination),
            settings["name"],
        ],
    )
    if not destination.is_file() or destination.stat().st_size == 0:
        raise BackupError("pg_dump produced an empty export.")


def snapshot_database(destination: Path, engine: str | None = None) -> None:
    """Snapshot the active database, whether that is PostgreSQL or SQLite."""
    if (engine or active_engine()) != "sqlite":
        snapshot_postgres(destination)
        return

    if not DB_PATH.exists():
        raise BackupError(
            f"Database not found at {DB_PATH}. Start the backend once "
            "(start-backend.cmd) so Django creates it, then retry."
        )

    try:
        source = sqlite3.connect(str(DB_PATH), timeout=30)
    except sqlite3.Error as error:
        raise BackupError(f"Cannot open the database: {error}") from error

    try:
        target = sqlite3.connect(str(destination))
        try:
            source.backup(target, pages=256)
            target.execute("PRAGMA wal_checkpoint(FULL)").fetchall()
            integrity = target.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise BackupError(f"Snapshot integrity check failed: {integrity!r}")
        finally:
            target.close()
    except sqlite3.Error as error:
        raise BackupError(f"Database snapshot failed: {error}") from error
    finally:
        source.close()


def scope_files():
    """Yield (group, absolute path, archive path) for every file to archive."""
    for group, base in (
        ("ai-models", MODEL_DIR),
        ("ai-results", RESULTS_DIR),
        ("media", MEDIA_DIR),
    ):
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and not should_skip(path):
                yield group, path, path.relative_to(ROOT).as_posix()


def unique_archive_path(out_dir: Path, label: str | None) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_label = ""
    if label:
        cleaned = "".join(
            character if character.isalnum() or character in "-_" else "-"
            for character in label.strip().lower()
        ).strip("-")
        if cleaned:
            safe_label = f"-{cleaned[:40]}"

    candidate = out_dir / f"freshguard-backup-{stamp}{safe_label}.zip"
    counter = 2
    while candidate.exists():
        candidate = out_dir / f"freshguard-backup-{stamp}{safe_label}-{counter}.zip"
        counter += 1
    return candidate


def create_backup(
    out_dir: Path = DEFAULT_OUT,
    label: str | None = None,
    quiet: bool = False,
) -> Path:
    """Create and verify an archive. Returns the archive path."""
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = unique_archive_path(out_dir, label)

    created_at = datetime.now(timezone.utc)
    entries: list[dict[str, object]] = []
    total_bytes = 0

    summary = {
        "database": 0,
        "ai-models": 0,
        "ai-results": 0,
        "media": 0,
    }

    engine = active_engine()
    db_arcname = database_archive_path(engine)
    if engine != "sqlite":
        values = postgres_settings()
        db_settings = {
            key: values[key] for key in ("name", "user", "host", "port")
        }
    else:
        db_settings = {"path": str(DB_PATH)}

    with tempfile.TemporaryDirectory(prefix="freshguard-backup-") as temp_dir:
        temp_db = Path(temp_dir) / Path(db_arcname).name
        snapshot_database(temp_db, engine)

        db_hash = sha256_file(temp_db)
        db_size = temp_db.stat().st_size
        entries.append(
            {
                "path": db_arcname,
                "group": "database",
                "size": db_size,
                "sha256": db_hash,
            }
        )
        total_bytes += db_size
        summary["database"] = 1

        with zipfile.ZipFile(
            archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as bundle:
            bundle.write(temp_db, db_arcname)

            for group, source, arcname in scope_files():
                if not quiet:
                    print(f"  + {arcname}")
                bundle.write(source, arcname, compresslevel=6)
                size = source.stat().st_size
                entries.append(
                    {
                        "path": arcname,
                        "group": group,
                        "size": size,
                        "sha256": sha256_file(source),
                    }
                )
                total_bytes += size
                summary[group] = summary.get(group, 0) + 1

            manifest = {
                "format": FORMAT_VERSION,
                "product": "FreshGuard Smart Food Storage System",
                "created_at": created_at.isoformat().replace("+00:00", "Z"),
                "created_at_local": datetime.now().astimezone().isoformat(),
                "host": platform.node(),
                "platform": platform.platform(),
                "python": platform.python_version(),
                "database": {
                    "engine": engine,
                    "path": db_arcname,
                    "settings": db_settings,
                    "integrity": "ok",
                },
                "files": entries,
                "totals": {"files": len(entries), "bytes": total_bytes},
                "excluded": [
                    "backend/dataset",
                    "**/__pycache__",
                    "**/.pytest_cache",
                    "**/node_modules",
                    "**/.venv",
                    "backups",
                ],
                "restore": "restore.cmd --archive <this-file> [--in-place --confirm]",
                "notes": (
                    "Database exported with pg_dump (PostgreSQL) or the sqlite3 online "
                    "backup API (fallback). Every file checksum is verified before restore."
                ),
            }
            bundle.writestr(
                MANIFEST_NAME,
                json.dumps(manifest, indent=2, sort_keys=False) + "\n",
            )

    try:
        with zipfile.ZipFile(archive) as check:
            corrupt = check.testzip()
            if corrupt:
                raise BackupError(f"Archive verification failed at {corrupt!r}")
            names = set(check.namelist())
            if MANIFEST_NAME not in names:
                raise BackupError("Archive is missing its manifest.")
            if db_arcname not in names:
                raise BackupError("Archive is missing the database snapshot.")
    except (OSError, zipfile.BadZipFile) as error:
        raise BackupError(f"Archive verification failed: {error}") from error

    if not quiet:
        print("")
        print(f"Backup:   {archive}")
        print(
            "Contents: "
            f"{summary['database']} database, "
            f"{summary['ai-models']} model file(s), "
            f"{summary['ai-results']} result file(s)"
            + (f", {summary['media']} media file(s)" if summary["media"] else "")
        )
        print(f"Size:     {human_bytes(archive.stat().st_size)} (uncompressed {human_bytes(total_bytes)})")
        print("Verified: archive readable, manifest present, SHA-256 recorded")
        print("")
        print("Restore safely to a staging folder:")
        print(f'  restore.cmd --archive "{archive}"')
        print("Restore over the live installation (services stopped):")
        print(f'  restore.cmd --archive "{archive}" --in-place --confirm')

    return archive


def prune_old_backups(out_dir: Path, keep: int) -> list[Path]:
    if keep <= 0:
        return []
    archives = sorted(
        out_dir.glob("freshguard-backup-*.zip"),
        key=lambda path: path.stat().st_mtime,
    )
    if len(archives) <= keep:
        return []
    removed = []
    for path in archives[: len(archives) - keep]:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            pass
    return removed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a verified FreshGuard backup archive.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--out",
        default=str(DEFAULT_OUT),
        help="Directory that receives the archive",
    )
    parser.add_argument("--label", default=None, help="Optional label, e.g. before-upgrade")
    parser.add_argument(
        "--keep",
        type=int,
        default=0,
        help="Keep only the newest N archives in the output directory (0 = keep all)",
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON summary")
    parser.add_argument("--quiet", action="store_true", help="Only print errors")
    args = parser.parse_args(argv)

    started = time.perf_counter()
    try:
        archive = create_backup(
            out_dir=Path(args.out),
            label=args.label,
            quiet=args.quiet or args.json,
        )
    except BackupError as error:
        print(f"[FAILED] {error}", file=sys.stderr)
        return 1

    removed = prune_old_backups(Path(args.out).resolve(), args.keep)
    elapsed = time.perf_counter() - started

    if args.json:
        print(
            json.dumps(
                {
                    "archive": str(archive),
                    "bytes": archive.stat().st_size,
                    "seconds": round(elapsed, 2),
                    "pruned": [str(path) for path in removed],
                },
                indent=2,
            )
        )
    elif not args.quiet:
        if removed:
            print("")
            print(f"Pruned {len(removed)} old archive(s) (keep={args.keep}).")
        print(f"Done in {elapsed:.2f}s.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
