from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from backend.app.core.database import SCHEMA_HEADS, require_current_schema
from sqlalchemy.orm import Session


@pytest.mark.parametrize("previous", [None, "005_lab_scoping", "006_browser_visits", "ecfc11a7d044"])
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
                if previous == "ecfc11a7d044":
                    connection.execute(text(
                        "INSERT INTO devices (device_id,pc_number,device_name,lab_name,lab_id,device_token_hash) "
                        "VALUES ('pc-token-only','02','Token Only','Live lab','lab','hash_token_only_123')"
                    ))
                    connection.execute(text(
                        "INSERT INTO devices (device_id,pc_number,device_name,lab_name,lab_id,credential_hash) "
                        "VALUES ('pc-cred-only','03','Cred Only','Live lab','lab','hash_cred_only_456')"
                    ))
        with Session(engine) as db, pytest.raises(RuntimeError, match="schema does not match"):
            require_current_schema(db)
        command.upgrade(config, "head")
        with Session(engine) as db:
            assert {require_current_schema(db)} == SCHEMA_HEADS
            assert "admin_notification_acknowledgements" in inspect(db.connection()).get_table_names()
            if previous:
                assert db.scalar(text("SELECT device_name FROM devices WHERE device_id = 'pc'")) == "Workstation"
            if previous == "ecfc11a7d044":
                assert db.scalar(text("SELECT credential_hash FROM devices WHERE device_id = 'pc-token-only'")) == "hash_token_only_123"
                assert db.scalar(text("SELECT device_token_hash FROM devices WHERE device_id = 'pc-cred-only'")) == "hash_cred_only_456"
        command.downgrade(config, "ecfc11a7d044")
        command.upgrade(config, "head")
        with Session(engine) as db:
            assert {require_current_schema(db)} == SCHEMA_HEADS
    finally:
        engine.dispose()
