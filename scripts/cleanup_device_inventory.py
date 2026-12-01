"""Clean up workstation inventory to ensure only PC-01 exists.

Inspects all database tables referencing device_id, previews affected records,
preserves PC-01 and all unrelated alerts, users, and audit records,
and safely performs the deletion of extraneous test/demo devices.

Usage:
    python scripts/cleanup_device_inventory.py --preview
    python scripts/cleanup_device_inventory.py --execute
"""

import argparse
import sys
from pathlib import Path
from sqlalchemy import create_engine, inspect, text

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.database import engine

CANONICAL_DEVICE_ID = "PC-01"


def get_tables_with_device_id(db_engine):
    insp = inspect(db_engine)
    tables = []
    for table_name in insp.get_table_names():
        cols = [c["name"] for c in insp.get_columns(table_name)]
        if "device_id" in cols:
            tables.append(table_name)
    return tables


def inspect_db(db_engine, name="Database"):
    print(f"\n=== Workstation Inventory Audit for {name} (Canonical: {CANONICAL_DEVICE_ID}) ===")
    with db_engine.connect() as conn:
        devices = conn.execute(
            text("SELECT device_id, pc_number, device_name, last_seen_at FROM devices ORDER BY device_id")
        ).mappings().all()

        print(f"Total devices: {len(devices)}")
        non_canonical = []
        for d in devices:
            is_canonical = (d["device_id"] == CANONICAL_DEVICE_ID)
            tag = "[KEEP - CANONICAL]" if is_canonical else "[EXTRANEOUS/TEST]"
            print(f"  {tag} {d['device_id']}: pc_number={d['pc_number']}, name={d['device_name']}, last_seen={d['last_seen_at']}")
            if not is_canonical:
                non_canonical.append(d["device_id"])

        print("\n--- Foreign Key / Dependency Inspection ---")
        tables = get_tables_with_device_id(db_engine)
        for t in tables:
            if t == "devices":
                continue
            total = conn.execute(text(f"SELECT count(*) FROM {t}")).scalar()
            pc01_count = conn.execute(
                text(f"SELECT count(*) FROM {t} WHERE device_id = :did"),
                {"did": CANONICAL_DEVICE_ID}
            ).scalar()
            other_count = conn.execute(
                text(f"SELECT count(*) FROM {t} WHERE device_id != :did"),
                {"did": CANONICAL_DEVICE_ID}
            ).scalar()
            print(f"Table '{t}': total={total}, {CANONICAL_DEVICE_ID}={pc01_count}, non-canonical={other_count}")

        return non_canonical


def clean_db(db_engine, name="Database", execute: bool = False):
    non_canonical = inspect_db(db_engine, name=name)
    if not non_canonical:
        print(f"\n{name} inventory is already clean. Only PC-01 exists!")
        return 0

    print(f"\nFound {len(non_canonical)} extraneous non-canonical device(s) in {name}: {non_canonical}")

    if not execute:
        print(f"\n[DRY RUN - {name}] Preview complete. No records were deleted.")
        return 0

    print(f"\n[EXECUTING CLEANUP - {name}] Preserving PC-01, cleaning extraneous test devices...")
    tables = get_tables_with_device_id(db_engine)

    with db_engine.begin() as conn:
        # If alerts table exists and references non-canonical devices, preserve alerts by clearing device_id
        if "alerts" in tables:
            res_alerts = conn.execute(
                text("UPDATE alerts SET device_id = NULL WHERE device_id != :did"),
                {"did": CANONICAL_DEVICE_ID}
            )
            print(f"  Preserved {res_alerts.rowcount} alerts by clearing test device_id")

        for t in tables:
            if t in {"devices", "alerts"}:
                continue
            res = conn.execute(
                text(f"DELETE FROM {t} WHERE device_id != :did"),
                {"did": CANONICAL_DEVICE_ID}
            )
            print(f"  Deleted {res.rowcount} extraneous rows from table '{t}'")

        res_dev = conn.execute(
            text("DELETE FROM devices WHERE device_id != :did"),
            {"did": CANONICAL_DEVICE_ID}
        )
        print(f"  Deleted {res_dev.rowcount} extraneous devices from table 'devices'")

    print(f"\nCleanup of {name} completed successfully. Verifying state:")
    inspect_db(db_engine, name=name)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Clean up device inventory to keep only PC-01")
    parser.add_argument("--preview", action="store_true", default=False, help="Preview records to be deleted (default)")
    parser.add_argument("--execute", action="store_true", default=False, help="Execute cleanup")
    args = parser.parse_args()

    # Clean primary database
    clean_db(engine, name="Primary Database", execute=args.execute)

    # If SQLite smartlab.db exists, clean it too
    sqlite_path = REPO_ROOT / "smartlab.db"
    if sqlite_path.exists():
        sqlite_engine = create_engine(f"sqlite:///{sqlite_path}")
        clean_db(sqlite_engine, name="SQLite (smartlab.db)", execute=args.execute)


if __name__ == "__main__":
    main()
