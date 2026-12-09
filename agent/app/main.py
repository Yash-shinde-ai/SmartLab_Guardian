"""CLI entry point for SmartLab Guardian agent.

Development mode (foreground):
    python -m agent.app.main --dev

The same AgentCore that the Windows Service uses is started here.
The IPC server is always started — you can connect the interactive UI
(python -m agent.ui) separately in another terminal.

Do NOT use this entry point to install the Windows Service.  Use:
    python -m agent.service install
"""

import argparse
import ctypes
import logging
import os
import re
import signal
import sys
from pathlib import Path

from .core.agent_core import AgentCore
from .core.config import AgentConfig

logger = logging.getLogger("agent.main")

_single_instance_mutex = None


def _default_mutex_name() -> str:
    raw_id = os.getenv("SMARTLAB_DEVICE_ID", "PC01").strip() or "PC01"
    safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", raw_id)
    return f"Local\\SmartLabGuardianAgent_{safe_id}"


def acquire_single_instance_mutex(mutex_name: str | None = None) -> bool:
    """Acquire a Windows named mutex to prevent multiple agent instances.

    Returns True if mutex was acquired (first instance).
    Returns False if another instance already owns the mutex.
    """
    global _single_instance_mutex
    if os.name != "nt":
        return True

    resolved_name = mutex_name or _default_mutex_name()
    try:
        ERROR_ALREADY_EXISTS = 183
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, resolved_name)
        last_error = ctypes.windll.kernel32.GetLastError()
        if last_error == ERROR_ALREADY_EXISTS:
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
            return False
        _single_instance_mutex = handle
        return True
    except Exception as e:
        logger.warning("Could not create single-instance mutex: %s", e)
        return True


def release_single_instance_mutex() -> None:
    """Explicitly release the single instance mutex."""
    global _single_instance_mutex
    if _single_instance_mutex and os.name == "nt":
        try:
            ctypes.windll.kernel32.CloseHandle(_single_instance_mutex)
        except Exception:
            pass
        _single_instance_mutex = None


def run(config: AgentConfig) -> None:
    core = AgentCore(config)

    def _handle_stop(_signum: int, _frame: object) -> None:
        core.stop()

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _handle_stop)
            except (ValueError, OSError):
                pass
    core.run()


def main() -> None:
    # Ensure working directory is project root
    project_root = Path(__file__).resolve().parents[2]
    if os.getcwd() != str(project_root):
        try:
            os.chdir(project_root)
        except Exception:
            pass

    if not acquire_single_instance_mutex():
        print("SmartLab Guardian agent is already running. Exiting.")
        sys.exit(0)

    try:
        parser = argparse.ArgumentParser(description="SmartLab Guardian PC agent")
        parser.add_argument(
            "--dev",
            action="store_true",
            help="Run in foreground development mode (same AgentCore as the service)",
        )
        args = parser.parse_args()
        config = AgentConfig.from_environment()
        if args.dev:
            logging.basicConfig(level=getattr(logging, config.log_level, logging.INFO))
            print("SmartLab Guardian — development mode")
            print("IPC server starting.  Connect the UI with: python -m agent.ui")
        run(config)
    finally:
        release_single_instance_mutex()


if __name__ == "__main__":
    main()
