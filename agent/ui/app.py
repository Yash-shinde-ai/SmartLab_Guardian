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
from tkinter import font as tkfont
from typing import Any

from ..app.ipc.client import IPCClient
from ..app.ipc.protocol import ServiceUnavailableError
from ..app.core.commands import lock_workstation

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
        self.client = IPCClient()
        self._admin_event_id: str | None = None
        self._poll_job: str | None = None
        self._notice_job: str | None = None
        self._shown_commands: set[str] = set()
        self._vision_stop = threading.Event()
        self._vision_thread: threading.Thread | None = None
        self._student: dict[str, Any] = {}

        self.root = tk.Tk()
        self.root.title("SmartLab Guardian")
        self.root.configure(bg=DARK_BG)
        self.root.resizable(False, False)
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
            mode_state = status.get("data", {}).get("mode_state", "USER")
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return

        if mode_state == "ADMIN_ACTIVE":
            snap = status.get("data", {}).get("admin_session")
            self._show_admin_active(snap)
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
        self._btn(self.root, "Close", self.root.destroy, "#444", "#333")

    # ------------------------------------------------------------------
    # Screen: Mode selection (with countdown)
    # ------------------------------------------------------------------

    def _show_mode_selection(self) -> None:
        self._clear()
        self._header(self.root)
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

        self._btn(self.root, "🎓  User / Student Mode",  self._select_user,  BTN_USER,  BTN_HOVER_U)
        self._btn(self.root, "🔑  Administrator Mode",   self._select_admin, BTN_ADMIN, BTN_HOVER_A)

        self._tick_countdown()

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
            self.client.request_user_mode()
        except ServiceUnavailableError:
            pass
        self._show_user_active()

    def _show_user_active(self) -> None:
        self._clear()
        self._centre(480, 430)
        self._header(self.root)
        tk.Label(
            self.root, text="🎓 STUDENT MODE",
            font=self._font_title, bg=DARK_BG, fg=ACCENT_GREEN,
        ).pack(pady=(4, 2))
        exam = tk.Label(self.root, text="", font=self._font_btn, bg=DARK_BG, fg=ACCENT_WARN)
        exam.pack()
        camera = tk.Label(self.root, text="", font=self._font_small, bg=DARK_BG, fg=ACCENT_WARN)
        camera.pack()
        tk.Label(
            self.root, text="Need help? Describe it briefly (optional) and raise your hand.",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT,
        ).pack(pady=(10, 4))
        note = tk.Entry(self.root, font=self._font_body, width=40, bg=PANEL_BG, fg=TEXT_LIGHT,
                        insertbackground=TEXT_LIGHT, relief="flat")
        note.pack(ipady=4)
        hand = self._btn(self.root, "✋  Raise hand", self._toggle_hand, BTN_USER, BTN_HOVER_U)
        status = tk.Label(self.root, text="", font=self._font_body, bg=DARK_BG, fg=TEXT_DIM, wraplength=420)
        status.pack(pady=4)
        self._btn(self.root, "Minimise", self.root.iconify, ACCENT_BLUE, BTN_HOVER_U)
        self._student = {"exam": exam, "camera": camera, "note": note, "hand": hand, "status": status, "raised": False}
        # Closing the window would stop instructor messages and help updates, so it minimises instead.
        self.root.protocol("WM_DELETE_WINDOW", self.root.iconify)
        self._refresh_hand()
        self._start_notices()

    # ------------------------------------------------------------------
    # Student features: raise hand, instructor commands, exam banner, camera
    # ------------------------------------------------------------------

    @staticmethod
    def _data(response: dict[str, Any]) -> dict[str, Any] | None:
        return response.get("data") if response.get("ok") else None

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
        self._sync_vision()
        self._notice_job = self.root.after(_NOTICE_POLL_MS, self._poll_notices)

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
        wanted = bool(config.get("enabled"))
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
    # Admin mode — step 1: warning
    # ------------------------------------------------------------------

    def _select_admin(self) -> None:
        if self._poll_job:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        try:
            result = self.client.request_admin_mode()
        except ServiceUnavailableError:
            self._show_service_unavailable()
            return

        data = result.get("data", result)
        self._admin_event_id = data.get("event_id")
        self._show_admin_warning()

    def _show_admin_warning(self) -> None:
        self._clear()
        self._header(self.root)
        tk.Label(
            self.root, text="⚠️  RESTRICTED ACCESS",
            font=self._font_title, bg=DARK_BG, fg=ACCENT_WARN,
        ).pack(pady=(8, 2))
        tk.Label(
            self.root,
            text="Administrator access is logged and monitored.\n"
                 "Unauthorised access attempts are recorded.",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT, justify="center", wraplength=400,
        ).pack(pady=8)
        self._btn(self.root, "Continue to Authorization", self._show_login_form, BTN_ADMIN, BTN_HOVER_A)
        self._btn(self.root, "Go Back",                   self._go_back,         ACCENT_BLUE, BTN_HOVER_U)

    # ------------------------------------------------------------------
    # Admin mode — step 2: login form
    # ------------------------------------------------------------------

    def _show_login_form(self) -> None:
        self._clear()
        self._header(self.root)
        tk.Label(
            self.root, text="Administrator Login",
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT,
        ).pack(pady=(8, 4))

        form = tk.Frame(self.root, bg=DARK_BG)
        form.pack()

        tk.Label(form, text="Username:", font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT).grid(row=0, column=0, sticky="e", padx=6, pady=4)
        self._username_entry = tk.Entry(form, font=self._font_body, width=22, bg=PANEL_BG, fg=TEXT_LIGHT, insertbackground=TEXT_LIGHT)
        self._username_entry.grid(row=0, column=1, padx=6, pady=4)

        tk.Label(form, text="Password:", font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT).grid(row=1, column=0, sticky="e", padx=6, pady=4)
        self._password_entry = tk.Entry(form, font=self._font_body, width=22, show="●", bg=PANEL_BG, fg=TEXT_LIGHT, insertbackground=TEXT_LIGHT)
        self._password_entry.grid(row=1, column=1, padx=6, pady=4)

        self._login_status = tk.Label(self.root, text="", font=self._font_small, bg=DARK_BG, fg=ACCENT_WARN)
        self._login_status.pack(pady=2)

        self._btn(self.root, "Login", self._submit_login, BTN_ADMIN, BTN_HOVER_A)
        self._btn(self.root, "Go Back", self._go_back,   ACCENT_BLUE, BTN_HOVER_U)

        self._username_entry.focus_set()
        self.root.bind("<Return>", lambda _: self._submit_login())

    def _submit_login(self) -> None:
        username = self._username_entry.get()
        password = self._password_entry.get()
        # Clear password widget immediately — before the IPC call returns
        self._password_entry.delete(0, tk.END)

        if not username or not password:
            self._login_status.config(text="Username and password are required.")
            return

        self._login_status.config(text="Authenticating…", fg=ACCENT_GREEN)
        self.root.update_idletasks()

        # Send credentials to service via IPC (not to any other destination)
        try:
            result = self.client.submit_admin_login(
                event_id=self._admin_event_id or "",
                username=username,
                password=password,
            )
        except ServiceUnavailableError:
            self._login_status.config(text="Service unavailable during login.", fg=ACCENT_WARN)
            return
        finally:
            # Ensure password local variable is cleared even on exception
            password = ""  # noqa: F841

        data = result.get("data", result)
        if not result.get("ok", True) or result.get("error"):
            self._login_status.config(text="Authentication failed. Check credentials.", fg=ACCENT_WARN)
            return

        self._show_admin_active(data)

    # ------------------------------------------------------------------
    # Admin active screen
    # ------------------------------------------------------------------

    def _show_admin_active(self, session_data: dict | None) -> None:
        self._clear()
        self._header(self.root)
        tk.Label(
            self.root, text="🔑 ADMINISTRATOR MODE ACTIVE",
            font=self._font_title, bg=DARK_BG, fg=ACCENT_WARN,
        ).pack(pady=(8, 4))

        if session_data:
            role     = session_data.get("role", "")
            exp      = session_data.get("expires_at", "")[:19].replace("T", " ")
            info_txt = f"Role: {role}\nSession expires: {exp} UTC"
        else:
            info_txt = "Session active"

        tk.Label(
            self.root, text=info_txt,
            font=self._font_body, bg=DARK_BG, fg=TEXT_LIGHT, justify="center",
        ).pack(pady=6)

        self._session_status_lbl = tk.Label(self.root, text="", font=self._font_small, bg=DARK_BG, fg=TEXT_DIM)
        self._session_status_lbl.pack()

        self._btn(self.root, "Logout", self._logout_admin, ACCENT_BLUE, BTN_HOVER_U)
        self._btn(self.root, "Close",  self.root.destroy,   "#444",    "#333")

        # Begin polling session validity
        self._poll_admin_session()

    def _poll_admin_session(self) -> None:
        try:
            result = self.client.get_admin_session()
            data = result.get("data", {})
            mode_state = data.get("mode_state", "")
            if mode_state in ("ADMIN_EXPIRED", "ADMIN_LOGGED_OUT", "USER"):
                self._session_status_lbl.config(text="Session expired — returning to User Mode.", fg=ACCENT_WARN)
                self.root.after(2000, self._show_mode_selection)
                return
        except ServiceUnavailableError:
            self._session_status_lbl.config(text="Service unavailable.", fg=ACCENT_WARN)

        self._poll_job = self.root.after(_POLL_INTERVAL_MS, self._poll_admin_session)

    # ------------------------------------------------------------------
    # Go back / logout
    # ------------------------------------------------------------------

    def _go_back(self) -> None:
        event_id = self._admin_event_id or ""
        try:
            self.client.cancel_admin_mode(event_id)
        except ServiceUnavailableError:
            pass
        self._admin_event_id = None
        self._show_mode_selection()

    def _logout_admin(self) -> None:
        try:
            self.client.logout_admin()
        except ServiceUnavailableError:
            pass
        self._admin_event_id = None
        self._show_mode_selection()

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def run(self) -> None:
        self.root.mainloop()


def launch() -> None:
    """Start the interactive UI.  Call from agent/ui/__main__.py."""
    try:
        app = SmartLabGuardianUI()
        app.run()
    except tk.TclError as exc:
        # Running headless (no display) — not an error for the service.
        raise SystemExit(f"Cannot start UI (no display?): {exc}") from exc
