from dataclasses import dataclass
import ctypes
import json
import logging
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import psutil

logger = logging.getLogger("agent.applications")


@dataclass(frozen=True)
class RunningProcess:
    process_name: str
    session_key: str


class RestrictedApplicationMonitor:
    def __init__(
        self,
        clock=time.time,
        debounce_seconds: float = 600.0,
        state_path: str | Path | None = None,
    ) -> None:
        if debounce_seconds <= 0:
            raise ValueError("debounce_seconds must be positive")
        self._clock = clock
        self._debounce_seconds = debounce_seconds
        self._policies: dict[str, str] = {}
        self._last_emitted_at: dict[str, float] = {}
        self._emitted_sessions: dict[str, float] = {}
        self._state_path = Path(state_path) if state_path is not None else None
        self._read_state()

    def update_policies(self, policies: Iterable[dict[str, str]]) -> None:
        self._policies = {
            item["process_name"].strip().lower(): item["policy_id"]
            for item in policies
            if item.get("process_name", "").strip() and item.get("policy_id")
        }

    def collect_violations(
        self,
        processes: Iterable[str | RunningProcess],
        username: str | None,
        *,
        student_mode: bool,
    ) -> list[dict[str, str]]:
        if not student_mode or not username or not username.strip():
            return []
        now = self._clock()
        previous_sessions = self._emitted_sessions.copy()
        previous_last_emitted = self._last_emitted_at.copy()
        observed: dict[str, str] = {}
        active_session_keys: set[str] = set()
        for process in processes:
            if isinstance(process, RunningProcess):
                name = process.process_name
                session_key = process.session_key
            else:
                name = process
                session_key = process
            if name and name.strip():
                normalized = name.strip().lower()
                observed[session_key] = normalized
                active_session_keys.add(session_key)
        self._emitted_sessions = {
            key: timestamp
            for key, timestamp in self._emitted_sessions.items()
            if key in active_session_keys
        }
        violations = []
        for session_key, process_name in sorted(observed.items()):
            if process_name not in self._policies or session_key in self._emitted_sessions:
                continue
            previous = self._last_emitted_at.get(process_name)
            if previous is not None and now - previous < self._debounce_seconds:
                continue
            self._last_emitted_at[process_name] = now
            self._emitted_sessions[session_key] = now
            violations.append(
                {
                    "process_name": process_name,
                    "policy_id": self._policies[process_name],
                    "subject_username": username.strip(),
                }
            )
        self._last_emitted_at = {
            process_name: timestamp
            for process_name, timestamp in self._last_emitted_at.items()
            if now - timestamp < 24 * 60 * 60
        }
        if (
            violations
            or previous_sessions != self._emitted_sessions
            or previous_last_emitted != self._last_emitted_at
        ):
            self._write_state()
        return violations

    def _read_state(self) -> None:
        if self._state_path is None:
            return
        try:
            state = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError):
            logger.warning("Restricted-application debounce state could not be read")
            return
        if not isinstance(state, dict):
            return
        raw_last_emitted = state.get("last_emitted_at", {})
        raw_sessions = state.get("emitted_sessions", {})
        if isinstance(raw_last_emitted, dict):
            self._last_emitted_at = {
                name: timestamp
                for name, timestamp in raw_last_emitted.items()
                if isinstance(name, str) and isinstance(timestamp, (int, float))
            }
        if isinstance(raw_sessions, dict):
            self._emitted_sessions = {
                key: timestamp
                for key, timestamp in raw_sessions.items()
                if isinstance(key, str) and isinstance(timestamp, (int, float))
            }

    def _write_state(self) -> None:
        if self._state_path is None:
            return
        temporary_path = self._state_path.with_suffix(".tmp")
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path.write_text(
                json.dumps(
                    {
                        "last_emitted_at": self._last_emitted_at,
                        "emitted_sessions": self._emitted_sessions,
                    },
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
            os.replace(temporary_path, self._state_path)
        except OSError:
            logger.error("Restricted-application debounce state could not be persisted")
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Temporary restricted-application debounce state could not be removed")


@dataclass(frozen=True)
class ApplicationSession:
    process_name: str
    started_at: float
    ended_at: float | None = None

    @property
    def duration_seconds(self) -> float | None:
        if self.ended_at is None:
            return None
        return max(0.0, self.ended_at - self.started_at)


class ApplicationMonitor:
    def __init__(
        self,
        clock=time.time,
        process_names_provider: Callable[[], Iterable[str]] | None = None,
        username_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self._clock = clock
        self._process_names_provider = process_names_provider
        self._username_provider = username_provider

    def active_process_name(self) -> str | None:
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return psutil.Process(pid.value).name() if pid.value else None
        except (AttributeError, OSError, psutil.Error):
            return None

    def active_session_username(self) -> str | None:
        if self._username_provider is not None:
            return self._username_provider()
        if os.name != "nt":
            return None
        session_id = self._active_console_session_id()
        if session_id is None:
            return None
        try:
            wtsapi32 = ctypes.windll.wtsapi32
            buffer = ctypes.c_void_p()
            bytes_returned = ctypes.c_ulong()
            if not wtsapi32.WTSQuerySessionInformationW(
                None,
                session_id,
                5,
                ctypes.byref(buffer),
                ctypes.byref(bytes_returned),
            ):
                return None
            try:
                username = ctypes.wstring_at(buffer).strip()
            finally:
                wtsapi32.WTSFreeMemory(buffer)
            if not username:
                return None
            domain_buffer = ctypes.c_void_p()
            domain_bytes = ctypes.c_ulong()
            if wtsapi32.WTSQuerySessionInformationW(
                None,
                session_id,
                7,
                ctypes.byref(domain_buffer),
                ctypes.byref(domain_bytes),
            ):
                try:
                    domain = ctypes.wstring_at(domain_buffer).strip()
                finally:
                    wtsapi32.WTSFreeMemory(domain_buffer)
                if domain:
                    return f"{domain}\\{username}"
            return username
        except (AttributeError, OSError, ValueError):
            return None

    def running_process_names(self) -> list[str]:
        return [process.process_name for process in self.running_processes()]

    def running_processes(self) -> list[RunningProcess]:
        if self._process_names_provider is not None:
            return [
                RunningProcess(name, name)
                for name in self._process_names_provider()
                if name
            ]
        if os.name != "nt":
            return []
        session_id = self._active_console_session_id()
        if session_id is None:
            return []
        processes: list[RunningProcess] = []
        kernel32 = ctypes.windll.kernel32
        for process in psutil.process_iter(attrs=["pid", "name", "create_time"]):
            try:
                pid = process.info["pid"]
                name = process.info["name"]
                create_time = process.info["create_time"]
                process_session_id = ctypes.c_ulong()
                if (
                    name
                    and create_time is not None
                    and kernel32.ProcessIdToSessionId(pid, ctypes.byref(process_session_id))
                    and process_session_id.value == session_id
                ):
                    processes.append(
                        RunningProcess(name, f"{pid}:{create_time:.6f}")
                    )
            except (AttributeError, OSError, psutil.Error):
                continue
        return processes

    @staticmethod
    def _active_console_session_id() -> int | None:
        try:
            session_id = ctypes.windll.kernel32.WTSGetActiveConsoleSessionId()
            if session_id == 0xFFFFFFFF:
                return None
            return int(session_id)
        except (AttributeError, OSError):
            return None

    def update(self, current: ApplicationSession | None) -> ApplicationSession | None:
        name = self.active_process_name()
        now = self._clock()
        if name is None:
            return current
        if current is None or current.process_name != name:
            return ApplicationSession(name, now)
        return current

    def close(self, session: ApplicationSession, ended_at: float | None = None) -> ApplicationSession:
        return ApplicationSession(session.process_name, session.started_at, ended_at or self._clock())
