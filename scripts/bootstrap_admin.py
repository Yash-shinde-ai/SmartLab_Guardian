#!/usr/bin/env python
"""
SmartLab Guardian - Secure Administrator Bootstrap Script.

Creates an administrator account in the production PostgreSQL database
using the real AuthService (scrypt hashing, role validation).

Usage:
    python scripts/bootstrap_admin.py
    python scripts/bootstrap_admin.py --username admin --role SUPER_ADMIN
"""

import argparse
import getpass
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

# Ensure project root is on sys.path
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv

# Load .env without overwriting existing environment variables
load_dotenv(REPO_ROOT / ".env", override=False)

from sqlalchemy import text
from backend.app.core.config import DATABASE_URL
from backend.app.core.database import SessionLocal, engine
from backend.app.models.models import AdminAccount
from backend.app.services.auth import AuthService


def parse_args():
    parser = argparse.ArgumentParser(description="Bootstrap an administrator account for SmartLab Guardian.")
    parser.add_argument("--username", help="Administrator username")
    parser.add_argument("--role", default="SUPER_ADMIN", choices=["SUPER_ADMIN", "LAB_ADMIN", "FACULTY", "STUDENT"], help="Administrator role (default: SUPER_ADMIN)")
    parser.add_argument("--yes", action="store_true", help="Skip confirmation prompt")
    parser.add_argument("--password-stdin", action="store_true", help="Read password from standard input")
    return parser.parse_args()


def main():
    args = parse_args()
    parsed_url = urlparse(DATABASE_URL)

    # Sanitize and report database details
    dialect = parsed_url.scheme
    host = parsed_url.hostname or "local"
    port = parsed_url.port or 5432
    db_name = parsed_url.path.lstrip("/")
    user = parsed_url.username or "unknown"

    print("=" * 60)
    print("SmartLab Guardian — Administrator Account Bootstrap")
    print("=" * 60)
    print(f"Target Database Dialect : {dialect}")
    print(f"Target Host             : {host}:{port}")
    print(f"Target Database Name    : {db_name}")
    print(f"Database User           : {user}")

    # Enforce PostgreSQL unless running in explicit test mode
    if "postgresql" not in dialect:
        print("\n[ERROR] Bootstrap rejected: Target database is not PostgreSQL.")
        print("Set SMARTLAB_DATABASE_URL to a valid postgresql+psycopg connection string.")
        sys.exit(1)

    # Verify live connectivity
    try:
        with engine.connect() as conn:
            row = conn.execute(text("SELECT current_database(), current_user, current_schema()")).fetchone()
            print(f"Verified Live Connection: DB='{row[0]}', User='{row[1]}', Schema='{row[2]}'")
    except Exception as e:
        print(f"\n[ERROR] Could not connect to PostgreSQL: {e}")
        sys.exit(1)

    print("-" * 60)

    # Obtain username
    username = args.username
    if not username:
        username = input("Enter administrator username: ").strip()

    if not username:
        print("[ERROR] Username cannot be empty.")
        sys.exit(1)

    # Check for duplicates in the target database
    db = SessionLocal()
    try:
        existing = db.query(AdminAccount).filter_by(username=username).first()
        if existing:
            print(f"\n[ERROR] Account '{username}' already exists (ID: {existing.admin_id}, Role: {existing.role}).")
            print("Bootstrap refused to overwrite or duplicate existing account.")
            sys.exit(1)

        # Obtain password
        if args.password_stdin:
            password = sys.stdin.readline().rstrip("\r\n")
        else:
            password = getpass.getpass("Enter administrator password (min 12 characters): ")
            password_confirm = getpass.getpass("Confirm administrator password: ")
            if password != password_confirm:
                print("[ERROR] Passwords do not match.")
                sys.exit(1)

        if len(password) < 12:
            print("[ERROR] Password must be at least 12 characters.")
            sys.exit(1)

        role = args.role

        print("\nSummary of account to create:")
        print(f"  Username: {username}")
        print(f"  Role    : {role}")
        print(f"  Target  : {db_name} @ {host}:{port}")

        if not args.yes:
            confirm = input("\nType 'yes' to confirm creating this administrator account: ").strip().lower()
            if confirm != "yes":
                print("Operation aborted by user.")
                sys.exit(0)

        # Create account using standard AuthService
        auth_svc = AuthService()
        account = auth_svc.create_account(db, username=username, password=password, role=role)
        db.commit()

        print("\n[SUCCESS] Administrator account successfully created.")
        print(f"  Admin ID : {account.admin_id}")
        print(f"  Username : {account.username}")
        print(f"  Role     : {account.role}")
        print("  Status   : Enabled")
        print("=" * 60)

    except Exception as e:
        db.rollback()
        print(f"\n[ERROR] Failed to create account: {e}")
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
