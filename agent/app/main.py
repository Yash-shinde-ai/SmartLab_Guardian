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
import sys
from pathlib import Path

from .core.agent_core import AgentCore
from .core.config import AgentConfig

logger = logging.getLogger("agent.main")

_single_instance_mutex = None


def acquire_single_instance_mutex(mutex_name: str = "Local\\SmartLabGuardianAgent_PC01") -> bool:
    """Acquire a Windows named mutex to prevent multiple agent instances.

    Returns True if mutex was acquired (first instance).
    Returns False if another instance already owns the mutex.
    """
    global _single_instance_mutex
    if os.name != "nt":
        return True

    try:
        ERROR_ALREADY_EXISTS = 183
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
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
    AgentCore(config).run()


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
