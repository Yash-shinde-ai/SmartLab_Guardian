"""Encrypted database backups and restore (tasks 39/40).

File format (.sgbak):
    line 1  b"SGBAK1"
    line 2  JSON metadata: kind (sqlite|postgresql), created_at, sha256 of the plaintext, size
    rest    Fernet token (AES-128-CBC + HMAC-SHA256) of the database dump

SQLite is copied with the online backup API, so it is consistent while the server runs. PostgreSQL uses
pg_dump/pg_restore in custom format. The key comes from SMARTLAB_BACKUP_KEY (generate with
scripts/generate_secrets.py); without the key a backup cannot be read, so store the key away from the backups.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

MAGIC = b"SGBAK1"


class BackupError(RuntimeError):
    pass


def _fernet(key: str | None = None):
    try:
        from cryptography.fernet import Fernet
    except ImportError as exc:  # pragma: no cover - dependency is in requirements.txt
        raise BackupError("Install the 'cryptography' package to use encrypted backups.") from exc
    key = (key or os.getenv("SMARTLAB_BACKUP_KEY", "")).strip()
    if not key:
        raise BackupError("SMARTLAB_BACKUP_KEY is not set. Generate one with scripts/generate_secrets.py.")
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise BackupError("SMARTLAB_BACKUP_KEY is not a valid Fernet key.") from exc


def _sqlite_path(url: str) -> Path:
    path = url.split("sqlite:///", 1)[1] if "sqlite:///" in url else ""
    if not path or path == ":memory:":
        raise BackupError("Only file-based SQLite databases can be backed up.")
    return Path(path)


def _pg_env(url: str) -> tuple[list[str], dict[str, str]]:
    parsed = urlparse(url.replace("postgresql+psycopg", "postgresql", 1))
    env = {**os.environ}
    if parsed.password:
        env["PGPASSWORD"] = parsed.password
    args = ["-h", parsed.hostname or "localhost", "-p", str(parsed.port or 5432), "-U", parsed.username or "postgres",
            "-d", (parsed.path or "/").lstrip("/")]
    return args, env


def dump(url: str) -> tuple[str, bytes]:
    if url.startswith("sqlite"):
        source = _sqlite_path(url)
        if not source.is_file():
            raise BackupError(f"Database file not found: {source}")
        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / "copy.db"
            with closing(sqlite3.connect(source)) as live, closing(sqlite3.connect(target)) as copy:
                live.backup(copy)
            return "sqlite", target.read_bytes()
    if url.startswith("postgresql"):
        if not shutil.which("pg_dump"):
            raise BackupError("pg_dump was not found on PATH.")
        args, env = _pg_env(url)
        result = subprocess.run(["pg_dump", "--format=custom", "--no-owner", *args], capture_output=True, env=env, check=False)
        if result.returncode:
            raise BackupError("pg_dump failed: " + result.stderr.decode(errors="replace")[:500])
        return "postgresql", result.stdout
    raise BackupError("Unsupported database URL.")


def create_backup(url: str, directory: Path, key: str | None = None, keep: int = 30) -> Path:
    fernet = _fernet(key)
    kind, data = dump(url)
    created = datetime.now(timezone.utc)
    meta = {"kind": kind, "created_at": created.isoformat(), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"smartlab-{created.strftime('%Y%m%d-%H%M%S')}.sgbak"
    partial = path.with_suffix(".partial")
    partial.write_bytes(MAGIC + b"\n" + json.dumps(meta).encode() + b"\n" + fernet.encrypt(data))
    partial.replace(path)
    if keep > 0:
        for old in sorted(directory.glob("smartlab-*.sgbak"))[:-keep]:
            old.unlink(missing_ok=True)
    return path


def read_backup(path: Path, key: str | None = None) -> tuple[dict, bytes]:
    from cryptography.fernet import InvalidToken

    raw = path.read_bytes()
    magic, _, rest = raw.partition(b"\n")
    header, _, token = rest.partition(b"\n")
    if magic != MAGIC:
        raise BackupError("This is not a SmartLab Guardian backup file.")
    meta = json.loads(header)
    try:
        data = _fernet(key).decrypt(token)
    except InvalidToken as exc:
        raise BackupError("Wrong backup key, or the file was modified.") from exc
    if hashlib.sha256(data).hexdigest() != meta.get("sha256"):
        raise BackupError("Checksum mismatch: the backup is damaged.")
    return meta, data


def restore_backup(path: Path, url: str, key: str | None = None, *, force: bool = False) -> dict:
    meta, data = read_backup(path, key)
    if meta["kind"] == "sqlite":
        if not url.startswith("sqlite"):
            raise BackupError("This backup is from SQLite; the target database is not SQLite.")
        target = _sqlite_path(url)
        if target.exists() and not force:
            raise BackupError(f"{target} exists. Stop the server and pass --force to replace it.")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.copy2(target, target.with_name(target.name + ".before-restore"))
        staging = target.with_name(target.name + ".restoring")
        staging.write_bytes(data)
        with closing(sqlite3.connect(staging)) as check:
            healthy = check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        if not healthy:
            staging.unlink(missing_ok=True)
            raise BackupError("The restored database failed its integrity check.")
        staging.replace(target)
        return meta
    if not url.startswith("postgresql"):
        raise BackupError("This backup is from PostgreSQL; the target database is not PostgreSQL.")
    if not shutil.which("pg_restore"):
        raise BackupError("pg_restore was not found on PATH.")
    if not force:
        raise BackupError("Restoring PostgreSQL replaces existing tables. Pass --force to continue.")
    args, env = _pg_env(url)
    with tempfile.NamedTemporaryFile(suffix=".dump", delete=False) as handle:
        handle.write(data)
    try:
        result = subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", *args, handle.name],
                                capture_output=True, env=env, check=False)
    finally:
        os.unlink(handle.name)
    if result.returncode:
        raise BackupError("pg_restore failed: " + result.stderr.decode(errors="replace")[:500])
    return meta
