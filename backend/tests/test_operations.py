"""Deployment and operations: encrypted backup/restore, retention roll-up, production checks, alerts, hosting."""
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app.core import observability, production
from backend.app.core.backup import BackupError, create_backup, read_backup, restore_backup
from backend.app.core.database import SessionLocal
from backend.app.core.maintenance import roll_up
from backend.app.models.models import Device, PCTelemetry, WorkstationHourlyUsage, WorkstationStateHistory

ROOT = Path(__file__).resolve().parents[2]


def make_db(path: Path, value: str) -> str:
    with closing(sqlite3.connect(path)) as db:
        db.execute("create table notes (body text)")
        db.execute("insert into notes values (?)", (value,))
        db.commit()
    return f"sqlite:///{path.as_posix()}"


def read_note(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("select body from notes").fetchone()[0]


def test_encrypted_backup_round_trip(tmp_path):
    key = Fernet.generate_key().decode()
    url = make_db(tmp_path / "lab.db", "original")
    backup = create_backup(url, tmp_path / "backups", key=key)
    assert backup.read_bytes().startswith(b"SGBAK1\n") and b"original" not in backup.read_bytes()
    meta, _ = read_backup(backup, key)
    assert meta["kind"] == "sqlite"

    with closing(sqlite3.connect(tmp_path / "lab.db")) as db:
        db.execute("update notes set body = 'damaged'")
        db.commit()
    with pytest.raises(BackupError, match="--force"):
        restore_backup(backup, url, key)
    restore_backup(backup, url, key, force=True)
    assert read_note(tmp_path / "lab.db") == "original"
    assert read_note(tmp_path / "lab.db.before-restore") == "damaged"

    with pytest.raises(BackupError, match="Wrong backup key"):
        read_backup(backup, Fernet.generate_key().decode())
    tampered = tmp_path / "tampered.sgbak"
    raw = backup.read_bytes()
    tampered.write_bytes(raw[:-5] + bytes(reversed(raw[-5:])))
    with pytest.raises(BackupError):
        read_backup(tampered, key)


def test_backup_keeps_only_the_newest(tmp_path):
    key = Fernet.generate_key().decode()
    url = make_db(tmp_path / "lab.db", "x")
    folder = tmp_path / "backups"
    for index in range(4):
        (folder / f"smartlab-2026010{index}-000000.sgbak").parent.mkdir(exist_ok=True)
        (folder / f"smartlab-2026010{index}-000000.sgbak").write_bytes(b"old")
    create_backup(url, folder, key=key, keep=2)
    assert len(list(folder.glob("*.sgbak"))) == 2


def test_backup_requires_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SMARTLAB_BACKUP_KEY", raising=False)
    with pytest.raises(BackupError, match="SMARTLAB_BACKUP_KEY"):
        create_backup(make_db(tmp_path / "lab.db", "x"), tmp_path)


def test_backup_cli_verifies(tmp_path):
    key = Fernet.generate_key().decode()
    backup = create_backup(make_db(tmp_path / "lab.db", "x"), tmp_path / "b", key=key)
    env = {"SMARTLAB_BACKUP_KEY": key, "SMARTLAB_DATABASE_URL": f"sqlite:///{(tmp_path / 'lab.db').as_posix()}",
           "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "backup.py"), "verify", str(backup)],
                            capture_output=True, text=True, env=env, cwd=ROOT)
    assert result.returncode == 0 and "checksum verified" in result.stdout


def test_old_raw_rows_roll_up_into_hourly_usage(monkeypatch):
    monkeypatch.setenv("SMARTLAB_RAW_RETENTION_DAYS", "14")
    device = f"roll-{uuid4().hex[:8]}"
    old = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    with SessionLocal.begin() as db:
        db.add(Device(device_id=device, pc_number="R1", device_name="R1", lab_name="Roll lab"))
    with SessionLocal.begin() as db:
        for minute, cpu in ((5, 20.0), (25, 60.0), (65, 40.0)):
            db.add(PCTelemetry(event_id=str(uuid4()), device_id=device, collected_at=old + timedelta(minutes=minute),
                               cpu_percent=cpu, memory_percent=50.0, disk_percent=10.0, bytes_sent=0, bytes_received=0, uptime_seconds=1))
        for minute, idle in ((5, 10.0), (25, 600.0)):
            db.add(WorkstationStateHistory(event_id=str(uuid4()), device_id=device, recorded_at=old + timedelta(minutes=minute), idle_seconds=idle))
        db.add(PCTelemetry(event_id=str(uuid4()), device_id=device, collected_at=datetime.now(timezone.utc),
                           cpu_percent=1.0, memory_percent=1.0, disk_percent=1.0, bytes_sent=0, bytes_received=0, uptime_seconds=1))
    with SessionLocal() as db:
        moved = roll_up(db)
        assert moved["telemetry"] >= 3 and moved["activity"] >= 2
        hours = {row.hour_start.replace(tzinfo=None): row for row in db.query(WorkstationHourlyUsage).filter_by(device_id=device)}
        ten = hours[datetime(2026, 1, 5, 10)]
        assert ten.telemetry_samples == 2 and ten.cpu_total == 80.0 and ten.cpu_max == 60.0
        assert ten.activity_samples == 2 and ten.active_samples == 1
        assert hours[datetime(2026, 1, 5, 11)].telemetry_samples == 1
        assert db.query(PCTelemetry).filter_by(device_id=device).count() == 1  # recent sample kept
        assert roll_up(db) == {"telemetry": 0, "activity": 0}


def test_production_check_lists_unsafe_settings(monkeypatch):
    monkeypatch.setenv("SMARTLAB_ENV", "production")
    monkeypatch.setenv("SMARTLAB_DASHBOARD_ORIGINS", "http://lab.example.edu")
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", '{"pc1": "short", "pc2": "short"}')
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", "not json")
    monkeypatch.setenv("SMARTLAB_BACKUP_DIR", "backups")
    monkeypatch.delenv("SMARTLAB_BACKUP_KEY", raising=False)
    issues = "\n".join(production.problems())
    for expected in ("must use https", "shorter than", "reuses the same token", "not valid JSON", "SMARTLAB_BACKUP_KEY is missing"):
        assert expected in issues
    with pytest.raises(RuntimeError, match="Unsafe production configuration"):
        production.enforce()
    monkeypatch.setenv("SMARTLAB_DASHBOARD_ORIGINS", "https://lab.example.edu")
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", "{}")
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", '{"pc1": "%s"}' % ("b" * 40))
    monkeypatch.setenv("SMARTLAB_BACKUP_KEY", Fernet.generate_key().decode())
    assert production.problems() == []
    production.enforce()


def test_alert_webhook_has_cooldown(monkeypatch):
    sent = []
    monkeypatch.setenv("SMARTLAB_ALERT_WEBHOOK_URL", "https://hooks.example.test/x")
    monkeypatch.setattr(observability, "_post", lambda url, text: sent.append(text))
    monkeypatch.setattr(observability, "_cooldown", {})
    assert observability.notify("k", "first", sync=True)
    assert not observability.notify("k", "again", sync=True)
    assert observability.notify("other", "second", sync=True)
    assert sent == ["[SmartLab Guardian] first", "[SmartLab Guardian] second"]
    monkeypatch.setenv("SMARTLAB_ALERT_WEBHOOK_URL", "")
    assert not observability.notify("new", "ignored", sync=True)


def test_dashboard_is_served_with_spa_fallback(tmp_path, monkeypatch):
    import backend.app.main as main

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>SmartLab app</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path.parent / "secret.txt").write_text("nope")
    monkeypatch.setattr(main, "DASHBOARD_DIR", tmp_path)
    client = TestClient(main.app)
    assert "SmartLab app" in client.get("/help-queue").text
    asset = client.get("/assets/app.js")
    assert asset.text == "console.log(1)" and "immutable" in asset.headers["cache-control"]
    assert client.get("/api/v1/nothing-here").status_code == 404
    assert "nope" not in client.get("/..%2Fsecret.txt").text
    headers = client.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"


def test_generate_secrets_output():
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_secrets.py"), "--origin", "https://lab.example.edu",
                             "--browser-devices", "PC1,PC2"], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if line and not line.startswith("#") and "=" in line)
    assert values["SMARTLAB_ENV"] == "production" and values["SMARTLAB_DASHBOARD_ORIGINS"] == "https://lab.example.edu"
    Fernet(values["SMARTLAB_BACKUP_KEY"].encode())
    assert '"PC1"' in values["SMARTLAB_BROWSER_TOKENS"]
