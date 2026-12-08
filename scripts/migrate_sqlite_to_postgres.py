"""Preflight or explicitly transfer SmartLab Guardian SQLite data to PostgreSQL."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import DateTime as SQLDateTime, Engine, Time as SQLTime, create_engine, insert, inspect, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.sql.schema import MetaData, Table

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TARGET_DATABASE = "smartlab_guardian_audit"
TARGET_REVISION = "b7e34a9c1d20"
SOURCE_REVISION = "167392cf5922"
SUPPORTED_SOURCE_REVISIONS = {SOURCE_REVISION, TARGET_REVISION}
QUARANTINE_PATH = PROJECT_ROOT / "quarantine" / "sqlite_orphan_admin_records_20260925.json"
EXCLUDED_ROWS = {
    ("admin_access_events", "event_id", "06d6f755-bac9-4e12-9d9c-314a72cd5ab2"),
    ("admin_sessions", "admin_session_id", "94af9d55-9567-4f55-9fe0-e5a7e0434949"),
}
TABLE_ORDER = (
    "labs",
    "admin_accounts",
    "devices",
    "workstation_enrollments",
    "device_sessions",
    "admin_sessions",
    "admin_access_events",
    "lab_schedules",
    "monitoring_policies",
    "admin_lab_assignments",
    "authorization_audit_events",
    "application_usage",
    "pc_telemetry",
    "workstation_state_history",
    "web_activity",
    "file_activity",
    "decision_events",
    "workstation_overrides",
    "shutdown_events",
    "maintenance_records",
    "maintenance_audit_events",
    "alerts",
    "auth_failure_records",
)
OPTIONAL_SOURCE_TABLES = {
    "maintenance_records",
    "maintenance_audit_events",
    "alerts",
    "auth_failure_records",
    "workstation_enrollments",
}
_LEGACY_SOURCE_OMITTED_COLUMNS: dict[str, set[str]] = {
    "workstation_state_history": {"is_fresh"},
    "admin_sessions": {"client_identity"},
    "admin_access_events": {"client_identity"},
    "devices": {
        "device_token_hash",
        "device_token_created_at",
        "hostname",
        "details",
        "decommissioned_at",
    },
}
_LEGACY_SOURCE_COLUMN_NULLABILITY: dict[tuple[str, str], bool] = {
    ("admin_sessions", "device_id"): False,
    ("admin_access_events", "device_id"): False,
}
_LEGACY_SOURCE_OMITTED_UNIQUES: dict[str, set[tuple[str, ...]]] = {
    "devices": {("device_token_hash",)},
}
# Columns added by Classroom migrations (009-011) after b7e34a9c1d20; omitted so
# _model_metadata() stays aligned with the historical TARGET_REVISION snapshot.
_POST_B7_EXCLUDED_COLUMNS: dict[str, set[str]] = {
    "labs": {
        "exam_mode",
        "exam_started_at",
        "exam_restricted_applications",
        "exam_restricted_domains",
        "exam_started_by",
        "vision_enabled",
    },
    "devices": {"credential_hash", "enrolled_at", "agent_version"},
    "monitoring_policies": {"restricted_applications", "restricted_domains", "enforce_restrictions"},
}


class MigrationPreflightError(RuntimeError):
    """Raised when migration preconditions are not satisfied."""


@dataclass
class MigrationPlan:
    source_counts: dict[str, int]
    candidate_counts: dict[str, int]
    existing_identical_counts: dict[str, int]
    excluded: list[dict[str, str]]
    target_revision: str
    target_database: str
    source_revision: str
    total_candidate_rows: int

    def as_dict(self, *, status: str) -> dict[str, Any]:
        return {
            "status": status,
            "source_revision": self.source_revision,
            "target_revision": self.target_revision,
            "target_database": self.target_database,
            "source_counts": self.source_counts,
            "candidate_counts": self.candidate_counts,
            "existing_identical_counts": self.existing_identical_counts,
            "total_candidate_rows": self.total_candidate_rows,
            "excluded": self.excluded,
            "table_order": list(TABLE_ORDER),
            "sqlite_modified": False,
        }


def _load_target_url() -> str:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    url = os.getenv("SMARTLAB_DATABASE_URL", "").strip()
    if not url:
        raise MigrationPreflightError("SMARTLAB_DATABASE_URL is required")
    if not url.startswith("postgresql+psycopg://"):
        raise MigrationPreflightError("SMARTLAB_DATABASE_URL must use postgresql+psycopg")
    return url


def _source_engine(path: Path) -> Engine:
    if not path.is_file():
        raise MigrationPreflightError(f"SQLite source does not exist: {path}")
    uri_path = path.resolve().as_posix()
    url = f"sqlite+pysqlite:///file:{uri_path}?mode=ro&uri=true"
    return create_engine(url, connect_args={"uri": True})


def _target_engine(url: str | None = None) -> Engine:
    return create_engine(url or _load_target_url(), pool_pre_ping=True)


def _model_metadata() -> MetaData:
    from backend.app.models.models import Base

    # This transfer tool intentionally targets the pre-security b7 schema.
    metadata = MetaData()
    for table_name in TABLE_ORDER:
        table = Base.metadata.tables[table_name].to_metadata(metadata)
        for column_name in _POST_B7_EXCLUDED_COLUMNS.get(table_name, ()):
            if column_name in table.c:
                table._columns.remove(table.c[column_name])
    return metadata


def _table_rows(connection: Connection, table: Table) -> list[dict[str, Any]]:
    schema = "public" if connection.dialect.name == "postgresql" else None
    existing_cols = {item["name"] for item in inspect(connection).get_columns(table.name, schema=schema)}
    selected_cols = [col for col in table.columns if col.name in existing_cols]
    query = select(*selected_cols) if selected_cols else table.select()
    return [dict(row) for row in connection.execute(query).mappings()]


def _pk_tuple(table: Table, row: dict[str, Any]) -> tuple[Any, ...]:
    columns = list(table.primary_key.columns)
    if not columns:
        raise MigrationPreflightError(f"Table has no primary key: {table.name}")
    return tuple(row[column.name] for column in columns)


def _excluded_row(table: Table, row: dict[str, Any]) -> bool:
    return any(
        table.name == table_name and row.get(column_name) == key
        for table_name, column_name, key in EXCLUDED_ROWS
    )


def _canonical(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, memoryview):
        return bytes(value)
    return value


def _canonical_column_value(column, value: Any) -> Any:
    if isinstance(value, datetime) and getattr(column.type, "timezone", False):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)
    return _canonical(value)


def _normalize_row_for_target(
    table: Table,
    row: dict[str, Any],
    *,
    source_revision: str = TARGET_REVISION,
) -> dict[str, Any]:
    normalized = dict(row)
    for column in table.columns:
        value = normalized.get(column.name)
        if isinstance(value, datetime) and getattr(column.type, "timezone", False) and value.tzinfo is None:
            normalized[column.name] = value.replace(tzinfo=timezone.utc)
    if source_revision == SOURCE_REVISION:
        if table.name == "workstation_state_history":
            normalized.setdefault("is_fresh", False)
        elif table.name in {"admin_sessions", "admin_access_events"}:
            normalized.setdefault("client_identity", normalized.get("device_id") or "WEB_DASHBOARD")
        for omitted_col in _LEGACY_SOURCE_OMITTED_COLUMNS.get(table.name, ()):
            normalized.setdefault(omitted_col, None)
    return normalized


def _rows_identical(table: Table, left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(
        _canonical_column_value(column, left.get(column.name)) == _canonical_column_value(column, right.get(column.name))
        for column in table.columns
    )


def _sqlite_fk_check(connection: Connection) -> list[tuple[str, Any, str, int]]:
    return [tuple(row) for row in connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()]


def _expected_orphan_signatures(connection: Connection, metadata: MetaData) -> tuple[set[tuple[str, Any, str, int]], list[dict[str, str]]]:
    inspector = inspect(connection)
    signatures: set[tuple[str, Any, str, int]] = set()
    excluded: list[dict[str, str]] = []
    expected_relationships = {
        ("admin_access_events", "event_id", "06d6f755-bac9-4e12-9d9c-314a72cd5ab2", "admin_id", "admin_accounts"),
        ("admin_access_events", "event_id", "06d6f755-bac9-4e12-9d9c-314a72cd5ab2", "device_id", "devices"),
        ("admin_sessions", "admin_session_id", "94af9d55-9567-4f55-9fe0-e5a7e0434949", "admin_id", "admin_accounts"),
        ("admin_sessions", "admin_session_id", "94af9d55-9567-4f55-9fe0-e5a7e0434949", "device_id", "devices"),
    }
    actual_relationships: set[tuple[str, str, str, str, str]] = set()
    try:
        quarantine = json.loads(QUARANTINE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MigrationPreflightError("Reviewed quarantine artifact is missing or invalid") from exc
    reviewed_records = {}
    for record in quarantine.get("records", []):
        primary_key, primary_value = next(iter(record.get("primary_key", {}).items()))
        reviewed_records[(record["table"], primary_key, primary_value)] = record
    for record in reviewed_records.values():
        declared = {
            (item["column"], item["parent_table"], item["parent_key"])
            for item in record.get("missing_foreign_keys", [])
        }
        expected = {
            (fk_column, parent_table, "admin_id" if parent_table == "admin_accounts" else "device_id")
            for table_name, pk_name, pk_value, fk_column, parent_table in expected_relationships
            if table_name == record["table"] and pk_name in record["primary_key"] and record["primary_key"][pk_name] == pk_value
        }
        if declared != expected:
            raise MigrationPreflightError("Quarantine artifact relationship declarations changed")
    for table_name, pk_name, pk_value, fk_column, parent_table in sorted(expected_relationships):
        row = connection.execute(
            text(f'SELECT rowid, "{fk_column}" FROM "{table_name}" WHERE "{pk_name}" = :value'),
            {"value": pk_value},
        ).mappings().first()
        if row is None:
            raise MigrationPreflightError(f"Expected quarantined row missing or changed: {table_name}.{pk_name}")
        reviewed = reviewed_records.get((table_name, pk_name, pk_value))
        if reviewed is None:
            raise MigrationPreflightError("Expected orphan is not listed in the quarantine artifact")
        complete_row = connection.execute(
            text(f'SELECT * FROM "{table_name}" WHERE "{pk_name}" = :value'), {"value": pk_value}
        ).mappings().one()
        for column_name, expected_value in reviewed.items():
            if column_name in {"table", "primary_key", "missing_foreign_keys"}:
                continue
            if _canonical(complete_row.get(column_name)) != expected_value:
                raise MigrationPreflightError(f"Quarantined row metadata changed: {table_name}.{column_name}")
        parent = connection.execute(
            text(f'SELECT 1 FROM "{parent_table}" WHERE "{fk_column if parent_table == "admin_accounts" else "device_id"}" = :value'),
            {"value": row[fk_column]},
        ).first()
        if parent is not None:
            raise MigrationPreflightError(f"Expected missing parent now exists for {table_name}.{fk_column}")
        foreign_keys = connection.exec_driver_sql(f'PRAGMA foreign_key_list("{table_name}")').fetchall()
        fk_id = next(
            (fk[0] for fk in foreign_keys if fk[2] == parent_table and fk[3] == fk_column),
            None,
        )
        if fk_id is None:
            raise MigrationPreflightError(f"Expected foreign key definition missing: {table_name}.{fk_column}")
        signatures.add((table_name, row["rowid"], parent_table, fk_id))
        actual_relationships.add((table_name, pk_name, pk_value, fk_column, parent_table))
    if actual_relationships != expected_relationships:
        raise MigrationPreflightError("Quarantine record relationships differ from the reviewed artifact")
    for table_name, pk_name, pk_value in sorted({item[:3] for item in expected_relationships}):
        excluded.append({"table": table_name, "primary_key": pk_name, "value": pk_value})
    return signatures, excluded


def _read_source_revision(connection: Connection) -> str:
    source_tables = set(inspect(connection).get_table_names())
    if "alembic_version" not in source_tables:
        raise MigrationPreflightError("SQLite Alembic version table is missing")
    revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    if revision not in SUPPORTED_SOURCE_REVISIONS:
        raise MigrationPreflightError(f"Unexpected SQLite Alembic revision: {revision!r}")
    return revision


def _validate_source_schema(connection: Connection, metadata: MetaData) -> tuple[list[str], str]:
    revision = _read_source_revision(connection)
    source_tables = set(inspect(connection).get_table_names())
    optional = OPTIONAL_SOURCE_TABLES if revision == SOURCE_REVISION else set()
    expected = set(metadata.tables) - optional
    missing = expected - source_tables
    unexpected = source_tables - set(metadata.tables) - {"alembic_version"}
    if missing:
        raise MigrationPreflightError(f"SQLite schema missing expected tables: {sorted(missing)}")
    if unexpected:
        raise MigrationPreflightError(f"SQLite schema contains unrecognized tables: {sorted(unexpected)}")
    return sorted(source_tables - {"alembic_version"}, key=lambda name: TABLE_ORDER.index(name)), revision


def _assert_schema_compatible(
    source: Connection,
    target: Connection,
    table: Table,
    *,
    source_revision: str | None = None,
) -> None:
    resolved_source_revision = source_revision or _read_source_revision(source)
    is_legacy_source = resolved_source_revision == SOURCE_REVISION
    omitted_source_cols = _LEGACY_SOURCE_OMITTED_COLUMNS.get(table.name, set()) if is_legacy_source else set()
    omitted_source_uniques = _LEGACY_SOURCE_OMITTED_UNIQUES.get(table.name, set()) if is_legacy_source else set()

    source_inspector = inspect(source)
    target_inspector = inspect(target)
    source_columns = {item["name"]: item for item in source_inspector.get_columns(table.name)}
    target_schema = "public" if target.dialect.name == "postgresql" else None
    target_columns = {item["name"]: item for item in target_inspector.get_columns(table.name, schema=target_schema)}
    expected_columns = {column.name for column in table.columns}
    expected_source_columns = expected_columns - omitted_source_cols
    if set(source_columns) != expected_source_columns or set(target_columns) != expected_columns:
        raise MigrationPreflightError(f"Column set mismatch for table {table.name}")
    source_pk = source_inspector.get_pk_constraint(table.name).get("constrained_columns", [])
    target_pk = target_inspector.get_pk_constraint(table.name, schema=target_schema).get("constrained_columns", [])
    expected_pk = [column.name for column in table.primary_key.columns]
    if source_pk != expected_pk or target_pk != expected_pk:
        raise MigrationPreflightError(f"Primary key mismatch for table {table.name}")
    for column in table.columns:
        target_column = target_columns[column.name]
        if not _column_type_compatible(column.type, target_column["type"], target.dialect.name):
            raise MigrationPreflightError(f"Incompatible data type for {table.name}.{column.name}")
        expected_length = getattr(column.type, "length", None)
        if expected_length is not None and getattr(target_column["type"], "length", None) != expected_length:
            raise MigrationPreflightError(f"Incompatible target column length for {table.name}.{column.name}")

        if column.name in omitted_source_cols:
            if target_column["nullable"] != column.nullable:
                raise MigrationPreflightError(f"Source/target nullability mismatch for {table.name}.{column.name}")
            continue
        source_column = source_columns[column.name]
        if not _column_type_compatible(column.type, source_column["type"], source.dialect.name):
            raise MigrationPreflightError(f"Incompatible source data type for {table.name}.{column.name}")
        if is_legacy_source and (table.name, column.name) in _LEGACY_SOURCE_COLUMN_NULLABILITY:
            if (
                source_column["nullable"] != _LEGACY_SOURCE_COLUMN_NULLABILITY[(table.name, column.name)]
                or target_column["nullable"] != column.nullable
            ):
                raise MigrationPreflightError(f"Source/target nullability mismatch for {table.name}.{column.name}")
        elif source_column["nullable"] != target_column["nullable"]:
            raise MigrationPreflightError(f"Source/target nullability mismatch for {table.name}.{column.name}")
        if expected_length is not None and getattr(source_column["type"], "length", None) != expected_length:
            raise MigrationPreflightError(f"Incompatible source column length for {table.name}.{column.name}")
    source_unique = _unique_signatures(source_inspector, table.name)
    target_unique = _unique_signatures(target_inspector, table.name, schema=target_schema)
    expected_unique = {tuple(sorted(column.name for column in constraint.columns)) for constraint in table.constraints if constraint.__class__.__name__ == "UniqueConstraint"}
    expected_unique.update((column.name,) for column in table.columns if column.unique)
    expected_source_unique = expected_unique - omitted_source_uniques
    if source_unique != expected_source_unique or target_unique != expected_unique:
        raise MigrationPreflightError(f"Unique constraint mismatch for table {table.name}")
    source_fks = _fk_signatures(source_inspector, table.name)
    target_fks = _fk_signatures(target_inspector, table.name, schema=target_schema)
    expected_fks = {
        (tuple(element.parent.name for element in constraint.elements), constraint.referred_table.name, tuple(element.column.name for element in constraint.elements))
        for constraint in table.foreign_key_constraints
    }
    if source_fks != expected_fks or target_fks != expected_fks:
        raise MigrationPreflightError(f"Foreign key mismatch for table {table.name}")


def _column_type_compatible(expected_type, reflected_type, dialect_name: str) -> bool:
    try:
        if expected_type.python_type != reflected_type.python_type:
            return False
    except (AttributeError, NotImplementedError):
        return False
    if isinstance(expected_type, SQLDateTime):
        return dialect_name == "sqlite" or getattr(expected_type, "timezone", False) == getattr(reflected_type, "timezone", False)
    if isinstance(expected_type, SQLTime):
        return dialect_name == "sqlite" or getattr(expected_type, "timezone", False) == getattr(reflected_type, "timezone", False)
    return expected_type.__class__ == reflected_type.__class__ or expected_type.python_type == reflected_type.python_type


def _unique_signatures(inspector, table_name: str, schema: str | None = None) -> set[tuple[str, ...]]:
    signatures = {
        tuple(sorted(item.get("column_names") or ()))
        for item in inspector.get_unique_constraints(table_name, schema=schema)
        if item.get("column_names")
    }
    signatures.update(
        tuple(sorted(item.get("column_names") or ()))
        for item in inspector.get_indexes(table_name, schema=schema)
        if item.get("unique") and item.get("column_names")
    )
    return signatures


def _fk_signatures(inspector, table_name: str, schema: str | None = None) -> set[tuple[tuple[str, ...], str, tuple[str, ...]]]:
    return {
        (tuple(item.get("constrained_columns") or ()), item.get("referred_table"), tuple(item.get("referred_columns") or ()))
        for item in inspector.get_foreign_keys(table_name, schema=schema)
    }


def _unique_keys(table: Table, row: dict[str, Any]) -> set[tuple[str, ...] | tuple[tuple[str, Any], ...]]:
    keys: set[tuple[str, ...] | tuple[tuple[str, Any], ...]] = set()
    for constraint in table.constraints:
        if constraint.__class__.__name__ == "UniqueConstraint":
            columns = tuple(sorted(column.name for column in constraint.columns))
            values = tuple(_canonical(row[column]) for column in columns)
            if None not in values:
                keys.add(tuple((column, value) for column, value in zip(columns, values)))
    for column in table.columns:
        if column.unique and row.get(column.name) is not None:
            keys.add(((column.name, _canonical(row[column.name])),))
    return keys


def _check_unique_constraints(table: Table, rows: list[dict[str, Any]], target_rows: list[dict[str, Any]]) -> None:
    seen: dict[Any, tuple[Any, ...]] = {}
    for existing in target_rows:
        seen.update({key: _pk_tuple(table, existing) for key in _unique_keys(table, existing)})
    for row in rows:
        row_key = _pk_tuple(table, row)
        for unique_key in _unique_keys(table, row):
            owner = seen.get(unique_key)
            if owner is not None and owner != row_key:
                raise MigrationPreflightError(f"Unique constraint conflict in table {table.name}")
            seen[unique_key] = row_key


def _check_target_identity(connection: Connection) -> tuple[str, str]:
    if connection.dialect.name != "postgresql":
        raise MigrationPreflightError("Target database must be PostgreSQL")
    database, schema = connection.execute(text("SELECT current_database(), current_schema()")).one()
    if database != TARGET_DATABASE or schema != "public":
        raise MigrationPreflightError("Connected PostgreSQL database/schema does not match the approved target")
    revision = connection.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one_or_none()
    if revision != TARGET_REVISION:
        raise MigrationPreflightError(f"Unexpected PostgreSQL Alembic revision: {revision!r}")
    return database, revision


def _validate_fk_candidates(
    source_rows: dict[str, list[dict[str, Any]]],
    target_rows: dict[str, list[dict[str, Any]]],
    metadata: MetaData,
) -> None:
    source_keys = {
        table_name: {_pk_tuple(metadata.tables[table_name], row) for row in rows}
        for table_name, rows in source_rows.items()
    }
    target_key_rows = {
        table_name: {_pk_tuple(metadata.tables[table_name], row): row for row in rows}
        for table_name, rows in target_rows.items()
    }
    for table_name, rows in source_rows.items():
        table = metadata.tables[table_name]
        for row in rows:
            for fk in table.foreign_key_constraints:
                pairs = [(element.parent.name, element.column.table.name, element.column.name) for element in fk.elements]
                values = tuple(row[source_column] for source_column, _, _ in pairs)
                if any(value is None for value in values):
                    continue
                parent_table = pairs[0][1]
                source_parent = None
                parent_table_obj = metadata.tables[parent_table]
                parent_pk = tuple(column.name for column in parent_table_obj.primary_key.columns)
                parent_values = tuple(row[source_column] for source_column, _, _ in pairs)
                if parent_pk == tuple(parent_column for _, _, parent_column in pairs):
                    parent_key = parent_values
                    if parent_key in source_keys.get(parent_table, set()):
                        continue
                    target_parent = target_key_rows.get(parent_table, {}).get(parent_key)
                else:
                    parent_column = pairs[0][2]
                    source_parent = next((candidate for candidate in source_rows.get(parent_table, []) if candidate[parent_column] == values[0]), None)
                    target_parent = next((candidate for candidate in target_rows.get(parent_table, []) if candidate[parent_column] == values[0]), None)
                    if source_parent is not None:
                        continue
                if target_parent is None:
                    raise MigrationPreflightError(f"Missing parent for candidate foreign key {table_name}.{pairs[0][0]}")
                if source_parent is not None and not _rows_identical(parent_table_obj, source_parent, target_parent):
                    raise MigrationPreflightError(f"Target parent conflicts with source row in {parent_table}")


def _verify_postgres_foreign_keys(connection: Connection, metadata: MetaData, table_names: list[str]) -> None:
    if connection.dialect.name != "postgresql":
        if connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall():
            raise MigrationPreflightError("Target foreign key verification failed")
        return
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    for table_name in table_names:
        table = metadata.tables[table_name]
        for fk in table.foreign_key_constraints:
            pairs = [(element.parent.name, element.column.table.name, element.column.name) for element in fk.elements]
            conditions = " AND ".join(
                f'p."{parent_column}" = c."{source_column}"'
                for source_column, _, parent_column in pairs
            )
            non_null = " AND ".join(f'c."{source_column}" IS NOT NULL' for source_column, _, _ in pairs)
            query = text(
                f'SELECT 1 FROM public."{table_name}" AS c LEFT JOIN public."{pairs[0][1]}" AS p ON {conditions} '
                f'WHERE {non_null} AND p."{pairs[0][2]}" IS NULL LIMIT 1'
            )
            if connection.execute(query).first() is not None:
                raise MigrationPreflightError(f"PostgreSQL foreign key verification failed for {table_name}")


def _reset_sequences(connection: Connection, metadata: MetaData, table_names: list[str]) -> dict[str, int]:
    inspector = inspect(connection)
    reset: dict[str, int] = {}
    for table_name in table_names:
        table = metadata.tables[table_name]
        integer_keys = [column for column in table.primary_key.columns if column.type.python_type is int]
        if len(integer_keys) != 1:
            continue
        column = integer_keys[0]
        if connection.dialect.name != "postgresql":
            continue
        info = next((item for item in inspector.get_columns(table_name, schema="public") if item["name"] == column.name), None)
        if info is None or not info.get("identity") and not (info.get("default") or "").startswith("nextval("):
            continue
        sequence = connection.execute(
            text("SELECT pg_get_serial_sequence(:table_name, :column_name)"),
            {"table_name": f"public.{table_name}", "column_name": column.name},
        ).scalar_one_or_none()
        if sequence is None:
            raise MigrationPreflightError(f"Expected sequence missing for {table_name}.{column.name}")
        maximum = connection.execute(text(f'SELECT MAX("{column.name}") FROM public."{table_name}"')).scalar_one()
        if maximum is None:
            continue
        quoted_sequence = connection.dialect.identifier_preparer.quote_schema(sequence.split(".")[0]) + "." + connection.dialect.identifier_preparer.quote(sequence.split(".")[-1])
        sequence_state = connection.execute(text(f"SELECT last_value, is_called FROM {quoted_sequence}")).one()
        next_value = sequence_state.last_value + 1 if sequence_state.is_called else sequence_state.last_value
        if next_value <= maximum:
            restart_value = int(maximum) + 1
            connection.execute(text(f"ALTER SEQUENCE {quoted_sequence} RESTART WITH {restart_value}"))
            sequence_state = connection.execute(text(f"SELECT last_value, is_called FROM {quoted_sequence}")).one()
            if sequence_state.last_value != restart_value or sequence_state.is_called:
                raise MigrationPreflightError(f"Sequence reset verification failed for {table_name}.{column.name}")
            reset[f"{table_name}.{column.name}"] = restart_value
    return reset


def _build_plan(source: Connection, target: Connection, metadata: MetaData) -> tuple[MigrationPlan, dict[str, list[dict[str, Any]]]]:
    database, target_revision = _check_target_identity(target)
    table_names, source_revision = _validate_source_schema(source, metadata)
    source_inspector = inspect(source)
    target_inspector = inspect(target)
    target_schema = "public" if target.dialect.name == "postgresql" else None
    target_tables = set(target_inspector.get_table_names(schema=target_schema))
    missing = (set(metadata.tables) | {"alembic_version"}) - target_tables
    if missing:
        raise MigrationPreflightError(f"PostgreSQL schema missing expected tables: {sorted(missing)}")
    for table_name in OPTIONAL_SOURCE_TABLES:
        if table_name not in table_names:
            table_reference = f'public."{table_name}"' if target.dialect.name == "postgresql" else f'"{table_name}"'
            count = target.execute(text(f"SELECT COUNT(*) FROM {table_reference}")).scalar_one()
            if count:
                raise MigrationPreflightError(f"Unexpected pre-existing target rows in {table_name}")

    expected_fk_signatures, excluded = _expected_orphan_signatures(source, metadata)
    raw_violations = _sqlite_fk_check(source)
    actual_fk_signatures = set(raw_violations)
    if actual_fk_signatures != expected_fk_signatures:
        raise MigrationPreflightError("SQLite has missing, changed, or unexpected foreign-key violations")

    source_counts: dict[str, int] = {}
    candidates: dict[str, list[dict[str, Any]]] = {}
    target_rows: dict[str, list[dict[str, Any]]] = {}
    identical_counts: dict[str, int] = {}
    for table_name in table_names:
        table = metadata.tables[table_name]
        _assert_schema_compatible(source, target, table, source_revision=source_revision)
        rows = _table_rows(source, table)
        source_counts[table_name] = len(rows)
        keys_seen: set[tuple[Any, ...]] = set()
        candidate_rows = []
        for row in rows:
            key = _pk_tuple(table, row)
            if key in keys_seen:
                raise MigrationPreflightError(f"Duplicate primary key in SQLite source table {table_name}")
            keys_seen.add(key)
            if not _excluded_row(table, row):
                candidate_rows.append(_normalize_row_for_target(table, row, source_revision=source_revision))
        candidates[table_name] = candidate_rows
        target_table_rows = _table_rows(target, table)
        target_rows[table_name] = target_table_rows
        source_by_key = {_pk_tuple(table, row): row for row in candidate_rows}
        target_by_key = {_pk_tuple(table, row): row for row in target_table_rows}
        for key, target_row in target_by_key.items():
            source_row = source_by_key.get(key)
            if source_row is None:
                raise MigrationPreflightError(f"Unexpected target-only row in table {table_name}")
            if not _rows_identical(table, source_row, target_row):
                raise MigrationPreflightError(f"Target row conflicts with SQLite source in table {table_name}")
        identical_counts[table_name] = len(target_by_key)
        _check_unique_constraints(table, candidate_rows, target_table_rows)

    _validate_fk_candidates(candidates, target_rows, metadata)
    candidate_counts = {table_name: len(rows) for table_name, rows in candidates.items()}
    return MigrationPlan(
        source_counts=source_counts,
        candidate_counts=candidate_counts,
        existing_identical_counts=identical_counts,
        excluded=excluded,
        target_revision=target_revision,
        target_database=database,
        source_revision=source_revision,
        total_candidate_rows=sum(candidate_counts.values()),
    ), candidates


def migrate(source_path: Path, target_engine: Engine, *, execute: bool = False, metadata: MetaData | None = None) -> dict[str, Any]:
    metadata = metadata or _model_metadata()
    source_engine = _source_engine(source_path)
    try:
        with source_engine.connect() as source:
            source.exec_driver_sql("PRAGMA query_only=ON")
            source.exec_driver_sql("BEGIN")
            with target_engine.connect() as target:
                transaction = target.begin()
                try:
                    plan, candidate_rows = _build_plan(source, target, metadata)
                    if not execute:
                        transaction.rollback()
                        return plan.as_dict(status="validated_no_write")
                    inserted_counts: dict[str, int] = {}
                    tables = [name for name in TABLE_ORDER if name in candidate_rows]
                    for table_name in tables:
                        table = metadata.tables[table_name]
                        target_rows = _table_rows(target, table)
                        target_keys = {_pk_tuple(table, row) for row in target_rows}
                        to_insert = [row for row in candidate_rows[table_name] if _pk_tuple(table, row) not in target_keys]
                        if to_insert:
                            target.execute(insert(table), to_insert)
                        inserted_counts[table_name] = len(to_insert)
                    sequence_resets = _reset_sequences(target, metadata, tables)
                    for table_name in tables:
                        table = metadata.tables[table_name]
                        table_reference = f'public."{table_name}"' if target.dialect.name == "postgresql" else f'"{table_name}"'
                        final_count = target.execute(text(f'SELECT COUNT(*) FROM {table_reference}')).scalar_one()
                        expected_count = plan.existing_identical_counts[table_name] + inserted_counts[table_name]
                        if final_count != expected_count:
                            raise MigrationPreflightError(f"Post-insert row-count verification failed for {table_name}")
                    _verify_postgres_foreign_keys(target, metadata, tables)
                    transaction.commit()
                    result = plan.as_dict(status="completed")
                    result["inserted_counts"] = inserted_counts
                    result["sequence_resets"] = sequence_resets
                    return result
                except Exception:
                    transaction.rollback()
                    raise
    finally:
        source_engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to the SQLite backup/source database")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Run read-only preflight validation (default)")
    mode.add_argument("--execute", action="store_true", help="Apply the transfer; default is read-only preflight")
    args = parser.parse_args(argv)
    try:
        report = migrate(args.source, _target_engine(), execute=args.execute)
    except (MigrationPreflightError, SQLAlchemyError, sqlite3.Error) as exc:
        error = str(exc) if isinstance(exc, MigrationPreflightError) else f"Database operation failed ({type(exc).__name__})"
        print(json.dumps({"status": "failed", "error": error, "sqlite_modified": False}, indent=2))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
