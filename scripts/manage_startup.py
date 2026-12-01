"""Manage per-user Windows startup registration for SmartLab Guardian desktop agent.

Uses HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run (no admin privileges required).

Usage:
    python scripts/manage_startup.py status
    python scripts/manage_startup.py register
    python scripts/manage_startup.py remove
"""

import argparse
import os
from pathlib import Path
import sys

REG_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_VALUE_NAME = "SmartLabGuardianAgent"

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LAUNCHER = REPO_ROOT / "scripts" / "launch_agent.pyw"
DEFAULT_PYTHONW = REPO_ROOT / ".venv" / "Scripts" / "pythonw.exe"
FALLBACK_PYTHON = REPO_ROOT / ".venv" / "Scripts" / "python.exe"


def _get_winreg():
    if sys.platform != "win32":
        raise RuntimeError("Windows startup management is only supported on Windows.")
    import winreg
    return winreg


def get_startup_command() -> str | None:
    winreg = _get_winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, REG_VALUE_NAME)
            return str(val)
    except FileNotFoundError:
        return None
    except OSError as e:
        print(f"Error accessing registry: {e}", file=sys.stderr)
        return None


def inspect_startup() -> int:
    cmd = get_startup_command()
    print("=== SmartLab Guardian Agent Startup Inspection ===")
    print(f"Registry Key: HKCU\\{REG_KEY_PATH}")
    print(f"Value Name:   {REG_VALUE_NAME}")
    if cmd is None:
        print("Status:       NOT REGISTERED")
        print("\nTo register startup, run:")
        print("    python scripts/manage_startup.py register")
        return 1
    else:
        print("Status:       REGISTERED")
        print(f"Command:      {cmd}")
        # Verify component existence
        py_path = DEFAULT_PYTHONW if DEFAULT_PYTHONW.exists() else FALLBACK_PYTHON
        launcher_ok = DEFAULT_LAUNCHER.exists()
        print(f"Launcher script ({DEFAULT_LAUNCHER.name}): {'EXISTS' if launcher_ok else 'MISSING'}")
        print(f"Python interpreter: {'EXISTS' if py_path.exists() else 'MISSING'} ({py_path})")
        return 0


def register_startup(force_python: str | None = None) -> int:
    winreg = _get_winreg()
    if force_python:
        py_exe = Path(force_python)
    elif DEFAULT_PYTHONW.exists():
        py_exe = DEFAULT_PYTHONW
    elif FALLBACK_PYTHON.exists():
        py_exe = FALLBACK_PYTHON
    else:
        py_exe = Path(sys.executable)

    if not py_exe.exists():
        print(f"Error: Python executable not found at {py_exe}", file=sys.stderr)
        return 1

    if not DEFAULT_LAUNCHER.exists():
        print(f"Error: Launcher script not found at {DEFAULT_LAUNCHER}", file=sys.stderr)
        return 1

    target_cmd = f'"{py_exe.resolve()}" "{DEFAULT_LAUNCHER.resolve()}"'

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY_PATH) as key:
            winreg.SetValueEx(key, REG_VALUE_NAME, 0, winreg.REG_SZ, target_cmd)
    except OSError as e:
        print(f"Failed to write to registry: {e}", file=sys.stderr)
        return 1

    # Verify registration before claiming success
    verified_cmd = get_startup_command()
    if verified_cmd == target_cmd:
        print("=== Startup Registration Succeeded ===")
        print(f"Key:     HKCU\\{REG_KEY_PATH}\\{REG_VALUE_NAME}")
        print(f"Command: {verified_cmd}")
        print("Verification: CONFIRMED")
        return 0
    else:
        print("Error: Registry verification failed after write.", file=sys.stderr)
        return 1


def remove_startup() -> int:
    winreg = _get_winreg()
    cmd = get_startup_command()
    if cmd is None:
        print("Startup entry is not currently registered. Nothing to remove.")
        return 0

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, REG_VALUE_NAME)
    except OSError as e:
        print(f"Failed to delete registry value: {e}", file=sys.stderr)
        return 1

    # Verify deletion
    if get_startup_command() is None:
        print("=== Startup Registration Removed ===")
        print(f"Value '{REG_VALUE_NAME}' removed from HKCU\\{REG_KEY_PATH}")
        print("Verification: CONFIRMED REMOVAL")
        return 0
    else:
        print("Error: Value still present in registry after removal attempt.", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage SmartLab Guardian agent startup")
    parser.add_argument("action", choices=["status", "inspect", "register", "remove", "unregister"])
    parser.add_argument("--python", dest="python_path", help="Explicit python executable path")
    args = parser.parse_args()

    if args.action in {"status", "inspect"}:
        sys.exit(inspect_startup())
    elif args.action == "register":
        sys.exit(register_startup(args.python_path))
    elif args.action in {"remove", "unregister"}:
        sys.exit(remove_startup())


if __name__ == "__main__":
    main()
