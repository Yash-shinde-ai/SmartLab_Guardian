import sys
from PySide6.QtWidgets import QApplication, QMessageBox

from agent.app.ipc.client import IPCClient, ServiceUnavailableError
from agent.ui.windows.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    
    ipc_client = IPCClient()
    
    # Check if service is available
    try:
        ipc_client.get_status()
    except ServiceUnavailableError as e:
        QMessageBox.critical(None, "SmartLab Guardian", f"Cannot connect to the monitoring service.\n\n{e}")
        return 1
        
    window = MainWindow(ipc_client)
    window.show()
    
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
