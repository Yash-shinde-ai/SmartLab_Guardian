import os
import sys
from pathlib import Path
import pytest

from agent.app.main import acquire_single_instance_mutex, release_single_instance_mutex
from agent.app.core.config import AgentConfig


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
