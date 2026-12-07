import os
import runpy
import sys
from pathlib import Path
import tkinter as tk
import pytest
from unittest.mock import patch

from agent.app.main import acquire_single_instance_mutex, release_single_instance_mutex
from agent.app.core.config import AgentConfig
from agent.ui.startup_logging import log_startup_failure


def test_startup_launcher_starts_ui_and_agent_without_spawning_a_process():
    repo_root = Path(__file__).resolve().parents[2]
    launcher = repo_root / "scripts" / "launch_agent.pyw"
    ui_launcher = repo_root / "scripts" / "launch_agent_ui.pyw"

    with patch("subprocess.Popen") as popen, patch("agent.app.main.main") as agent_main:
        runpy.run_path(str(launcher), run_name="__main__")

    popen.assert_called_once_with(
        [sys.executable, str(ui_launcher)],
        cwd=str(repo_root),
        close_fds=True,
    )
    agent_main.assert_called_once_with()


def test_startup_launcher_logs_ui_process_failure(monkeypatch, tmp_path):
    repo_root = Path(__file__).resolve().parents[2]
    launcher = repo_root / "scripts" / "launch_agent.pyw"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    with patch("subprocess.Popen", side_effect=OSError("test launch failure")), patch("agent.app.main.main"):
        runpy.run_path(str(launcher), run_name="__main__")

    log_path = tmp_path / "SmartLabGuardian" / "logs" / "ui-startup.log"
    assert log_path.is_file()
    assert "Could not start the interactive SmartLab Guardian UI" in log_path.read_text(encoding="utf-8")
    assert "test launch failure" in log_path.read_text(encoding="utf-8")


def test_ui_startup_failure_is_logged_without_showing_console(monkeypatch, tmp_path):
    from agent.ui.app import launch

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with patch("agent.ui.app.SmartLabGuardianUI", side_effect=tk.TclError("display unavailable")):
        with pytest.raises(SystemExit, match="Cannot start UI"):
            launch()

    log_path = tmp_path / "SmartLabGuardian" / "logs" / "ui-startup.log"
    assert log_path.is_file()
    assert "Cannot initialize the interactive UI" in log_path.read_text(encoding="utf-8")


def test_agent_config_loads_project_env_by_default(monkeypatch, tmp_path):
    # Verify that from_environment checks default .env when env_file is None
    config = AgentConfig.from_environment()
    assert config.device_id == "PC-01"
    assert config.backend_url.startswith("http")


@pytest.mark.skipif(os.name != "nt", reason="Windows mutex test requires Windows NT")
def test_single_instance_mutex():
    test_mutex_name = "Local\\SmartLabGuardianAgent_UnitTest_Unique"
    # First acquisition should succeed
    acquired1 = acquire_single_instance_mutex(test_mutex_name)
    assert acquired1 is True

    # Second acquisition with same name must fail (returns False)
    # Testing duplicate prevention
    import ctypes
    ERROR_ALREADY_EXISTS = 183
    handle2 = ctypes.windll.kernel32.CreateMutexW(None, False, test_mutex_name)
    last_error = ctypes.windll.kernel32.GetLastError()
    assert last_error == ERROR_ALREADY_EXISTS
    if handle2:
        ctypes.windll.kernel32.CloseHandle(handle2)

    # Release first mutex
    release_single_instance_mutex()

    # Third acquisition should succeed again
    acquired3 = acquire_single_instance_mutex(test_mutex_name)
    assert acquired3 is True
    release_single_instance_mutex()
