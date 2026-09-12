from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton
from PySide6.QtCore import Qt


class StudentModeWindow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Monitoring Notice")
        self.setFixedSize(500, 300)
        
        layout = QVBoxLayout()
        layout.setAlignment(Qt.AlignCenter)
        
        title = QLabel("Student / User Mode Active")
        title.setStyleSheet("font-size: 20px; font-weight: bold;")
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        notice = QLabel(
            "This workstation is currently being monitored by SmartLab Guardian.\n\n"
            "Monitored categories include:\n"
            "• Application Activity\n"
            "• Web Browsing Activity\n"
            "• File Operations\n"
            "• Workstation Presence\n\n"
            "Note: Passwords and sensitive personal data are NOT recorded."
        )
        notice.setWordWrap(True)
        notice.setAlignment(Qt.AlignCenter)
        layout.addWidget(notice)
        
        self.btn_understand = QPushButton("I UNDERSTAND")
        self.btn_understand.setFixedSize(200, 40)
        layout.addWidget(self.btn_understand, alignment=Qt.AlignCenter)
        
        self.setLayout(layout)
