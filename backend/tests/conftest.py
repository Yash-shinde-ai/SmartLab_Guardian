import os
import tempfile
import uuid
from pathlib import Path

import pytest


_TEST_DB_PATH: Path | None = None


def _sqlite_temp_path() -> Path:
    temp_root = Path(tempfile.gettempdir())
    return temp_root / f"smartlab_guardian_tests_{uuid.uuid4().hex}.sqlite"


def _cleanup_sqlite_artifacts(db_path: Path) -> None:
    for candidate in (
        db_path,
        db_path.with_name(db_path.name + "-wal"),
        db_path.with_name(db_path.name + "-shm"),
        db_path.with_name(db_path.name + ".journal"),
    ):
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


def pytest_configure(config):
    global _TEST_DB_PATH
    _TEST_DB_PATH = _sqlite_temp_path()
    os.environ["SMARTLAB_DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"

    from alembic import command
    from alembic.config import Config

    root_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = Config(str(root_dir / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", os.environ["SMARTLAB_DATABASE_URL"])
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def isolated_test_db():
    yield
    import backend.app.core.database as database_module

    database_module.engine.dispose()
    if _TEST_DB_PATH is not None:
        _cleanup_sqlite_artifacts(_TEST_DB_PATH)


def pytest_unconfigure(config):
    import backend.app.core.database as database_module

    try:
        database_module.engine.dispose()
    except Exception:
        pass
    if _TEST_DB_PATH is not None:
        _cleanup_sqlite_artifacts(_TEST_DB_PATH)
