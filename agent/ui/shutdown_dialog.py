"""SmartLab Guardian — Interactive Inactivity Shutdown Warning Dialog.

Displays a topmost visual countdown window with a CANCEL button.
Interacting with this dialog (clicking CANCEL or pressing any key/mouse)
generates Windows input events, resetting GetLastInputInfo and cancelling shutdown.
"""

from __future__ import annotations

import sys
import tkinter as tk

from . import ensure_tcl_tk_env

ensure_tcl_tk_env()


class ShutdownWarningDialog:
    def __init__(self, countdown_seconds: int = 30) -> None:
        self.countdown = countdown_seconds
        self.root = tk.Tk()
        self.root.title("SmartLab Guardian — Inactivity Warning")
        self.root.attributes("-topmost", True)
        self.root.geometry("460x270")
        self.root.configure(bg="#1a1a2e")
        self.root.resizable(False, False)

        # Center on screen
        self.root.update_idletasks()
        width = 460
        height = 270
        x = (self.root.winfo_screenwidth() // 2) - (width // 2)
        y = (self.root.winfo_screenheight() // 2) - (height // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

        title = tk.Label(
            self.root,
            text="WORKSTATION INACTIVITY WARNING",
            font=("Segoe UI", 13, "bold"),
            fg="#e94560",
            bg="#1a1a2e",
        )
        title.pack(pady=(22, 8))

        subtitle = tk.Label(
            self.root,
            text="This workstation has been inactive and is scheduled to shut down.",
            font=("Segoe UI", 9),
            fg="#eaeaea",
            bg="#1a1a2e",
        )
        subtitle.pack()

        self.lbl_countdown = tk.Label(
            self.root,
            text=f"Shutting down in {self.countdown} seconds",
            font=("Segoe UI", 16, "bold"),
            fg="#00b4d8",
            bg="#1a1a2e",
        )
        self.lbl_countdown.pack(pady=16)

        self.btn_cancel = tk.Button(
            self.root,
            text="CANCEL SHUTDOWN",
            font=("Segoe UI", 11, "bold"),
            bg="#0077b6",
            fg="white",
            activebackground="#023e8a",
            activeforeground="white",
            relief="flat",
            padx=24,
            pady=8,
            cursor="hand2",
            command=self.cancel,
        )
        self.btn_cancel.pack(pady=6)

        # Cancel on window close ('X' button), any key press, mouse click, or mouse movement
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)
        self.root.bind("<Any-KeyPress>", lambda _e: self.cancel())
        self.root.bind("<Button>", lambda _e: self.cancel())

        self._initial_mouse_pos: tuple[int, int] | None = None

        def _on_mouse_motion(event) -> None:
            if self._initial_mouse_pos is None:
                self._initial_mouse_pos = (event.x_root, event.y_root)
                return
            dx = abs(event.x_root - self._initial_mouse_pos[0])
            dy = abs(event.y_root - self._initial_mouse_pos[1])
            # Cancel immediately if cursor is moved across the dialog window
            if dx > 4 or dy > 4:
                self.cancel()

        self.root.bind("<Motion>", _on_mouse_motion)

        self.root.after(1000, self._tick)

    def _tick(self) -> None:
        self.countdown -= 1
        if self.countdown <= 0:
            self.lbl_countdown.config(text="Shutting down...", fg="#e94560")
            self.btn_cancel.config(state="disabled")
            self.root.after(1000, self._finish_countdown)
        else:
            self.lbl_countdown.config(text=f"Shutting down in {self.countdown} seconds")
            self.root.after(1000, self._tick)

    def _finish_countdown(self) -> None:
        self.root.destroy()
        sys.exit(0)

    def cancel(self) -> None:
        try:
            self.root.destroy()
        except Exception:
            pass
        sys.exit(2)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    seconds = 30
    if len(sys.argv) > 1:
        try:
            seconds = int(sys.argv[1])
        except ValueError:
            seconds = 30
    dialog = ShutdownWarningDialog(seconds)
    dialog.run()


if __name__ == "__main__":
    main()
