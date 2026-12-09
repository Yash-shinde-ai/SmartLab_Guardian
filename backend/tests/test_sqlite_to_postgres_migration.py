from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import DateTime, Time, create_engine, insert, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.sql.dml import Insert
from sqlalchemy.engine import Connection

from backend.app.models.models import AdminAccount, Base, Device, Lab, MaintenanceAuditEvent, MaintenanceRecord
from scripts import migrate_sqlite_to_postgres as migration


ORPHAN_EVENT_ID = "06d6f755-bac9-4e12-9d9c-314a72cd5ab2"
ORPHAN_SESSION_ID = "94af9d55-9567-4f55-9fe0-e5a7e0434949"
ORPHAN_ADMIN_ID = "a7d570ba-27ee-4d59-bd4e-8d66639f4ef3"
ORPHAN_DEVICE_ID = "E2E-PC-01-54893ad7"


def _seed_source(engine, *, include_orphans: bool = True):
    insp = inspect(engine)
    lab_cols = {col["name"] for col in insp.get_columns("labs")}
    device_cols = {col["name"] for col in insp.get_columns("devices")}
    event_cols = {col["name"] for col in insp.get_columns("admin_access_events")}
    session_cols = {col["name"] for col in insp.get_columns("admin_sessions")}
    with engine.begin() as connection:
        lab_row = {"lab_id": "lab-1", "name": "Lab 1", "active": True}
        lab_data = {k: v for k, v in lab_row.items() if k in lab_cols}
        cols_sql = ", ".join(lab_data.keys())
        vals_sql = ", ".join(f":{k}" for k in lab_data.keys())
        connection.execute(text(f"INSERT INTO labs ({cols_sql}) VALUES ({vals_sql})"), lab_data)
        connection.execute(insert(AdminAccount), {"admin_id": "admin-1", "username": "admin-one", "password_hash": "not-a-real-secret", "role": "SUPER_ADMIN", "enabled": True})
        dev_row = {"device_id": "device-1", "pc_number": "PC-1", "device_name": "PC-1", "lab_name": "Lab 1", "lab_id": "lab-1"}
        dev_data = {k: v for k, v in dev_row.items() if k in device_cols}
        dcols_sql = ", ".join(dev_data.keys())
        dvals_sql = ", ".join(f":{k}" for k in dev_data.keys())
        connection.execute(text(f"INSERT INTO devices ({dcols_sql}) VALUES ({dvals_sql})"), dev_data)
        if include_orphans:
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            if "client_identity" in event_cols:
                connection.execute(text("""
                    INSERT INTO admin_access_events
                    (event_id, device_id, client_identity, pc_number, lab_name, attempted_at, status, authorization_completed_at, admin_id, role)
                    VALUES (:event_id, :device_id, :device_id, 'PC-01', 'E2E-LAB-54893ad7', '2026-09-14 18:02:32.359503', 'AUTHORIZED', '2026-09-14 18:02:32.976999', :admin_id, 'SUPER_ADMIN')
                """), {"event_id": ORPHAN_EVENT_ID, "device_id": ORPHAN_DEVICE_ID, "admin_id": ORPHAN_ADMIN_ID})
            else:
                connection.execute(text("""
                    INSERT INTO admin_access_events
                    (event_id, device_id, pc_number, lab_name, attempted_at, status, authorization_completed_at, admin_id, role)
                    VALUES (:event_id, :device_id, 'PC-01', 'E2E-LAB-54893ad7', '2026-09-14 18:02:32.359503', 'AUTHORIZED', '2026-09-14 18:02:32.976999', :admin_id, 'SUPER_ADMIN')
                """), {"event_id": ORPHAN_EVENT_ID, "device_id": ORPHAN_DEVICE_ID, "admin_id": ORPHAN_ADMIN_ID})
            if "client_identity" in session_cols:
                connection.execute(text("""
                    INSERT INTO admin_sessions
                    (admin_session_id, admin_id, device_id, client_identity, role, token_hash, started_at, expires_at, status)
                    VALUES (:session_id, :admin_id, :device_id, :device_id, 'SUPER_ADMIN', 'excluded-token-hash', '2026-09-14 18:02:32.976053', '2026-09-14 18:32:32.976053', 'ACTIVE')
                """), {"session_id": ORPHAN_SESSION_ID, "admin_id": ORPHAN_ADMIN_ID, "device_id": ORPHAN_DEVICE_ID})
            else:
                connection.execute(text("""
                    INSERT INTO admin_sessions
                    (admin_session_id, admin_id, device_id, role, token_hash, started_at, expires_at, status)
                    VALUES (:session_id, :admin_id, :device_id, 'SUPER_ADMIN', 'excluded-token-hash', '2026-09-14 18:02:32.976053', '2026-09-14 18:32:32.976053', 'ACTIVE')
                """), {"session_id": ORPHAN_SESSION_ID, "admin_id": ORPHAN_ADMIN_ID, "device_id": ORPHAN_DEVICE_ID})
    return engine


def _make_source(path: Path, *, include_orphans: bool = True, revision: str = migration.TARGET_REVISION):
    engine = create_engine(f"sqlite:///{path}")
    migration._model_metadata().create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        connection.execute(text("INSERT INTO alembic_version (version_num) VALUES (:revision)"), {"revision": revision})
    return _seed_source(engine, include_orphans=include_orphans)


def _make_alembic_source(path: Path, *, include_orphans: bool = True, revision: str = migration.SOURCE_REVISION):
    source_url = f"sqlite:///{path.resolve().as_posix()}"
    previous_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = source_url
    try:
        project_root = Path(__file__).resolve().parents[2]
        config = Config(str(project_root / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", source_url.replace("%", "%%"))
        command.upgrade(config, revision)
    finally:
        if previous_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = previous_url
    return _seed_source(create_engine(source_url), include_orphans=include_orphans)


def _make_alembic_target(path: Path):
    target_url = f"sqlite:///{path.resolve().as_posix()}"
    previous_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = target_url
    try:
        project_root = Path(__file__).resolve().parents[2]
        config = Config(str(project_root / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", target_url.replace("%", "%%"))
        command.upgrade(config, migration.TARGET_REVISION)
    finally:
        if previous_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = previous_url
    engine = create_engine(target_url, connect_args={"check_same_thread": False})
    @__import__("sqlalchemy").event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
    return engine


def _make_target(path: Path):
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    @__import__("sqlalchemy").event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
    migration._model_metadata().create_all(engine)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        connection.execute(text("INSERT INTO alembic_version (version_num) VALUES (:revision)"), {"revision": migration.TARGET_REVISION})
    return engine


@pytest.fixture
def migration_databases(tmp_path, monkeypatch):
    source_path = tmp_path / "source.sqlite"
    source_engine = _make_source(source_path)
    target_engine = _make_target(tmp_path / "target.sqlite")
    monkeypatch.setattr(migration, "_check_target_identity", lambda _connection: ("isolated-test-database", migration.TARGET_REVISION))
    yield source_path, source_engine, target_engine
    source_engine.dispose()
    target_engine.dispose()


def test_expected_orphans_are_excluded_and_preflight_is_read_only(migration_databases):
    source_path, _source_engine, target = migration_databases
    report = migration.migrate(source_path, target)
    assert report["status"] == "validated_no_write"
    assert report["total_candidate_rows"] == 3
    assert {(row["table"], row["value"]) for row in report["excluded"]} == {
        ("admin_access_events", ORPHAN_EVENT_ID), ("admin_sessions", ORPHAN_SESSION_ID)
    }
    with target.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM labs")).scalar_one() == 0


def test_legacy_source_without_workstation_enrollments_is_supported(tmp_path, monkeypatch):
    source_path = tmp_path / "legacy-alembic-source.sqlite"
    source = _make_alembic_source(source_path, revision=migration.SOURCE_REVISION)
    target = _make_alembic_target(tmp_path / "head-target.sqlite")
    monkeypatch.setattr(migration, "_check_target_identity", lambda _connection: ("isolated-test-database", migration.TARGET_REVISION))
    try:
        with source.begin() as connection:
            connection.execute(text(
                "INSERT INTO workstation_state_history "
                "(event_id, device_id, recorded_at, idle_seconds) "
                "VALUES ('legacy-wsh-1', 'device-1', '2026-09-25 12:00:00', 300.0)"
            ))

        report = migration.migrate(source_path, target, execute=True)

        assert report["status"] == "completed"
        assert report["source_revision"] == migration.SOURCE_REVISION
        assert report["target_revision"] == migration.TARGET_REVISION
        assert "workstation_enrollments" not in report["source_counts"]
        with target.connect() as connection:
            is_fresh_val = connection.execute(
                text("SELECT is_fresh FROM workstation_state_history WHERE event_id = 'legacy-wsh-1'")
            ).scalar_one()
            assert bool(is_fresh_val) is False
    finally:
        source.dispose()
        target.dispose()


def test_head_source_missing_table_is_rejected_as_schema_drift(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.exec_driver_sql("DROP TABLE workstation_enrollments")

    with pytest.raises(migration.MigrationPreflightError, match="missing expected tables"):
        migration.migrate(source_path, target)


def test_unsupported_revision_and_target_table_drift_are_rejected(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = '7a4f3b2c1d90'"))
    with pytest.raises(migration.MigrationPreflightError, match="Unexpected SQLite Alembic revision"):
        migration.migrate(source_path, target)

    with source.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = :rev"), {"rev": migration.TARGET_REVISION})
    with target.begin() as connection:
        connection.exec_driver_sql("DROP TABLE alerts")
    with pytest.raises(migration.MigrationPreflightError, match="missing expected tables"):
        migration.migrate(source_path, target)


def test_unexpected_foreign_key_violation_is_rejected(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(text("INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id) VALUES ('orphan-device', 'x', 'x', 'x', 'absent-lab')"))
    with pytest.raises(migration.MigrationPreflightError, match="unexpected foreign-key"):
        migration.migrate(source_path, target)


def test_missing_expected_orphan_is_rejected(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(text("DELETE FROM admin_access_events WHERE event_id=:event_id"), {"event_id": ORPHAN_EVENT_ID})
    with pytest.raises(migration.MigrationPreflightError, match="Expected quarantined row missing or changed"):
        migration.migrate(source_path, target)


def test_changed_expected_orphan_metadata_is_rejected(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(text("UPDATE admin_access_events SET status='FAILED' WHERE event_id=:event_id"), {"event_id": ORPHAN_EVENT_ID})
    with pytest.raises(migration.MigrationPreflightError, match="Quarantined row metadata changed"):
        migration.migrate(source_path, target)


def test_duplicate_primary_key_rows_fail_closed(migration_databases, monkeypatch):
    source_path, source, target = migration_databases
    original = migration._table_rows
    def duplicate_lab_rows(connection, table):
        rows = original(connection, table)
        if table.name == "labs":
            return rows + rows
        return rows
    monkeypatch.setattr(migration, "_table_rows", duplicate_lab_rows)
    with pytest.raises(migration.MigrationPreflightError, match="Duplicate primary key"):
        migration.migrate(source_path, target)


def test_unique_constraint_conflicts_fail_closed():
    table = Base.metadata.tables["admin_accounts"]
    first = {"admin_id": "one", "username": "same", "password_hash": "a", "role": "SUPER_ADMIN", "enabled": True}
    second = {**first, "admin_id": "two"}
    with pytest.raises(migration.MigrationPreflightError, match="Unique constraint conflict"):
        migration._check_unique_constraints(table, [first, second], [])


def test_identical_target_record_is_accepted(migration_databases):
    source_path, source, target = migration_databases
    labs_table = migration._model_metadata().tables["labs"]
    with source.connect() as connection:
        row = connection.execute(select_lab()).mappings().one()
    with target.begin() as connection:
        connection.execute(labs_table.insert(), dict(row))
    report = migration.migrate(source_path, target)
    assert report["existing_identical_counts"]["labs"] == 1


def test_conflicting_target_record_is_rejected(migration_databases):
    source_path, _source, target = migration_databases
    labs_table = migration._model_metadata().tables["labs"]
    with target.begin() as connection:
        connection.execute(labs_table.insert(), {"lab_id": "lab-1", "name": "Different Lab", "active": True})
    with pytest.raises(migration.MigrationPreflightError, match="Target row conflicts"):
        migration.migrate(source_path, target)


def test_missing_parent_is_rejected(migration_databases):
    source_path, source, target = migration_databases
    with source.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.execute(text("INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id) VALUES ('orphan-device', 'x', 'x', 'x', 'absent-lab')"))
    with pytest.raises(migration.MigrationPreflightError):
        migration.migrate(source_path, target)


def test_insert_failure_rolls_back_entire_target(migration_databases, monkeypatch):
    source_path, _source, target = migration_databases
    def fail_fk_verification(*_args):
        raise migration.MigrationPreflightError("forced post-insert verification failure")
    monkeypatch.setattr(migration, "_verify_postgres_foreign_keys", fail_fk_verification)
    with pytest.raises(migration.MigrationPreflightError, match="forced post-insert"):
        migration.migrate(source_path, target, execute=True)
    with target.connect() as connection:
        for table_name in ("labs", "admin_accounts", "devices"):
            assert connection.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one() == 0


def test_mid_transfer_insert_error_rolls_back_prior_table_inserts(migration_databases, monkeypatch):
    source_path, _source, target = migration_databases
    original_execute = Connection.execute
    insert_count = 0

    def fail_second_target_insert(connection, statement, *args, **kwargs):
        nonlocal insert_count
        if connection.engine is target and isinstance(statement, Insert):
            insert_count += 1
            if insert_count == 2:
                raise RuntimeError("forced insert failure")
        return original_execute(connection, statement, *args, **kwargs)

    monkeypatch.setattr(Connection, "execute", fail_second_target_insert)
    with pytest.raises(RuntimeError, match="forced insert failure"):
        migration.migrate(source_path, target, execute=True)
    assert insert_count == 2
    with target.connect() as connection:
        for table_name in ("labs", "admin_accounts", "devices"):
            assert connection.execute(text(f'SELECT COUNT(*) FROM "{table_name}"')).scalar_one() == 0


def test_transfer_row_counts_and_exclusions(migration_databases):
    source_path, _source, target = migration_databases
    report = migration.migrate(source_path, target, execute=True)
    assert report["status"] == "completed"
    assert report["total_candidate_rows"] == 3
    assert sum(report["inserted_counts"].values()) == 3
    assert report["inserted_counts"]["labs"] == 1
    assert report["inserted_counts"]["admin_accounts"] == 1
    assert report["inserted_counts"]["devices"] == 1
    with target.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM admin_access_events")).scalar_one() == 0
        assert connection.execute(text("SELECT COUNT(*) FROM admin_sessions")).scalar_one() == 0


def test_target_foreign_key_verification_rejects_violations(tmp_path):
    target = _make_target(tmp_path / "target.sqlite")
    try:
        with target.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.execute(text("INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id) VALUES ('bad', 'x', 'x', 'x', 'missing')"))
        with target.connect() as connection:
            with pytest.raises(migration.MigrationPreflightError, match="Target foreign key verification failed"):
                migration._verify_postgres_foreign_keys(connection, Base.metadata, ["devices"])
    finally:
        target.dispose()


def test_sqlite_source_is_opened_read_only(tmp_path):
    path = tmp_path / "source.sqlite"
    engine = _make_source(path, include_orphans=False)
    engine.dispose()
    source = migration._source_engine(path)
    labs_table = migration._model_metadata().tables["labs"]
    try:
        with source.begin() as connection:
            with pytest.raises(OperationalError):
                connection.execute(labs_table.insert(), {"lab_id": "no", "name": "No", "active": True})
    finally:
        source.dispose()


def test_missing_and_invalid_database_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(migration, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(migration, "load_dotenv", lambda *_args, **_kwargs: None)
    monkeypatch.delenv("SMARTLAB_DATABASE_URL", raising=False)
    with pytest.raises(migration.MigrationPreflightError, match="required"):
        migration._load_target_url()
    monkeypatch.setenv("SMARTLAB_DATABASE_URL", "sqlite:///not-postgres.db")
    with pytest.raises(migration.MigrationPreflightError, match=r"postgresql\+psycopg"):
        migration._load_target_url()


def test_environment_variable_overrides_root_dotenv(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("SMARTLAB_DATABASE_URL=postgresql+psycopg://dotenv.invalid/db\n", encoding="utf-8")
    monkeypatch.setattr(migration, "PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("SMARTLAB_DATABASE_URL", "postgresql+psycopg://env.invalid/db")
    assert migration._load_target_url() == "postgresql+psycopg://env.invalid/db"


class _FakeSequenceResult:
    def __init__(self, value=None, row=None):
        self.value = value
        self.row = row

    def scalar_one_or_none(self):
        return self.value

    def scalar_one(self):
        return self.value

    def one(self):
        return self.row


class _FakeSequenceConnection:
    def __init__(self, last_value, is_called):
        self.dialect = SimpleNamespace(
            name="postgresql",
            identifier_preparer=SimpleNamespace(quote_schema=lambda value: f'"{value}"', quote=lambda value: f'"{value}"'),
        )
        self.last_value = last_value
        self.is_called = is_called
        self.setval_calls = []

    def execute(self, statement, parameters=None):
        sql = str(statement)
        if "pg_get_serial_sequence" in sql:
            return _FakeSequenceResult(value="public.pc_telemetry_id_seq")
        if "MAX(" in sql:
            return _FakeSequenceResult(value=5)
        if "ALTER SEQUENCE" in sql:
            self.last_value = int(sql.rsplit(" ", 1)[1])
            self.is_called = False
            self.setval_calls.append(self.last_value)
            return _FakeSequenceResult()
        return _FakeSequenceResult(row=SimpleNamespace(last_value=self.last_value, is_called=self.is_called))


@pytest.mark.parametrize(
    ("last_value", "is_called", "expected_resets"),
    [(5, True, {}), (6, True, {}), (4, True, {"pc_telemetry.id": 6}), (5, False, {"pc_telemetry.id": 6})],
)
def test_sequence_reset_only_advances_when_required(monkeypatch, last_value, is_called, expected_resets):
    monkeypatch.setattr(migration, "inspect", lambda _connection: SimpleNamespace(get_columns=lambda *_args, **_kwargs: [{"name": "id", "identity": True, "default": None}]))
    connection = _FakeSequenceConnection(last_value, is_called)

    resets = migration._reset_sequences(connection, Base.metadata, ["pc_telemetry"])

    assert resets == expected_resets
    assert connection.setval_calls == ([6] if expected_resets else [])


def test_timezone_compatibility_accounts_for_sqlite_limitations():
    assert migration._column_type_compatible(DateTime(timezone=True), DateTime(timezone=False), "sqlite")
    assert not migration._column_type_compatible(DateTime(timezone=True), DateTime(timezone=False), "postgresql")
    assert migration._column_type_compatible(Time(timezone=True), Time(timezone=False), "sqlite")
    assert not migration._column_type_compatible(Time(timezone=True), Time(timezone=False), "postgresql")


@pytest.fixture(scope="module")
def postgresql_test_database():
    test_url = os.getenv("SMARTLAB_TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("SMARTLAB_TEST_DATABASE_URL is not configured")
    url = make_url(test_url)
    if not url.drivername.startswith("postgresql+") or not url.database or not url.database.startswith("smartlab_migration_test_"):
        pytest.fail("SMARTLAB_TEST_DATABASE_URL must identify a disposable smartlab_migration_test_* database")
    production_url = os.getenv("SMARTLAB_DATABASE_URL", "")
    if production_url and make_url(production_url).database == url.database:
        pytest.fail("PostgreSQL integration tests may not use the production database")

    engine = create_engine(url, pool_pre_ping=True)
    if inspect(engine).get_table_names(schema="public"):
        engine.dispose()
        pytest.fail("Disposable PostgreSQL integration database must have an empty public schema")

    project_root = Path(__file__).resolve().parents[2]
    previous_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = url.render_as_string(hide_password=False)
    try:
        alembic_config = Config(str(project_root / "alembic.ini"))
        alembic_config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%"))
        command.upgrade(alembic_config, migration.TARGET_REVISION)
        yield engine, url.database
    finally:
        engine.dispose()
        cleanup_engine = create_engine(url, pool_pre_ping=True)
        try:
            Base.metadata.drop_all(cleanup_engine)
            with cleanup_engine.begin() as connection:
                connection.execute(text("DROP TABLE IF EXISTS public.alembic_version"))
        finally:
            cleanup_engine.dispose()
            if previous_url is None:
                os.environ.pop("SMARTLAB_DATABASE_URL", None)
            else:
                os.environ["SMARTLAB_DATABASE_URL"] = previous_url


@pytest.fixture
def postgresql_target(postgresql_test_database, monkeypatch):
    engine, database_name = postgresql_test_database
    monkeypatch.setattr(migration, "TARGET_DATABASE", database_name)
    with engine.begin() as connection:
        connection.execute(text(
            "TRUNCATE TABLE "
            "workstation_enrollments, auth_failure_records, alerts, "
            "maintenance_audit_events, maintenance_records, shutdown_events, workstation_overrides, "
            "decision_events, file_activity, web_activity, workstation_state_history, pc_telemetry, "
            "application_usage, authorization_audit_events, admin_lab_assignments, lab_schedules, "
            "monitoring_policies, admin_access_events, admin_sessions, device_sessions, devices, "
            "admin_accounts, labs RESTART IDENTITY CASCADE"
        ))
    return engine


def test_postgresql_target_identity_checks_database_and_revision(postgresql_target, monkeypatch):
    with postgresql_target.connect() as connection:
        database, revision = migration._check_target_identity(connection)
    assert database.startswith("smartlab_migration_test_")
    assert revision == migration.TARGET_REVISION
    monkeypatch.setattr(migration, "TARGET_DATABASE", "wrong_database")
    with postgresql_target.connect() as connection:
        with pytest.raises(migration.MigrationPreflightError, match="does not match"):
            migration._check_target_identity(connection)


def test_postgresql_schema_check_rejects_nullability_drift(postgresql_target, tmp_path):
    source_engine = _make_alembic_source(tmp_path / "nullable-source.sqlite", include_orphans=False)
    try:
        with source_engine.connect() as source, postgresql_target.connect() as target:
            transaction = target.begin()
            target.execute(text("ALTER TABLE public.labs ALTER COLUMN description SET NOT NULL"))
            with pytest.raises(migration.MigrationPreflightError, match="Source/target nullability mismatch"):
                migration._assert_schema_compatible(source, target, migration._model_metadata().tables["labs"])
            transaction.rollback()
    finally:
        source_engine.dispose()


def test_postgresql_schema_check_rejects_timezone_drift(postgresql_target, tmp_path):
    source_engine = _make_alembic_source(tmp_path / "timezone-source.sqlite", include_orphans=False)
    try:
        with source_engine.connect() as source, postgresql_target.connect() as target:
            transaction = target.begin()
            target.execute(text("ALTER TABLE public.devices ALTER COLUMN last_seen_at TYPE timestamp without time zone USING last_seen_at AT TIME ZONE 'UTC'"))
            with pytest.raises(migration.MigrationPreflightError, match="Incompatible data type"):
                migration._assert_schema_compatible(source, target, migration._model_metadata().tables["devices"])
            transaction.rollback()
    finally:
        source_engine.dispose()


def test_postgresql_foreign_key_verification_checks_actual_rows(postgresql_target):
    with postgresql_target.connect() as connection:
        transaction = connection.begin()
        foreign_key = next(
            item for item in inspect(connection).get_foreign_keys("devices", schema="public")
            if item["referred_table"] == "labs"
        )
        constraint = connection.dialect.identifier_preparer.quote(foreign_key["name"])
        connection.execute(text(f"ALTER TABLE public.devices DROP CONSTRAINT {constraint}"))
        connection.execute(text(
            "INSERT INTO public.devices (device_id, pc_number, device_name, lab_name, lab_id) "
            "VALUES ('orphan-device', 'orphan', 'orphan', 'missing', 'missing-lab')"
        ))
        with pytest.raises(migration.MigrationPreflightError, match="PostgreSQL foreign key verification failed"):
            migration._verify_postgres_foreign_keys(connection, Base.metadata, ["devices"])
        transaction.rollback()


def test_postgresql_candidate_parent_validation_rejects_missing_parent():
    device = {"device_id": "orphan", "lab_id": "missing-lab"}
    with pytest.raises(migration.MigrationPreflightError, match="Missing parent"):
        migration._validate_fk_candidates(
            {"devices": [device], "labs": []},
            {"devices": [], "labs": []},
            Base.metadata,
        )


def test_postgresql_transfer_and_sequence_reset(postgresql_target, tmp_path):
    source_path = tmp_path / "postgres-transfer-source.sqlite"
    source_engine = _make_alembic_source(source_path)
    try:
        with source_engine.begin() as source:
            source.execute(text(
                "INSERT INTO pc_telemetry "
                "(id, event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                "VALUES (41, 'telemetry-41', 'device-1', '2026-09-26 12:00:00', 1, 2, 3, 4, 5, 6)"
            ))
        report = migration.migrate(source_path, postgresql_target, execute=True)
        assert report["status"] == "completed"
        assert report["total_candidate_rows"] == 4
        assert report["inserted_counts"]["pc_telemetry"] == 1
        assert report["sequence_resets"]["pc_telemetry.id"] == 42
        with postgresql_target.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM public.pc_telemetry WHERE id=41")).scalar_one() == 1
            next_id = connection.execute(text("SELECT nextval(pg_get_serial_sequence('public.pc_telemetry', 'id'))")).scalar_one()
            assert next_id == 42
            assert connection.execute(text("SELECT COUNT(*) FROM public.admin_access_events")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM public.admin_sessions")).scalar_one() == 0
    finally:
        source_engine.dispose()


def test_postgresql_transaction_rolls_back_rows_and_sequence(postgresql_target, tmp_path, monkeypatch):
    source_path = tmp_path / "postgres-rollback-source.sqlite"
    source_engine = _make_alembic_source(source_path)
    original_verify = migration._verify_postgres_foreign_keys
    try:
        with source_engine.begin() as source:
            source.execute(text(
                "INSERT INTO pc_telemetry "
                "(id, event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                "VALUES (41, 'telemetry-rollback', 'device-1', '2026-09-26 12:00:00', 1, 2, 3, 4, 5, 6)"
            ))

        def fail_after_pg_integrity_check(connection, metadata, table_names):
            original_verify(connection, metadata, table_names)
            raise RuntimeError("force PostgreSQL transaction rollback")

        monkeypatch.setattr(migration, "_verify_postgres_foreign_keys", fail_after_pg_integrity_check)
        with pytest.raises(RuntimeError, match="force PostgreSQL transaction rollback"):
            migration.migrate(source_path, postgresql_target, execute=True)
        with postgresql_target.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM public.labs")).scalar_one() == 0
            assert connection.execute(text("SELECT COUNT(*) FROM public.pc_telemetry")).scalar_one() == 0
            next_id = connection.execute(text("SELECT nextval(pg_get_serial_sequence('public.pc_telemetry', 'id'))")).scalar_one()
            assert next_id == 1
    finally:
        source_engine.dispose()


def select_lab():
    return migration._model_metadata().tables["labs"].select()
