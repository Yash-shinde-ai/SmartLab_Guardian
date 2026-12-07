"""Background launcher for SmartLab Guardian Agent.

Designed to be executed silently by pythonw.exe on Windows startup or directly by the user.
Sets working directory and sys.path to repository root before invoking agent.app.main.
"""

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Ensure repo root is in sys.path
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Ensure CWD is repo root
try:
    os.chdir(REPO_ROOT)
except Exception:
    pass

from agent.app.main import main
from agent.ui.startup_logging import log_startup_failure

if __name__ == "__main__":
    ui_launcher = REPO_ROOT / "scripts" / "launch_agent_ui.pyw"
    if ui_launcher.is_file():
        try:
            subprocess.Popen(
                [sys.executable, str(ui_launcher)],
                cwd=str(REPO_ROOT),
                close_fds=True,
            )
        except OSError as exc:
            log_startup_failure(
                "Could not start the interactive SmartLab Guardian UI",
                exc,
            )
    else:
        log_startup_failure(
            "Interactive SmartLab Guardian UI launcher is missing",
            FileNotFoundError(str(ui_launcher)),
        )
    main()
