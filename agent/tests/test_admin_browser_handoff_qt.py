from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication

from agent.ui.windows.main_window import MainWindow


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_qt_admin_selection_opens_browser_without_admin_ipc(qt_app):
    client = MagicMock()
    window = MainWindow(client)

    def reenter_handoff(_url, **_kwargs):
        window.select_admin_mode()
        return True

    with patch("agent.ui.windows.main_window.webbrowser.open", side_effect=reenter_handoff) as open_browser:
        window.select_admin_mode()

    open_browser.assert_called_once()
    client.request_admin_mode.assert_not_called()
    client.submit_admin_login.assert_not_called()
    assert not window.isVisible()


def test_qt_browser_failure_keeps_retry_available(qt_app):
    client = MagicMock()
    window = MainWindow(client)

    with (
        patch("agent.ui.windows.main_window.webbrowser.open", return_value=False),
        patch("agent.ui.windows.main_window.QMessageBox.critical"),
    ):
        window.select_admin_mode()

    assert window._handoff_in_progress is False
    assert window.btn_admin.isEnabled()
    client.request_admin_mode.assert_not_called()
    window.close()
