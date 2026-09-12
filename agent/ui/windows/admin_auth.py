from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, QMessageBox, QStackedWidget
from PySide6.QtCore import Qt


class AdminAuthWindow(QWidget):
    def __init__(self, ipc_client, event_id: str, parent=None):
        super().__init__(parent)
        self.ipc_client = ipc_client
        self.event_id = event_id
        
        self.setWindowTitle("Administrator Authentication")
        self.setFixedSize(500, 300)
        
        self.stack = QStackedWidget(self)
        
        # Warning page
        self.warning_page = QWidget()
        warning_layout = QVBoxLayout()
        warning_layout.setAlignment(Qt.AlignCenter)
        
        warn_title = QLabel("RESTRICTED ACCESS")
        warn_title.setStyleSheet("font-size: 20px; font-weight: bold; color: #cc0000;")
        warn_title.setAlignment(Qt.AlignCenter)
        warning_layout.addWidget(warn_title)
        
        warn_text = QLabel(
            "You are attempting to access Administrator Mode.\n\n"
            "This mode is strictly for authorized personnel only.\n"
            "Unauthorized access attempts are logged and reported."
        )
        warn_text.setWordWrap(True)
        warn_text.setAlignment(Qt.AlignCenter)
        warning_layout.addWidget(warn_text)
        
        warn_btn_layout = QHBoxLayout()
        self.btn_cancel_warning = QPushButton("GO BACK")
        self.btn_continue = QPushButton("CONTINUE TO AUTHORIZATION")
        warn_btn_layout.addWidget(self.btn_cancel_warning)
        warn_btn_layout.addWidget(self.btn_continue)
        warning_layout.addLayout(warn_btn_layout)
        
        self.warning_page.setLayout(warning_layout)
        self.stack.addWidget(self.warning_page)
        
        # Login page
        self.login_page = QWidget()
        login_layout = QVBoxLayout()
        login_layout.setAlignment(Qt.AlignCenter)
        
        login_title = QLabel("Administrator Login")
        login_title.setStyleSheet("font-size: 20px; font-weight: bold;")
        login_title.setAlignment(Qt.AlignCenter)
        login_layout.addWidget(login_title)
        
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Username")
        self.username_input.setFixedWidth(250)
        login_layout.addWidget(self.username_input, alignment=Qt.AlignCenter)
        
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password")
        self.password_input.setEchoMode(QLineEdit.Password)
        self.password_input.setFixedWidth(250)
        login_layout.addWidget(self.password_input, alignment=Qt.AlignCenter)
        
        login_btn_layout = QHBoxLayout()
        self.btn_cancel_login = QPushButton("CANCEL")
        self.btn_login = QPushButton("LOGIN")
        login_btn_layout.addWidget(self.btn_cancel_login)
        login_btn_layout.addWidget(self.btn_login)
        login_layout.addLayout(login_btn_layout)
        
        self.login_page.setLayout(login_layout)
        self.stack.addWidget(self.login_page)
        
        main_layout = QVBoxLayout()
        main_layout.addWidget(self.stack)
        self.setLayout(main_layout)
        
        # Signals
        self.btn_continue.clicked.connect(self.show_login)
        self.btn_login.clicked.connect(self.submit_login)
        
    def show_login(self):
        self.stack.setCurrentIndex(1)
        self.username_input.setFocus()
        
    def submit_login(self):
        username = self.username_input.text()
        password = self.password_input.text()
        
        if not username or not password:
            QMessageBox.warning(self, "Error", "Username and password required.")
            return
            
        try:
            res = self.ipc_client.submit_admin_login(self.event_id, username, password)
            if res.get("ok"):
                QMessageBox.information(self, "Success", "Administrator Mode Active")
                self.close()
            else:
                QMessageBox.critical(self, "Error", res.get("detail", "Invalid credentials"))
                self.password_input.clear()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Service unavailable: {e}")
