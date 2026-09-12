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
import logging

from .core.agent_core import AgentCore
from .core.config import AgentConfig


def run(config: AgentConfig) -> None:
    AgentCore(config).run()


def main() -> None:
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


if __name__ == "__main__":
    main()
