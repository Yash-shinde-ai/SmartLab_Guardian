"""Windows Service wrapper for SmartLab Guardian (Process A).

This module is the only Windows-Service-specific code.  It wraps AgentCore
which is completely headless.  The IPC server is started inside AgentCore so
the interactive UI (Process B) can connect to it from the user session.

The service does NOT create any Tkinter windows or desktop UI.

Installation (elevated PowerShell):
    pip install -r agent\\requirements-windows.txt
    python -m agent.service install
    python -m agent.service start
    python -m agent.service status
    python -m agent.service stop
    python -m agent.service remove
"""

import argparse
import sys

try:
    import win32event
    import win32service
    import win32serviceutil
except ImportError:  # Allows tests and development mode on non-Windows hosts.
    win32serviceutil = None  # type: ignore[assignment]

from .app.core.agent_core import AgentCore
import os
from pathlib import Path

# Written by scripts/install-agent.ps1; readable only by SYSTEM and Administrators because it holds the credential.
DEFAULT_CONFIG = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "SmartLabGuardian" / "agent.env"


def service_config_file() -> Path | None:
    path = Path(os.environ.get("SMARTLAB_AGENT_CONFIG", DEFAULT_CONFIG))
    return path if path.is_file() else None

from .app.core.config import AgentConfig


if win32serviceutil:
    class SmartLabGuardianService(win32serviceutil.ServiceFramework):
        _svc_name_ = "SmartLabGuardian"
        _svc_display_name_ = "SmartLab Guardian Agent"
        _svc_description_ = (
            "Collects approved SmartLab Guardian workstation metadata "
            "and hosts the local IPC server for the interactive UI."
        )

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self.stop_handle = win32event.CreateEvent(None, 0, 0, None)
            # AgentCore is always headless when used as a service.
            # The interactive UI runs as a separate process in the user session.
            self.core = AgentCore(AgentConfig.from_environment(service_config_file()), interactive_session=False)

        def SvcStop(self) -> None:
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.core.stop()
            win32event.SetEvent(self.stop_handle)

        def SvcDoRun(self) -> None:
            self.core.run()
else:
    class SmartLabGuardianService:  # type: ignore[no-redef]
        """Placeholder so command mapping can be inspected without pywin32."""

        _svc_name_ = "SmartLabGuardian"


SERVICE_COMMANDS = ("install", "uninstall", "start", "stop", "status")
SERVICE_COMMAND_MAP = {
    "install": "install",
    "uninstall": "remove",
    "start": "start",
    "stop": "stop",
}


def _create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "SmartLab Guardian headless Windows service. The service runs AgentCore "
            "and hosts IPC; the interactive UI runs separately in the user session."
        ),
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=SERVICE_COMMANDS,
        help="service operation to perform",
    )
    return parser


def _service_status() -> int:
    if win32serviceutil is None:
        raise RuntimeError("pywin32 is required for Windows Service commands")
    status = win32serviceutil.QueryServiceStatus(SmartLabGuardianService._svc_name_)
    state = status[1]
    state_names = {
        1: "STOPPED",
        2: "START_PENDING",
        3: "STOP_PENDING",
        4: "RUNNING",
        5: "CONTINUE_PENDING",
        6: "PAUSE_PENDING",
        7: "PAUSED",
    }
    print(f"{SmartLabGuardianService._svc_name_}: {state_names.get(state, state)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _create_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_usage(sys.stderr)
        return 2
    if win32serviceutil is None:
        parser.error("pywin32 is required for Windows Service commands")
    if args.command == "status":
        return _service_status()
    win32serviceutil.HandleCommandLine(
        SmartLabGuardianService,
        argv=[sys.argv[0], SERVICE_COMMAND_MAP[args.command]],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
