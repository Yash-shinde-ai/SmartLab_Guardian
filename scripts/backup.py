"""Encrypted backup and restore for the SmartLab Guardian database (tasks 39/40).

    python scripts/backup.py create  [--dir backups]
    python scripts/backup.py verify  backups/smartlab-20261208-020000.sgbak
    python scripts/backup.py restore backups/smartlab-20261208-020000.sgbak --force

Uses SMARTLAB_DATABASE_URL and SMARTLAB_BACKUP_KEY (load them with --env-file or from the environment).
Stop the backend before restoring. A SQLite restore keeps the previous file as <db>.before-restore.
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_env(path: str | None) -> None:
    if not path:
        return
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("create", "verify", "restore"))
    parser.add_argument("file", nargs="?", help="backup file for verify/restore")
    parser.add_argument("--dir", default=None, help="backup folder (default SMARTLAB_BACKUP_DIR or ./backups)")
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--force", action="store_true", help="replace the existing database when restoring")
    args = parser.parse_args()
    load_env(args.env_file)

    from backend.app.core.backup import BackupError, create_backup, read_backup, restore_backup

    url = os.getenv("SMARTLAB_DATABASE_URL", "sqlite:///./smartlab.db")
    try:
        if args.command == "create":
            directory = Path(args.dir or os.getenv("SMARTLAB_BACKUP_DIR") or "backups")
            print(f"Backup written: {create_backup(url, directory)}")
        elif not args.file:
            parser.error("a backup file is required")
        elif args.command == "verify":
            meta, data = read_backup(Path(args.file))
            print(f"OK: {meta['kind']} backup from {meta['created_at']}, {len(data):,} bytes, checksum verified")
        else:
            meta = restore_backup(Path(args.file), url, force=args.force)
            print(f"Restored {meta['kind']} backup from {meta['created_at']}. Run 'alembic upgrade head', then start the backend.")
    except BackupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
