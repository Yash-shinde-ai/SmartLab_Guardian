import sys
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QHBoxLayout, QMessageBox
from PySide6.QtCore import Qt

from agent.ui.windows.student_mode import StudentModeWindow
from agent.ui.windows.admin_auth import AdminAuthWindow

class MainWindow(QWidget):
    def __init__(self, ipc_client):
        super().__init__()
        self.ipc_client = ipc_client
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
        try:
            res = self.ipc_client.request_admin_mode()
            if res.get("ok"):
                event_id = res["data"].get("event_id", "")
                self.admin_window = AdminAuthWindow(self.ipc_client, event_id)
                self.admin_window.btn_cancel_warning.clicked.connect(self.cancel_admin_mode_warning)
                self.admin_window.btn_cancel_login.clicked.connect(self.cancel_admin_mode_login)
                self.admin_window.show()
                self.hide()
            else:
                QMessageBox.warning(self, "Error", f"Failed to request admin mode: {res.get('error')}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Service unavailable: {e}")
            
    def cancel_admin_mode_warning(self):
        self.ipc_client.cancel_admin_mode(self.admin_window.event_id)
        self.admin_window.close()
        self.show()
        
    def cancel_admin_mode_login(self):
        self.ipc_client.cancel_admin_mode(self.admin_window.event_id)
        self.admin_window.close()
        self.show()
