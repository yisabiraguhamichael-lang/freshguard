#!/usr/bin/env python3
"""
FreshGuard restore tool.

Two modes, both checksum-verified:

1. **Staging (default, safe).** Extracts an archive into
   ``backups/restore-<archive>`` so you can inspect the database, model files and
   reports before touching a live installation.

2. **In place (explicit).** Replaces ``backend/db.sqlite3``, ``backend/media``,
   ``ai_service/models`` and ``ai_service/results`` with the archive contents.
   This mode requires ``--in-place --confirm``, refuses to run while a FreshGuard
   service is listening on its usual port, and takes a fresh *pre-restore* backup
   first unless ``--no-pre-backup`` is given.

Only data paths are ever written. Source code, virtualenvs and ``node_modules``
are never restored from an archive.

The script uses only the Python standard library and runs from a plain Windows
Command Prompt through ``restore.cmd``.

Examples
--------
    restore.cmd                                  staged restore of the newest backup
    restore.cmd --archive backups\\freshguard-backup-...zip
    restore.cmd --archive ... --in-place --confirm
    restore.cmd --archive ... --in-place --confirm --clean
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backup import (  # noqa: E402  (path is prepared above)
    DB_PATH,
    DEFAULT_OUT,
    FORMAT_VERSION,
    IN_PLACE_PREFIXES,
    MANIFEST_NAME,
    MEDIA_DIR,
    MODEL_DIR,
    RESULTS_DIR,
    BackupError,
    create_backup,
    find_postgres_tool,
    human_bytes,
    postgres_settings,
    run_postgres_tool,
    sha256_file,
)

SERVICE_PORTS = {
    8000: "Django API",
    8001: "AI service",
    5173: "Vite dev server",
    4173: "Vite preview",
}


class RestoreError(RuntimeError):
    """Raised when an archive cannot be restored safely."""


def member_path(raw: object) -> PurePosixPath:
    """Validate an archive member path and return a safe POSIX path."""
    if not isinstance(raw, str) or not raw.strip():
        raise RestoreError("Archive manifest contains an empty file path.")
    if "\\" in raw:
        raise RestoreError(f"Archive path uses a backslash: {raw!r}")
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts:
        raise RestoreError(f"Archive path escapes the destination: {raw!r}")
    return path


def is_allowed_in_place(path: PurePosixPath) -> bool:
    text = path.as_posix()
    return any(
        text == prefix or (prefix.endswith("/") and text.startswith(prefix))
        for prefix in IN_PLACE_PREFIXES
    )


def listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.4)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def active_services() -> list[str]:
    return [
        f"{name} on port {port}"
        for port, name in SERVICE_PORTS.items()
        if listening(port)
    ]


def find_latest(out_dir: Path) -> Path:
    archives = sorted(
        out_dir.glob("freshguard-backup-*.zip"),
        key=lambda path: path.stat().st_mtime,
    )
    if not archives:
        raise RestoreError(
            f"No backup archive found in {out_dir}. Run backup.cmd first, "
            "or pass --archive <path>."
        )
    return archives[-1]


def load_manifest(bundle: zipfile.ZipFile) -> dict:
    try:
        raw = bundle.read(MANIFEST_NAME)
    except KeyError as error:
        raise RestoreError(
            "Archive has no freshguard-backup-manifest.json; it was not created "
            "by backup.py and cannot be trusted."
        ) from error

    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RestoreError(f"Archive manifest is unreadable: {error}") from error

    if not isinstance(manifest, dict):
        raise RestoreError("Archive manifest is not a JSON object.")
    if manifest.get("format") != FORMAT_VERSION:
        raise RestoreError(
            f"Unsupported archive format {manifest.get('format')!r}; expected {FORMAT_VERSION}."
        )

    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise RestoreError("Archive manifest lists no files.")

    names = set(bundle.namelist())
    for entry in entries:
        if not isinstance(entry, dict):
            raise RestoreError("Archive manifest has a malformed file entry.")
        path = member_path(entry.get("path"))
        if path.as_posix() not in names:
            raise RestoreError(f"Archive is missing a file listed in the manifest: {path}")
        if not isinstance(entry.get("size"), int) or entry["size"] < 0:
            raise RestoreError(f"Archive manifest has an invalid size for {path}.")
        digest = entry.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64:
            raise RestoreError(f"Archive manifest has an invalid SHA-256 for {path}.")

    return manifest


def hash_stream(handle) -> str:
    digest = hashlib.sha256()
    for block in iter(lambda: handle.read(64 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def copy_member(bundle: zipfile.ZipFile, name: str, destination: Path) -> tuple[int, str]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    with bundle.open(name) as source, destination.open("wb") as target:
        for block in iter(lambda: source.read(64 * 1024), b""):
            digest.update(block)
            target.write(block)
            total += len(block)
    return total, digest.hexdigest()


def extract_to_staging(bundle: zipfile.ZipFile, manifest: dict, target: Path) -> dict:
    target.mkdir(parents=True, exist_ok=True)
    manifest_target = target / MANIFEST_NAME
    manifest_target.write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )

    copied = 0
    total_bytes = 0
    for entry in manifest["files"]:
        path = member_path(entry["path"])
        name = path.as_posix()
        destination = target.joinpath(*path.parts)
        resolved = destination.resolve()
        if not resolved.is_relative_to(target.resolve()):
            raise RestoreError(f"Refusing to extract outside the staging folder: {name}")

        size, digest = copy_member(bundle, name, destination)
        if size != entry["size"]:
            raise RestoreError(
                f"Size mismatch for {name}: archive {size} B, manifest {entry['size']} B."
            )
        if digest != entry["sha256"]:
            raise RestoreError(f"SHA-256 mismatch for {name}; the archive is corrupt.")
        copied += 1
        total_bytes += size
        print(f"  + {name}")

    return {"files": copied, "bytes": total_bytes}


def clear_data_directories() -> list[str]:
    cleared = []
    for directory in (MODEL_DIR, RESULTS_DIR, MEDIA_DIR):
        if not directory.is_dir():
            continue
        for path in directory.rglob("*"):
            if path.is_file():
                try:
                    path.unlink()
                except OSError as error:
                    raise RestoreError(f"Cannot remove {path}: {error}") from error
        cleared.append(str(directory.relative_to(ROOT)))
    if DB_PATH.exists():
        try:
            DB_PATH.unlink()
            cleared.append("backend/db.sqlite3")
        except OSError as error:
            raise RestoreError(f"Cannot remove the live database: {error}") from error
    return cleared


def restore_postgres_database(dump_path: Path) -> None:
    """Load a verified pg_dump export into the configured PostgreSQL database."""
    tool = find_postgres_tool("PSQL", "psql.exe")
    settings = postgres_settings()
    common = [
        "--host", settings["host"],
        "--port", settings["port"],
        "--username", settings["user"],
        "--no-password",
        "--dbname", settings["name"],
        "--no-psqlrc",
        "-v", "ON_ERROR_STOP=1",
    ]
    # psql has no --clean/--if-exists (those belong to pg_restore). Reset the
    # target schema first, then load the plain SQL export produced by pg_dump.
    run_postgres_tool(
        tool,
        [*common, "-c", "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"],
    )
    run_postgres_tool(tool, [*common, "--file", str(dump_path)])


def restore_in_place(bundle: zipfile.ZipFile, manifest: dict, clean: bool) -> dict:
    blocked = active_services()
    if blocked:
        raise RestoreError(
            "Refusing an in-place restore while services are running: "
            + ", ".join(blocked)
            + ". Close the FreshGuard windows (or stop the systemd units), then retry."
        )

    for entry in manifest["files"]:
        path = member_path(entry["path"])
        if not is_allowed_in_place(path):
            raise RestoreError(
                f"Archive contains a path that is not a FreshGuard data path: {path}"
            )

    if clean:
        cleared = clear_data_directories()
        if cleared:
            print("Cleared: " + ", ".join(cleared))

    restored = 0
    total_bytes = 0
    for entry in manifest["files"]:
        path = member_path(entry["path"])
        name = path.as_posix()
        destination = ROOT.joinpath(*path.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)

        handle, temp_name = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".restore", dir=str(destination.parent)
        )
        os.close(handle)
        temp_path = Path(temp_name)
        try:
            size, digest = copy_member(bundle, name, temp_path)
            if size != entry["size"]:
                raise RestoreError(
                    f"Size mismatch for {name}: archive {size} B, manifest {entry['size']} B."
                )
            if digest != entry["sha256"]:
                raise RestoreError(f"SHA-256 mismatch for {name}; the archive is corrupt.")
            os.replace(temp_path, destination)
        finally:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)

        if sha256_file(destination) != entry["sha256"]:
            raise RestoreError(f"Post-restore verification failed for {name}.")

        restored += 1
        total_bytes += size
        print(f"  > {name}")

    database = manifest.get("database") or {}
    if database.get("engine") in {"postgres", "postgresql"}:
        dump_path = ROOT / "backend" / "postgres_dump.sql"
        if not dump_path.is_file():
            raise RestoreError(f"PostgreSQL dump was not restored to {dump_path}.")
        print("  > loading PostgreSQL dump into the configured database")
        restore_postgres_database(dump_path)

    return {"files": restored, "bytes": total_bytes}


def choose_staging_target(args, archive: Path) -> Path:
    if args.into:
        target = Path(args.into).expanduser().resolve()
        if target.exists():
            if target.is_file():
                raise RestoreError(f"Staging target is a file: {target}")
            if any(target.iterdir()):
                if not args.force:
                    raise RestoreError(
                        f"Staging folder is not empty: {target}. "
                        "Pass --force to replace it, or choose another --into path."
                    )
                shutil.rmtree(target)
        return target

    base = f"restore-{archive.stem}"
    target = DEFAULT_OUT / base
    counter = 2
    while target.exists():
        target = DEFAULT_OUT / f"{base}-{counter}"
        counter += 1
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify and restore a FreshGuard backup archive.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--archive",
        default=None,
        help="Archive to restore; defaults to the newest one in the backup folder",
    )
    parser.add_argument(
        "--into",
        default=None,
        help="Staging destination (staging mode only)",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Overwrite live data instead of extracting to a staging folder",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Required with --in-place; confirms live data will be replaced",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="With --in-place, remove files not present in the archive first",
    )
    parser.add_argument(
        "--no-pre-backup",
        action="store_true",
        help="With --in-place, skip the automatic pre-restore backup (emergency use only)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace a non-empty staging folder",
    )
    parser.add_argument("--json", action="store_true", help="Print a JSON summary")
    args = parser.parse_args(argv)

    if args.in_place and args.into:
        print("[FAILED] --into is only valid for staging restores.", file=sys.stderr)
        return 1
    if args.clean and not args.in_place:
        print("[FAILED] --clean requires --in-place.", file=sys.stderr)
        return 1
    if args.in_place and not args.confirm:
        print(
            "[FAILED] In-place restore overwrites the live database, models and reports.\n"
            "         Re-run with --in-place --confirm, or omit --in-place for a safe\n"
            "         staged extraction.",
            file=sys.stderr,
        )
        return 1

    started = time.perf_counter()
    archive = Path(args.archive).expanduser().resolve() if args.archive else find_latest(DEFAULT_OUT)
    if not archive.is_file():
        print(f"[FAILED] Archive not found: {archive}", file=sys.stderr)
        return 1

    print("FreshGuard restore")
    print(f"  Archive  {archive}")
    print(f"  Mode     {'in place' if args.in_place else 'staging'}")

    if args.in_place:
        blocked = active_services()
        if blocked:
            print(
                "[FAILED] Refusing an in-place restore while services are running: "
                + ", ".join(blocked)
                + ".\n         Close the FreshGuard windows (or stop the systemd units), then retry.",
                file=sys.stderr,
            )
            return 1

    try:
        with zipfile.ZipFile(archive) as bundle:
            manifest = load_manifest(bundle)
            totals = manifest.get("totals", {})
            print(
                "  Created  "
                f"{manifest.get('created_at', 'unknown')} on {manifest.get('host', 'unknown host')}"
            )
            print(
                "  Contents "
                f"{totals.get('files', len(manifest['files']))} file(s), "
                f"{human_bytes(int(totals.get('bytes', 0) or 0))}"
            )

            if args.in_place:
                if not args.no_pre_backup:
                    print("")
                    print("Creating a pre-restore backup...")
                    try:
                        safety = create_backup(
                            out_dir=DEFAULT_OUT,
                            label="pre-restore",
                            quiet=True,
                        )
                    except BackupError as error:
                        raise RestoreError(
                            "Could not create the pre-restore backup "
                            f"({error}). Fix the database or pass --no-pre-backup "
                            "only if you accept the risk."
                        ) from error
                    print(f"  Pre-restore backup: {safety}")
                print("")
                print("Restoring live data...")
                result = restore_in_place(bundle, manifest, clean=args.clean)
            else:
                target = choose_staging_target(args, archive)
                print(f"  Target   {target}")
                print("")
                print("Extracting to staging...")
                result = extract_to_staging(bundle, manifest, target)
    except (RestoreError, BackupError) as error:
        print(f"[FAILED] {error}", file=sys.stderr)
        return 1
    except (OSError, zipfile.BadZipFile) as error:
        print(f"[FAILED] {error}", file=sys.stderr)
        return 1

    elapsed = time.perf_counter() - started
    if args.json:
        print(
            json.dumps(
                {
                    "archive": str(archive),
                    "mode": "in-place" if args.in_place else "staging",
                    "target": str(ROOT) if args.in_place else str(target),
                    "files": result["files"],
                    "bytes": result["bytes"],
                    "seconds": round(elapsed, 2),
                },
                indent=2,
            )
        )
        return 0

    print("")
    print(f"Restored {result['files']} file(s), {human_bytes(result['bytes'])} in {elapsed:.2f}s.")
    print("Every file matched its SHA-256 checksum.")
    print("")

    if args.in_place:
        print("Next steps:")
        print("  1. Apply migrations:  cd backend && python -m pipenv run python manage.py migrate")
        print("  2. Start the stack:   start-all.cmd")
        print("  3. Verify:            verify-all.cmd")
    else:
        print("Staging restore complete. Nothing live was changed.")
        print("Inspect the files above, then restore in place when ready:")
        print(f'  restore.cmd --archive "{archive}" --in-place --confirm')

    return 0


if __name__ == "__main__":
    sys.exit(main())
