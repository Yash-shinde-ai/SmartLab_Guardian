"""Launch the interactive SmartLab Guardian workstation UI without a console."""

import ctypes
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
_ui_mutex_handle = None


def acquire_ui_instance() -> bool:
    """Allow only one interactive UI window per logged-in Windows session."""
    global _ui_mutex_handle
    if os.name != "nt":
        return True

    already_exists = 183
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = (
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_wchar_p,
    )
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel32.CloseHandle.restype = ctypes.c_int
    handle = kernel32.CreateMutexW(
        None,
        False,
        "Local\\SmartLabGuardianUI_PC01",
    )
    if not handle:
        return True
    if kernel32.GetLastError() == already_exists:
        kernel32.CloseHandle(handle)
        return False
    _ui_mutex_handle = handle
    return True

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.chdir(REPO_ROOT)

from agent.ui.app import launch


if __name__ == "__main__":
    if acquire_ui_instance():
        launch()
