from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from backend.app.core.database import SCHEMA_HEADS, require_current_schema
from sqlalchemy.orm import Session


@pytest.mark.parametrize("previous", [None, "005_lab_scoping", "006_browser_visits"])
def test_migrations_reach_one_head_and_keep_existing_devices(previous, tmp_path):
    path = tmp_path / "upgrade.sqlite"
    url = f"sqlite:///{path.as_posix()}"
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "backend" / "alembic"))
    config.attributes["database_url"] = url
    engine = create_engine(url)
    try:
        if previous:
            command.upgrade(config, previous)
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO labs (lab_id,name) VALUES ('lab','Live lab')"))
                connection.execute(text(
                    "INSERT INTO devices (device_id,pc_number,device_name,lab_name,lab_id) "
                    "VALUES ('pc','pc','Workstation','Live lab','lab')"
                ))
        with Session(engine) as db, pytest.raises(RuntimeError, match="schema does not match"):
            require_current_schema(db)
        command.upgrade(config, "head")
        with Session(engine) as db:
            assert {require_current_schema(db)} == SCHEMA_HEADS
            assert "admin_notification_acknowledgements" in inspect(db.connection()).get_table_names()
            if previous:
                assert db.scalar(text("SELECT device_name FROM devices WHERE device_id = 'pc'")) == "Workstation"
    finally:
        engine.dispose()
