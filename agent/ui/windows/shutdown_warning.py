from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QMessageBox
from PySide6.QtCore import Qt, QTimer


class ShutdownWarningWindow(QWidget):
    def __init__(self, countdown_seconds: int, parent=None):
        super().__init__(parent)
        self.countdown = countdown_seconds
        
        self.setWindowTitle("Shutdown Warning")
        self.setFixedSize(400, 200)
        
        # Ensure it stays on top
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        
        layout = QVBoxLayout()
        layout.setAlignment(Qt.AlignCenter)
        
        title = QLabel("This computer appears to be inactive.")
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        self.lbl_countdown = QLabel(f"The workstation will shut down in:\n\n{self.countdown} seconds")
        self.lbl_countdown.setStyleSheet("font-size: 14px;")
        self.lbl_countdown.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.lbl_countdown)
        
        self.btn_cancel = QPushButton("CANCEL")
        self.btn_cancel.setFixedSize(150, 40)
        layout.addWidget(self.btn_cancel, alignment=Qt.AlignCenter)
        
        self.setLayout(layout)
        
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_countdown)
        self.timer.start(1000)
        
    def update_countdown(self):
        self.countdown -= 1
        if self.countdown <= 0:
            self.lbl_countdown.setText("Shutting down...")
            self.timer.stop()
            self.btn_cancel.setEnabled(False)
        else:
            self.lbl_countdown.setText(f"The workstation will shut down in:\n\n{self.countdown} seconds")
