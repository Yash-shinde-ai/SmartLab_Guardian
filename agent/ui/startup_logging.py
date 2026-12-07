import json
import logging
import os
from datetime import datetime
from pathlib import Path


def log_startup_event(
    event: str,
    *,
    reason: str | None = None,
    previous_state: str | None = None,
    current_state: str | None = None,
    agent_mode: str | None = None,
) -> None:
    data_directory = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    log_path = data_directory / "SmartLabGuardian" / "logs" / "startup-mode.log"
    record = {"timestamp": datetime.now().astimezone().isoformat(timespec="seconds"), "event": event}
    if reason is not None:
        record["reason"] = reason
    if previous_state is not None:
        record["previous_state"] = previous_state
    if current_state is not None:
        record["current_state"] = current_state
    if agent_mode is not None:
        record["agent_mode"] = agent_mode
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, separators=(",", ":")) + "\n")
    except OSError as log_error:
        logging.getLogger("agent.ui.startup").error(
            "Could not persist startup/mode event (%s).",
            type(log_error).__name__,
        )


def log_startup_failure(message: str, error: Exception) -> None:
    data_directory = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    log_path = data_directory / "SmartLabGuardian" / "logs" / "ui-startup.log"
    line = (
        f"{datetime.now().astimezone().isoformat(timespec='seconds')} "
        f"ERROR {message}: {type(error).__name__}: {error}\n"
    )
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as stream:
            stream.write(line)
    except OSError as log_error:
        logging.getLogger("agent.ui.startup").error(
            "Could not persist UI startup failure (%s).",
            type(log_error).__name__,
        )
