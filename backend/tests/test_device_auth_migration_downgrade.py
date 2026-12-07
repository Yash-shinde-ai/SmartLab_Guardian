from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def _load_migration(filename: str):
    spec = importlib.util.spec_from_file_location(f"test_{filename[:-3]}", VERSIONS / filename)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


class _Result:
    def __init__(self, present: bool):
        self.present = present

    def first(self):
        return ("present",) if self.present else None


class _Connection:
    def __init__(self, present_tables: set[str]):
        self.present_tables = present_tables
        self.dialect = SimpleNamespace(name="sqlite")

    def execute(self, statement):
        query = str(statement)
        if "FROM workstation_enrollments" in query:
            return _Result("workstation_enrollments" in self.present_tables)
        if "FROM devices" in query:
            return _Result("devices" in self.present_tables)
        raise AssertionError(f"Unexpected downgrade preflight query: {query}")


@pytest.mark.parametrize("present_tables", [{"workstation_enrollments"}, {"devices"}])
def test_enrollment_downgrade_refuses_to_delete_enrollment_or_device_state(monkeypatch, present_tables):
    migration = _load_migration("ea81c9d4b620_add_workstation_enrollments.py")
    drops = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            get_bind=lambda: _Connection(present_tables),
            drop_index=lambda *args, **kwargs: drops.append(("index", args)),
            drop_table=lambda *args, **kwargs: drops.append(("table", args)),
        ),
    )

    with pytest.raises(RuntimeError, match="Refusing downgrade"):
        migration.downgrade()

    assert drops == []


def test_device_auth_downgrade_refuses_to_delete_existing_credentials(monkeypatch):
    migration = _load_migration("f3a7c2d9e801_add_device_authentication_credentials.py")
    drops = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            get_bind=lambda: _Connection({"devices"}),
            drop_index=lambda *args, **kwargs: drops.append(("index", args)),
            batch_alter_table=lambda *args, **kwargs: pytest.fail("columns must not be dropped"),
        ),
    )

    with pytest.raises(RuntimeError, match="Refusing downgrade"):
        migration.downgrade()

    assert drops == []
