"""SmartLab Guardian Interactive UI (Process B).

This process runs in the interactive Windows user session.  It communicates
exclusively through the IPC pipe/socket to the Windows Service (Process A).

Security properties:
  - Does NOT access PostgreSQL.
  - Does NOT contain administrator credentials.
  - Does NOT save, log, or buffer passwords — they are cleared immediately
    after the IPC call completes.
  - Does NOT cache authorisation state — every status display is fetched
    from the service.
  - If the service is unavailable: shows a clear error; no local bypass.
  - If this process crashes: the service continues unaffected.
  - On restart: connects to the service and reads the current mode state.

Mode selection timeout is read from SMARTLAB_MODE_SELECTION_TIMEOUT (env).
Default: 15 seconds.
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
import webbrowser
from tkinter import font as tkfont
from typing import Any

from ..app.core.config import AgentConfig, validate_dashboard_login_url
from ..app.core.commands import lock_workstation
from ..app.ipc.client import IPCClient
from ..app.ipc.protocol import ServiceUnavailableError
from . import ensure_tcl_tk_env
from .startup_logging import log_startup_event, log_startup_failure

ensure_tcl_tk_env()

_TIMEOUT = max(1.0, float(os.getenv("SMARTLAB_MODE_SELECTION_TIMEOUT", "15")))
_POLL_INTERVAL_MS = 5000  # 5 s admin session poll
_NOTICE_POLL_MS = 3000    # instructor messages, exam banner, help status


# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------

DARK_BG      = "#1a1a2e"
PANEL_BG     = "#16213e"
ACCENT_BLUE  = "#0f3460"
ACCENT_GREEN = "#00b4d8"
ACCENT_WARN  = "#e94560"
TEXT_LIGHT   = "#eaeaea"
TEXT_DIM     = "#8892a4"
BTN_USER     = "#0077b6"
BTN_ADMIN    = "#e94560"
BTN_HOVER_U  = "#023e8a"
BTN_HOVER_A  = "#c1121f"


# ---------------------------------------------------------------------------
# Main application window
# ---------------------------------------------------------------------------

class SmartLabGuardianUI:
    """Single-window Tkinter UI for SmartLab Guardian mode selection."""

    def __init__(self) -> None:
        self.config = AgentConfig.from_environment()
        self.client = IPCClient()
        self._admin_event_id: str | None = None
        self._poll_job: str | None = None
        self._auth_poll_job: str | None = None
        self._service_retry_job: str | None = None
        self._notice_job: str | None = None
        self._service_status: dict[str, Any] = {}
        self._auth_status_label: tk.Label | None = None
        self._enrollment_code_entry: tk.Entry | None = None
        self._enrollment_status_label: tk.Label | None = None
        self._enrollment_frame: tk.Frame | None = None
        self._admin_button: tk.Button | None = None
        self._handoff_status_label: tk.Label | None = None
        self._handoff_in_progress = False
        self._legacy_logout_pending = False
        self._legacy_logout_retryable = False
        self._exit_logged = False
        self._shown_commands: set[str] = set()
        self._shutdown_popup: tk.Toplevel | None = None
        self._shutdown_countdown_lbl: tk.Label | None = None
        self._active_shutdown_event_id: str | None = None
        self._vision_stop = threading.Event()
        self._vision_thread: threading.Thread | None = None
        self._student: dict[str, Any] = {}

        self.root = tk.Tk()
        self.root.title("SmartLab Guardian")
        self.root.configure(bg=DARK_BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)
        self._centre(480, 360)

        self._setup_styles()
        self._build_ui()
        self._connect_to_service()

    # ------------------------------------------------------------------
    # Window setup
    # ------------------------------------------------------------------

    def _centre(self, w: int, h: int) -> None:
        self.root.geometry(f"{w}x{h}")
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _setup_styles(self) -> None:
        try:
            self._font_title = tkfont.Font(family="Segoe UI", size=16, weight="bold")
            self._font_body  = tkfont.Font(family="Segoe UI", size=10)
            self._font_btn   = tkfont.Font(family="Segoe UI", size=11, weight="bold")
            self._font_small = tkfont.Font(family="Segoe UI", size=8)
        except Exception:
            self._font_title = tkfont.Font(size=16, weight="bold")
            self._font_body  = tkfont.Font(size=10)
            self._font_btn   = tkfont.Font(size=11, weight="bold")
            self._font_small = tkfont.Font(size=8)

    def _build_ui(self) -> None:
        """Initial scaffolding hook before service state is connected and rendered."""
        pass

    # ------------------------------------------------------------------
    # Frame factory helpers
    # ------------------------------------------------------------------

    def _clear(self) -> None:
        for widget in self.root.winfo_children():
            widget.destroy()
        if self._poll_job:
            try:
                self.root.after_cancel(self._poll_job)
            except Exception:
                pass
            self._poll_job = None
        if self._auth_poll_job:
            try:
                self.root.after_cancel(self._auth_poll_job)
            except Exception:
                pass
            self._auth_poll_job = None
        if self._service_retry_job:
            try:
                self.root.after_cancel(self._service_retry_job)
            except Exception:
                pass
            self._service_retry_job = None
        if self._notice_job:
            try:
                self.root.after_cancel(self._notice_job)
            except Exception:
                pass
            self._notice_job = None
        self._student = {}
        self._auth_status_label = None
        self._enrollment_code_entry = None
        self._enrollment_status_label = None
        self._enrollment_frame = None
        self._admin_button = None
        self._handoff_status_label = None

    def _header(self, parent: tk.Widget) -> None:
        tk.Label(
            parent, text="🔒 SmartLab Guardian", font=self._font_title,
            bg=DARK_BG, fg=ACCENT_GREEN,
        ).pack(pady=(18, 4))

    def _status_label(self, parent: tk.Widget, text: str, colour: str = TEXT_DIM) -> tk.Label:
        lbl = tk.Label(parent, text=text, font=self._font_small, bg=DARK_BG, fg=colour)
        lbl.pack(pady=2)
        return lbl

    def _btn(self, parent: tk.Widget, text: str, command: Any, bg: str, hover: str) -> tk.Button:
        b = tk.Button(
            parent, text=text, font=self._font_btn, bg=bg, fg=TEXT_LIGHT,
            activebackground=hover, activeforeground=TEXT_LIGHT,
            relief="flat", cursor="hand2", width=24, pady=8,
            command=command,
        )
        b.bind("<Enter>", lambda _e: b.configure(bg=hover))
        b.bind("<Leave>", lambda _e: b.configure(bg=bg))
        b.pack(pady=6)
        return b

    # ------------------------------------------------------------------
    # Service connection
    # ------------------------------------------------------------------

    def _connect_to_service(self) -> None:
        try:
            status = self.client.get_status()
            data = status.get("data", {})
            self._service_status = data if isinstance(data, dict) else {}
            mode_state = self._service_status.get("mode_state", "USER")
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return

        if mode_state == "ADMIN_ACTIVE":
            self._logout_admin()
        elif mode_state == "ADMIN_PENDING":
            self._show_admin_pending()
        else:
            self._show_mode_selection()

    # ------------------------------------------------------------------
    # Screen: Service unavailable
    # ------------------------------------------------------------------

    def _show_service_unavailable(self) -> None:
        self._clear()
        self._header(self.root)
        tk.Label(
            self.root,
            text="SmartLab Guardian Service is unavailable.",
            font=self._font_body, bg=DARK_BG, fg=ACCENT_WARN, wraplength=400,
        ).pack(pady=10)
        tk.Label(
            self.root,
            text="Ensure the SmartLab Guardian service is running\n"
                 "and try again.",
            font=self._font_small, bg=DARK_BG, fg=TEXT_DIM,
        ).pack(pady=4)
        self._btn(self.root, "Retry", self._connect_to_service, ACCENT_BLUE, BTN_HOVER_U)
        self._btn(self.root, "Close", lambda: self._close_ui("service_unavailable_close"), "#444", "#333")
        self._service_retry_job = self.root.after(2000, self._retry_service_connection)

    def _retry_service_connection(self) -> None:
        self._service_retry_job = None
        self._connect_to_service()

    def _show_admin_pending(self) -> None:
        self._clear()
        self._centre(500, 340)
        self._header(self.root)
        tk.Label(
            self.root,
            text="Administrator authorization pending, Student privileges remain.",
            font=self._font_title,
            bg=DARK_BG,
            fg=ACCENT_WARN,
            wraplength=440,
        ).pack(pady=(18, 8))
        tk.Label(
            self.root,
            text="Administrator mode becomes active only after successful authorization.",
            font=self._font_body,
            bg=DARK_BG,
            fg=TEXT_LIGHT,
            wraplength=420,
            justify="center",
        ).pack(pady=8)
        self._btn(
            self.root,
            "Cancel and return to Student Mode",
            self._select_user,
            BTN_USER,
            BTN_HOVER_U,
        )

    # ------------------------------------------------------------------
    # Screen: Mode selection (with countdown)
    # ------------------------------------------------------------------

    def _render_backend_auth_banner(self) -> None:
        auth_state = self._service_status.get("auth_state")
        if not auth_state:
            return
        diagnostic = self._service_status.get("auth_diagnostic") or auth_state
        authenticated = self._is_backend_authenticated()
        displayed_state = auth_state
        if auth_state == "AUTHENTICATED" and not authenticated:
            displayed_state = "UNVERIFIED"
            diagnostic = "Backend authentication has not been confirmed."
        self._auth_status_label = self._status_label(
            self.root,
            f"Agent connection: {displayed_state} — {diagnostic}",
            colour=ACCENT_GREEN if authenticated else ACCENT_WARN,
        )

    def _is_backend_authenticated(self) -> bool:
        return (
            self._service_status.get("enrolled") is True
            and self._service_status.get("auth_state") == "AUTHENTICATED"
        )

    def _render_enrollment_pairing(self) -> None:
        if self._is_backend_authenticated() or self._service_status.get("enrolled") is True:
            return

        frame = tk.Frame(self.root, bg=PANEL_BG, padx=12, pady=10)
        frame.pack(fill="x", padx=28, pady=(8, 2))
        self._enrollment_frame = frame
        tk.Label(
            frame,
            text="CONNECT WORKSTATION",
            font=self._font_btn,
            bg=PANEL_BG,
            fg=ACCENT_GREEN,
        ).pack(anchor="w")
        tk.Label(
            frame,
            text="Enrollment required. Enter the one-time code issued by an authorized "
                 "Workstations admin. The Agent stores its device credential locally; "
                 "it is never shown here.",
            font=self._font_small,
            bg=PANEL_BG,
            fg=TEXT_DIM,
            wraplength=390,
            justify="left",
        ).pack(anchor="w", pady=(3, 7))
        self._enrollment_code_entry = tk.Entry(
            frame,
            font=self._font_body,
            width=34,
            show="•",
            bg=DARK_BG,
            fg=TEXT_LIGHT,
            insertbackground=TEXT_LIGHT,
        )
        self._enrollment_code_entry.pack(fill="x", pady=(0, 6))
        self._enrollment_status_label = tk.Label(
            frame,
            text="",
            font=self._font_small,
            bg=PANEL_BG,
            fg=TEXT_DIM,
            wraplength=390,
            justify="left",
        )
        self._enrollment_status_label.pack(anchor="w")
        self._btn(frame, "Connect Workstation", self._submit_workstation_enrollment_code, ACCENT_BLUE, BTN_HOVER_U)

    def _submit_workstation_enrollment_code(self) -> None:
        if self._enrollment_code_entry is None or self._enrollment_status_label is None:
            return
        code = self._enrollment_code_entry.get().strip()
        self._enrollment_code_entry.delete(0, tk.END)
        if not 32 <= len(code) <= 128:
            self._enrollment_status_label.config(text="Enter the valid one-time code from Workstations.")
            code = ""
            return

        try:
            result = self.client.submit_workstation_enrollment_code(code)
        except ServiceUnavailableError:
            self._enrollment_status_label.config(text="Agent service is unavailable. Try again when it is running.")
            code = ""
            return
        finally:
            code = ""

        data = result.get("data", result)
        if not result.get("ok", True) or result.get("error") or data.get("error"):
            self._enrollment_status_label.config(
                text="Enrollment code was not accepted. Check that it is current and belongs to this workstation.",
            )
            return

        self._enrollment_status_label.config(
            text="Code handed securely to the Agent. Backend authentication is pending.",
            fg=ACCENT_WARN,
        )
        if self._auth_status_label is not None:
            self._auth_status_label.config(
                text="Agent connection: ENROLLING — waiting for authenticated Agent connection.",
                fg=ACCENT_WARN,
            )
        self._schedule_auth_refresh()

    def _schedule_auth_refresh(self) -> None:
        if self._auth_poll_job is not None:
            return
        if self._is_backend_authenticated():
            return
        self._auth_poll_job = self.root.after(3000, self._refresh_auth_status)

    def _refresh_auth_status(self) -> None:
        self._auth_poll_job = None
        try:
            response = self.client.get_status()
            data = response.get("data", {})
            if isinstance(data, dict):
                self._service_status = data
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return

        auth_state = self._service_status.get("auth_state", "UNKNOWN")
        diagnostic = self._service_status.get("auth_diagnostic") or auth_state
        authenticated = self._is_backend_authenticated()
        displayed_state = auth_state
        if auth_state == "AUTHENTICATED" and not authenticated:
            displayed_state = "UNVERIFIED"
            diagnostic = "Backend authentication has not been confirmed."
        if self._auth_status_label is not None:
            self._auth_status_label.config(
                text=f"Agent connection: {displayed_state} — {diagnostic}",
                fg=ACCENT_GREEN if authenticated else ACCENT_WARN,
            )
        if authenticated and self._enrollment_frame is not None:
            self._enrollment_frame.pack_forget()
            self._enrollment_frame = None
        elif not authenticated:
            self._schedule_auth_refresh()

    def _show_mode_selection(self, notice: str | None = None) -> None:
        self._clear()
        needs_enrollment = not self._is_backend_authenticated()
        self._centre(520, 640 if needs_enrollment else 420)
        self._header(self.root)
        self._render_backend_auth_banner()
        self._render_enrollment_pairing()
        tk.Label(
            self.root, text="Select operating mode for this session:",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT,
        ).pack(pady=(8, 0))

        self._countdown_var = tk.StringVar()
        self._countdown_remaining = _TIMEOUT
        countdown_lbl = tk.Label(
            self.root, textvariable=self._countdown_var,
            font=self._font_small, bg=DARK_BG, fg=TEXT_DIM,
        )
        countdown_lbl.pack()

        self._btn(self.root, "🎓  User / Student Mode", self._select_user, BTN_USER, BTN_HOVER_U)
        self._admin_button = self._btn(
            self.root,
            "🔑  Administrator Mode",
            self._select_admin,
            BTN_ADMIN,
            BTN_HOVER_A,
        )
        tk.Label(
            self.root,
            text=(
                "Application usage is monitored in Student Mode. Login-event monitoring is not "
                "active in this pilot. The Windows username is recorded for security events; "
                "events are retained for 30 days."
            ),
            font=self._font_small,
            bg=DARK_BG,
            fg=TEXT_DIM,
            wraplength=460,
            justify="center",
        ).pack(padx=24, pady=(8, 2))
        self._handoff_status_label = tk.Label(
            self.root,
            text=notice or "",
            font=self._font_small,
            bg=DARK_BG,
            fg=ACCENT_WARN,
            wraplength=440,
        )
        self._handoff_status_label.pack(pady=(2, 0))
        if self._legacy_logout_retryable:
            self._btn(
                self.root,
                "Retry native session logout",
                self._logout_admin,
                ACCENT_BLUE,
                BTN_HOVER_U,
            )

        self._tick_countdown()
        self._schedule_auth_refresh()

    def _tick_countdown(self) -> None:
        if self._countdown_remaining <= 0:
            self._select_user()
            return
        self._countdown_var.set(f"Auto-selecting User mode in {int(self._countdown_remaining)} s…")
        self._countdown_remaining -= 1
        self._poll_job = self.root.after(1000, self._tick_countdown)

    # ------------------------------------------------------------------
    # User mode
    # ------------------------------------------------------------------

    def _select_user(self) -> None:
        try:
            result = self.client.request_user_mode()
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return
        data = result.get("data", result)
        if result.get("error") or data.get("error"):
            self._connect_to_service()
            return
        self._service_status.update(data)
        if data.get("mode_state") == "ADMIN_ACTIVE":
            self._logout_admin()
            return
        self._show_user_active()

    def _show_user_active(self) -> None:
        self._clear()
        needs_enrollment = not self._is_backend_authenticated()
        self._centre(520, 740 if needs_enrollment else 560)
        self._header(self.root)
        self._render_backend_auth_banner()
        self._render_enrollment_pairing()
        tk.Label(
            self.root, text="🎓 USER / STUDENT MODE ACTIVE",
            font=self._font_title, bg=DARK_BG, fg=ACCENT_GREEN,
        ).pack(pady=(6, 2))
        tk.Label(
            self.root,
            text="This workstation is currently being monitored by SmartLab Guardian.\n\n"
                 "Monitored categories include:\n"
                 "• Application Activity\n"
                 "• Web Browsing Activity\n"
                 "• File Operations\n"
                 "• Workstation Presence\n\n"
                 "Note: Passwords and sensitive personal data are NOT recorded.",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT, justify="center", wraplength=440,
        ).pack(pady=(4, 8))
        exam = tk.Label(self.root, text="", font=self._font_btn, bg=DARK_BG, fg=ACCENT_WARN)
        exam.pack()
        camera = tk.Label(self.root, text="", font=self._font_small, bg=DARK_BG, fg=ACCENT_WARN)
        camera.pack()
        tk.Label(
            self.root, text="Need help? Describe it briefly (optional) and raise your hand.",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT,
        ).pack(pady=(6, 2))
        note = tk.Entry(self.root, font=self._font_body, width=40, bg=PANEL_BG, fg=TEXT_LIGHT,
                        insertbackground=TEXT_LIGHT, relief="flat")
        note.pack(ipady=4)
        hand = self._btn(self.root, "✋  Raise hand", self._toggle_hand, BTN_USER, BTN_HOVER_U)
        status = tk.Label(self.root, text="", font=self._font_body, bg=DARK_BG, fg=TEXT_DIM, wraplength=420)
        status.pack(pady=4)
        self._btn(
            self.root,
            "I UNDERSTAND",
            self._acknowledge_student_notice,
            BTN_USER,
            BTN_HOVER_U,
        )
        self._btn(self.root, "Minimise", self.root.iconify, ACCENT_BLUE, BTN_HOVER_U)
        self._student = {"exam": exam, "camera": camera, "note": note, "hand": hand, "status": status, "raised": False}
        self._schedule_auth_refresh()
        self._refresh_hand()
        self._start_notices()

    # ------------------------------------------------------------------
    # Student features: raise hand, instructor commands, exam banner, camera
    # ------------------------------------------------------------------

    @staticmethod
    def _data(response: Any) -> dict[str, Any] | None:
        if not isinstance(response, dict) or response.get("ok") is not True:
            return None
        data = response.get("data")
        return data if isinstance(data, dict) else None

    def _render_hand(self, hand: dict[str, Any] | None) -> None:
        widgets = self._student
        if not widgets or not widgets["status"].winfo_exists():
            return
        state = (hand or {}).get("status", "NONE")
        widgets["raised"] = state in {"OPEN", "ACKNOWLEDGED"}
        widgets["hand"].configure(text="⬇  Lower hand" if widgets["raised"] else "✋  Raise hand")
        if state == "OPEN":
            place = hand.get("position")
            text, colour = (f"Hand raised - you are number {place} in the queue." if place else "Hand raised."), ACCENT_GREEN
        elif state == "ACKNOWLEDGED":
            text, colour = "Your instructor has seen your request and is on the way.", ACCENT_GREEN
        elif hand is None:
            text, colour = "Help queue unavailable - the lab server could not be reached.", ACCENT_WARN
        else:
            text, colour = "", TEXT_DIM
        widgets["status"].configure(text=text, fg=colour)

    def _refresh_hand(self) -> None:
        try:
            self._render_hand((self._data(self.client.hand_status()) or {}).get("hand"))
        except ServiceUnavailableError:
            self._render_hand(None)

    def _toggle_hand(self) -> None:
        widgets = self._student
        try:
            if widgets.get("raised"):
                response = self.client.cancel_hand()
            else:
                response = self.client.raise_hand(widgets["note"].get().strip())
                widgets["note"].delete(0, "end")
            self._render_hand((self._data(response) or {}).get("hand"))
        except ServiceUnavailableError:
            self._render_hand(None)

    def _acknowledge_student_notice(self) -> None:
        """Keep the interactive UI alive in the background so IPC notices/shutdown warnings continue."""
        try:
            self.client.request_user_mode()
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return
        log_startup_event("student_acknowledged")
        self.root.iconify()

    def _start_notices(self) -> None:
        if self._notice_job is None:
            self._poll_notices()

    def _poll_notices(self) -> None:
        self._notice_job = None
        try:
            data = self._data(self.client.notifications()) or {}
        except ServiceUnavailableError:
            data = {}
        for command in data.get("commands", []):
            if command.get("command_id") not in self._shown_commands:
                self._shown_commands.add(command["command_id"])
                self._run_command(command)
        widgets = self._student
        if widgets and widgets["exam"].winfo_exists():
            widgets["exam"].configure(text="📝 EXAM IN PROGRESS - restricted apps and sites are blocked" if data.get("exam_mode") else "")
            widgets["camera"].configure(text="● Camera active - seat presence only, no video is recorded" if data.get("camera_active") else "")
            if widgets.get("raised"):
                self._refresh_hand()
        self._sync_shutdown_warning()
        self._sync_vision()
        self._notice_job = self.root.after(_NOTICE_POLL_MS, self._poll_notices)

    def _sync_shutdown_warning(self) -> None:
        try:
            warning_data = self._data(self.client.get_shutdown_warning()) or {}
        except ServiceUnavailableError:
            return
        status = str(warning_data.get("status") or "").upper()
        event_id = warning_data.get("event_id")
        if status in {"WARNING", "COUNTDOWN"} and isinstance(event_id, str) and event_id:
            remaining = int(warning_data.get("remaining_seconds") or 0)
            if self._active_shutdown_event_id != event_id:
                self._active_shutdown_event_id = event_id
                try:
                    self.client.acknowledge_shutdown_warning(event_id)
                except ServiceUnavailableError:
                    pass
                self._show_ipc_shutdown_popup(event_id, remaining)
            elif self._shutdown_countdown_lbl is not None and self._shutdown_countdown_lbl.winfo_exists():
                self._shutdown_countdown_lbl.configure(text=f"Shutting down in {remaining} seconds")
        else:
            self._close_ipc_shutdown_popup()

    def _show_ipc_shutdown_popup(self, event_id: str, remaining: int) -> None:
        self._close_ipc_shutdown_popup()
        self.root.deiconify()
        popup = tk.Toplevel(self.root)
        popup.title("SmartLab Guardian — Inactivity Warning")
        popup.configure(bg=DARK_BG)
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        tk.Label(
            popup,
            text="WORKSTATION INACTIVITY WARNING",
            font=self._font_btn,
            bg=DARK_BG,
            fg=ACCENT_WARN,
        ).pack(padx=24, pady=(18, 6))
        tk.Label(
            popup,
            text="This workstation appears inactive and will shut down automatically.",
            font=self._font_body,
            bg=DARK_BG,
            fg=TEXT_LIGHT,
            wraplength=360,
            justify="center",
        ).pack(padx=24, pady=4)
        countdown_lbl = tk.Label(
            popup,
            text=f"Shutting down in {remaining} seconds",
            font=self._font_title,
            bg=DARK_BG,
            fg=ACCENT_GREEN,
        )
        countdown_lbl.pack(pady=10)

        def _cancel() -> None:
            try:
                self.client.cancel_shutdown(event_id)
            except ServiceUnavailableError:
                pass
            self._close_ipc_shutdown_popup()

        tk.Button(
            popup,
            text="CANCEL SHUTDOWN",
            font=self._font_btn,
            bg=BTN_USER,
            fg=TEXT_LIGHT,
            relief="flat",
            padx=18,
            pady=6,
            command=_cancel,
        ).pack(pady=(4, 18))
        popup.protocol("WM_DELETE_WINDOW", _cancel)
        popup.bind("<Any-KeyPress>", lambda _e: _cancel())
        popup.bell()
        self._shutdown_popup = popup
        self._shutdown_countdown_lbl = countdown_lbl

    def _close_ipc_shutdown_popup(self) -> None:
        self._active_shutdown_event_id = None
        self._shutdown_countdown_lbl = None
        if self._shutdown_popup is not None:
            try:
                if self._shutdown_popup.winfo_exists():
                    self._shutdown_popup.destroy()
            except Exception:
                pass
            self._shutdown_popup = None

    def _run_command(self, command: dict[str, Any]) -> None:
        command_id = command["command_id"]
        if command.get("kind") == "LOCK_SCREEN":
            ok = lock_workstation()
            self._report(command_id, "COMPLETED" if ok else "FAILED", "Screen locked" if ok else "Lock not supported")
            return
        self._message_popup(str(command.get("message") or ""))
        self._report(command_id, "COMPLETED", "Shown on screen")

    def _report(self, command_id: str, status: str, result: str) -> None:
        try:
            self.client.command_done(command_id, status, result)
        except ServiceUnavailableError:
            self._shown_commands.discard(command_id)  # retry on the next poll

    def _message_popup(self, text: str) -> None:
        self.root.deiconify()
        popup = tk.Toplevel(self.root)
        popup.title("Message from your instructor")
        popup.configure(bg=PANEL_BG)
        popup.attributes("-topmost", True)
        popup.resizable(False, False)
        tk.Label(popup, text="📣 Message from your instructor", font=self._font_btn, bg=PANEL_BG, fg=ACCENT_GREEN).pack(padx=24, pady=(18, 6))
        tk.Label(popup, text=text, font=self._font_body, bg=PANEL_BG, fg=TEXT_LIGHT, wraplength=380, justify="left").pack(padx=24, pady=6)
        tk.Button(popup, text="OK", font=self._font_btn, bg=BTN_USER, fg=TEXT_LIGHT, relief="flat", width=12,
                  command=popup.destroy).pack(pady=(6, 18))
        popup.bell()

    def _sync_vision(self) -> None:
        """In service mode the camera is sampled here, in the student's own session, and reported to the service."""
        try:
            config = self._data(self.client.vision_config()) or {}
        except ServiceUnavailableError:
            config = {}
        wanted = config.get("enabled") is True
        running = self._vision_thread is not None and self._vision_thread.is_alive()
        if wanted and not running:
            self._vision_stop.clear()
            self._vision_thread = threading.Thread(target=self._vision_loop, args=(config,), daemon=True)
            self._vision_thread.start()
        elif not wanted and running:
            self._vision_stop.set()

    def _vision_loop(self, config: dict[str, Any]) -> None:
        from ..app.monitoring.vision import VisionMonitor

        monitor = VisionMonitor(True, interval=float(config.get("interval") or 5), detector_spec=str(config.get("detector") or ""),
                                camera_index=int(config.get("camera_index") or 0))
        client = IPCClient()
        try:
            while not self._vision_stop.is_set():
                observation = monitor.sample().as_payload()
                observation.pop("observed_at", None)
                try:
                    client.vision_report(observation)
                except ServiceUnavailableError:
                    pass
                self._vision_stop.wait(monitor.interval)
        finally:
            monitor.stop()  # releases the camera so its light goes off

    # ------------------------------------------------------------------
    # Admin mode — browser login handoff
    # ------------------------------------------------------------------

    def _select_admin(self) -> None:
        if self._handoff_in_progress:
            return
        self._handoff_in_progress = True
        if self._poll_job:
            try:
                self.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if self._admin_button is not None:
            self._admin_button.configure(state=tk.DISABLED)
        if self._handoff_status_label is not None:
            self._handoff_status_label.configure(text="Opening administrator sign-in…")

        try:
            login_url = validate_dashboard_login_url(self.config.dashboard_login_url)
            opened = webbrowser.open(login_url, new=2)
        except (ValueError, webbrowser.Error, OSError) as exc:
            self._handoff_failed(f"Could not open administrator sign-in: {exc}")
            return

        if not opened:
            self._handoff_failed(
                "Could not open the configured sign-in page. Check the default browser, "
                "then retry or choose Student Mode."
            )
            return

        log_startup_event("administrator_browser_handoff")
        self._close_ui("administrator_browser_handoff", request_student_mode=False)

    def _handoff_failed(self, message: str) -> None:
        self._handoff_in_progress = False
        if self._admin_button is not None:
            self._admin_button.configure(state=tk.NORMAL)
        if self._handoff_status_label is not None:
            self._handoff_status_label.configure(text=message, fg=ACCENT_WARN)

    # ------------------------------------------------------------------
    # Go back / logout
    # ------------------------------------------------------------------

    def _go_back(self) -> None:
        event_id = self._admin_event_id or ""
        try:
            result = self.client.cancel_admin_mode(event_id)
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return
        if result.get("error"):
            self._connect_to_service()
            return
        self._admin_event_id = None
        self._service_status["mode_state"] = "USER"
        self._show_mode_selection()

    def _logout_admin(self) -> None:
        try:
            result = self.client.logout_admin()
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return
        data = result.get("data", result)
        self._legacy_logout_pending = data.get("server_revoked") is False
        self._legacy_logout_retryable = bool(data.get("retryable", False))
        self._service_status["mode_state"] = data.get("mode_state", "USER")
        notice = None
        if self._legacy_logout_pending:
            if self._legacy_logout_retryable:
                notice = (
                    "The native session is inactive on this workstation, but server logout "
                    "could not be confirmed. Retry logout; server-side expiry remains authoritative."
                )
            else:
                notice = (
                    "The native session is inactive on this workstation, but server logout "
                    "could not be attempted. Server-side expiry remains authoritative."
                )
        self._show_mode_selection(notice=notice)

    def _on_window_close(self) -> None:
        self._close_ui("window_close")

    def _close_ui(self, reason: str, *, request_student_mode: bool = True) -> None:
        if self._exit_logged:
            return
        if request_student_mode and self._service_status.get("mode_state") != "ADMIN_ACTIVE":
            try:
                result = self.client.request_user_mode()
                data = result.get("data", result)
                if result.get("error") or data.get("error"):
                    reason = "cancellation_rejected_on_close"
            except ServiceUnavailableError:
                reason = "service_unavailable_on_close"
        self._vision_stop.set()
        self._clear()
        self._exit_logged = True
        log_startup_event("ui_exit", reason=reason)
        self.root.destroy()

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def run(self) -> None:
        self.root.mainloop()
        if not self._exit_logged:
            self._exit_logged = True
            log_startup_event("ui_exit", reason="mainloop_returned")


def launch() -> None:
    """Start the interactive UI.  Call from agent/ui/__main__.py."""
    try:
        app = SmartLabGuardianUI()
        log_startup_event("ui_started")
        app.run()
    except tk.TclError as exc:
        log_startup_failure("Cannot initialize the interactive UI", exc)
        raise SystemExit(f"Cannot start UI (no display?): {exc}") from exc
