"""Restricted-application detection and optional enforcement.

The lab policy (from the backend control snapshot) lists restricted process
names. Every running process is checked, not only the foreground window, so an
app hidden in the background is still found.

Enforcement (closing the app) needs BOTH:
* the lab policy's ``enforce_restrictions`` flag, set by an administrator, and
* this workstation's local SMARTLAB_ENFORCEMENT_ENABLED setting.
Either one alone only reports. System and SmartLab processes are never closed.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Iterable

import psutil

logger = logging.getLogger(__name__)

NEVER_TERMINATE = frozenset({
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "explorer.exe", "dwm.exe", "python.exe", "pythonw.exe",
    "smartlab-agent.exe", "smartlabguardian.exe",
})
REPORT_EVERY_SECONDS = 300


@dataclass(frozen=True)
class Violation:
    process_name: str
    pid: int
    windows_user: str | None
    action_taken: str  # NONE, TERMINATED, TERMINATE_FAILED


def running_processes() -> Iterable[tuple[int, str, str | None]]:
    for process in psutil.process_iter(["pid", "name", "username"]):
        try:
            name = process.info.get("name")
            if name:
                user = process.info.get("username")
                yield process.info["pid"], name, user.split("\\")[-1] if user else None
        except (psutil.Error, KeyError):
            continue


def terminate(pid: int) -> bool:
    try:
        process = psutil.Process(pid)
        process.terminate()
        process.wait(timeout=3)
        return True
    except psutil.TimeoutExpired:
        try:
            psutil.Process(pid).kill()
            return True
        except psutil.Error:
            return False
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False


class ContentGuard:
    def __init__(
        self,
        local_enforcement: bool,
        *,
        list_processes: Callable[[], Iterable[tuple[int, str, str | None]]] = running_processes,
        terminate_process: Callable[[int], bool] = terminate,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.local_enforcement = local_enforcement
        self._list = list_processes
        self._terminate = terminate_process
        self._clock = clock
        self._reported: dict[tuple[str, int], float] = {}

    def check(self, policy: dict | None) -> list[Violation]:
        """One violation per restricted app name per interval, however many processes it runs."""
        if not isinstance(policy, dict):
            return []
        restricted = {str(name).casefold() for name in policy.get("restricted_applications") or []} - NEVER_TERMINATE
        if not restricted:
            self._reported.clear()
            return []
        enforce = bool(policy.get("enforce_restrictions")) and self.local_enforcement
        now = self._clock()
        found: dict[str, list[tuple[int, str | None]]] = {}
        for pid, name, user in self._list():
            if name.casefold() in restricted:
                found.setdefault(name.casefold(), []).append((pid, user))
        violations: list[Violation] = []
        for name, processes in sorted(found.items()):
            action = "NONE"
            if enforce:
                results = [self._terminate(pid) for pid, _ in processes]
                action = "TERMINATED" if all(results) else "TERMINATE_FAILED"
                logger.warning("Restricted application %s (%d processes): %s", name, len(processes), action)
            elif now - self._reported.get((name, 0), -REPORT_EVERY_SECONDS) < REPORT_EVERY_SECONDS:
                continue
            self._reported[(name, 0)] = now
            user = next((user for _, user in processes if user), None)
            violations.append(Violation(name, processes[0][0], user, action))
        # Forget apps that have closed so a relaunch is reported again.
        self._reported = {key: at for key, at in self._reported.items() if key[0] in found}
        return violations
