import webbrowser

from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QHBoxLayout, QMessageBox
from PySide6.QtCore import Qt

from agent.app.core.config import AgentConfig, validate_dashboard_login_url
from agent.ui.windows.student_mode import StudentModeWindow

class MainWindow(QWidget):
    def __init__(self, ipc_client):
        super().__init__()
        self.ipc_client = ipc_client
        self.dashboard_login_url = AgentConfig.from_environment().dashboard_login_url
        self._handoff_in_progress = False
        self.setWindowTitle("SmartLab Guardian")
        self.setFixedSize(600, 400)
        
        layout = QVBoxLayout()
        layout.setAlignment(Qt.AlignCenter)
        
        title = QLabel("SMARTLAB GUARDIAN")
        title.setStyleSheet("font-size: 24px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        subtitle = QLabel("Select Startup Mode")
        subtitle.setStyleSheet("font-size: 16px; margin-bottom: 30px;")
        subtitle.setAlignment(Qt.AlignCenter)
        layout.addWidget(subtitle)
        
        btn_layout = QHBoxLayout()
        self.btn_student = QPushButton("USER / STUDENT MODE")
        self.btn_student.setFixedSize(250, 60)
        
        self.btn_admin = QPushButton("ADMINISTRATOR MODE")
        self.btn_admin.setFixedSize(250, 60)
        
        btn_layout.addWidget(self.btn_student)
        btn_layout.addWidget(self.btn_admin)
        
        layout.addLayout(btn_layout)
        self.setLayout(layout)
        
        # Signals
        self.btn_student.clicked.connect(self.select_student_mode)
        self.btn_admin.clicked.connect(self.select_admin_mode)
        
    def select_student_mode(self):
        try:
            res = self.ipc_client.request_user_mode()
            if res.get("ok"):
                self.student_window = StudentModeWindow()
                self.student_window.btn_understand.clicked.connect(self.student_window.close)
                self.student_window.btn_understand.clicked.connect(self.close)
                self.student_window.show()
                self.hide()
            else:
                QMessageBox.warning(self, "Error", f"Failed to enter user mode: {res.get('error')}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Service unavailable: {e}")
            
    def select_admin_mode(self):
        if self._handoff_in_progress:
            return
        self._handoff_in_progress = True
        self.btn_admin.setEnabled(False)
        try:
            login_url = validate_dashboard_login_url(self.dashboard_login_url)
            opened = webbrowser.open(login_url, new=2)
        except (ValueError, webbrowser.Error, OSError) as exc:
            self._show_handoff_error(f"Could not open administrator sign-in: {exc}")
            return

        if not opened:
            self._show_handoff_error(
                "Could not open the configured sign-in page. Check the default browser, "
                "then retry or choose Student Mode."
            )
            return

        self.close()

    def _show_handoff_error(self, message: str) -> None:
        self._handoff_in_progress = False
        self.btn_admin.setEnabled(True)
        QMessageBox.critical(self, "SmartLab Guardian", message)
